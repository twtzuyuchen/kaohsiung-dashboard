"""
抓取內政部不動產資訊平台「全國社會住宅興辦進度統計表」
來源：https://pip.moi.gov.tw/Publicize/Info/B5010?mode=7
"""
from __future__ import annotations

import copy
import re
from typing import Any, Dict, Optional, Tuple

from bs4 import BeautifulSoup

from common import (
    ALL_REGIONS,
    CITIES,
    http_request,
    load_existing_domain,
    make_meta,
    normalize_city,
    now_taipei_iso,
    write_staging,
)

SOURCE_NAME = "內政部不動產資訊平台"
SOURCE_URL = "https://pip.moi.gov.tw/Publicize/Info/B5010?mode=7"
FREQUENCY = "每月更新"
NOTE = "達成數＝既有＋新完工＋興建中（已完工＋興建中），含中央與地方興辦；以月底為截止日。"


def _parse_int(text: str) -> int:
    cleaned = re.sub(r"[^\d\-]", "", text or "")
    return int(cleaned) if cleaned and cleaned != "-" else 0


def scrape_housing_table() -> Tuple[str, Dict[str, Any]]:
    """
    集中封裝內政部不動產資訊平台社宅表格抓取與解析邏輯。
    回傳 (snapshot_key 如 '115-11-30', snapshot_dict)。
    """
    resp = http_request("GET", SOURCE_URL, timeout=25, retries=3)
    resp.encoding = resp.apparent_encoding or "utf-8"
    html = resp.text

    # 偵測資料截止日期（民國年，例如「115年11月30日」）
    m_date = re.search(r"(\d{3})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", html)
    if not m_date:
        raise ValueError("無法從社宅頁面解析截止日期")
    snap_key = f"{int(m_date.group(1)):03d}-{int(m_date.group(2)):02d}-{int(m_date.group(3)):02d}"

    soup = BeautifulSoup(html, "html.parser")
    target_table = None
    for tbl in soup.find_all("table"):
        txt = tbl.get_text(" ", strip=True)
        if "高雄市" in txt and ("興建中" in txt or "新完工" in txt):
            target_table = tbl
            break
    if target_table is None:
        raise ValueError("無法在社宅頁面找到包含六都數據之表格")

    snap: Dict[str, Dict[str, Dict[str, int]]] = {}
    current_city: Optional[str] = None

    for tr in target_table.find_all("tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all(["td", "th"])]
        if len(cells) < 6:
            continue

        # 判斷是否為縣市首列（8 欄：縣市 + 興辦主體 + 6 欄數值）或延續列（7 欄：興辦主體 + 6 欄數值）
        scope = None
        nums_start = 0

        if len(cells) >= 8 and any(k in cells[1] for k in ("中央", "地方", "小計", "合計")):
            # 遇到新縣市列時一律更新 current_city（非六都／全國則為 None，避免後續列覆蓋前一縣市）
            current_city = normalize_city(cells[0])
            scope = "中央" if "中央" in cells[1] else ("地方" if "地方" in cells[1] else "小計")
            nums_start = 2
        elif len(cells) >= 7 and any(k in cells[0] for k in ("中央", "地方", "小計", "合計")):
            scope = "中央" if "中央" in cells[0] else ("地方" if "地方" in cells[0] else "小計")
            nums_start = 1
        elif len(cells) >= 7 and normalize_city(cells[0]) in ALL_REGIONS:
            current_city = normalize_city(cells[0])
            scope = "小計"
            nums_start = 1
        else:
            continue

        if not current_city or not scope:
            continue

        nums = [_parse_int(c) for c in cells[nums_start:]]
        # 典型欄位順序：既有、新完工、興建中、已決標待開工(或達成數)、規劃中、總計
        if len(nums) >= 6:
            ex, nw, bd = nums[0], nums[1], nums[2]
            # 若第 4 欄等於 ex+nw+bd，代表第 4 欄即為「達成數」
            if nums[3] == ex + nw + bd:
                ach = nums[3]
                plan = nums[4]
                total = nums[5]
            else:
                # 含「已決標待開工」欄時，達成數依舊版定義＝既有＋新完工＋興建中
                ach = ex + nw + bd
                plan = nums[3] + nums[4] if len(nums) >= 6 else nums[3]
                total = nums[-1] if nums[-1] >= ach else ach + plan

            snap.setdefault(current_city, {})[scope] = {
                "既有": ex,
                "新完工": nw,
                "興建中": bd,
                "達成數": ach,
                "規劃中": plan,
                "總計": total,
            }

    # 確認六都皆有小計資料
    missing = [c for c in CITIES if c not in snap or "小計" not in snap[c]]
    if missing:
        raise ValueError(f"社宅表格缺少六都小計資料：{missing}")

    return snap_key, snap


def main() -> None:
    existing = copy.deepcopy(load_existing_domain("housing") or {"latest": None, "snapshots": {}})
    fetched_at = now_taipei_iso()
    try:
        snap_key, snap_data = scrape_housing_table()
        snapshots = existing.get("snapshots", {})
        snapshots[snap_key] = snap_data
        latest_key = sorted(snapshots.keys())[-1]
        payload = {
            "domain": "housing",
            "status": "ok",
            "fetched_at": fetched_at,
            "data": {
                "latest": latest_key,
                "snapshots": snapshots,
                "meta": make_meta(
                    source_name=SOURCE_NAME,
                    source_url=SOURCE_URL,
                    frequency=FREQUENCY,
                    period_latest=latest_key,
                    note=NOTE,
                    status="ok",
                    fetched_at=fetched_at,
                    update_mode="自動",
                ),
            },
        }
        print(f"[fetch_housing] 成功抓取快照 {snap_key}（六都齊全，高雄達成數={snap_data['高雄市']['小計']['達成數']}）")
    except Exception as exc:
        print(f"[fetch_housing] 抓取失敗，保留上次資料：{exc}")
        existing_latest = existing.get("latest")
        existing["meta"] = make_meta(
            source_name=SOURCE_NAME,
            source_url=SOURCE_URL,
            frequency=FREQUENCY,
            period_latest=existing_latest,
            note=NOTE,
            status="failed",
            fetched_at=fetched_at,
            update_mode="自動",
            error=str(exc),
        )
        payload = {
            "domain": "housing",
            "status": "failed",
            "error": str(exc),
            "fetched_at": fetched_at,
            "data": existing,
        }

    write_staging("housing", payload)


if __name__ == "__main__":
    main()
