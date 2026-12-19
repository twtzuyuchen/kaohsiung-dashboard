# 高雄市施政數據儀表板

以高雄市為核心、與其他五都（新北市、臺北市、桃園市、臺中市、臺南市）進行公開數據比較的純靜態儀表板。  
涵蓋 **總覽、交通與軌道建設、治安、職安、社會住宅、經濟、人口與環境、高雄比較、資料來源** 共 9 個分頁；所有數據與畫面完全分離，透過 **GitHub Actions 每月自動抓取官方公開資料** 並自動部署至 **GitHub Pages**。

> **資料原則**：所有數字一律取自官方公開資料，禁止編造或以估計值替代；尚未公布之月份一律存為 `null` 並顯示「尚未公布」或「尚未取得」。詳細來源盤點請見 [`docs/data-sources.md`](docs/data-sources.md)。

---

## 一、專案架構

```text
/
├─ index.html                     # 頁面骨架（不含任何寫死數字）
├─ assets/
│  ├─ styles.css                  # 白底/深色模式、標準/大/特大字級、RWD、列印樣式
│  └─ app.js                      # 讀取 data/*.json 並以原生 SVG 繪製所有圖表
├─ data/
│  ├─ auto.json                   # 程式自動抓取的數據（請勿手動修改）
│  ├─ manual.json                 # 人工維護的數據（捷運進度、紫線、槍擊案件等）
│  └─ meta.json                   # 各來源最後抓取時間、狀態與資料截止期
├─ scripts/
│  ├─ common.py                   # 共用 HTTP 重試、民國年月、未公布 0→null 清洗
│  ├─ fetch_traffic.py            # 交通（30 日內死亡、A1 死亡）
│  ├─ fetch_crime.py              # 治安（7 項刑案與酒駕死亡）
│  ├─ fetch_labor.py              # 職安（每季重大職災死亡）
│  ├─ fetch_housing.py            # 社宅（內政部不動產資訊平台每月快照）
│  ├─ fetch_economy.py            # 經濟（四層 12 項官方指標）
│  ├─ fetch_population_env.py     # 人口與環境（內政部戶政司、環境部）
│  ├─ validate.py                 # 異常檢查（0→null、3 倍暴增 / 70% 驟降防呆）
│  └─ build.py                    # 合併輸出 auto.json、meta.json（失敗保留舊值）
├─ docs/
│  └─ data-sources.md             # 全指標官方來源與自動化程度盤點報告
├─ legacy/index.html              # 舊版參考檔（不部署至 GitHub Pages）
├─ .github/workflows/
│  └─ monthly-update.yml          # 每月 5 日、20 日自動更新與 GitHub Pages 部署
└─ requirements.txt               # Python 3.11 套件清單
```

---

## 二、GitHub Pages 部署與自動更新設定

### 步驟 1：推送專案到 GitHub
在本機專案目錄執行：
```bash
git init
git add .
git commit -m "feat: 高雄市施政數據儀表板改版與自動更新管線"
git branch -M main
git remote add origin https://github.com/<你的帳號>/<你的儲存庫名稱>.git
git push -u origin main
```

### 步驟 2：啟用 GitHub Pages
1. 打開 GitHub 儲存庫頁面，點選上方 **Settings** → 左側 **Pages**。
2. 在 **Build and deployment → Source** 選擇 **GitHub Actions**。

### 步驟 3：確認 Actions 寫入權限
1. 前往 **Settings → Actions → General**。
2. 在 **Workflow permissions** 選擇 **Read and write permissions**，按下 **Save**。
   （這讓每月排程能自動 commit `data/auto.json`、`data/meta.json`，並在偵測到數據異常時自動開立 GitHub Issue。）

