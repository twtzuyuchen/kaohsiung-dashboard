"""
抓取交通死亡統計：
1. 30 日內死亡人數：交通部道安總動員 (roadsafety.tw)
2. A1 死亡人數（24 小時內）：內政部警政署統計查詢網 (ba.npa.gov.tw)

抓取邏輯集中封裝，設定 timeout 與 3 次重試；單一來源失敗時保留既有歷史資料並於 meta 標記狀態。
"""
from __future__ import annotations

import copy
import io
import re
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from common import (
    fmt_roc_ym,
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
URL_LRT_JSON = "https://data.kcg.gov.tw/Json/Get/72e2e1e1-ede1-4fc7-a551-b91113154120"
URL_KRTC_STATS = "https://corp.krtc.com.tw/News/statistics"


def _to_int(val: Any) -> Optional[int]:
    s = re.sub(r"[,\s]", "", str(val or ""))
    if not s or not s.isdigit():
        return None
    return int(s)


def _extract_pdf_text(pdf_bytes: bytes) -> str:
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(io.BytesIO(pdf_bytes))
        return "\n".join((p.extract_text() or "") for p in reader.pages)
    except Exception:
        pass
    try:
        import pdfplumber  # type: ignore

        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            return "\n".join((p.extract_text() or "") for p in pdf.pages)
    except Exception:
        pass
    try:
        from pdfminer.high_level import extract_text  # type: ignore

        return extract_text(io.BytesIO(pdf_bytes)) or ""
    except Exception:
        pass
    return ""


def fetch_rail_ridership(existing_rail: Dict[str, Any]) -> Tuple[Dict[str, Any], str, Optional[str]]:
    """
    抓取高雄市營運中軌道（紅線、橘線、環狀輕軌）逐月運量：
    1. 環狀輕軌：高雄市政府資料開放平臺 JSON (data.kcg.gov.tw)
    2. 紅線、橘線：高雄捷運公司官網每月運量統計表 PDF (corp.krtc.com.tw)
    已成功解析的歷史月份會沿用快取，避免重複下載 PDF。
    """
    lines: Dict[str, Dict[str, Optional[int]]] = copy.deepcopy(
        existing_rail.get("lines") or {"紅線": {}, "橘線": {}, "環狀輕軌": {}}
    )
    for k in ("紅線", "橘線", "環狀輕軌"):
        lines.setdefault(k, {})

    errors: List[str] = []

    # 1. 環狀輕軌 JSON
    try:
        r_lrt = http_request("GET", URL_LRT_JSON, timeout=20, retries=3)
        rows = r_lrt.json().get("Data", [])
        for row in rows:
            yr = _to_int(row.get("年"))
            mo = _to_int(row.get("月"))
            tot = _to_int(row.get("總運量"))
            if yr and mo and 1 <= mo <= 12 and tot and tot > 0 and yr >= 108:
                lines["環狀輕軌"][fmt_roc_ym(yr, mo)] = tot
    except Exception as exc:
        errors.append(f"輕軌 JSON 失敗: {exc}")

    # 2. 紅線／橘線（高捷官網 PDF，近 2 頁最多 24 個月）
    try:
        month_links: List[Tuple[str, str]] = []
        seen_ym = set()
        for page in (1, 2):
            page_url = URL_KRTC_STATS if page == 1 else f"{URL_KRTC_STATS}?page={page}"
            resp = http_request("GET", page_url, timeout=20, retries=2)
            sp = BeautifulSoup(resp.text, "html.parser")
            for a in sp.find_all("a", href=True):
                txt = a.get_text(" ", strip=True)
                m = re.search(r"高雄捷運(11\d)年0?(\d{1,2})月份運量統計表", txt)
                if m and "statistics_more" in a["href"]:
                    ym = fmt_roc_ym(int(m.group(1)), int(m.group(2)))
                    if ym not in seen_ym:
                        seen_ym.add(ym)
                        month_links.append((ym, urljoin(page_url, a["href"])))

        # 取近 24 個月（若快取之紅線月運量 < 1,000,000 視為異常單日值，重抓）
        month_links.sort(key=lambda x: x[0], reverse=True)
        for ym, detail_url in month_links[:24]:
            if (
                isinstance(lines["紅線"].get(ym), int)
                and isinstance(lines["橘線"].get(ym), int)
                and lines["紅線"][ym] >= 1_000_000
                and lines["橘線"][ym] >= 300_000
            ):
                continue
            r_det = http_request("GET", detail_url, timeout=15, retries=2)
            sp_det = BeautifulSoup(r_det.text, "html.parser")
            pdf_a = sp_det.find("a", href=lambda h: h and (".pdf" in h.lower() or "ReadFileClick" in h))
            if not pdf_a:
                continue
            pdf_url = urljoin(detail_url, pdf_a["href"])
            r_pdf = http_request("GET", pdf_url, timeout=20, retries=2)
            txt = _extract_pdf_text(r_pdf.content)
            if not txt:
                continue
            # 尋找「總計」後的 3 個大數字，或所有滿足 a + b == c 的三元組中總和最大者（即整月總計）
            m_tot = re.search(r"總\s*計\s*([\d,]{7,})\s+([\d,]{7,})\s+([\d,]{7,})", txt)
            if m_tot:
                a_v, b_v = _to_int(m_tot.group(1)), _to_int(m_tot.group(2))
                if a_v and b_v and a_v >= 1_000_000:
                    lines["紅線"][ym] = a_v
                    lines["橘線"][ym] = b_v
                    continue
            best_pair: Optional[Tuple[int, int, int]] = None
            for a_s, b_s, c_s in re.findall(r"([\d,]{6,})\s+([\d,]{6,})\s+([\d,]{6,})", txt):
                a_v, b_v, c_v = _to_int(a_s), _to_int(b_s), _to_int(c_s)
                if a_v and b_v and c_v and abs((a_v + b_v) - c_v) <= 5 and a_v > b_v and c_v >= 2_000_000:
                    if best_pair is None or c_v > best_pair[2]:
                        best_pair = (a_v, b_v, c_v)
            if best_pair:
                lines["紅線"][ym] = best_pair[0]
                lines["橘線"][ym] = best_pair[1]
    except Exception as exc:
        errors.append(f"高捷紅橘線 PDF 失敗: {exc}")

    # 排序各線月別
    for k in lines:
        lines[k] = dict(sorted(lines[k].items()))

    all_yms = sorted({ym for d in lines.values() for ym in d.keys()})
    latest = all_yms[-1] if all_yms else None
    status = "ok" if (lines["環狀輕軌"] and (lines["紅線"] or not errors)) else ("partial" if latest else "failed")
    err_str = "; ".join(errors) if errors else None
    return {
        "latest": latest,
        "unit": "人次",
        "lines": lines,
        "meta": make_meta(
            source_name="高雄捷運股份有限公司／高雄市政府資料開放平臺",
            source_url=URL_KRTC_STATS,
            frequency="每月更新",
            period_latest=latest,
            note="紅線與橘線取自高雄捷運公司每月運量統計表 PDF；環狀輕軌取自高雄市政府開放資料 JSON。",
            status=status,
            fetched_at=now_taipei_iso(),
            update_mode="自動",
            error=err_str,
        ),
    }, status, err_str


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

    # 3. 營運中軌道月運量（紅線、橘線、環狀輕軌）
    rail_obj, rail_status, _rail_err = fetch_rail_ridership(existing.get("rail_ridership") or {})
    existing["rail_ridership"] = rail_obj
    statuses["營運中軌道月運量"] = rail_status

    fetched_at = now_taipei_iso()
    existing["series"] = series
    existing["latestBy"] = latest_by
    existing["latest"] = latest_by.get("30日內死亡人數")

    # 3. 營運中軌道月運量（紅線、橘線、環狀輕軌）
    rail_obj, rail_status, _rail_err = fetch_rail_ridership(existing.get("rail_ridership") or {})
    existing["rail_ridership"] = rail_obj
    statuses["營運中軌道月運量"] = rail_status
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
