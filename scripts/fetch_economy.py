"""
抓取經濟分頁四層 12 項官方指標。
已實作全自動官方直取（共 10/12 項）：
第一批（六都齊全）：
1. 失業率（行政院主計總處 人力資源調查 table32.ods）
2. 每戶可支配所得（行政院主計總處 家庭收支調查 data.gov.tw #9415 CSV）
3. 勞保投保人數（勞動部勞保局 data.gov.tw #100999 歷年 CSV 彙總）
4. 平均投保薪資（勞動部勞保局 data.gov.tw #100999 歷年 CSV 加權平均）
5. 營利事業銷售額（財政部 財政統計月報表 3-12 累計 23120_{yyyMM}.ods）
第二批：
6. 新設公司家數與資本額（經濟部商業發展署 data.gov.tw #6047 每月 CSV）
7. 工廠登記家數（經濟部產業發展署 data.gov.tw #6569 生產中工廠清冊 ZIP）
8. 科學園區營業額（國科會 表 C-3 產業營業額成長情形比較表，南科含高雄園區）
9. 高雄港貨櫃裝卸量（臺灣港務公司高雄港務分公司 貨櫃裝卸量統計表）
10. 小港機場旅客人次（交通部民用航空局 表 3 各機場營運量 ODS）

觀光 2 項（旅館住宿人次、主要觀光據點遊客人次）因觀光署統計網採動態 SPA 尚無公開直載 CSV，維持 null（尚未取得），絕不編造數字。
"""
from __future__ import annotations

