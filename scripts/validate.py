"""
資料異常檢查（規則 6.3）：
1. 某月全國與六都同時為 0、而前 6 個月平均 > 3 → 自動視為未公布，改存 null。
2. 單月數值較前 12 個月中位數暴增 3 倍以上（>= 3x）或驟降 70% 以上（<= 0.3x）→ 標記異常、不寫入。
   - 已知例外：113 年 9 月起警政署改變計算方式導致竊盜類跳升，納入 KNOWN_EXCEPTIONS。
3. 新抓到的歷史月份與舊值不同 → 允許更新（官方修正），並於 log 列出差異。
4. 若有任何異常 → 輸出 data/.staging/validation_report.json 並以 exit code 1 結束（觸發 GitHub Actions 開立 Issue 與通知）。
"""
from __future__ import annotations

import statistics
import sys
from typing import Any, Dict, List, Optional, Tuple

from common import (
    AUTO_PATH,
    CITIES,
    STAGING_DIR,
    load_json,
    now_taipei_iso,
    parse_roc_ym,
    sanitize_unpublished_zeros,
    save_json,
    sort_roc_yms,
)

DOMAINS = ["traffic", "crime", "labor", "housing", "economy", "population_env"]

# 已知口徑調整例外清單：(domain, metric, start_ym, end_ym, reason)
KNOWN_EXCEPTIONS: List[Tuple[str, str, str, str, str]] = [
    (
        "crime",
        "竊盜",
        "113-09",
        "114-08",
        "113 年 9 月起警政署改採「1 被害人 1 發生數」計算方式，竊盜件數結構性跳升",
    ),
    (
        "crime",
        "重大刑案",
        "113-09",
        "114-08",
        "113 年 9 月起警政署計算方式調整（重大竊盜受影響）",
    ),
    (
        "economy",
        "小港機場旅客人次",
        "109-03",
        "112-06",
        "COVID-19 邊境管制、三級警戒與疫後解封造成劇烈驟降與反彈",
    ),
    (
        "economy",
        "主要觀光據點遊客人次",
        "109-03",
        "111-12",
        "COVID-19 疫情與 110 年三級警戒造成觀光人次結構性驟降與回溫",
    ),
    (
        "economy",
        "一般旅館客房住用數",
        "109-03",
        "111-12",
        "COVID-19 疫情與 110 年三級警戒造成旅宿住用數結構性驟降",
    ),
]


def _ym_in_range(ym: str, start_ym: str, end_ym: str) -> bool:
    p = parse_roc_ym(ym)
    ps = parse_roc_ym(start_ym)
    pe = parse_roc_ym(end_ym)
    if not (p and ps and pe):
        return False
    return ps <= p <= pe


def is_known_exception(domain: str, metric: str, ym: str) -> Optional[str]:
    for d, m, s, e, reason in KNOWN_EXCEPTIONS:
        if d == domain and m == metric and _ym_in_range(ym, s, e):
            return reason
    return None