### 步驟 4：（選用）設定環境部空氣品質 API Key
1. 至 [環境部環境資料開放平臺](https://data.moenv.gov.tw/) 免費註冊並取得 `api_key`。
2. 在 GitHub 儲存庫點選 **Settings → Secrets and variables → Actions → New repository secret**。
3. Name 填入 `MOENV_API_KEY`，Value 貼上你的金鑰後儲存。

### 步驟 5：手動觸發一次更新與部署
1. 點選上方 **Actions** → 左側 **Monthly Official Data Update & Deploy**。
2. 點右側 **Run workflow** → 選擇 `main` → 按下綠色 **Run workflow** 按鈕。
3. 等待兩個工作（`update-data` 與 `deploy-pages`）皆轉為綠勾，即可透過 Pages 網址瀏覽最新儀表板！
4. 後續系統會於**每月 5 日與 20 日台北時間凌晨 3:00** 自動執行（UTC `0 19 4,19 * *`）。

### 如何測試「異常偵測自動失敗並開立 Issue」？
若要驗證異常防護機制：
1. 暫時於 `scripts/fetch_traffic.py`（或暫存資料）注入一筆不合理暴增數字（例如單月死亡 `999` 人）。
2. 手動觸發一次 workflow，`validate.py` 會回傳 exit code `1`，拒絕寫入該領域並保留 `data/auto.json` 舊值，同時自動建立標題為 `[資料異常] 每月自動更新驗證未通過` 的 GitHub Issue 並觸發 email 通知。
3. 驗證完成後還原測試改動即可。

---

## 三、人工更新教學（不會寫程式也能直接在 GitHub 網頁改）

凡是官方沒有固定開放 API 的項目（**捷運工程進度、紫線審議時間軸、槍擊案件**），全部集中在 **`data/manual.json`** 一個檔案中。

### 如何在 GitHub 網頁上直接修改？
1. 在 GitHub 儲存庫頁面點進資料夾 **`data`** → 點開 **`manual.json`**。
2. 點右上角的 **鉛筆圖示（Edit this file）**。
3. 依照下方範例修改對應的數字與日期（**注意：雙引號 `"` 與行尾逗號 `,` 不要刪掉**）。
4. 改完後點右上角綠色 **Commit changes...**，輸入簡短說明（例如 `更新 115 年 12 月捷運工程進度`）並確認送出。
5. 回到 **Actions** 手動按一次 **Run workflow**（或等下次排程），網站就會自動更新！

---

### 範例 A：更新捷運施工進度（黃線／小港林園線／岡山路竹延伸線）

在 `data/manual.json` 中找到 `"rail"` → `"lines"`，對應路線修改以下欄位：

```json
{
  "id": "yellow",
  "name": "黃線（都會線）",
  "stage_index": 4,
  "stage_label": "施工",
  "planned_pct": 14.80,
  "actual_pct": 16.57,
  "diff_pct": 1.77,
  "open_display": "預計 2032 年局部、2034 年全線（原 2028 年，因缺工缺料及物價調整修正）",
  "updated": "115-12-31",
  "source_name": "高雄市政府捷運工程局 115 年 12 月工程月報",
  "source_url": "https://mtbu.kcg.gov.tw/",
  "待核對": false
}
```

欄位對照說明：
- `stage_index`：路線所在階段（`0` 路網規劃、`1` 可行性研究、`2` 綜合規劃、`3` 設計發包、`4` 施工、`5` 通車）。
- `planned_pct`：預定進度百分比（例如 `14.80`）。
- `actual_pct`：實際進度百分比（例如 `16.57`）。
- `diff_pct`：超前填正數（如 `1.77`），落後填負數（如 `-0.50`）。
- `待核對`：核對過捷運局官網最新月報後，請將 `true` 改成 `false`，網頁上的黃色「待核對」標籤就會自動消失。

---

### 範例 B：新增紫線推動時間軸里程碑

在 `data/manual.json` 中找到 `"purple_timeline"`，在陣列中新增或更新項目：

```json
{
  "date": "116-03",
  "title": "交通部審查通過可行性研究",
  "detail": "交通部委員會審查通過紫線第一期可行性研究，後續報請行政院核定。",
  "status": "current"
}
```
- `status` 可填 `"done"`（已完成）、`"current"`（目前進行中／卡關節點）、`"upcoming"`（尚未到達）。記得把上一筆原本的 `"current"` 改成 `"done"`。

---

### 範例 C：更新槍擊案件（每半年隨市議會定期大會更新）

在 `data/manual.json` 中找到 `"gun"`：

```json
"gun": {
  "updated": "116-03-31",
  "period_latest": "115-12",
  "latest": "115-12",
  "six": {
    "新北市": 6,
    "臺北市": 5,
    "桃園市": 2,
    "臺中市": 4,
    "臺南市": 2,
    "高雄市": 1
  },
  "full": {
    "114": 3,
    "115": 1
  },
  "待核對": false
}
```
- `latest` 與 `period_latest` 統一使用民國年月格式（例如 `"115-12"`）。

---

## 四、本機開發與測試

```bash
# 安裝 Python 套件
pip install -r requirements.txt

# 執行資料抓取、驗證與合併
python3 scripts/fetch_traffic.py
python3 scripts/fetch_crime.py
python3 scripts/fetch_labor.py
python3 scripts/fetch_housing.py
python3 scripts/fetch_economy.py
python3 scripts/fetch_population_env.py
python3 scripts/validate.py
python3 scripts/build.py

# 啟動本機預覽伺服器
python3 -m http.server 8765
# 開啟瀏覽器前往 http://127.0.0.1:8765/
```
