"""
抓取人口與環境分頁官方指標：
1. 人口（內政部戶政司 info-popudata ODS 直載）：
   - m0s1：現住人口數
   - m0s2：人口總增加、出生數
   - m0s6：遷入、遷出、淨遷入
2. 環境（環境部 API STAT_P_115，需設定 MOENV_API_KEY）。

原則：禁止編造任何數字；未取得之項目存 null，失敗時保留上一次成功數據。
"""
from __future__ import annotations

import copy
import os
import re
from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import requests

from common import (
    CITIES,
    DEFAULT_HEADERS,
    TZ_TAIPEI,
    fmt_roc_ym,
    http_request,
    latest_complete_six_city_ym,
    load_existing_domain,
    make_meta,
    normalize_city,
    now_taipei_iso,
    parse_ods_rows,
    write_staging,
)

MOI_PORTAL_URL = "https://www.ris.gov.tw/app/portal/346"
RIS_PANEL_URL = "https://www.ris.gov.tw/info-popudata/app/awFastDownload/toMain_panel"
RIS_VIEW_URL = "https://www.ris.gov.tw/info-popudata/app/awFastDownload/view"
MOENV_AQI_STAT_API = "https://data.moenv.gov.tw/api/v2/stat_p_115"
MOENV_PORTAL_URL = "https://airtw.moenv.gov.tw/"