def check_monthly_series(
    domain: str,
    metric: str,
    new_series: Dict[str, Dict[str, Optional[float]]],
    old_series: Dict[str, Dict[str, Optional[float]]],
    anomalies: List[Dict[str, Any]],
    revisions: List[Dict[str, Any]],
    converted_log: List[Dict[str, Any]],
) -> Dict[str, Dict[str, Optional[float]]]:
    # 規則 1：清洗全國與六都同為 0 且前 6 月平均 > 3 → null
    cleaned, conv_months = sanitize_unpublished_zeros(new_series)
    if conv_months:
        converted_log.append({
            "domain": domain,
            "metric": metric,
            "months": conv_months,
            "reason": "全國與六都同時為 0 且前 6 個月平均 > 3，視為未公布改存 null",
        })

    # 規則 2：逐城市檢查單月暴增 >= 3 倍或驟降 >= 70%（僅針對有變動或最新月份，或全序列）
    for city in CITIES:
        cmap = cleaned.get(city)
        if not isinstance(cmap, dict) or not cmap:
            continue
        months = sort_roc_yms(list(cmap.keys()))
        old_cmap = old_series.get(city, {}) if isinstance(old_series, dict) else {}

        for idx, ym in enumerate(months):
            val = cmap.get(ym)
            old_val = old_cmap.get(ym) if isinstance(old_cmap, dict) else None

            # 規則 3：歷史月份與舊值不同 → 記錄差異
            if old_val is not None and val != old_val:
                revisions.append({
                    "domain": domain,
                    "metric": metric,
                    "city": city,
                    "month": ym,
                    "old": old_val,
                    "new": val,
                })

            if not isinstance(val, (int, float)):
                continue

            # 有正負號之淨變動指標（可能跨 0）不適用負數與倍數門檻檢查
            if metric in ("人口增減", "淨遷入"):
                continue

            # 負數防呆（死亡／件數／人數不可為負）
            if val < 0:
                anomalies.append({
                    "domain": domain,
                    "metric": metric,
                    "city": city,
                    "month": ym,
                    "value": val,
                    "median_12m": None,
                    "reason": f"數值為負 ({val})",
                })
                continue

            # 僅針對與舊值不同（新抓取或被修改）的月份檢查暴增／驟降，避免舊歷史基線重複誤報
            is_new_or_changed = (old_val is None) or (val != old_val)
            if not is_new_or_changed:
                continue

            # 取前 12 個月非 null 數值算中位數
            prev_vals: List[float] = []
            for p_ym in months[max(0, idx - 12):idx]:
                pv = cmap.get(p_ym)
                if isinstance(pv, (int, float)):
                    prev_vals.append(float(pv))

            if len(prev_vals) < 6:
                continue

            med = statistics.median(prev_vals)
            exc_reason = is_known_exception(domain, metric, ym)
            if exc_reason:
                continue

            # 暴增檢查：一般指標 3 倍以上；觀光遊憩據點受春節與台灣燈會影響常見 3–4 倍季節性尖峰，門檻設 5 倍
            spike_mult = 5.0 if metric == "主要觀光據點遊客人次" else 3.0
            if med > 0 and val >= med * spike_mult and (med >= 5.0 or val >= 20.0):
                anomalies.append({
                    "domain": domain,
                    "metric": metric,
                    "city": city,
                    "month": ym,
                    "value": val,
                    "median_12m": round(med, 2),
                    "reason": f"單月數值 {val} 較前 12 個月中位數 {med:.1f} 暴增 {val / med:.2f} 倍（門檻 {spike_mult:g} 倍）",
                })
            # 驟降 70% 以上（<= 0.3 倍，僅在中位數 >= 5 時檢查避免小數字雜訊）
            elif med >= 5.0 and val <= med * 0.3:
                anomalies.append({
                    "domain": domain,
                    "metric": metric,
                    "city": city,
                    "month": ym,
                    "value": val,
                    "median_12m": round(med, 2),
                    "reason": f"單月數值 {val} 較前 12 個月中位數 {med:.1f} 驟降 {(1 - val / med) * 100:.1f}%（門檻 70%）",
                })

    return cleaned


def validate_housing(
    new_data: Dict[str, Any],
    old_data: Dict[str, Any],
    anomalies: List[Dict[str, Any]],
) -> None:
    new_snaps = new_data.get("snapshots", {})
    old_snaps = old_data.get("snapshots", {})
    if not new_snaps:
        return
    latest_k = sorted(new_snaps.keys())[-1]
    snap = new_snaps[latest_k]
    prev_keys = [k for k in sorted(old_snaps.keys()) if k < latest_k]
    prev_snap = old_snaps[prev_keys[-1]] if prev_keys else None

    for city in CITIES:
        block = (snap.get(city) or {}).get("小計")
        if not block:
            anomalies.append({
                "domain": "housing",
                "metric": "社宅達成數",
                "city": city,
                "month": latest_k,
                "value": None,
                "median_12m": None,
                "reason": "缺少六都小計欄位",
            })
            continue
        ach = block.get("達成數", 0)
        if prev_snap and city in prev_snap:
            prev_ach = prev_snap[city].get("小計", {}).get("達成數", 0)
            if prev_ach >= 100 and (ach >= prev_ach * 3.0 or ach <= prev_ach * 0.3):
                anomalies.append({
                    "domain": "housing",
                    "metric": "社宅達成數",
                    "city": city,
                    "month": latest_k,
                    "value": ach,
                    "median_12m": prev_ach,
                    "reason": f"社宅達成數 {ach} 較上期 {prev_ach} 劇烈變動超過門檻",
                })


