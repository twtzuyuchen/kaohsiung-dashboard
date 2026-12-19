from __future__ import annotations

import io
import json
import re
import time
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
STAGING_DIR = DATA_DIR / ".staging"
AUTO_PATH = DATA_DIR / "auto.json"
MANUAL_PATH = DATA_DIR / "manual.json"
META_PATH = DATA_DIR / "meta.json"
LEGACY_HTML = ROOT / "legacy" / "index.html"

CITIES: List[str] = ["新北市", "臺北市", "桃園市", "臺中市", "臺南市", "高雄市"]
ALL_REGIONS: List[str] = ["全國"] + CITIES
KH = "高雄市"

TZ_TAIPEI = timezone(timedelta(hours=8))

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "zh-TW,zh;q=0.9,en;q=0.8",
}

CITY_ALIAS = {
    "台北市": "臺北市",
    "臺北市": "臺北市",
    "新北市": "新北市",
    "桃園市": "桃園市",
    "桃園縣": "桃園市",
    "台中市": "臺中市",
    "臺中市": "臺中市",
    "台南市": "臺南市",
    "臺南市": "臺南市",
    "高雄市": "高雄市",
    "全國": "全國",
    "總計": "全國",
    "合計": "全國",
    "臺灣地區": "全國",
    "台灣地區": "全國",
}


def normalize_city(name: str) -> Optional[str]:
    if not name:
        return None
    s = re.sub(r"\s+", "", str(name)).replace("台", "臺")
    if s in CITY_ALIAS:
        return CITY_ALIAS[s]
    for k, v in CITY_ALIAS.items():
        if k in s:
            return v
    return None


def now_taipei_iso() -> str:
    return datetime.now(TZ_TAIPEI).isoformat(timespec="seconds")


def today_roc_str() -> str:
    now = datetime.now(TZ_TAIPEI)
    return f"{now.year - 1911}年{now.month}月{now.day}日"


def parse_roc_ym(ym: str) -> Optional[Tuple[int, int]]:
    m = re.match(r"^(\d{2,3})-(\d{1,2})$", str(ym or "").strip())
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def fmt_roc_ym(roc_year: int, month: int) -> str:
    return f"{int(roc_year):03d}-{int(month):02d}"


def ad_to_roc_ym(ad_year: int, month: int) -> str:
    return fmt_roc_ym(int(ad_year) - 1911, int(month))


def sort_roc_yms(keys: List[str]) -> List[str]:
    def key_fn(k: str) -> Tuple[int, int]:
        p = parse_roc_ym(k)
        return p if p else (0, 0)
    return sorted(set(keys), key=key_fn)


def http_request(
    method: str,
    url: str,
    *,
    params: Optional[Dict[str, Any]] = None,
    data: Optional[Any] = None,
    json_body: Optional[Any] = None,
    headers: Optional[Dict[str, str]] = None,
    timeout: int = 20,
    retries: int = 3,
    verify: bool = False,
) -> requests.Response:
    hdrs = dict(DEFAULT_HEADERS)
    if headers:
        hdrs.update(headers)
    last_err: Optional[Exception] = None
    for attempt in range(1, retries + 1):
        try:
            resp = requests.request(
                method,
                url,
                params=params,
                data=data,
                json=json_body,
                headers=hdrs,
                timeout=timeout,
                verify=verify,
            )
            resp.raise_for_status()
            return resp
        except Exception as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(1.5 * attempt)
    raise RuntimeError(f"HTTP {method} {url} failed after {retries} retries: {last_err}")


def load_json(path: Path, default: Any = None) -> Any:
    if not path.exists():
        return default
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")


