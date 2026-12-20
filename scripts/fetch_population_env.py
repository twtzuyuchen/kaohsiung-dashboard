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

import calendar
import copy
import os
import re
from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import requests
from bs4 import BeautifulSoup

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
MOENV_MONTH_VAL_URL = "https://airtw.moenv.gov.tw/CHT/Query/Month_Value.aspx"
MOENV_BAD_DAY_URL = "https://airtw.moenv.gov.tw/CHT/Query/Bad_Day.aspx"

# 環境部空品監測網六都測站對照表（依 airtw.moenv.gov.tw 正式測站分類）
STATION_TO_CITY: Dict[str, str] = {
    # 臺北市
    "陽明": "臺北市", "萬華": "臺北市", "士林": "臺北市", "大同": "臺北市",
    "中山": "臺北市", "古亭": "臺北市", "松山": "臺北市",
    # 新北市
    "板橋": "新北市", "林口": "新北市", "汐止": "新北市", "永和": "新北市",
    "三重": "新北市", "土城": "新北市", "新店": "新北市", "新莊": "新北市",
    "菜寮": "新北市", "淡水": "新北市", "富貴角": "新北市",
    # 桃園市
    "桃園": "桃園市", "龍潭": "桃園市", "觀音": "桃園市", "大園": "桃園市",
    "中壢": "桃園市", "平鎮": "桃園市",
    # 臺中市
    "豐原": "臺中市", "忠明": "臺中市", "大里": "臺中市", "西屯": "臺中市",
    "沙鹿": "臺中市", "臺灣大道": "臺中市",
    # 臺南市
    "安南": "臺南市", "新營": "臺南市", "臺南": "臺南市", "善化": "臺南市",
    # 高雄市
    "林森": "高雄市", "復興": "高雄市", "美濃": "高雄市", "鳳山": "高雄市",
    "橋頭": "高雄市", "楠梓": "高雄市", "左營": "高雄市", "仁武": "高雄市",
    "大寮": "高雄市", "小港": "高雄市", "前金": "高雄市", "前鎮": "高雄市",
    "林園": "高雄市",
}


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
    # 補齊 107–113 年底歷史基準與 109 年 6 月任期節點（已完整快取者自動略過）
    for hist_yr in range(107, now.year - 1911):
        if (hist_yr, 12) not in target_yms:
            target_yms.append((hist_yr, 12))
    if (109, 6) not in target_yms:
        target_yms.append((109, 6))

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


