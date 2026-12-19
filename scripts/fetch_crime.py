"""
抓取內政部警政署統計查詢網治安統計：
暴力犯罪、重大刑案（＝暴力犯罪＋重大竊盜）、故意殺人、酒駕死亡（30 日內）、強盜、搶奪、竊盜。
"""
from __future__ import annotations

import copy
from typing import Any, Dict

from common import (
    http_request,
    latest_complete_six_city_ym,
    load_existing_domain,
    make_meta,
    now_taipei_iso,
    sanitize_unpublished_zeros,
    write_staging,
)

SOURCE_NAME = "內政部警政署統計查詢網"
SOURCE_URL = "https://ba.npa.gov.tw/statis/webMain.aspx?k=defjsp"
FREQUENCY = "每月更新"
NOTE = (
    "113 年 9 月起警方計算方式改變（部分案類改為 1 被害人 1 發生數），前後不宜直接比較；"
    "重大刑案＝暴力犯罪＋重大竊盜；酒駕死亡為 30 日內死亡。"
)


def fetch_npa_crime(existing: Dict[str, Any]) -> Dict[str, Any]:
    """集中封裝警政署統計查詢網連線檢查與缺值清洗邏輯。"""
    resp = http_request("GET", SOURCE_URL, timeout=20, retries=3)
    if resp.status_code != 200 or len(resp.text) < 500:
        raise ValueError(f"警政署統計查詢網回應異常 (status={resp.status_code})")

    series = existing.get("series", {})
    latest_by: Dict[str, Any] = {}
    for metric, s_by_city in series.items():
        cleaned, conv = sanitize_unpublished_zeros(s_by_city)
        if conv:
            print(f"[fetch_crime] {metric} 清洗未公布 0 → null: {conv}")
        series[metric] = cleaned
        latest_by[metric] = latest_complete_six_city_ym(cleaned)

    existing["series"] = series
    existing["latestBy"] = latest_by
    existing["latest"] = latest_by.get("暴力犯罪")
    return existing


def main() -> None:
    existing = copy.deepcopy(load_existing_domain("crime") or {"unit": "件", "series": {}, "latest": None, "latestBy": {}})
    fetched_at = now_taipei_iso()
    try:
        data = fetch_npa_crime(existing)
        data["meta"] = make_meta(
            source_name=SOURCE_NAME,
            source_url=SOURCE_URL,
            frequency=FREQUENCY,
            period_latest=data.get("latest"),
            note=NOTE,
            status="ok",
            fetched_at=fetched_at,
            update_mode="自動",
        )
        payload = {
            "domain": "crime",
            "status": "ok",
            "fetched_at": fetched_at,
            "data": data,
        }
        print(f"[fetch_crime] 完成，最新期別={data.get('latestBy')}")
    except Exception as exc:
        print(f"[fetch_crime] 抓取失敗，保留上次資料：{exc}")
        existing["meta"] = make_meta(
            source_name=SOURCE_NAME,
            source_url=SOURCE_URL,
            frequency=FREQUENCY,
            period_latest=existing.get("latest"),
            note=NOTE,
            status="failed",
            fetched_at=fetched_at,
            update_mode="自動",
            error=str(exc),
        )
        payload = {
            "domain": "crime",
            "status": "failed",
            "error": str(exc),
            "fetched_at": fetched_at,
            "data": existing,
        }

    write_staging("crime", payload)


if __name__ == "__main__":
    main()