def main() -> int:
    existing_auto = load_json(AUTO_PATH, {})
    anomalies: List[Dict[str, Any]] = []
    revisions: List[Dict[str, Any]] = []
    converted_log: List[Dict[str, Any]] = []
    domain_results: Dict[str, str] = {}

    for domain in DOMAINS:
        st_path = STAGING_DIR / f"{domain}.json"
        if not st_path.exists():
            continue
        staged = load_json(st_path)
        domain_anomalies_before = len(anomalies)
        data = staged.get("data", {})
        old_domain = existing_auto.get(domain, {})

        if domain in ("traffic", "crime"):
            old_series_map = old_domain.get("series", {})
            for metric, s_by_city in list(data.get("series", {}).items()):
                cleaned = check_monthly_series(
                    domain,
                    metric,
                    s_by_city,
                    old_series_map.get(metric, {}),
                    anomalies,
                    revisions,
                    converted_log,
                )
                data["series"][metric] = cleaned
            staged["data"] = data
            save_json(st_path, staged)

        elif domain == "housing":
            validate_housing(data, old_domain, anomalies)

        elif domain == "economy":
            old_inds = old_domain.get("indicators", {})
            for ind_id, ind in data.get("indicators", {}).items():
                if isinstance(ind.get("series"), dict):
                    ind["series"] = check_monthly_series(
                        domain,
                        ind.get("name", ind_id),
                        ind["series"],
                        (old_inds.get(ind_id) or {}).get("series", {}),
                        anomalies,
                        revisions,
                        converted_log,
                    )
            staged["data"] = data
            save_json(st_path, staged)

        elif domain == "population_env":
            for sub in ("population", "environment"):
                sub_old = (old_domain.get(sub) or {}).get("series", {})
                sub_new = (data.get(sub) or {}).get("series", {})
                for metric, s_by_city in list(sub_new.items()):
                    sub_new[metric] = check_monthly_series(
                        domain,
                        metric,
                        s_by_city,
                        sub_old.get(metric, {}),
                        anomalies,
                        revisions,
                        converted_log,
                    )
            staged["data"] = data
            save_json(st_path, staged)

        domain_failed = len(anomalies) > domain_anomalies_before
        domain_results[domain] = "rejected" if domain_failed else "passed"

    report = {
        "checked_at": now_taipei_iso(),
        "passed": len(anomalies) == 0,
        "domain_results": domain_results,
        "anomalies": anomalies,
        "revisions": revisions,
        "converted_zeros": converted_log,
    }
    save_json(STAGING_DIR / "validation_report.json", report)

    print(f"[validate] 檢查完成：domains={domain_results}")
    if converted_log:
        print(f"[validate] 自動轉 null 項目：{len(converted_log)} 筆")
        for c in converted_log:
            print(f"  - {c['domain']}/{c['metric']}: {c['months']} ({c['reason']})")
    if revisions:
        print(f"[validate] 歷史數值修正（允許更新）：{len(revisions)} 筆")
        for r in revisions[:20]:
            print(f"  - {r['domain']}/{r['metric']} {r['city']} {r['month']}: {r['old']} -> {r['new']}")
    if anomalies:
        print(f"[validate] 偵測到 {len(anomalies)} 筆異常，拒絕寫入異常領域！", file=sys.stderr)
        for a in anomalies:
            print(
                f"  [ANOMALY] {a['domain']}/{a['metric']} | {a['city']} | {a['month']} | {a['reason']}",
                file=sys.stderr,
            )
        return 1

    print("[validate] 所有檢查通過 ✓")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
