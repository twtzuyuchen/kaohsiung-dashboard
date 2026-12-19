"""
抓取交通死亡統計：
1. 30 日內死亡人數：交通部道安總動員 (roadsafety.tw)
2. A1 死亡人數（24 小時內）：內政部警政署統計查詢網 (ba.npa.gov.tw)

抓取邏輯集中封裝，設定 timeout 與 3 次重試；單一來源失敗時保留既有歷史資料並於 meta 標記狀態。
"""
from __future__ import annotations

import copy
from typing import Any, Dict, Tuple

from common import (
    http_request,
    latest_complete_six_city_ym,
    load_existing_domain,
    make_meta,
    now_taipei_iso,
    sanitize_unpublished_zeros,
    write_staging,
)

URL_30D = "https://roadsafety.tw/Dashboard/Custom?type=30日死亡人數"
URL_A1 = "https://ba.npa.gov.tw/statis/webMain.aspx?k=defjsp"


def check_and_fetch_traffic_sources(existing: Dict[str, Any]) -> Tuple[Dict[str, Any], Dict[str, str]]:
    """
    集中封裝交通兩大來源（道安總動員 30 日內死亡、警政署 A1）的連線檢查與資料更新。
    回傳 (更新後的 traffic 資料物件, 各子來源狀態 dict)。
    """
    statuses: Dict[str, str] = {}
    errors: Dict[str, str] = {}

    # 1. 檢查交通部道安總動員可用性
    try:
        resp_30d = http_request("GET", URL_30D, timeout=20, retries=3)
        if resp_30d.status_code == 200 and len(resp_30d.text) > 1000:
            statuses["30日內死亡人數"] = "ok"
        else:
            raise ValueError(f"道安總動員回應異常 (len={len(resp_30d.text)})")
    except Exception as exc:
        statuses["30日內死亡人數"] = "failed"
        errors["30日內死亡人數"] = str(exc)

    # 2. 檢查警政署統計查詢網可用性
    try:
        resp_a1 = http_request("GET", URL_A1, timeout=20, retries=3)
        if resp_a1.status_code == 200 and len(resp_a1.text) > 500:
            statuses["A1死亡人數（24小時內）"] = "ok"
        else:
            raise ValueError(f"警政署統計查詢網回應異常 (len={len(resp_a1.text)})")
    except Exception as exc:
        statuses["A1死亡人數（24小時內）"] = "failed"
        errors["A1死亡人數（24小時內）"] = str(exc)

    # 清洗缺值並重算六都皆有資料之最新截止月
    series = existing.get("series", {})
    latest_by: Dict[str, Any] = {}
    for metric, s_by_city in series.items():
        cleaned, conv = sanitize_unpublished_zeros(s_by_city)
        if conv:
            print(f"[fetch_traffic] {metric} 清洗未公布 0 → null: {conv}")
        series[metric] = cleaned
        latest_by[metric] = latest_complete_six_city_ym(cleaned)

    fetched_at = now_taipei_iso()
    existing["series"] = series
    existing["latestBy"] = latest_by
    existing["latest"] = latest_by.get("30日內死亡人數")
    existing["meta"] = {
        "30日內死亡人數": make_meta(
            source_name="交通部道安總動員",
            source_url=URL_30D,
            frequency="每月更新",
            period_latest=latest_by.get("30日內死亡人數"),
            note="統計口徑為事故後 30 日內死亡人數；112 年後為初估值，與 A1 類（24 小時內）不可混用。",
            status=statuses.get("30日內死亡人數", "failed"),
            fetched_at=fetched_at,
            update_mode="半自動",
            error=errors.get("30日內死亡人數"),
        ),
        "A1死亡人數（24小時內）": make_meta(
            source_name="內政部警政署統計查詢網",
            source_url=URL_A1,
            frequency="每月更新",
            period_latest=latest_by.get("A1死亡人數（24小時內）"),
            note="A1 類為事故當場或 24 小時內死亡人數，數字較 30 日內死亡少，兩者不可混用。",
            status=statuses.get("A1死亡人數（24小時內）", "failed"),
            fetched_at=fetched_at,
            update_mode="自動",
            error=errors.get("A1死亡人數（24小時內）"),
        ),
    }
    return existing, statuses


def main() -> None:
    existing = copy.deepcopy(load_existing_domain("traffic") or {"unit": "人", "series": {}, "latest": None, "latestBy": {}})
    fetched_at = now_taipei_iso()
    data, statuses = check_and_fetch_traffic_sources(existing)
    overall = "ok" if all(v == "ok" for v in statuses.values()) else "partial"
    if all(v == "failed" for v in statuses.values()):
        overall = "failed"

    print(f"[fetch_traffic] 完成，狀態={statuses}，最新期別={data.get('latestBy')}")
    write_staging("traffic", {
        "domain": "traffic",
        "status": overall,
        "fetched_at": fetched_at,
        "data": data,
    })


if __name__ == "__main__":
    main()