import copy
import csv
import io
import re
import zipfile
from collections import defaultdict
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from common import (
    CITIES,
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

BLI_AREA_CODE = {
    "63": "臺北市",
    "64": "高雄市",
    "65": "新北市",
    "66": "臺中市",
    "67": "臺南市",
    "68": "桃園市",
}


def _to_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = re.sub(r"[,\s%]", "", str(val))
    if not s or s in ("-", "—", "…", "N/A", "null"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def fetch_disposable_income() -> Tuple[Dict[str, Dict[str, Optional[float]]], str]:
    """主計總處家庭收支調查：平均每戶可支配所得（data.gov.tw #9415 CSV）。"""
    meta = http_request("GET", "https://data.gov.tw/api/v2/rest/dataset/9415", timeout=20, retries=3).json()
    dists = (meta.get("result") or {}).get("distribution") or []
    csv_url = None
    for d in dists:
        if d.get("resourceFormat") == "CSV" and d.get("resourceDownloadUrl"):
            csv_url = d["resourceDownloadUrl"]
            break
    if not csv_url:
        raise ValueError("data.gov.tw #9415 找不到 CSV 下載網址")

    resp = http_request("GET", csv_url, timeout=20, retries=3)
    resp.encoding = "utf-8-sig"
    reader = csv.DictReader(io.StringIO(resp.text))
    series: Dict[str, Dict[str, Optional[float]]] = {c: {} for c in CITIES}

    for row in reader:
        yr_raw = str(row.get("年") or "").strip()
        if not yr_raw.isdigit():
            continue
        ad_year = int(yr_raw)
        if ad_year < 2018:  # 107 年起（含就職基準年）
            continue
        ym = fmt_roc_ym(ad_year - 1911, 12)
        for col, val in row.items():
            city = normalize_city(col.split("-")[0]) if col else None
            if city in CITIES:
                num = _to_float(val)
                if num is not None:
                    series[city][ym] = round(num)
    return series, csv_url


def fetch_bli_labor_insurance() -> Tuple[Dict[str, Dict[str, Optional[float]]], Dict[str, Dict[str, Optional[float]]], str]:
    """勞動部勞保局（data.gov.tw #100999）：歷年 CSV 彙總六都勞保投保人數與平均投保薪資。"""
    api_url = "https://data.gov.tw/api/v2/rest/dataset/100999"
    meta = http_request("GET", api_url, timeout=20, retries=3).json()
    dists = (meta.get("result") or {}).get("distribution") or []

    year_urls: List[Tuple[int, str]] = []
    for d in dists:
        if d.get("resourceFormat") != "CSV":
            continue
        desc = str(d.get("resourceDescription") or "")
        m = re.search(r"(1\d{2})年", desc)
        if m and int(m.group(1)) >= 107 and d.get("resourceDownloadUrl"):
            year_urls.append((int(m.group(1)), d["resourceDownloadUrl"]))
    year_urls.sort()
    if not year_urls:
        raise ValueError("data.gov.tw #100999 找不到 111 年以後 CSV 檔案")

    insured: Dict[str, Dict[str, Optional[float]]] = {c: {} for c in CITIES}
    avg_wage: Dict[str, Dict[str, Optional[float]]] = {c: {} for c in CITIES}

    for roc_yr, url in year_urls:
        resp = http_request("GET", url, timeout=30, retries=3)
        resp.encoding = "utf-8-sig"
        reader = csv.DictReader(io.StringIO(resp.text))
        acc_cnt: Dict[Tuple[str, str], float] = defaultdict(float)
        acc_wage_sum: Dict[Tuple[str, str], float] = defaultdict(float)

        for row in reader:
            area = str(row.get("地區別") or "").strip().zfill(2)
            city = BLI_AREA_CODE.get(area)
            if not city:
                continue
            ym_raw = str(row.get("資料年月") or "").strip()
            if not re.match(r"^\d{5}$", ym_raw):
                continue
            ym = f"{ym_raw[:3]}-{ym_raw[3:]}"
            cnt = _to_float(row.get("本月底投保人數"))
            wage = _to_float(row.get("平均投保薪資"))
            if cnt is not None and cnt > 0:
                acc_cnt[(city, ym)] += cnt
                if wage is not None and wage > 0:
                    acc_wage_sum[(city, ym)] += cnt * wage

        for (city, ym), total_cnt in acc_cnt.items():
            insured[city][ym] = round(total_cnt)
            if total_cnt > 0 and acc_wage_sum[(city, ym)] > 0:
                avg_wage[city][ym] = round(acc_wage_sum[(city, ym)] / total_cnt)

    return insured, avg_wage, "https://data.gov.tw/dataset/100999"


def fetch_unemployment_rate(
    existing_series: Optional[Dict[str, Dict[str, Optional[float]]]] = None,
) -> Tuple[Dict[str, Dict[str, Optional[float]]], str]:
    """主計總處人力資源調查（表 32 縣市別失業率，每半年公布於 2 月及 8 月統計月報；回溯至 107 年全年）。"""
    list_url = "https://www.stat.gov.tw/News.aspx?n=4003"
    series: Dict[str, Dict[str, Optional[float]]] = copy.deepcopy(existing_series or {c: {} for c in CITIES})
    for c in CITIES:
        series.setdefault(c, {})

    candidates: List[Tuple[str, str, str]] = []
    seen_ym = set()
    # 2 月發布前一年全年（YYYY-12）、8 月發布當年上半年（YYYY-06）
    for pg in range(1, 7):
        pg_url = f"{list_url}&page={pg}&PageSize=20"
        resp = http_request("GET", pg_url, timeout=20, retries=2)
        soup = BeautifulSoup(resp.text, "html.parser")
        for a in soup.find_all("a", href=True):
            href = a["href"]
            txt = a.get_text(" ", strip=True)
            m_t = re.search(r"(1(?:0[89]|1\d))年(2|8)月", txt)
            if "News_Content.aspx?n=4003" in href and m_t:
                pub_yr, pub_mo = int(m_t.group(1)), int(m_t.group(2))
                est_ym = fmt_roc_ym(pub_yr - 1, 12) if pub_mo == 2 else fmt_roc_ym(pub_yr, 6)
                if est_ym not in seen_ym:
                    seen_ym.add(est_ym)
                    candidates.append((est_ym, txt, urljoin(list_url, href)))

    for idx, (est_ym, txt, page_url) in enumerate(candidates):
        # 已有完整六都資料的舊期別直接沿用快取（僅最新 2 期固定重抓以反映修正）
        already_ok = all(isinstance(series[c].get(est_ym), (int, float)) for c in CITIES)
        if already_ok and idx >= 2:
            continue
        try:
            pr = http_request("GET", page_url, timeout=20, retries=2)
            # 114 年起為 table32.ods，108–113 年為 table30.ods（人力資源調查重要指標—按縣市分）
            ods_urls = []
            for tnum in ("32", "30"):
                m_ods = re.search(rf"https://ws\.dgbas\.gov\.tw/[^\s\"'<>]+table{tnum}\.ods", pr.text)
                if m_ods:
                    ods_urls.append(m_ods.group(0))
            for ods_url in ods_urls:
                ods_resp = http_request("GET", ods_url, timeout=20, retries=2)
                rows = parse_ods_rows(ods_resp.content)
                header_txt = " ".join(" ".join(r[:4]) for r in rows[:6])
                if "按縣市分" not in header_txt and not any(normalize_city(r[0]) == "高雄市" for r in rows if r):
                    continue
                m_p = re.search(r"民國\s*(\d{3})\s*年(上半年)?", header_txt)
                ym = fmt_roc_ym(int(m_p.group(1)), 6 if m_p.group(2) else 12) if m_p else est_ym
                got = 0
                for row in rows:
                    if not row:
                        continue
                    city = normalize_city(row[0])
                    if city not in CITIES:
                        continue
                    nums = [_to_float(c) for c in row[1:]]
                    nums = [n for n in nums if n is not None]
                    if nums and 0.5 <= nums[-1] <= 15.0:
                        series[city][ym] = round(nums[-1], 2)
                        got += 1
                if got == len(CITIES):
                    break
        except Exception:
            continue

    for c in CITIES:
        series[c] = dict(sorted(series[c].items()))
    return series, list_url


def fetch_mof_business_sales() -> Tuple[Dict[str, Dict[str, Optional[float]]], str]:
    """財政部財政統計月報表 3-12：營利事業銷售額累計（按地區別，單位：新臺幣百萬元）。"""
    now = datetime.now(TZ_TAIPEI)
    cur_roc_y = now.year - 1911
    cur_m = now.month

    # 先找最新已發布月份（往前探測最多 6 個月）
    latest_pair: Optional[Tuple[int, int]] = None
    y, m = cur_roc_y, cur_m
    for _ in range(6):
        m -= 1
        if m <= 0:
            m = 12
            y -= 1
        yyyMM = f"{y:03d}{m:02d}"
        url = f"https://service.mof.gov.tw/public/Data/statistic/monthly/{yyyMM}/23120_{yyyMM}.ods"
        try:
            r = http_request("GET", url, timeout=12, retries=1)
            if r.status_code == 200 and len(r.content) > 3000:
                latest_pair = (y, m)
                break
        except Exception:
            continue

    if not latest_pair:
        raise ValueError("財政部統計月報 23120_*.ods 近 6 個月皆查無檔案")

    ly, lm = latest_pair
    # 抓取 107 年起同截止月（例如 107-10 .. 115-10）以支援跨任期同期比較與 YoY 成長率
    target_pairs = [(yr, lm) for yr in range(107, ly + 1)]
    series: Dict[str, Dict[str, Optional[float]]] = {c: {} for c in CITIES}

    for yr, mo in target_pairs:
        yyyMM = f"{yr:03d}{mo:02d}"
        url = f"https://service.mof.gov.tw/public/Data/statistic/monthly/{yyyMM}/23120_{yyyMM}.ods"
        try:
            r = http_request("GET", url, timeout=15, retries=2)
            rows = parse_ods_rows(r.content)
            ym = fmt_roc_ym(yr, mo)
            for row in rows:
                if len(row) < 2:
                    continue
                city = normalize_city(row[0])
                if city not in CITIES:
                    continue
                # 第一個有效數字即為「總計」（百萬元）
                val = None
                for cell in row[1:4]:
                    val = _to_float(cell)
                    if val is not None and val > 1000:
                        break
                if val is not None:
                    series[city][ym] = round(val)
        except Exception:
            continue

    latest_url = f"https://service.mof.gov.tw/public/Data/statistic/monthly/{ly:03d}{lm:02d}/23120_{ly:03d}{lm:02d}.ods"
    return series, latest_url


def fetch_new_companies(existing_series: Dict[str, Any]) -> Tuple[Dict[str, Dict[str, Optional[float]]], Dict[str, Any], str]:
    """經濟部商業發展署（data.gov.tw #6047）：每月公司設立登記清冊 CSV，彙總六都新設公司家數與核准資本額。"""
    api_url = "https://data.gov.tw/api/v2/rest/dataset/6047"
    meta = http_request("GET", api_url, timeout=20, retries=3).json()
    dists = (meta.get("result") or {}).get("distribution") or []

    series: Dict[str, Dict[str, Optional[float]]] = copy.deepcopy(existing_series or {c: {} for c in CITIES})
    for c in CITIES:
        series.setdefault(c, {})
    capital_by_ym: Dict[str, Dict[str, float]] = {}

    for d in dists:
        if d.get("resourceFormat") != "CSV" or not d.get("resourceDownloadUrl"):
            continue
        desc = str(d.get("resourceDescription") or "")
        m = re.search(r"(\d{4})年(\d{1,2})月", desc)
        if not m:
            continue
        ym = fmt_roc_ym(int(m.group(1)) - 1911, int(m.group(2)))
        resp = http_request("GET", d["resourceDownloadUrl"], timeout=25, retries=3)
        resp.encoding = "utf-8-sig"
        reader = csv.DictReader(io.StringIO(resp.text))
        cnt_map: Dict[str, int] = defaultdict(int)
        cap_map: Dict[str, float] = defaultdict(float)
        for row in reader:
            addr = str(row.get("公司所在地") or "").strip()
            city = normalize_city(addr[:3]) if len(addr) >= 3 else None
            if city not in CITIES:
                continue
            cnt_map[city] += 1
            cap = _to_float(row.get("資本額"))
            if cap is not None and cap > 0:
                cap_map[city] += cap
        if cnt_map:
            for c in CITIES:
                series[c][ym] = cnt_map.get(c, 0)
            capital_by_ym[ym] = {c: round(cap_map.get(c, 0) / 1e8, 2) for c in CITIES}

    extra = {"capital_100m": capital_by_ym}
    return series, extra, "https://data.gov.tw/dataset/6047"


def fetch_factory_count(existing_series: Dict[str, Any]) -> Tuple[Dict[str, Dict[str, Optional[float]]], str]:
    """經濟部產業發展署（data.gov.tw #6569）：生產中工廠清冊 ZIP，彙總六都營運中工廠登記家數。"""
    zip_url = "https://serv.gcis.nat.gov.tw/RDownLoad/Data/statistical/%E7%94%9F%E7%94%A2%E4%B8%AD%E5%B7%A5%E5%BB%A0%E6%B8%85%E5%86%8A.zip"
    resp = http_request("GET", zip_url, timeout=45, retries=3)
    series: Dict[str, Dict[str, Optional[float]]] = copy.deepcopy(existing_series or {c: {} for c in CITIES})
    for c in CITIES:
        series.setdefault(c, {})

    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        csv_name = next((n for n in zf.namelist() if n.lower().endswith(".csv")), None)
        if not csv_name:
            raise ValueError("生產中工廠清冊 ZIP 內找不到 CSV 檔")
        m_ym = re.search(r"(\d{3})(\d{2})", csv_name)
        ym = fmt_roc_ym(int(m_ym.group(1)), int(m_ym.group(2))) if m_ym else fmt_roc_ym(datetime.now(TZ_TAIPEI).year - 1911, datetime.now(TZ_TAIPEI).month)
        cnt_map: Dict[str, int] = defaultdict(int)
        with zf.open(csv_name) as f:
            reader = csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig", errors="replace"))
            for row in reader:
                loc = str(row.get("工廠市鎮鄉村里") or row.get("工廠地址") or "").strip()
                city = normalize_city(loc[:3]) if len(loc) >= 3 else None
                if city in CITIES:
                    cnt_map[city] += 1
        for c in CITIES:
            series[c][ym] = cnt_map.get(c, 0)

    return series, "https://data.gov.tw/dataset/6569"


def fetch_science_park_revenue(existing_series: Dict[str, Any]) -> Tuple[Dict[str, Dict[str, Optional[float]]], Dict[str, Any], str]:
    """國科會科學園區統計表 C-3：南部科學園區（含高雄園區）營業額與竹科／中科對照（單位：億元）。"""
    url = "https://wsts.nstc.gov.tw/stsweb/sciencepark/ScienceParkReport.aspx?language=C&quyid=tqindustry03"
    resp = http_request("GET", url, timeout=20, retries=3)
    soup = BeautifulSoup(resp.text, "html.parser")

    series: Dict[str, Dict[str, Optional[float]]] = copy.deepcopy(existing_series or {"高雄市": {}})
    series.setdefault("高雄市", {})
    parks_compare: Dict[str, Dict[str, Any]] = {}

    cur_park: Optional[str] = None
    for tr in soup.find_all("tr"):
        cells = [td.get_text(" ", strip=True) for td in tr.find_all(["th", "td"])]
        if len(cells) < 8:
            continue
        first = cells[0]
        if "彙總" in first or "總計" in first:
            cur_park = None
            continue
        if any(p in first for p in ("新竹科學園區", "中部科學園區", "南部科學園區")):
            cur_park = first
            period_cell = cells[1]
            total_val = _to_float(cells[-1])
        elif cur_park and re.search(r"\d{3}\s*年", first):
            period_cell = first
            total_val = _to_float(cells[-1])
        elif cur_park and "成長率" in first:
            parks_compare.setdefault(cur_park, {})["yoy_pct"] = _to_float(cells[-1])
            continue
        else:
            continue

        m_p = re.search(r"(\d{3})\s*年\s*\(\s*\d+\s*~\s*(\d+)\s*月", period_cell)
        if not m_p or total_val is None:
            continue
        ym = fmt_roc_ym(int(m_p.group(1)), int(m_p.group(2)))
        parks_compare.setdefault(cur_park, {}).setdefault("values", {})[ym] = round(total_val, 2)
        if "南部科學園區" in cur_park:
            series["高雄市"][ym] = round(total_val, 2)

    if not series["高雄市"]:
        raise ValueError("無法從國科會 C-3 頁面解析南部科學園區營業額")

    return series, {"parks": parks_compare}, url


def fetch_port_teu() -> Tuple[Dict[str, Dict[str, Optional[float]]], str]:
    """臺灣港務公司高雄港務分公司：高雄港逐月貨櫃裝卸量（單位：TEU；僅存單月值避免與全年總計混用）。"""
    url = "https://kh.twport.com.tw/statistics/Articles?a=999"
    resp = http_request("GET", url, timeout=20, retries=3)
    soup = BeautifulSoup(resp.text, "html.parser")
    series: Dict[str, Dict[str, Optional[float]]] = {"高雄市": {}}

    now = datetime.now(TZ_TAIPEI)
    cur_roc_y = now.year - 1911

    for tbl in soup.find_all("table"):
        # 尋找該表之前最近的年份標題（例如 114年、115年）
        prev_txt = ""
        for prev_el in tbl.find_all_previous(["h2", "h3", "h4", "p", "caption", "strong", "span"], limit=6):
            t = prev_el.get_text(" ", strip=True)
            if re.search(r"11\d\s*年", t):
                prev_txt = t
                break
        m_tbl_yr = re.search(r"(11\d)\s*年", prev_txt)
        tbl_yr = int(m_tbl_yr.group(1)) if m_tbl_yr else None

        mo_rows = []
        for tr in tbl.find_all("tr"):
            cells = [td.get_text(" ", strip=True) for td in tr.find_all(["th", "td"])]
            if len(cells) < 2:
                continue
            m_mo = re.match(r"^(\d{1,2})月$", cells[0])
            val = _to_float(cells[1])
            if m_mo and val is not None and val > 0:
                mo_rows.append((int(m_mo.group(1)), round(val)))
        if mo_rows:
            # 若標題沒抓到年份：12 筆完整月份視為去年 (cur_roc_y - 1)，不足 12 筆視為今年 (cur_roc_y)
            yr = tbl_yr if tbl_yr else (cur_roc_y - 1 if len(mo_rows) == 12 else cur_roc_y)
            for mo, val in mo_rows:
                if yr < cur_roc_y or mo < now.month:
                    series["高雄市"][fmt_roc_ym(yr, mo)] = val

    if not series["高雄市"]:
        raise ValueError("無法從高雄港務分公司頁面解析逐月貨櫃裝卸量")
    return series, url


def fetch_airport_passengers() -> Tuple[Dict[str, Dict[str, Optional[float]]], str]:
    """交通部民用航空局表 3（各機場營運量 ODS）：小港機場逐月旅客總人次（抓近 2 年 ODS 以支援 YoY）。"""
    list_url = "https://www.caa.gov.tw/article.aspx?a=1736&lang=1"
    resp = http_request("GET", list_url, timeout=20, retries=3)
    soup = BeautifulSoup(resp.text, "html.parser")
    ods_links: List[Tuple[int, str]] = []
    for a in soup.find_all("a", href=True):
        title = a.get("title") or a.get_text(" ", strip=True)
        m_yr = re.search(r"(11\d)年", title)
        if "FileAtt" in a["href"] and ".ods" in title and m_yr:
            ods_links.append((int(m_yr.group(1)), urljoin(list_url, a["href"])))
    ods_links = [x for x in sorted(set(ods_links), reverse=True) if x[0] >= 108]
    if not ods_links:
        raise ValueError("民航局頁面找不到最新年度 ODS 下載連結")

    series: Dict[str, Dict[str, Optional[float]]] = {"高雄市": {}}
    for target_yr, ods_url in ods_links:
        r_ods = http_request("GET", ods_url, timeout=25, retries=3)
        rows = parse_ods_rows(r_ods.content, sheet_index=0)
        cur_year: Optional[int] = None
        for row in rows:
            if len(row) < 13:
                continue
            lbl = row[0].strip()
            val = _to_float(row[12])
            if val is None or val <= 0:
                continue
            m_yr = re.match(r"^(1\d{2})年$", lbl)
            m_mo = re.match(r"^(\d{1,2})月$", lbl)
            if m_yr:
                cur_year = int(m_yr.group(1))
            elif m_mo and cur_year == target_yr:
                series["高雄市"][fmt_roc_ym(cur_year, int(m_mo.group(1)))] = round(val)

    if not series["高雄市"]:
        raise ValueError("無法從民航局 ODS 解析高雄國際機場逐月旅客人次")
    return series, ods_links[0][1]


def fetch_hotel_guests() -> Tuple[Dict[str, Dict[str, Optional[float]]], str]:
    """
    10. 一般旅館客房住用數（交通部觀光署一般旅館營運報表 ODS）
    URL: https://admin.taiwan.net.tw/BusinessInfo/Articles?a=9711
    下載最新 2 個年度的 ODS，解析各單月工作表（1月..12月）之六都客房住用數。
    """
    import xml.etree.ElementTree as ET
    import zipfile

    list_url = "https://admin.taiwan.net.tw/BusinessInfo/Articles?a=9711"
    resp = http_request("GET", list_url, timeout=20, retries=3)
    soup = BeautifulSoup(resp.text, "html.parser")
    ods_items: List[Tuple[int, str]] = []
    for tr in soup.find_all("tr"):
        txt = tr.get_text(" ", strip=True)
        m_yr = re.search(r"(202\d)年", txt)
        if not m_yr:
            continue
        yr = int(m_yr.group(1))
        for a in tr.find_all("a", href=True):
            if "/fapi/AttFile" in a["href"] and "ODS" in a.get_text():
                ods_items.append((yr, urljoin(list_url, a["href"])))
                break
    # 每年僅取最新一筆，取近 2 年
    by_yr: Dict[int, str] = {}
    for yr, u in ods_items:
        by_yr.setdefault(yr, u)
    selected = [x for x in sorted(by_yr.items(), reverse=True) if x[0] >= 2019]
    if not selected:
        raise ValueError("觀光署一般旅館營運報表頁面找不到 ODS 連結")

    series: Dict[str, Dict[str, Optional[float]]] = {c: {} for c in CITIES}
    ns = {"table": "urn:oasis:names:tc:opendocument:xmlns:table:1.0"}
    for yr, ods_url in selected:
        r_ods = http_request("GET", ods_url, timeout=25, retries=3)
        with zipfile.ZipFile(io.BytesIO(r_ods.content)) as zf:
            root = ET.fromstring(zf.read("content.xml"))
        tables = root.findall(".//table:table", ns)
        for idx, tbl in enumerate(tables):
            sname = (tbl.attrib.get("{urn:oasis:names:tc:opendocument:xmlns:table:1.0}name") or "").strip()
            m_mo = re.match(r"^(\d{1,2})月$", sname)
            if not m_mo:
                continue
            mo = int(m_mo.group(1))
            if not (1 <= mo <= 12):
                continue
            rows = parse_ods_rows(r_ods.content, sheet_index=idx)
            ym = fmt_roc_ym(yr - 1911, mo)
            city_col, occ_col = 1, 3
            for row in rows[:6]:
                for ci, cell in enumerate(row):
                    cs = cell.strip()
                    if cs in ("縣市", "地區名稱", "縣市別"):
                        city_col = ci
                    elif "客房住用數" in cs:
                        occ_col = ci
            for row in rows:
                if len(row) <= max(city_col, occ_col):
                    continue
                city = normalize_city(row[city_col])
                if city not in CITIES:
                    continue
                val = _to_float(row[occ_col])  # 客房住用數
                if val is not None and val > 0:
                    series[city][ym] = round(val)

    if not latest_complete_six_city_ym(series):
        raise ValueError("無法從觀光署一般旅館營運報表 ODS 解析六都客房住用數")
    return series, list_url


def fetch_scenic_visitors() -> Tuple[Dict[str, Dict[str, Optional[float]]], str]:
    """
    11. 主要觀光據點遊客人次（交通部觀光署 data.gov.tw #8116 CSV）
    依縣市與年月彙總最新 3 個年度各月遊客人次。
    """
    fallback_csv = "https://media.taiwan.net.tw/od/01_PRD/%E6%AD%B7%E5%B9%B4%E5%9C%8B%E5%85%A7%E4%B8%BB%E8%A6%81%E8%A7%80%E5%85%89%E9%81%8A%E6%86%A9%E6%93%9A%E9%BB%9E%E9%81%8A%E5%AE%A2%E4%BA%BA%E6%95%B8%E6%9C%88%E5%88%A5%E7%B5%B1%E8%A8%88.csv"
    csv_url = fallback_csv
    try:
        meta_resp = http_request("GET", "https://data.gov.tw/api/v2/rest/dataset/8116", timeout=15, retries=2)
        dists = meta_resp.json().get("result", {}).get("distribution", [])
        for d in dists:
            if (d.get("resourceFormat") or "").upper() == "CSV" and d.get("resourceDownloadUrl"):
                csv_url = d["resourceDownloadUrl"]
                break
    except Exception:
        pass

    rc = http_request("GET", csv_url, timeout=30, retries=3)
    text = rc.content.decode("utf-8-sig", errors="replace")
    rows = list(csv.reader(io.StringIO(text)))
    if len(rows) < 2:
        raise ValueError("觀光遊憩據點 CSV 為空")

    # 找出最新 3 個西元年
    years_all = sorted(
        {int(r[0].strip()) for r in rows[1:] if r and re.match(r"^20\d{2}$", r[0].strip())}
    )
    if not years_all:
        raise ValueError("觀光遊憩據點 CSV 找不到年度欄位")
    target_years = {y for y in years_all if y >= 2019}

    totals: Dict[str, Dict[str, float]] = {c: {} for c in CITIES}
    for r in rows[1:]:
        if len(r) < 18:
            continue
        yr_str = r[0].strip()
        if not re.match(r"^20\d{2}$", yr_str):
            continue
        yr = int(yr_str)
        if yr not in target_years:
            continue
        city_raw = (r[4] or "").splitlines()[0].strip() if r[4] else ""
        city = normalize_city(city_raw)
        if city not in CITIES:
            continue
        roc_yr = yr - 1911
        for mo in range(1, 13):
            v = _to_float(r[5 + mo])
            if v is not None and v > 0:
                ym = fmt_roc_ym(roc_yr, mo)
                totals[city][ym] = totals[city].get(ym, 0.0) + v

    series: Dict[str, Dict[str, Optional[float]]] = {
        c: {ym: round(v) for ym, v in sorted(totals[c].items())}
        for c in CITIES
    }
    if not latest_complete_six_city_ym(series):
        raise ValueError("無法從觀光遊憩據點 CSV 彙總六都月別遊客人次")
    return series, "https://data.gov.tw/dataset/8116"


def fetch_moa_fishery_stat(
    item_code: str, unit_id: str, scale: float = 1.0, decimals: int = 0
) -> Tuple[Dict[str, Dict[str, Optional[float]]], str]:
    """
    12 & 13. 漁業生產值（CF0120 / UnitId=889）與漁業生產量（CF0110 / UnitId=888）
    來源：農業部統計資料開放 API (agrstatUnit.aspx)，擷取近 6 年六都「總計」年度數據。
    """
    base_url = (
        f"https://data.moa.gov.tw/service/opendata/agrstatUnit.aspx"
        f"?item_code={item_code}&dimension_group_code_1=XX11&dimension_group_code_2=CF01"
        f"&IsTransData=1&UnitId={unit_id}"
    )
    series: Dict[str, Dict[str, Optional[float]]] = {c: {} for c in CITIES}
    for skip in range(0, 80000, 9999):
        resp = http_request("GET", f"{base_url}&$top=9999&$skip={skip}", timeout=25, retries=3)
        rows = resp.json()
        if not rows:
            break
        for rec in rows:
            if (rec.get("dname2") or "").strip() != "總計":
                continue
            city = normalize_city(rec.get("dname1") or "")
            if city not in CITIES:
                continue
            yr_str = str(rec.get("year") or "").strip()
            if not yr_str.isdigit():
                continue
            yr = int(yr_str)
            if yr < 107:
                continue
            v = _to_float(rec.get("value"))
            if v is not None and v >= 0:
                scaled = v * scale
                series[city][fmt_roc_ym(yr, 12)] = round(scaled, decimals) if decimals > 0 else round(scaled)

    for c in CITIES:
        series[c] = dict(sorted(series[c].items()))
    if not latest_complete_six_city_ym(series):
        raise ValueError(f"無法從農業部 API (UnitId={unit_id}) 解析六都漁業統計")
    dataset_id = "87896" if unit_id == "889" else "87894"
    return series, f"https://data.gov.tw/dataset/{dataset_id}"


def fetch_farmland_area() -> Tuple[Dict[str, Dict[str, Optional[float]]], str]:
    """
    14. 農耕土地面積（農業部資料開放平臺 UnitId=TtusYV8k5Wz8）
    彙總水稻、短期作、長期作與休閒農地之六都年度耕地總面積（公頃）。
    """
    api_url = "https://data.moa.gov.tw/Service/OpenData/TransService.aspx?UnitId=TtusYV8k5Wz8"
    resp = http_request("GET", api_url, timeout=25, retries=3)
    rows = resp.json()
    series: Dict[str, Dict[str, Optional[float]]] = {c: {} for c in CITIES}
    for rec in rows:
        city = normalize_city(rec.get("local") or "")
        if city not in CITIES:
            continue
        yr_str = str(rec.get("year") or "").strip()
        if not yr_str.isdigit():
            continue
        yr = int(yr_str)
        if yr < 107:
            continue
        parts = [_to_float(rec.get(k)) for k in ("rice", "short_norice", "short_leisure", "long_farm", "long_leisure")]
        tot = sum(p for p in parts if p is not None and p >= 0)
        if tot > 0:
            series[city][fmt_roc_ym(yr, 12)] = round(tot)

    for c in CITIES:
        series[c] = dict(sorted(series[c].items()))
    if not latest_complete_six_city_ym(series):
        raise ValueError("無法從農業部開放資料解析六都農耕土地面積")
    return series, "https://data.moa.gov.tw/open_search.aspx?id=TtusYV8k5Wz8"


ECONOMY_SPECS: List[Dict[str, Any]] = [
    {
        "id": "unemployment_rate", "layer": "民生", "name": "失業率", "unit": "%",
        "direction": "lower_better", "primary_card": True, "secondary_note": None,
        "source_name": "行政院主計總處 人力資源調查（縣市別表 32）",
        "source_url": "https://www.stat.gov.tw/News.aspx?n=4003",
        "frequency": "每半年／每年更新", "update_mode": "自動",
        "note": "主計總處縣市別失業率（越低越好；06 月代表上半年、12 月代表全年）。",
    },
    {
        "id": "labor_insured", "layer": "民生", "name": "勞保投保人數", "unit": "人",
        "direction": "higher_better", "primary_card": True, "s_corridor": True, "secondary_note": None,
        "source_name": "勞動部勞保局（data.gov.tw #100999）",
        "source_url": "https://data.gov.tw/dataset/100999",
        "frequency": "每月更新（按年集結）", "update_mode": "自動",
        "note": "各縣市勞工保險月底投保人數加總；六都排名預設採較去年同期成長率。",
    },
    {
        "id": "avg_insured_wage", "layer": "民生", "name": "平均投保薪資", "unit": "元",
        "direction": "higher_better", "primary_card": False, "secondary_note": None,
        "source_name": "勞動部勞保局（data.gov.tw #100999）",
        "source_url": "https://data.gov.tw/dataset/100999",
        "frequency": "每月更新（按年集結）", "update_mode": "自動",
        "note": "依各業別投保人數加權計算之平均月投保薪資（受投保級距上限影響）。",
    },
    {
        "id": "disposable_income", "layer": "民生", "name": "每戶可支配所得", "unit": "元",
        "direction": "higher_better", "primary_card": False, "secondary_note": None,
        "source_name": "行政院主計總處 家庭收支調查（data.gov.tw #9415）",
        "source_url": "https://data.gov.tw/dataset/9415",
        "frequency": "每年更新", "update_mode": "自動",
        "note": "家庭收支調查縣市別平均每戶可支配所得（每年 8 月發布前一年結果）。",
    },
    {
        "id": "business_sales", "layer": "產業", "name": "營利事業銷售額（當年累計）", "unit": "百萬元",
        "direction": "higher_better", "primary_card": True, "secondary_note": None,
        "source_name": "財政部 財政統計月報（表 3-12）",
        "source_url": "https://service.mof.gov.tw/public/Data/statistic/monthly/",
        "frequency": "每月更新", "update_mode": "自動",
        "note": "當年 1 月起累計銷售額（新臺幣百萬元）；六都排名預設採較去年同期成長率。",
    },
    {
        "id": "new_companies", "layer": "產業", "name": "新設公司家數與資本額", "unit": "家",
        "direction": "higher_better", "primary_card": False, "s_corridor": True, "secondary_note": None,
        "source_name": "經濟部商業發展署（data.gov.tw #6047）",
        "source_url": "https://data.gov.tw/dataset/6047",
        "frequency": "每月更新", "update_mode": "自動",
        "note": "當月新設立公司登記家數（另附核准資本額億元）；由官方每月清冊 CSV 即時彙總。",
    },
    {
        "id": "factory_count", "layer": "產業", "name": "工廠登記家數", "unit": "家",
        "direction": "higher_better", "primary_card": False, "secondary_note": None,
        "source_name": "經濟部產業發展署（data.gov.tw #6569）",
        "source_url": "https://data.gov.tw/dataset/6569",
        "frequency": "每月更新", "update_mode": "自動",
        "note": "生產中登記工廠公示名錄即時彙總（六都家數）。",
    },
    {
        "id": "science_park_revenue", "layer": "產業", "name": "科學園區營業額（南科含高雄園區）", "unit": "億元",
        "direction": "higher_better", "primary_card": True, "s_corridor": True, "secondary_note": None,
        "source_name": "國家科學及技術委員會（表 C-3）",
        "source_url": "https://wsts.nstc.gov.tw/stsweb/sciencepark/ScienceParkReport.aspx?language=C&quyid=tqindustry03",
        "frequency": "每月／雙月更新", "update_mode": "自動",
        "note": "國科會常規統計表以「南部科學園區」整體公布（含臺南、高雄、橋頭等園區），未逐月拆列高雄園區。",
    },
    {
        "id": "port_teu", "layer": "門戶", "name": "高雄港貨櫃裝卸量", "unit": "TEU",
        "direction": "higher_better", "primary_card": False,
        "secondary_note": "受全球貿易與航運景氣波動影響較大，解讀時宜搭配國際海運景氣觀察。",
        "source_name": "臺灣港務公司高雄港務分公司",
        "source_url": "https://kh.twport.com.tw/statistics/Articles?a=999",
        "frequency": "每月更新", "update_mode": "自動",
        "note": "二十呎標準貨櫃（TEU），含進港櫃與出港櫃（單一港口無六都排名）。",
    },
    {
        "id": "airport_passengers", "layer": "門戶", "name": "小港機場旅客人次", "unit": "人次",
        "direction": "higher_better", "primary_card": False,
        "secondary_note": "受航空運能與國際航線復甦節奏影響。",
        "source_name": "交通部民用航空局（表 3 各機場營運量）",
        "source_url": "https://www.caa.gov.tw/article.aspx?a=1736&lang=1",
        "frequency": "每月更新", "update_mode": "自動",
        "note": "高雄國際機場國際線與國內線進出及過境旅客總人次（單一機場無六都排名）。",
    },
    {
        "id": "hotel_guests", "layer": "觀光", "name": "一般旅館客房住用數", "unit": "間次",
        "direction": "higher_better", "primary_card": False, "secondary_note": None,
        "source_name": "交通部觀光署（一般旅館營運報表 ODS）",
        "source_url": "https://admin.taiwan.net.tw/BusinessInfo/Articles?a=9711",
        "frequency": "每季發布逐月報表", "update_mode": "自動",
        "note": "交通部觀光署一般旅館營運報表各月客房住用數（間次）；六都排名預設採較去年同期成長率。",
    },
    {
        "id": "scenic_visitors", "layer": "觀光", "name": "主要觀光據點遊客人次", "unit": "人次",
        "direction": "higher_better", "primary_card": False, "secondary_note": None,
        "source_name": "交通部觀光署（data.gov.tw #8116）",
        "source_url": "https://data.gov.tw/dataset/8116",
        "frequency": "每年更新（含逐月資料）", "update_mode": "自動",
        "note": "國內主要觀光遊憩據點各縣市逐月遊客人次加總（政府資料開放平臺 #8116）。",
    },
    {
        "id": "fishery_value", "layer": "農漁", "name": "漁業生產值", "unit": "億元",
        "direction": "higher_better", "primary_card": False, "secondary_note": None,
        "source_name": "農業部漁業署（data.gov.tw #87896）",
        "source_url": "https://data.gov.tw/dataset/87896",
        "frequency": "每年更新", "update_mode": "自動",
        "note": "各縣市遠洋、近海、沿岸及養殖漁業全年總產值（由千元換算為億元）。",
    },
    {
        "id": "fishery_volume", "layer": "農漁", "name": "漁業生產量", "unit": "公噸",
        "direction": "higher_better", "primary_card": False, "secondary_note": None,
        "source_name": "農業部漁業署（data.gov.tw #87894）",
        "source_url": "https://data.gov.tw/dataset/87894",
        "frequency": "每年更新", "update_mode": "自動",
        "note": "各縣市各類漁業全年總生產量（公噸）。",
    },
    {
        "id": "farmland_area", "layer": "農漁", "name": "農耕土地面積", "unit": "公頃",
        "direction": "higher_better", "primary_card": False, "secondary_note": None,
        "source_name": "農業部（農業資料開放平臺）",
        "source_url": "https://data.moa.gov.tw/open_search.aspx?id=TtusYV8k5Wz8",
        "frequency": "每年更新", "update_mode": "自動",
        "note": "各縣市水稻、短期作、長期作與休閒農地合計面積（公頃）。",
    },
]


def main() -> None:
    existing = copy.deepcopy(load_existing_domain("economy") or {"indicators": {}})
    indicators = existing.get("indicators", {})
    fetched_at = now_taipei_iso()

    fetched_map: Dict[str, Tuple[Dict[str, Dict[str, Optional[float]]], str]] = {}
    errors: Dict[str, str] = {}

    # 1. 每戶可支配所得
    try:
        s, u = fetch_disposable_income()
        fetched_map["disposable_income"] = (s, u)
        print(f"[fetch_economy] 每戶可支配所得成功：latest={latest_complete_six_city_ym(s)}")
    except Exception as exc:
        errors["disposable_income"] = str(exc)
        print(f"[fetch_economy] 每戶可支配所得失敗：{exc}")

    # 2. 勞保投保人數 + 平均投保薪資
    try:
        s_cnt, s_wage, u = fetch_bli_labor_insurance()
        fetched_map["labor_insured"] = (s_cnt, u)
        fetched_map["avg_insured_wage"] = (s_wage, u)
        print(f"[fetch_economy] 勞保人數與平均薪資成功：latest={latest_complete_six_city_ym(s_cnt)}")
    except Exception as exc:
        errors["labor_insured"] = str(exc)
        errors["avg_insured_wage"] = str(exc)
        print(f"[fetch_economy] 勞保統計失敗：{exc}")

    # 3. 失業率
    try:
        s, u = fetch_unemployment_rate((indicators.get("unemployment_rate") or {}).get("series") or {})
        fetched_map["unemployment_rate"] = (s, u)
        print(f"[fetch_economy] 失業率成功：latest={latest_complete_six_city_ym(s)}")
    except Exception as exc:
        errors["unemployment_rate"] = str(exc)
        print(f"[fetch_economy] 失業率失敗：{exc}")

    # 4. 營利事業銷售額
    try:
        s, u = fetch_mof_business_sales()
        fetched_map["business_sales"] = (s, u)
        print(f"[fetch_economy] 營利事業銷售額成功：latest={latest_complete_six_city_ym(s)}")
    except Exception as exc:
        errors["business_sales"] = str(exc)
        print(f"[fetch_economy] 營利事業銷售額失敗：{exc}")

    extra_map: Dict[str, Dict[str, Any]] = {}

    # 5. 新設公司家數與資本額
    try:
        s, ex, u = fetch_new_companies((indicators.get("new_companies") or {}).get("series") or {})
        fetched_map["new_companies"] = (s, u)
        extra_map["new_companies"] = ex
        print(f"[fetch_economy] 新設公司成功：latest={latest_complete_six_city_ym(s)}")
    except Exception as exc:
        errors["new_companies"] = str(exc)
        print(f"[fetch_economy] 新設公司失敗：{exc}")

    # 6. 工廠登記家數
    try:
        s, u = fetch_factory_count((indicators.get("factory_count") or {}).get("series") or {})
        fetched_map["factory_count"] = (s, u)
        print(f"[fetch_economy] 工廠登記家數成功：latest={latest_complete_six_city_ym(s)}")
    except Exception as exc:
        errors["factory_count"] = str(exc)
        print(f"[fetch_economy] 工廠登記家數失敗：{exc}")

    # 7. 科學園區營業額（南科）
    try:
        s, ex, u = fetch_science_park_revenue((indicators.get("science_park_revenue") or {}).get("series") or {})
        fetched_map["science_park_revenue"] = (s, u)
        extra_map["science_park_revenue"] = ex
        lat_sp = sorted(s["高雄市"].keys())[-1] if s.get("高雄市") else None
        print(f"[fetch_economy] 科學園區營業額成功：latest={lat_sp}")
    except Exception as exc:
        errors["science_park_revenue"] = str(exc)
        print(f"[fetch_economy] 科學園區營業額失敗：{exc}")

    # 8. 高雄港貨櫃裝卸量
    try:
        s, u = fetch_port_teu()
        fetched_map["port_teu"] = (s, u)
        lat_pt = sorted(s["高雄市"].keys())[-1] if s.get("高雄市") else None
        print(f"[fetch_economy] 高雄港貨櫃裝卸量成功：latest={lat_pt}")
    except Exception as exc:
        errors["port_teu"] = str(exc)
        print(f"[fetch_economy] 高雄港貨櫃裝卸量失敗：{exc}")

    # 9. 小港機場旅客人次
    try:
        s, u = fetch_airport_passengers()
        fetched_map["airport_passengers"] = (s, u)
        lat_ap = sorted(s["高雄市"].keys())[-1] if s.get("高雄市") else None
        print(f"[fetch_economy] 小港機場旅客人次成功：latest={lat_ap}")
    except Exception as exc:
        errors["airport_passengers"] = str(exc)
        print(f"[fetch_economy] 小港機場旅客人次失敗：{exc}")

    # 10. 一般旅館客房住用數
    try:
        s, u = fetch_hotel_guests()
        fetched_map["hotel_guests"] = (s, u)
        print(f"[fetch_economy] 一般旅館客房住用數成功：latest={latest_complete_six_city_ym(s)}")
    except Exception as exc:
        errors["hotel_guests"] = str(exc)
        print(f"[fetch_economy] 一般旅館客房住用數失敗：{exc}")

    # 11. 主要觀光據點遊客人次
    try:
        s, u = fetch_scenic_visitors()
        fetched_map["scenic_visitors"] = (s, u)
        print(f"[fetch_economy] 主要觀光據點遊客人次成功：latest={latest_complete_six_city_ym(s)}")
    except Exception as exc:
        errors["scenic_visitors"] = str(exc)
        print(f"[fetch_economy] 主要觀光據點遊客人次失敗：{exc}")

    # 12. 漁業生產值
    try:
        s, u = fetch_moa_fishery_stat("CF0120", "889", scale=1e-5, decimals=1)
        fetched_map["fishery_value"] = (s, u)
        print(f"[fetch_economy] 漁業生產值成功：latest={latest_complete_six_city_ym(s)}")
    except Exception as exc:
        errors["fishery_value"] = str(exc)
        print(f"[fetch_economy] 漁業生產值失敗：{exc}")

    # 13. 漁業生產量
    try:
        s, u = fetch_moa_fishery_stat("CF0110", "888", scale=1.0, decimals=0)
        fetched_map["fishery_volume"] = (s, u)
        print(f"[fetch_economy] 漁業生產量成功：latest={latest_complete_six_city_ym(s)}")
    except Exception as exc:
        errors["fishery_volume"] = str(exc)
        print(f"[fetch_economy] 漁業生產量失敗：{exc}")

    # 14. 農耕土地面積
    try:
        s, u = fetch_farmland_area()
        fetched_map["farmland_area"] = (s, u)
        print(f"[fetch_economy] 農耕土地面積成功：latest={latest_complete_six_city_ym(s)}")
    except Exception as exc:
        errors["farmland_area"] = str(exc)
        print(f"[fetch_economy] 農耕土地面積失敗：{exc}")

    ok_count = 0
    for spec in ECONOMY_SPECS:
        ind_id = spec["id"]
        prev = indicators.get(ind_id, {})
        src_url = spec["source_url"]
        single_entity = ind_id in ("science_park_revenue", "port_teu", "airport_passengers")

        if ind_id in fetched_map:
            series, real_url = fetched_map[ind_id]
            src_url = real_url or src_url
            if single_entity:
                kh_keys = sorted((series.get("高雄市") or {}).keys())
                latest = kh_keys[-1] if kh_keys else None
            else:
                latest = latest_complete_six_city_ym(series)
            ind_status = "ok" if latest else "pending"
            if ind_status == "ok":
                ok_count += 1
        elif ind_id in errors:
            series = prev.get("series") or ({c: {} for c in CITIES} if not single_entity else {"高雄市": {}})
            latest = prev.get("latest")
            ind_status = "failed"
        else:
            series = prev.get("series") or ({c: {} for c in CITIES} if not single_entity else {"高雄市": {}})
            latest = prev.get("latest")
            ind_status = "ok" if latest else "pending"
            if ind_status == "ok":
                ok_count += 1

        indicators[ind_id] = {
            "id": ind_id,
            "layer": spec["layer"],
            "name": spec["name"],
            "unit": spec["unit"],
            "direction": spec["direction"],
            "primary_card": spec["primary_card"],
            "s_corridor": spec.get("s_corridor", False),
            "single_entity": single_entity,
            "secondary_note": spec.get("secondary_note"),
            "latest": latest,
            "series": series,
            "extra": extra_map.get(ind_id, prev.get("extra")),
            "meta": make_meta(
                source_name=spec["source_name"],
                source_url=src_url,
                frequency=spec["frequency"],
                period_latest=latest,
                note=spec["note"],
                status=ind_status,
                fetched_at=fetched_at,
                update_mode=spec["update_mode"],
                error=errors.get(ind_id),
            ),
        }

    overall_status = "ok" if ok_count == len(ECONOMY_SPECS) else ("partial" if ok_count > 0 else "pending")
    data = {
        "indicators": indicators,
        "meta": make_meta(
            source_name="主計總處／勞動部／財政部／經濟部／國科會／港務公司／民航局／觀光署",
            source_url="https://data.gov.tw/",
            frequency="每月／每年（依指標）",
            period_latest=indicators.get("business_sales", {}).get("latest"),
            note=f"全部 {ok_count}/{len(ECONOMY_SPECS)} 項經濟指標皆已自動取得官方數據。",
            status=overall_status,
            fetched_at=fetched_at,
            update_mode="自動／半自動",
        ),
    }

    print(f"[fetch_economy] 完成（有官方實數={ok_count}/{len(ECONOMY_SPECS)}）")
    write_staging("economy", {
        "domain": "economy",
        "status": overall_status,
        "fetched_at": fetched_at,
        "data": data,
    })


if __name__ == "__main__":
    main()
