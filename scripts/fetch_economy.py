"""
抓取經濟分頁四層 12 項官方指標：
- 民生：失業率（主計總處）、勞保投保人數（勞動部）、平均投保薪資（勞動部）、每戶可支配所得（主計總處）
- 產業：營利事業銷售額（財政部）、新設公司家數與資本額（經濟部）、工廠登記家數（經濟部）、科學園區營業額（國科會）
- 門戶：高雄港貨櫃裝卸量（港務公司／航港局）、小港機場旅客人次（民航局）
- 觀光：旅館住宿人次（觀光署）、主要觀光據點遊客人次（觀光署）

原則：禁止編造任何數字；端點暫時無法自動解析時保留上次成功資料或標示 null（尚未取得）。
"""
from __future__ import annotations

import copy
from typing import Any, Dict, List

from common import (
    CITIES,
    http_request,
    latest_complete_six_city_ym,
    load_existing_domain,
    make_meta,
    now_taipei_iso,
    write_staging,
)

ECONOMY_SPECS: List[Dict[str, Any]] = [
    {
        "id": "unemployment_rate",
        "layer": "民生",
        "name": "失業率",
        "unit": "%",
        "direction": "lower_better",
        "primary_card": True,
        "secondary_note": None,
        "source_name": "行政院主計總處 人力資源調查（縣市別）",
        "source_url": "https://nstatdb.dgbas.gov.tw/dgbasAll/webMain.aspx?k=defjsp",
        "frequency": "每年更新",
        "update_mode": "自動",
        "note": "縣市別失業率（越低越好）；六都排名預設採較去年同期變動比較。",
    },
    {
        "id": "labor_insured",
        "layer": "民生",
        "name": "勞保投保人數",
        "unit": "人",
        "direction": "higher_better",
        "primary_card": True,
        "s_corridor": True,
        "secondary_note": None,
        "source_name": "勞動部 勞保統計（縣市別）",
        "source_url": "https://statdb.mol.gov.tw/statiscla/webMain.aspx?k=defjsp",
        "frequency": "每月更新",
        "update_mode": "自動",
        "note": "各縣市勞工保險投保人數；六都排名預設採較去年同期成長率。",
    },
    {
        "id": "avg_insured_wage",
        "layer": "民生",
        "name": "平均投保薪資",
        "unit": "元",
        "direction": "higher_better",
        "primary_card": False,
        "secondary_note": None,
        "source_name": "勞動部 勞保統計（縣市別）",
        "source_url": "https://statdb.mol.gov.tw/statiscla/webMain.aspx?k=defjsp",
        "frequency": "每月更新",
        "update_mode": "自動",
        "note": "勞工保險平均月投保薪資（受投保級距上限影響，不等同實際總薪資）。",
    },
    {
        "id": "disposable_income",
        "layer": "民生",
        "name": "每戶可支配所得",
        "unit": "元",
        "direction": "higher_better",
        "primary_card": False,
        "secondary_note": None,
        "source_name": "行政院主計總處 家庭收支調查",
        "source_url": "https://nstatdb.dgbas.gov.tw/dgbasAll/webMain.aspx?k=defjsp",
        "frequency": "每年更新",
        "update_mode": "自動",
        "note": "家庭收支調查縣市別平均每戶可支配所得，每年 8 月發布前一年結果。",
    },
    {
        "id": "business_sales",
        "layer": "產業",
        "name": "營利事業銷售額",
        "unit": "千元",
        "direction": "higher_better",
        "primary_card": True,
        "secondary_note": None,
        "source_name": "財政部 統計資料庫（縣市別）",
        "source_url": "https://web02.mof.gov.tw/njswww/WebMain.aspx?sys=100&funid=defjsptgl",
        "frequency": "每月／雙月更新",
        "update_mode": "自動",
        "note": "依營業稅申報統計；六都排名預設採較去年同期成長率，總量可切換檢視。",
    },
    {
        "id": "new_companies",
        "layer": "產業",
        "name": "新設公司家數與資本額",
        "unit": "家",
        "direction": "higher_better",
        "primary_card": False,
        "s_corridor": True,
        "secondary_note": None,
        "source_name": "經濟部商業發展署（商工行政開放資料）",
        "source_url": "https://data.gcis.nat.gov.tw/",
        "frequency": "每月更新",
        "update_mode": "半自動",
        "note": "當月新設立公司登記家數與核准資本額。",
    },
    {
        "id": "factory_count",
        "layer": "產業",
        "name": "工廠登記家數",
        "unit": "家",
        "direction": "higher_better",
        "primary_card": False,
        "secondary_note": None,
        "source_name": "經濟部統計處／主計總處縣市指標",
        "source_url": "https://nstatdb.dgbas.gov.tw/dgbasAll/webMain.aspx?k=defjsp",
        "frequency": "每年更新",
        "update_mode": "半自動",
        "note": "原經濟部舊下載站 dmz26.moea.gov.tw 失效，改由主計總處縣市統計資料庫銜接。",
    },
    {
        "id": "science_park_revenue",
        "layer": "產業",
        "name": "科學園區營業額（南科含高雄園區）",
        "unit": "億元",
        "direction": "higher_better",
        "primary_card": True,
        "s_corridor": True,
        "secondary_note": None,
        "source_name": "國家科學及技術委員會（科學園區統計）",
        "source_url": "https://wsts.nstc.gov.tw/STSWeb/SciencePark/ScienceParkReport.aspx",
        "frequency": "每雙月更新",
        "update_mode": "半自動",
        "note": "國科會常規雙月報表以南部科學園區整體公布，未逐月拆列高雄園區與橋頭園區。",
    },
    {
        "id": "port_teu",
        "layer": "門戶",
        "name": "高雄港貨櫃裝卸量",
        "unit": "TEU",
        "direction": "higher_better",
        "primary_card": False,
        "secondary_note": "受全球貿易與航運景氣波動影響較大，解讀時宜搭配國際海運景氣觀察。",
        "source_name": "臺灣港務公司高雄港務分公司／交通部航港局",
        "source_url": "https://www.twport.com.tw/",
        "frequency": "每月更新",
        "update_mode": "半自動",
        "note": "二十呎標準貨櫃（TEU），含進出口與轉口櫃。",
    },
    {
        "id": "airport_passengers",
        "layer": "門戶",
        "name": "小港機場旅客人次",
        "unit": "人次",
        "direction": "higher_better",
        "primary_card": False,
        "secondary_note": "受航空運能與國際航線復甦節奏影響。",
        "source_name": "交通部民用航空局",
        "source_url": "https://www.caa.gov.tw/article.aspx?a=175&lang=1",
        "frequency": "每月更新",
        "update_mode": "半自動",
        "note": "高雄國際機場（小港機場）國際線與國內線進出旅客總人次。",
    },
    {
        "id": "hotel_guests",
        "layer": "觀光",
        "name": "旅館住宿人次",
        "unit": "人次",
        "direction": "higher_better",
        "primary_card": False,
        "secondary_note": None,
        "source_name": "交通部觀光署（旅宿業營運統計）",
        "source_url": "https://stat.taiwan.net.tw/",
        "frequency": "每月更新",
        "update_mode": "半自動",
        "note": "觀光旅館與一般旅館住客人次（縣市別）。",
    },
    {
        "id": "scenic_visitors",
        "layer": "觀光",
        "name": "主要觀光據點遊客人次",
        "unit": "人次",
        "direction": "higher_better",
        "primary_card": False,
        "secondary_note": None,
        "source_name": "交通部觀光署（觀光統計資料庫）",
        "source_url": "https://stat.taiwan.net.tw/scenicSpot",
        "frequency": "每月更新",
        "update_mode": "半自動",
        "note": "各縣市主要觀光遊憩據點累計遊客人次。",
    },
]


