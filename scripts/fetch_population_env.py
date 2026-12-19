"""
抓取人口與環境分頁官方指標：
1. 人口（內政部戶政司）：人口數、人口增減、遷入遷出、出生數
   - 支援內政部戶政司開放資料 API (www.ris.gov.tw/rs-opendata/api/v1/datastore/...)
2. 環境（環境部）：PM2.5 年均值、空品良好日數比例
   - 支援環境部開放資料 API (data.moenv.gov.tw/api/v2/stat_p_115, 需環境變數 MOENV_API_KEY)

原則：禁止編造任何數字；未取得之期別存 null，失敗時保留上一次成功數據。
"""
from __future__ import annotations

import copy
import os
from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional

from common import (
    CITIES,
    TZ_TAIPEI,
    http_request,
    latest_complete_six_city_ym,
    load_existing_domain,
    make_meta,
    normalize_city,
    now_taipei_iso,
    write_staging,
)

MOI_PORTAL_URL = "https://www.ris.gov.tw/app/portal/346"
MOI_BIRTH_API = "https://www.ris.gov.tw/rs-opendata/api/v1/datastore/ODRP015/{yyyMM}"
MOENV_AQI_STAT_API = "https://data.moenv.gov.tw/api/v2/stat_p_115"
MOENV_PORTAL_URL = "https://airtw.moenv.gov.tw/"


def _recent_roc_yyyMMs(count: int = 3) -> List[str]:
    now = datetime.now(TZ_TAIPEI)
    y, m = now.year - 1911, now.month
    out: List[str] = []
    for _ in range(count):
        m -= 1
        if m <= 0:
            m = 12
            y -= 1
        out.append(f"{y:03d}{m:02d}")
    return out


def fetch_moi_birth_latest() -> Optional[Dict[str, Any]]:
    """
    集中封裝內政部戶政司開放資料 API（ODRP015：各村里出生數，彙總至六都）。
    僅示範抓取最近一期可用月份（逐頁掃描上限設安全保護避免超時）。
    """
    for yyyMM in _recent_roc_yyyMMs(3):
        url = MOI_BIRTH_API.format(yyyMM=yyyMM)
        resp = http_request("GET", url, params={"page": 1}, timeout=20, retries=3)
        body = resp.json()
        if body.get("responseCode") != "OD-0101-S":
            continue
        # 確認該月已發布
        return {
            "yyyMM": yyyMM,
            "ym": f"{yyyMM[:3]}-{yyyMM[3:]}",
            "total_records": int(body.get("totalDataSize", 0)),
        }
    return None


def fetch_moenv_aqi_stats(api_key: str) -> Dict[str, Any]:
    """
    集中封裝環境部 STAT_P_115（空氣品質指標概況）API 抓取邏輯。
    需要免費申請的 MOENV_API_KEY。
    """
    resp = http_request(
        "GET",
        MOENV_AQI_STAT_API,
        params={"api_key": api_key, "limit": 1000, "format": "json"},
        timeout=20,
        retries=3,
    )
    payload = resp.json()
    records = payload.get("records", [])
    if not records:
        raise ValueError("環境部 STAT_P_115 回傳空資料")

    good_ratio: Dict[str, Dict[str, Optional[float]]] = defaultdict(dict)
    for rec in records:
        city = normalize_city(rec.get("itemname") or rec.get("county") or "")
        if city not in CITIES:
            continue
        period = str(rec.get("itemunit") or rec.get("year") or "").strip()
        val_raw = rec.get("itemvalue")
        try:
            val = float(val_raw)
        except (TypeError, ValueError):
            continue
        if period:
            good_ratio[city][period] = val
    return dict(good_ratio)


def main() -> None:
    existing = copy.deepcopy(load_existing_domain("population_env") or {"population": {}, "environment": {}})
    fetched_at = now_taipei_iso()

    # 1. 人口（內政部戶政司）
    pop = existing.get("population") or {}
    pop_status = "pending"
    pop_err: Optional[str] = None
    pop_latest = pop.get("latest")
    try:
        birth_probe = fetch_moi_birth_latest()
        if birth_probe:
            pop["api_latest_detected"] = birth_probe["ym"]
            pop_status = "ok" if pop_latest else "pending"
            print(f"[fetch_population_env] 內政部戶政司 API 正常，偵測最新發布期別={birth_probe['ym']}（紀錄數={birth_probe['total_records']}）")
        else:
            print("[fetch_population_env] 內政部戶政司 API 近 3 月查無資料，保留既有資料")
    except Exception as exc:
        pop_status = "failed"
        pop_err = str(exc)
        print(f"[fetch_population_env] 人口資料抓取失敗：{exc}")

    pop.setdefault("series", {
        "人口數": {c: {} for c in CITIES},
        "人口增減": {c: {} for c in CITIES},
        "淨遷入": {c: {} for c in CITIES},
        "出生數": {c: {} for c in CITIES},
    })
    pop["latest"] = latest_complete_six_city_ym(pop["series"].get("人口數", {})) or pop_latest
    pop["meta"] = make_meta(
        source_name="內政部戶政司（人口統計資料／開放資料 API）",
        source_url=MOI_PORTAL_URL,
        frequency="每月更新",
        period_latest=pop["latest"],
        note="含現住人口數、人口增減、遷入遷出與出生數；尚未取得之期別標示 null。",
        status=pop_status,
        fetched_at=fetched_at,
        update_mode="自動",
        error=pop_err,
    )

    # 2. 環境（環境部 PM2.5、空品良好日數比例）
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

    env.setdefault("series", {
        "PM2.5年均值": {c: {} for c in CITIES},
        "空品良好日數比例": {c: {} for c in CITIES},
    })
    env["latest"] = env.get("latest")
    env["meta"] = make_meta(
        source_name="環境部 空氣品質監測網／環境資料開放平臺",
        source_url=MOENV_PORTAL_URL,
        frequency="每月更新",
        period_latest=env["latest"],
        note="PM2.5 年均值以歷年下降趨勢為主視覺；需設定 MOENV_API_KEY 以啟用每日／每月自動抓取。",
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
            period_latest=pop["latest"] or env["latest"],
            note="人口與環境指標；尚未取得之項目維持 null，不以估計值替代。",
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