def sanitize_unpublished_zeros(
    series_by_city: Dict[str, Dict[str, Optional[float]]],
) -> Tuple[Dict[str, Dict[str, Optional[float]]], List[str]]:
    """
    規則 3.1：某月全國與六都同時為 0、而前 6 個月平均 > 3 → 視為未公布，存 null。
    回傳 (清洗後的 series, 被轉為 null 的月份清單)。
    """
    all_months: List[str] = []
    for cmap in series_by_city.values():
        if isinstance(cmap, dict):
            all_months.extend(cmap.keys())
    months = sort_roc_yms(all_months)
    cleaned: Dict[str, Dict[str, Optional[float]]] = {
        c: dict(v) for c, v in series_by_city.items() if isinstance(v, dict)
    }
    converted: List[str] = []

    present_regions = [r for r in ALL_REGIONS if r in cleaned]
    if not present_regions:
        return cleaned, converted

    for idx, ym in enumerate(months):
        vals = [cleaned[r].get(ym) for r in present_regions]
        numeric_vals = [v for v in vals if isinstance(v, (int, float))]
        if len(numeric_vals) == len(present_regions) and all(v == 0 for v in numeric_vals):
            # 計算前 6 個月（非 null）平均：優先看全國，若無全國則看六都加總
            prev_totals: List[float] = []
            for prev_ym in months[max(0, idx - 6):idx]:
                if "全國" in cleaned and isinstance(cleaned["全國"].get(prev_ym), (int, float)):
                    prev_totals.append(float(cleaned["全國"][prev_ym]))
                else:
                    city_vals = [
                        float(cleaned[c][prev_ym])
                        for c in CITIES
                        if c in cleaned and isinstance(cleaned[c].get(prev_ym), (int, float))
                    ]
                    if city_vals:
                        prev_totals.append(sum(city_vals))
            if prev_totals and (sum(prev_totals) / len(prev_totals)) > 3.0:
                for r in present_regions:
                    cleaned[r][ym] = None
                converted.append(ym)

    return cleaned, converted


def latest_complete_six_city_ym(
    series_by_city: Dict[str, Dict[str, Optional[float]]],
) -> Optional[str]:
    """規則 3.2：累計只算到『六都都有資料』的最後一個月。"""
    if not series_by_city:
        return None
    all_months: List[str] = []
    for c in CITIES:
        cmap = series_by_city.get(c)
        if not isinstance(cmap, dict):
            return None
        all_months.extend(cmap.keys())
    months = sort_roc_yms(all_months)
    for ym in reversed(months):
        if all(
            isinstance(series_by_city[c].get(ym), (int, float))
            for c in CITIES
        ):
            return ym
    return None


def make_meta(
    *,
    source_name: str,
    source_url: str,
    frequency: str,
    period_latest: Optional[str],
    note: str,
    status: str = "ok",
    fetched_at: Optional[str] = None,
    update_mode: str = "自動",
    error: Optional[str] = None,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "source_name": source_name,
        "source_url": source_url,
        "frequency": frequency,
        "period_latest": period_latest,
        "fetched_at": fetched_at or now_taipei_iso(),
        "note": note,
        "status": status,
        "update_mode": update_mode,
    }
    if error:
        out["error"] = error
    return out


def load_existing_domain(domain: str) -> Optional[Dict[str, Any]]:
    auto = load_json(AUTO_PATH, {})
    if isinstance(auto, dict) and domain in auto:
        return auto[domain]
    return None


def parse_ods_rows(content: bytes, sheet_index: int = 0) -> List[List[str]]:
    """使用 Python 標準函式庫解析 .ods 試算表，回傳二維字串列。"""
    ns_tbl = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        root = ET.fromstring(zf.read("content.xml"))
    sheets = root.findall(f".//{{{ns_tbl}}}table")
    if not sheets or sheet_index >= len(sheets):
        return []
    rows_out: List[List[str]] = []
    for row in sheets[sheet_index].findall(f"{{{ns_tbl}}}table-row"):
        vals: List[str] = []
        for cell in row.findall(f"{{{ns_tbl}}}table-cell"):
            rep = int(cell.attrib.get(f"{{{ns_tbl}}}number-columns-repeated", "1"))
            txt = "".join(cell.itertext()).strip()
            if rep > 40 and not txt:
                continue
            vals.extend([txt] * min(rep, 40))
        if any(vals):
            rows_out.append(vals)
    return rows_out


def write_staging(domain: str, payload: Dict[str, Any]) -> Path:
    STAGING_DIR.mkdir(parents=True, exist_ok=True)
    path = STAGING_DIR / f"{domain}.json"
    save_json(path, payload)
    return path