def _airtw_hidden_fields(html: str) -> Dict[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    return {
        inp["name"]: inp.get("value", "")
        for inp in soup.find_all("input")
        if inp.get("name") and inp.get("type") == "hidden"
    }


def fetch_airtw_pm25_and_good_days(
    existing_env_series: Dict[str, Any],
) -> Tuple[Dict[str, Dict[str, Optional[float]]], Dict[str, Dict[str, Optional[float]]], Optional[str]]:
    """
    無需 API Key，直接從環境部空氣品質監測網抓取：
    1. Month_Value.aspx（污染物測值月報表）：六都歷年（近 6 年）PM2.5 年均值／當年累計均值（μg/m³）
    2. Bad_Day.aspx（不良日數月報表 AQI > 100）：六都近 3 年空品良好／普通日數比例（AQI ≤ 100，%）
    已完整之過去年度會直接沿用快取，避免重複請求。
    """
    pm25_series: Dict[str, Dict[str, Optional[float]]] = copy.deepcopy(
        existing_env_series.get("PM2.5年均值") or {c: {} for c in CITIES}
    )
    good_series: Dict[str, Dict[str, Optional[float]]] = copy.deepcopy(
        existing_env_series.get("空品良好日數比例") or {c: {} for c in CITIES}
    )
    for c in CITIES:
        pm25_series.setdefault(c, {})
        good_series.setdefault(c, {})

    sess = requests.Session()
    sess.headers.update(DEFAULT_HEADERS)

    # 1. PM2.5 月報表 -> 年度均値（2021..最新年）
    r0 = sess.get(MOENV_MONTH_VAL_URL, timeout=20, verify=False)
    r0.raise_for_status()
    soup0 = BeautifulSoup(r0.text, "html.parser")
    yr_sel = soup0.find("select", {"name": "ctl00$CPH_Content$ddlQYear"})
    mo_sel = soup0.find("select", {"name": "ctl00$CPH_Content$ddlQMonth"})
    avail_years = [int(o["value"]) for o in yr_sel.find_all("option") if o.get("value", "").isdigit()] if yr_sel else []
    latest_yr = max(avail_years) if avail_years else datetime.now(TZ_TAIPEI).year
    latest_yr_months = [int(o["value"]) for o in mo_sel.find_all("option") if o.get("value", "").isdigit()] if mo_sel else [11]
    latest_mo = max(latest_yr_months) if latest_yr_months else 11
    hidden = _airtw_hidden_fields(r0.text)

    target_pm_years = [y for y in range(2018, latest_yr + 1) if y in avail_years]
    latest_ym_label: Optional[str] = None

    for yr in target_pm_years:
        roc_yr = yr - 1911
        is_current = (yr == latest_yr)
        ym_key = fmt_roc_ym(roc_yr, latest_mo if is_current else 12)
        if not is_current and all(isinstance(pm25_series[c].get(ym_key), (int, float)) for c in CITIES):
            continue

        months = list(range(1, latest_mo + 1)) if is_current else list(range(1, 13))
        city_vals: Dict[str, List[float]] = defaultdict(list)
        max_mo_seen = 0
        for mo in months:
            fd = dict(hidden)
            fd["ctl00$CPH_Content$ddlQYear"] = str(yr)
            fd["ctl00$CPH_Content$ddlQMonth"] = str(mo)
            fd["ctl00$CPH_Content$btnQuery"] = "查詢"
            resp = sess.post(MOENV_MONTH_VAL_URL, data=fd, timeout=20, verify=False)
            if resp.status_code != 200:
                continue
            hidden = _airtw_hidden_fields(resp.text) or hidden
            sp = BeautifulSoup(resp.text, "html.parser")
            got_mo = False
            for tb in sp.find_all("table"):
                trs = tb.find_all("tr")
                if len(trs) < 20:
                    continue
                for tr in trs[2:]:
                    tds = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
                    if len(tds) < 13:
                        continue
                    city = STATION_TO_CITY.get(tds[0])
                    if not city:
                        continue
                    v = _to_float(tds[11])  # PM2.5 月平均
                    if v is not None and 0 < v < 200:
                        city_vals[city].append(v)
                        got_mo = True
                if got_mo:
                    break
            if got_mo:
                max_mo_seen = max(max_mo_seen, mo)

        if max_mo_seen > 0 and all(len(city_vals[c]) > 0 for c in CITIES):
            # 清除同一年舊月份鍵（避免當年累計跨月重複）
            if is_current:
                for c in CITIES:
                    for old_k in [k for k in list(pm25_series[c].keys()) if k.startswith(f"{roc_yr:03d}-")]:
                        del pm25_series[c][old_k]
            actual_key = fmt_roc_ym(roc_yr, max_mo_seen if is_current else 12)
            for c in CITIES:
                pm25_series[c][actual_key] = round(sum(city_vals[c]) / len(city_vals[c]), 1)
            if is_current:
                latest_ym_label = actual_key

    # 2. Bad_Day.aspx (AQI > 100) -> 近 3 年空品良好／普通日數比例（AQI ≤ 100）
    rb0 = sess.get(MOENV_BAD_DAY_URL, timeout=20, verify=False)
    rb0.raise_for_status()
    hidden_b = _airtw_hidden_fields(rb0.text)
    target_good_years = [y for y in range(2019, latest_yr + 1) if y in avail_years]
    for yr in target_good_years:
        roc_yr = yr - 1911
        is_current = (yr == latest_yr)
        ym_key = fmt_roc_ym(roc_yr, latest_mo if is_current else 12)
        if not is_current and all(isinstance(good_series[c].get(ym_key), (int, float)) for c in CITIES):
            continue

        months = list(range(1, latest_mo + 1)) if is_current else list(range(1, 13))
        city_bad_sum: Dict[str, float] = defaultdict(float)
        total_days = 0
        max_mo_seen = 0
        for mo in months:
            fd = dict(hidden_b)
            fd["ctl00$CPH_Content$ddlQYear"] = str(yr)
            fd["ctl00$CPH_Content$ddlQMonth"] = str(mo)
            fd["ctl00$CPH_Content$ddl_Parameter"] = "100"
            fd["ctl00$CPH_Content$btnQuery"] = "查詢"
            resp = sess.post(MOENV_BAD_DAY_URL, data=fd, timeout=20, verify=False)
            if resp.status_code != 200:
                continue
            hidden_b = _airtw_hidden_fields(resp.text) or hidden_b
            sp = BeautifulSoup(resp.text, "html.parser")
            mo_city_vals: Dict[str, List[float]] = defaultdict(list)
            for tb in sp.find_all("table"):
                trs = tb.find_all("tr")
                if len(trs) < 20:
                    continue
                for tr in trs[1:]:
                    tds = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
                    if len(tds) < 2:
                        continue
                    city = STATION_TO_CITY.get(tds[0])
                    if not city:
                        continue
                    v = _to_float(tds[1])  # AQI > 100 日數
                    if v is not None and 0 <= v <= 31:
                        mo_city_vals[city].append(v)
                if mo_city_vals:
                    break
            if all(len(mo_city_vals[c]) > 0 for c in CITIES):
                days_in_mo = calendar.monthrange(yr, mo)[1]
                total_days += days_in_mo
                max_mo_seen = max(max_mo_seen, mo)
                for c in CITIES:
                    city_bad_sum[c] += sum(mo_city_vals[c]) / len(mo_city_vals[c])

        if total_days > 0 and max_mo_seen > 0:
            if is_current:
                for c in CITIES:
                    for old_k in [k for k in list(good_series[c].keys()) if k.startswith(f"{roc_yr:03d}-")]:
                        del good_series[c][old_k]
            actual_key = fmt_roc_ym(roc_yr, max_mo_seen if is_current else 12)
            for c in CITIES:
                ratio = max(0.0, min(100.0, (total_days - city_bad_sum[c]) / total_days * 100.0))
                good_series[c][actual_key] = round(ratio, 1)

    latest = latest_ym_label or latest_complete_six_city_ym(pm25_series)
    return pm25_series, good_series, latest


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

    # 2. 環境（優先直接抓取環境部空氣品質監測網月報，免 API Key）
    env = existing.get("environment") or {}
    env_status = "pending"
    env_err: Optional[str] = None
    try:
        pm25_map, good_map, env_latest = fetch_airtw_pm25_and_good_days(env.get("series") or {})
        env["series"] = {
            "PM2.5年均值": pm25_map,
            "空品良好日數比例": good_map,
        }
        env["latest"] = env_latest
        if env_latest:
            env_status = "ok"
            print(f"[fetch_population_env] 環境部空品監測網抓取成功：latest={env_latest}")
        else:
            env_err = "空品監測網未回傳完整六都資料"
    except Exception as exc:
        env_status = "failed"
        env_err = str(exc)
        print(f"[fetch_population_env] 環境部空品監測網抓取失敗：{exc}")
        api_key = os.environ.get("MOENV_API_KEY", "").strip()
        if api_key:
            try:
                good_map = fetch_moenv_aqi_stats(api_key)
                if good_map:
                    env.setdefault("series", {})["空品良好日數比例"] = good_map
                    env_status = "ok"
                    env_err = None
            except Exception as exc2:
                env_err = f"{exc}; API fallback: {exc2}"

    env.setdefault("series", {"PM2.5年均值": {c: {} for c in CITIES}, "空品良好日數比例": {c: {} for c in CITIES}})
    env["meta"] = make_meta(
        source_name="環境部 空氣品質監測網（月報表直抓）",
        source_url=MOENV_MONTH_VAL_URL,
        frequency="每月更新",
        period_latest=env.get("latest"),
        note="依環境部各縣市測站月報彙總之 PM2.5 年均值（當年為累計均值）與 AQI ≤ 100 良好／普通日數比例。",
        status=env_status,
        fetched_at=fetched_at,
        update_mode="自動",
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
            note="人口（戶政司月報 ODS）與環境（空品監測網月報）皆已自動串接。",
            status=overall,
            fetched_at=fetched_at,
            update_mode="自動",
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
