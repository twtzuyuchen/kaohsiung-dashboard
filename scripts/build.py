"""
合併各 fetch_*.py 的暫存結果（data/.staging/*.json），依 validate.py 結果：
- 驗證通過且抓取成功（或部分成功）的領域 → 寫入 data/auto.json
- 驗證未通過（rejected）或抓取失敗（failed）的領域 → 保留上一次的 data/auto.json 舊值，
  並在 data/meta.json 標記 status: "failed" 與錯誤原因。
"""
from __future__ import annotations

import copy
from typing import Any, Dict

from common import (
    AUTO_PATH,
    CITIES,
    MANUAL_PATH,
    META_PATH,
    STAGING_DIR,
    load_json,
    now_taipei_iso,
    save_json,
    today_roc_str,
)

DOMAINS = ["traffic", "crime", "labor", "housing", "economy", "population_env"]


def main() -> None:
    auto = copy.deepcopy(load_json(AUTO_PATH, {"cities": CITIES}))
    auto["cities"] = CITIES
    manual = load_json(MANUAL_PATH, {})
    report = load_json(STAGING_DIR / "validation_report.json", {"domain_results": {}, "anomalies": []})
    domain_results = report.get("domain_results", {})
    anomalies = report.get("anomalies", [])

    meta_sources: Dict[str, Any] = {}
    built_at = now_taipei_iso()

    for domain in DOMAINS:
        st_path = STAGING_DIR / f"{domain}.json"
        old_data = auto.get(domain)

        if not st_path.exists():
            if old_data:
                meta_sources[domain] = old_data.get("meta", {"status": "unchanged"})
            continue

        staged = load_json(st_path)
        st_status = staged.get("status", "failed")
        val_result = domain_results.get(domain, "passed")

        if val_result == "rejected":
            # 異常未通過：保留舊值，並在 meta.json 標記 failed
            domain_anoms = [a for a in anomalies if a.get("domain") == domain]
            reason = "; ".join(f"{a['metric']} {a['city']} {a['month']}: {a['reason']}" for a in domain_anoms[:3])
            print(f"[build] {domain} 驗證未通過，保留舊值：{reason}")
            prev_meta = copy.deepcopy((old_data or {}).get("meta", {}))
            if isinstance(prev_meta, dict) and "status" in prev_meta:
                prev_meta["status"] = "failed"
                prev_meta["error"] = f"異常檢查未通過：{reason}"
                prev_meta["fetched_at"] = staged.get("fetched_at", built_at)
                meta_sources[domain] = prev_meta
            else:
                meta_sources[domain] = {
                    "status": "failed",
                    "error": f"異常檢查未通過：{reason}",
                    "fetched_at": staged.get("fetched_at", built_at),
                }
            continue

        if st_status == "failed":
            # 抓取失敗：保留舊值，meta 標記 failed
            print(f"[build] {domain} 抓取失敗，保留上次資料：{staged.get('error')}")
            new_meta = (staged.get("data") or {}).get("meta", {})
            meta_sources[domain] = new_meta if new_meta else {
                "status": "failed",
                "error": staged.get("error"),
                "fetched_at": staged.get("fetched_at", built_at),
            }
            continue

        # 通過驗證 → 寫入 auto.json
        auto[domain] = staged["data"]
        meta_sources[domain] = staged["data"].get("meta", {"status": st_status, "fetched_at": built_at})
        print(f"[build] {domain} 已更新至 data/auto.json (status={st_status})")

    # 加入 manual.json 的 meta 摘要，方便前端「資料來源」分頁統一讀取
    if "gun" in manual:
        g = manual["gun"]
        meta_sources["gun"] = {
            "source_name": g.get("source_name"),
            "source_url": g.get("source_url"),
            "frequency": g.get("frequency"),
            "period_latest": g.get("period_latest") or g.get("latest"),
            "fetched_at": g.get("updated"),
            "note": g.get("note"),
            "status": "manual",
            "update_mode": "人工",
            "待核對": g.get("待核對", False),
        }
    if "rail" in manual:
        r = manual["rail"]
        meta_sources["rail"] = {
            "source_name": r.get("source_name"),
            "source_url": r.get("source_url"),
            "frequency": r.get("frequency"),
            "period_latest": r.get("period_latest"),
            "fetched_at": r.get("updated"),
            "note": r.get("note"),
            "status": "manual",
            "update_mode": "人工",
            "待核對": r.get("待核對", True),
        }

    meta = {
        "updated_roc": today_roc_str(),
        "built_at": built_at,
        "validation_passed": len(anomalies) == 0,
        "anomalies_count": len(anomalies),
        "sources": meta_sources,
    }

    save_json(AUTO_PATH, auto)
    save_json(META_PATH, meta)
    print(f"[build] 已輸出 {AUTO_PATH} 與 {META_PATH}")


if __name__ == "__main__":
    main()
