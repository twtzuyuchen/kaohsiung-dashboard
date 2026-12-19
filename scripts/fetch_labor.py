"""
抓取勞動部職業安全衛生署「重大職災死亡統計訊息」
來源：https://www.osha.gov.tw/48110/48417/198096/198099/lpsimplelist
"""
from __future__ import annotations

import copy
import re
from typing import Any, Dict, Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from common import (
    http_request,
    load_existing_domain,
    make_meta,
    now_taipei_iso,
    write_staging,
)

SOURCE_NAME = "勞動部職業安全衛生署「重大職災死亡統計訊息」"
SOURCE_URL = "https://www.osha.gov.tw/48110/48417/198096/198099/lpsimplelist"
FREQUENCY = "每季更新"
NOTE = "當年 1 月起累計值，尚待認定案件未列入。"


def scrape_osha_latest_post() -> Dict[str, Any]:
    """
    集中封裝職安署列表頁抓取邏輯：檢查是否有新一季報表發布。
    回傳最新一篇文章的 {title, url, published, year, months}。
    """
    resp = http_request("GET", SOURCE_URL, timeout=20, retries=3)
    resp.encoding = resp.apparent_encoding or "utf-8"
    soup = BeautifulSoup(resp.text, "html.parser")

    for a in soup.find_all("a", href=True):
        title = a.get_text(" ", strip=True)
        if "重大職災死亡統計" not in title or not re.search(r"\d{3}年", title):
            continue
        href = urljoin(SOURCE_URL, a["href"])
        m_yr = re.search(r"(\d{3})年", title)
        m_q = re.search(r"第([1-4])季", title)
        year = int(m_yr.group(1)) if m_yr else None
        months = int(m_q.group(1)) * 3 if m_q else (12 if "全年" in title or "年度" in title else None)

        # 尋找同列發布日期
        parent_txt = a.parent.get_text(" ", strip=True) if a.parent else ""
        m_pub = re.search(r"(\d{3})[-/](\d{1,2})[-/](\d{1,2})", parent_txt)
        published = (
            f"{int(m_pub.group(1)):03d}-{int(m_pub.group(2)):02d}-{int(m_pub.group(3)):02d}"
            if m_pub
            else None
        )
        return {
            "title": title,
            "url": href,
            "published": published,
            "year": year,
            "months": months,
            "key": f"{year:03d}-{months:02d}" if (year and months) else None,
        }

    raise ValueError("職安署列表頁找不到『重大職災死亡統計』文章連結")


def main() -> None:
    existing = copy.deepcopy(load_existing_domain("labor") or {"latest": None, "newest": None, "periods": []})
    fetched_at = now_taipei_iso()
    try:
        newest = scrape_osha_latest_post()
        existing_latest = existing.get("latest")
        # 若有更近期報表（超過現有 periods），標記提醒（季報 PDF 需人工或專屬解析補入）
        has_period = any(p.get("key") == newest.get("key") for p in existing.get("periods", []))
        if newest.get("title"):
            existing["newest"] = {
                "title": newest["title"],
                "published": newest.get("published") or (existing.get("newest") or {}).get("published"),
                "url": newest["url"],
            }
        note_extra = ""
        if newest.get("key") and not has_period:
            note_extra = f"（偵測到最新季報 {newest['title']}，尚待補入該季各縣市數據）"
            print(f"[fetch_labor] 偵測到新季報 {newest['title']} ({newest['url']})，目前保留既有期別 {existing_latest}")
        else:
            print(f"[fetch_labor] 已確認職安署最新發布為 {newest['title']}，與現有資料 {existing_latest} 一致")

        existing["meta"] = make_meta(
            source_name=SOURCE_NAME,
            source_url=SOURCE_URL,
            frequency=FREQUENCY,
            period_latest=existing_latest,
            note=NOTE + note_extra,
            status="ok",
            fetched_at=fetched_at,
            update_mode="半自動",
        )
        payload = {
            "domain": "labor",
            "status": "ok",
            "fetched_at": fetched_at,
            "data": existing,
        }
    except Exception as exc:
        print(f"[fetch_labor] 抓取失敗，保留上次資料：{exc}")
        existing["meta"] = make_meta(
            source_name=SOURCE_NAME,
            source_url=SOURCE_URL,
            frequency=FREQUENCY,
            period_latest=existing.get("latest"),
            note=NOTE,
            status="failed",
            fetched_at=fetched_at,
            update_mode="半自動",
            error=str(exc),
        )
        payload = {
            "domain": "labor",
            "status": "failed",
            "error": str(exc),
            "fetched_at": fetched_at,
            "data": existing,
        }

    write_staging("labor", payload)


if __name__ == "__main__":
    main()
