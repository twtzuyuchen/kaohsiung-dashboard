"""
抓取經濟分頁四層 12 項官方指標。
第一批已實作全自動官方直取（六都齊全）：
1. 失業率（行政院主計總處 人力資源調查 table32.ods）
2. 每戶可支配所得（行政院主計總處 家庭收支調查 data.gov.tw #9415 CSV）
3. 勞保投保人數（勞動部勞保局 data.gov.tw #100999 歷年 CSV 彙總）
4. 平均投保薪資（勞動部勞保局 data.gov.tw #100999 歷年 CSV 加權平均）
5. 營利事業銷售額（財政部 財政統計月報表 3-12 累計 23120_{yyyMM}.ods）

其餘第二批指標維持 null（尚未取得），絕不編造任何數字。
"""
from __future__ import annotations

import copy
import csv
import io
import re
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


def _to_float(val: str) -> Optional[float]:
    s = re.sub(r"[,\s%]", "", str(val or ""))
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
        if ad_year < 2020:  # 109 年起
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
        if m and int(m.group(1)) >= 111 and d.get("resourceDownloadUrl"):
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


def fetch_unemployment_rate() -> Tuple[Dict[str, Dict[str, Optional[float]]], str]:
    """主計總處人力資源調查（表 32 縣市別失業率，每半年公布於 2 月及 8 月統計月報）。"""
    list_url = "https://www.stat.gov.tw/News.aspx?n=4003"
    resp = http_request("GET", list_url, timeout=20, retries=3)
    soup = BeautifulSoup(resp.text, "html.parser")

    # 2 月發布前一年全年、8 月發布當年上半年（最多取近 6 筆含 table32.ods 之期別）
    candidates: List[Tuple[str, str]] = []
    for a in soup.find_all("a", href=True):
        href = a["href"]
        txt = a.get_text(" ", strip=True)
        if "News_Content.aspx?n=4003" in href and re.search(r"11\d年(2|8)月", txt):
            candidates.append((txt, urljoin(list_url, href)))

    series: Dict[str, Dict[str, Optional[float]]] = {c: {} for c in CITIES}
    for txt, page_url in candidates[:6]:
        try:
            pr = http_request("GET", page_url, timeout=20, retries=2)
            m_ods = re.search(r"https://ws\.dgbas\.gov\.tw/[^\s\"'<>]+table32\.ods", pr.text)
            if not m_ods:
                continue
            ods_resp = http_request("GET", m_ods.group(0), timeout=20, retries=2)
            rows = parse_ods_rows(ods_resp.content)
            # 判斷期間：例如「民國114年上半年」→ 114-06，「民國114年」→ 114-12
            header_txt = " ".join(" ".join(r[:4]) for r in rows[:6])
            m_p = re.search(r"民國\s*(\d{3})\s*年(上半年)?", header_txt)
            if not m_p:
                continue
            ym = fmt_roc_ym(int(m_p.group(1)), 6 if m_p.group(2) else 12)
            for row in rows:
                if not row:
                    continue
                city = normalize_city(row[0])
                if city not in CITIES:
                    continue
                # 最後一個有效數字即為失業率 (%)
                nums = [_to_float(c) for c in row[1:]]
                nums = [n for n in nums if n is not None]
                if nums and 0.5 <= nums[-1] <= 15.0:
                    series[city][ym] = round(nums[-1], 2)
        except Exception:
            continue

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
    # 抓取近 5 年同截止月（例如 111-10, 112-10, 113-10, 114-10, 115-10）以支援同期比較與 YoY 成長率
    target_pairs = [(yr, lm) for yr in range(max(110, ly - 4), ly + 1)]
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
        "source_name": "經濟部商業發展署（商工行政開放資料）",
        "source_url": "https://data.gcis.nat.gov.tw/",
        "frequency": "每月更新", "update_mode": "半自動",
        "note": "第二批待串接；目前維持 null（尚未取得）。",
    },
    {
        "id": "factory_count", "layer": "產業", "name": "工廠登記家數", "unit": "家",
        "direction": "higher_better", "primary_card": False, "secondary_note": None,
        "source_name": "經濟部統計處／主計總處縣市指標",
        "source_url": "https://nstatdb.dgbas.gov.tw/dgbasAll/webMain.aspx?k=defjsp",
        "frequency": "每年更新", "update_mode": "半自動",
        "note": "第二批待串接；目前維持 null（尚未取得）。",
    },
    {
        "id": "science_park_revenue", "layer": "產業", "name": "科學園區營業額（南科含高雄園區）", "unit": "億元",
        "direction": "higher_better", "primary_card": True, "s_corridor": True, "secondary_note": None,
        "source_name": "國家科學及技術委員會（科學園區統計）",
        "source_url": "https://wsts.nstc.gov.tw/STSWeb/SciencePark/ScienceParkReport.aspx",
        "frequency": "每雙月更新", "update_mode": "半自動",
        "note": "國科會常規雙月報表以南科整體公布，未拆列高雄與橋頭園區；第二批待串接。",
    },
    {
        "id": "port_teu", "layer": "門戶", "name": "高雄港貨櫃裝卸量", "unit": "TEU",
        "direction": "higher_better", "primary_card": False,
        "secondary_note": "受全球貿易與航運景氣波動影響較大，解讀時宜搭配國際海運景氣觀察。",
        "source_name": "臺灣港務公司高雄港務分公司／交通部航港局",
        "source_url": "https://www.twport.com.tw/",
        "frequency": "每月更新", "update_mode": "半自動",
        "note": "第二批待串接；目前維持 null（尚未取得）。",
    },
    {
        "id": "airport_passengers", "layer": "門戶", "name": "小港機場旅客人次", "unit": "人次",
        "direction": "higher_better", "primary_card": False,
        "secondary_note": "受航空運能與國際航線復甦節奏影響。",
        "source_name": "交通部民用航空局",
        "source_url": "https://www.caa.gov.tw/article.aspx?a=175&lang=1",
        "frequency": "每月更新", "update_mode": "半自動",
        "note": "第二批待串接；目前維持 null（尚未取得）。",
    },
    {
        "id": "hotel_guests", "layer": "觀光", "name": "旅館住宿人次", "unit": "人次",
        "direction": "higher_better", "primary_card": False, "secondary_note": None,
        "source_name": "交通部觀光署（旅宿業營運統計）",
        "source_url": "https://stat.taiwan.net.tw/",
        "frequency": "每月更新", "update_mode": "半自動",
        "note": "第二批待串接；目前維持 null（尚未取得）。",
    },
    {
        "id": "scenic_visitors", "layer": "觀光", "name": "主要觀光據點遊客人次", "unit": "人次",
        "direction": "higher_better", "primary_card": False, "secondary_note": None,
        "source_name": "交通部觀光署（觀光統計資料庫）",
        "source_url": "https://stat.taiwan.net.tw/scenicSpot",
        "frequency": "每月更新", "update_mode": "半自動",
        "note": "第二批待串接；目前維持 null（尚未取得）。",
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
        s, u = fetch_unemployment_rate()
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

    ok_count = 0
    for spec in ECONOMY_SPECS:
        ind_id = spec["id"]
        prev = indicators.get(ind_id, {})
        src_url = spec["source_url"]

        if ind_id in fetched_map:
            series, real_url = fetched_map[ind_id]
            src_url = real_url or src_url
            latest = latest_complete_six_city_ym(series)
            ind_status = "ok" if latest else "pending"
            if ind_status == "ok":
                ok_count += 1
        elif ind_id in errors:
            series = prev.get("series") or {c: {} for c in CITIES}
            latest = latest_complete_six_city_ym(series) if any(series.values()) else prev.get("latest")
            ind_status = "failed"
        else:
            series = prev.get("series") or {c: {} for c in CITIES}
            latest = latest_complete_six_city_ym(series) if any(series.values()) else prev.get("latest")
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
            "secondary_note": spec.get("secondary_note"),
            "latest": latest,
            "series": series,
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
            note=f"第一批 5 項核心經濟指標已自動取得官方數據（共 {ok_count}/{len(ECONOMY_SPECS)} 項有實數）；其餘維持 null 不估計。",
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