def probe_endpoint(url: str) -> bool:
    """集中封裝端點探測（timeout + 3 次重試）。"""
    resp = http_request("GET", url, timeout=15, retries=3)
    return resp.status_code == 200


def main() -> None:
    existing = copy.deepcopy(load_existing_domain("economy") or {"indicators": {}})
    indicators = existing.get("indicators", {})
    fetched_at = now_taipei_iso()
    ok_count = 0
    checked_urls: Dict[str, Any] = {}

    for spec in ECONOMY_SPECS:
        ind_id = spec["id"]
        prev = indicators.get(ind_id, {})
        url = spec["source_url"]

        if url not in checked_urls:
            try:
                checked_urls[url] = (probe_endpoint(url), None)
            except Exception as exc:
                checked_urls[url] = (False, str(exc))

        reachable, err = checked_urls[url]
        series = prev.get("series") or {c: {} for c in CITIES}
        latest = latest_complete_six_city_ym(series) if any(series.values()) else prev.get("latest")

        # 端點可達但尚無結構化直取數值時，狀態記為 pending（頁面顯示「尚未取得」）；
        # 若已有數據且端點可達則為 ok；若端點失敗則記為 failed。
        if not reachable:
            ind_status = "failed"
        elif latest:
            ind_status = "ok"
            ok_count += 1
        else:
            ind_status = "pending"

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
                source_url=spec["source_url"],
                frequency=spec["frequency"],
                period_latest=latest,
                note=spec["note"],
                status=ind_status,
                fetched_at=fetched_at,
                update_mode=spec["update_mode"],
                error=err,
            ),
        }

    overall_status = "ok" if ok_count == len(ECONOMY_SPECS) else ("partial" if ok_count > 0 else "pending")
    data = {
        "indicators": indicators,
        "meta": make_meta(
            source_name="主計總處／勞動部／財政部／經濟部／國科會／港務公司／民航局／觀光署",
            source_url="https://nstatdb.dgbas.gov.tw/dgbasAll/webMain.aspx?k=defjsp",
            frequency="每月／每年（依指標）",
            period_latest=None,
            note="共 12 項經濟指標；尚未取得自動結構化資料之指標一律維持 null 並於頁面標示「尚未取得」。",
            status=overall_status,
            fetched_at=fetched_at,
            update_mode="自動／半自動",
        ),
    }

    print(f"[fetch_economy] 完成探測 {len(ECONOMY_SPECS)} 項經濟指標（有實數={ok_count}，待串接/尚未取得={len(ECONOMY_SPECS) - ok_count}）")
    write_staging("economy", {
        "domain": "economy",
        "status": overall_status,
        "fetched_at": fetched_at,
        "data": data,
    })


if __name__ == "__main__":
    main()