def _to_float(val: str) -> Optional[float]:
    s = str(val or "").replace("–", "-").replace("−", "-").replace("－", "-")
    s = re.sub(r"[,\s%]", "", s)
    if not s or s in ("-", "—", "…"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _create_ris_session() -> Tuple[requests.Session, Optional[str]]:
    """取得內政部戶政司 info-popudata 的 Session Cookie 與 CSRF Token。"""
    sess = requests.Session()
    sess.headers.update(DEFAULT_HEADERS)
    r0 = sess.get(RIS_PANEL_URL, timeout=20, verify=False)
    r0.raise_for_status()
    m_csrf = (
        re.search(r'name="_csrf"\s+content="([^"]+)"', r0.text)
        or re.search(r'name="_csrf"\s+value="([^"]+)"', r0.text)
    )
    return sess, (m_csrf.group(1) if m_csrf else None)


def _fetch_ris_ods(
    sess: requests.Session, csrf: Optional[str], m4c: str, d5c: str, sheet_index: int = 0
) -> Optional[List[List[str]]]:
    """集中封裝內政部戶政司 info-popudata ODS 下載（帶 Session + CSRF）。"""
    hdrs = {"Referer": RIS_PANEL_URL}
    form: Dict[str, str] = {"type": "ods", "m4c": m4c, "d5c": d5c}
    if csrf:
        form["_csrf"] = csrf
        hdrs["X-CSRF-TOKEN"] = csrf
    resp = sess.post(RIS_VIEW_URL, data=form, headers=hdrs, timeout=20, verify=False)
    if resp.status_code != 200:
        return None
    ct = (resp.headers.get("Content-Type") or "").lower()
    if "html" in ct or len(resp.content) < 2000:
        return None
    return parse_ods_rows(resp.content, sheet_index=sheet_index)


def fetch_moi_population_series(existing_series: Dict[str, Any]) -> Dict[str, Dict[str, Dict[str, Optional[float]]]]:
    """
    抓取近 14 個月（涵蓋最新月、去年同期與 12 月走勢）的六都人口數、人口增減、淨遷入、出生數。
    - m0s1 (sheet 1): 各縣市現住人口數 (col 6)
    - m0s2 (sheet 0): 人口總增加 (col 1)、自然增加 (col 4)、出生數 (col 7)；淨遷入＝總增加－自然增加
    """
    sess, csrf = _create_ris_session()
    series: Dict[str, Dict[str, Dict[str, Optional[float]]]] = {
        "人口數": copy.deepcopy(existing_series.get("人口數") or {c: {} for c in CITIES}),
        "人口增減": copy.deepcopy(existing_series.get("人口增減") or {c: {} for c in CITIES}),
        "淨遷入": copy.deepcopy(existing_series.get("淨遷入") or {c: {} for c in CITIES}),
        "出生數": copy.deepcopy(existing_series.get("出生數") or {c: {} for c in CITIES}),
    }
    for k in series:
        for c in CITIES:
            series[k].setdefault(c, {})

    now = datetime.now(TZ_TAIPEI)
    y, m = now.year - 1911, now.month
    target_yms: List[Tuple[int, int]] = []
    for _ in range(14):
        m -= 1
        if m <= 0:
            m = 12
            y -= 1
        target_yms.append((y, m))

    fetched_months = 0
    for yr, mo in target_yms:
        ym = fmt_roc_ym(yr, mo)
        d5c = f"{yr:03d}{mo:02d}"

        already_complete = all(
            isinstance(series[k][c].get(ym), (int, float))
            for k in ("人口數", "人口增減", "淨遷入", "出生數")
            for c in CITIES
        )
        if already_complete and fetched_months >= 2:
            continue

        # m0s1 sheet 1: 各縣市現住人口數
        rows1 = _fetch_ris_ods(sess, csrf, "m0s1", d5c, sheet_index=1)
        if not rows1:
            continue
        got_any = False
        for row in rows1:
            if len(row) < 7:
                continue
            city = normalize_city(row[0])
            if city not in CITIES:
                continue
            pop_val = _to_float(row[6])
            if pop_val is not None and pop_val >= 1_500_000:
                series["人口數"][city][ym] = round(pop_val)
                got_any = True

        # m0s2 sheet 0: 總增加 (col 1)、自然增加 (col 4)、出生數 (col 7)
        rows2 = _fetch_ris_ods(sess, csrf, "m0s2", d5c, sheet_index=0)
        if rows2:
            for row in rows2:
                if len(row) < 8:
                    continue
                city = normalize_city(row[0])
                if city not in CITIES:
                    continue
                v_tot_inc = _to_float(row[1])
                v_nat_inc = _to_float(row[4])
                v_birth = _to_float(row[7])
                if v_tot_inc is not None:
                    series["人口增減"][city][ym] = round(v_tot_inc)
                if v_tot_inc is not None and v_nat_inc is not None:
                    series["淨遷入"][city][ym] = round(v_tot_inc - v_nat_inc)
                if v_birth is not None and v_birth >= 0:
                    series["出生數"][city][ym] = round(v_birth)

        if got_any:
            fetched_months += 1

    return series


def fetch_moenv_aqi_stats(api_key: str) -> Dict[str, Any]:
    resp = http_request(
        "GET",
        MOENV_AQI_STAT_API,
        params={"api_key": api_key, "limit": 1000, "format": "json"},
        timeout=20,
        retries=3,
    )
    records = resp.json().get("records", [])
    if not records:
        raise ValueError("環境部 STAT_P_115 回傳空資料")
    good_ratio: Dict[str, Dict[str, Optional[float]]] = defaultdict(dict)
    for rec in records:
        city = normalize_city(rec.get("itemname") or rec.get("county") or "")
        if city not in CITIES:
            continue
        period = str(rec.get("itemunit") or rec.get("year") or "").strip()
        val = _to_float(rec.get("itemvalue"))
        if period and val is not None:
            good_ratio[city][period] = val
    return dict(good_ratio)


def main() -> None:
    existing = copy.deepcopy(load_existing_domain("population_env") or {"population": {}, "environment": {}})
    fetched_at = now_taipei_iso()

    # 1. 人口（內政部戶政司 ODS 直載）
    pop = existing.get("population") or {}
    pop_status = "pending"
    pop_err: Optional[str] = None
    try:
        pop_series = fetch_moi_population_series(pop.get("series") or {})
        pop["series"] = pop_series
        pop["latest"] = latest_complete_six_city_ym(pop_series.get("人口數", {}))
        pop_status = "ok" if pop["latest"] else "pending"
        print(f"[fetch_population_env] 內政部戶政司人口 ODS 抓取成功：latest={pop['latest']}")
    except Exception as exc:
        pop_status = "failed"
        pop_err = str(exc)
        print(f"[fetch_population_env] 人口資料抓取失敗，保留上次資料：{exc}")

    pop["meta"] = make_meta(
        source_name="內政部戶政司（人口統計資料庫 ODS）",
        source_url=MOI_PORTAL_URL,
        frequency="每月更新",
        period_latest=pop.get("latest"),
        note="含現住人口數、人口增減、淨遷入與出生數；直接取自戶政司各縣市月報 ODS。",
        status=pop_status,
        fetched_at=fetched_at,
        update_mode="自動",
        error=pop_err,
    )

    # 2. 環境（環境部 API，需 MOENV_API_KEY）
    env = existing.get("environment") or {}
    env_status = "pending"
    env_err: Optional[str] = None
    api_key = os.environ.get("MOENV_API_KEY", "").strip()
    if api_key:
        try:
            good_map = fetch_moenv_aqi_stats(api_key)
            if good_map:
                env.setdefault("series", {})["空品良好日數比例"] = good_map
                env_status = "ok"
                print("[fetch_population_env] 環境部 API 抓取成功")
        except Exception as exc:
            env_status = "failed"
            env_err = str(exc)
            print(f"[fetch_population_env] 環境部 API 抓取失敗：{exc}")
    else:
        env_err = "尚未設定環境變數 MOENV_API_KEY（請至 data.moenv.gov.tw 免費申請後存入 GitHub Secrets）"
        print(f"[fetch_population_env] 環境部：{env_err}")

    env.setdefault("series", {"PM2.5年均值": {c: {} for c in CITIES}, "空品良好日數比例": {c: {} for c in CITIES}})
    env["meta"] = make_meta(
        source_name="環境部 空氣品質監測網／環境資料開放平臺",
        source_url=MOENV_PORTAL_URL,
        frequency="每月更新",
        period_latest=env.get("latest"),
        note="PM2.5 年均值以歷年下降趨勢為主視覺；需設定 MOENV_API_KEY 啟用自動抓取。",
        status=env_status,
        fetched_at=fetched_at,
        update_mode="半自動",
        error=env_err,
    )

    overall = "ok" if (pop_status == "ok" and env_status == "ok") else (
        "failed" if (pop_status == "failed" and env_status == "failed") else "partial"
    )
    data = {
        "population": pop,
        "environment": env,
        "meta": make_meta(
            source_name="內政部戶政司／環境部空氣品質監測網",
            source_url=MOI_PORTAL_URL,
            frequency="每月更新",
            period_latest=pop.get("latest") or env.get("latest"),
            note="人口數據已自動串接戶政司月報；環境數據待設定 MOENV_API_KEY。",
            status=overall,
            fetched_at=fetched_at,
            update_mode="自動／半自動",
        ),
    }

    write_staging("population_env", {
        "domain": "population_env",
        "status": overall,
        "fetched_at": fetched_at,
        "data": data,
    })


if __name__ == "__main__":
    main()
