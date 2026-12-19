"""
一次性從 legacy/index.html 匯出已驗證之歷史基線至 data/auto.json（不寫死在前端）。
同時依規則 3.1 清洗舊版「酒駕死亡」115-09、115-10 誤存的 0 為 null。
"""
from __future__ import annotations

import json
import re
from common import (
    AUTO_PATH,
    CITIES,
    LEGACY_HTML,
    latest_complete_six_city_ym,
    make_meta,
    sanitize_unpublished_zeros,
    save_json,
)


def main() -> None:
    text = LEGACY_HTML.read_text(encoding="utf-8")
    m = re.search(r"const D = (\{.*?\});\n", text)
    if not m:
        raise RuntimeError("找不到 legacy/index.html 中的 const D 物件")
    legacy = json.loads(m.group(1))

    # 清洗治安各系列中的未公布 0 值
    crime_series = {}
    crime_latest_by = {}
    for metric, s_by_city in legacy["crime"]["series"].items():
        cleaned, conv = sanitize_unpublished_zeros(s_by_city)
        if conv:
            print(f"[seed] 治安/{metric} 偵測未公布 0 → null: {conv}")
        crime_series[metric] = cleaned
        crime_latest_by[metric] = latest_complete_six_city_ym(cleaned)

    traffic_series = {}
    traffic_latest_by = {}
    for metric, s_by_city in legacy["traffic"]["series"].items():
        cleaned, conv = sanitize_unpublished_zeros(s_by_city)
        if conv:
            print(f"[seed] 交通/{metric} 偵測未公布 0 → null: {conv}")
        traffic_series[metric] = cleaned
        traffic_latest_by[metric] = latest_complete_six_city_ym(cleaned)

    auto = {
        "cities": CITIES,
        "traffic": {
            "unit": "人",
            "latest": traffic_latest_by.get("30日內死亡人數"),
            "latestBy": traffic_latest_by,
            "series": traffic_series,
            "meta": {
                "30日內死亡人數": make_meta(
                    source_name="交通部道安總動員",
                    source_url="https://roadsafety.tw/Dashboard/Custom?type=30日死亡人數",
                    frequency="每月更新",
                    period_latest=traffic_latest_by.get("30日內死亡人數"),
                    note="統計口徑為事故後 30 日內死亡人數；112 年後為初估值，與 A1 類（24 小時內）不可混用。",
                    update_mode="半自動",
                ),
                "A1死亡人數（24小時內）": make_meta(
                    source_name="內政部警政署統計查詢網",
                    source_url="https://ba.npa.gov.tw/statis/webMain.aspx?k=defjsp",
                    frequency="每月更新",
                    period_latest=traffic_latest_by.get("A1死亡人數（24小時內）"),
                    note="A1 類為事故當場或 24 小時內死亡人數，數字較 30 日內死亡少，兩者不可混用。",
                    update_mode="自動",
                ),
            },
        },
        "crime": {
            "unit": "件",
            "latest": crime_latest_by.get("暴力犯罪"),
            "latestBy": crime_latest_by,
            "series": crime_series,
            "meta": make_meta(
                source_name="內政部警政署統計查詢網",
                source_url="https://ba.npa.gov.tw/statis/webMain.aspx?k=defjsp",
                frequency="每月更新",
                period_latest=crime_latest_by.get("暴力犯罪"),
                note="113 年 9 月起警方計算方式改變（部分案類改為 1 被害人 1 發生數），前後不宜直接比較；重大刑案＝暴力犯罪＋重大竊盜；酒駕死亡為 30 日內死亡。",
                update_mode="自動",
            ),
        },
        "labor": {
            "latest": legacy["labor"].get("latest"),
            "newest": legacy["labor"].get("newest"),
            "periods": legacy["labor"].get("periods", []),
            "meta": make_meta(
                source_name="勞動部職業安全衛生署「重大職災死亡統計訊息」",
                source_url="https://www.osha.gov.tw/48110/48417/198096/198099/lpsimplelist",
                frequency="每季更新",
                period_latest=legacy["labor"].get("latest"),
                note="當年 1 月起累計值，尚待認定案件未列入。",
                update_mode="半自動",
            ),
        },
        "housing": {
            "latest": legacy["housing"].get("latest"),
            "snapshots": legacy["housing"].get("snapshots", {}),
            "meta": make_meta(
                source_name="內政部不動產資訊平台",
                source_url="https://pip.moi.gov.tw/Publicize/Info/B5010?mode=7",
                frequency="每月更新",
                period_latest=legacy["housing"].get("latest"),
                note="達成數＝既有＋新完工＋興建中（已完工＋興建中），含中央與地方興辦；以月底為截止日。",
                update_mode="自動",
            ),
        },
        "economy": {
            "indicators": {},
            "meta": make_meta(
                source_name="主計總處／勞動部／財政部／經濟部／國科會／航港局／民航局／觀光署",
                source_url="https://nstatdb.dgbas.gov.tw/dgbasAll/webMain.aspx?k=defjsp",
                frequency="每月／每年（依指標）",
                period_latest=None,
                note="經濟四層 12 項官方指標；尚未取得之項目標示為 null，不以估計值替代。",
                status="pending",
                update_mode="自動／半自動",
            ),
        },
        "population_env": {
            "population": {},
            "environment": {},
            "meta": make_meta(
                source_name="內政部戶政司／環境部空氣品質監測網",
                source_url="https://www.ris.gov.tw/app/portal/346",
                frequency="每月更新",
                period_latest=None,
                note="人口含現住人口數、人口增減、遷入遷出與出生數；環境含 PM2.5 年均值與空品良好日數比例。",
                status="pending",
                update_mode="自動／半自動",
            ),
        },
    }

    save_json(AUTO_PATH, auto)
    print(f"[seed] 已輸出歷史基線至 {AUTO_PATH}")
    print(f"[seed] traffic latestBy={traffic_latest_by}")
    print(f"[seed] crime latestBy={crime_latest_by}")


if __name__ == "__main__":
    main()
