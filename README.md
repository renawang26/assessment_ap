# Asset Assessment Management System / 資產評估管理系統

![Python](https://img.shields.io/badge/Python-3.10+-blue.svg)
![Streamlit](https://img.shields.io/badge/Streamlit-1.28+-red.svg)
![License](https://img.shields.io/badge/License-Personal_Use-green.svg)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey.svg)

A Streamlit-based personal asset management system with multi-currency support, stock tracking, and profit/loss analysis.

基於 Streamlit 的個人資產管理系統，支援多幣種資產追蹤、股票管理、盈虧分析等功能。

---

## Features / 功能特色

### Asset Management / 資產管理
| English | 中文 |
|---------|------|
| Asset inventory with add, edit, copy from last record | 資產盤點：支援新增、編輯、複製上次盤點 |
| Asset maintenance (add/close/reactivate) | 資產維護：管理資產項目（新增/結清/重新啟用） |
| Batch delete inventory records | 批量刪除：支援勾選批量刪除盤點記錄 |
| Multi-currency: TWD, USD, GBP, CNY with auto conversion | 多幣種支援：臺幣、美金、英鎊、人民幣自動換算 |

### Stock Management / 股票管理
| English | 中文 |
|---------|------|
| Track stock positions, cost basis, current price, P&L | 持倉記錄：追蹤股票買入成本、現價、盈虧 |
| Dual Y-axis charts for P&L amount and percentage | 盈虧分析：雙Y軸圖表顯示盈虧金額與盈虧率 |
| Stock list maintenance (add/close/reactivate) | 股票維護：管理股票清單（新增/結清/重新啟用） |

### Analytics & Charts / 分析圖表
| English | 中文 |
|---------|------|
| Total assets trend with amount & growth rate | 總資產趨勢：金額與成長率雙Y軸圖表 |
| Distribution by name/type/institution | 依姓名/類型/機構分布：圓餅圖與長條圖 |
| Liquidity analysis (high/medium/low/real estate) | 流動性分析：依流動性分類（高/中/低/不動產） |
| Time series analysis for asset changes | 時間序列分析：追蹤資產變化趨勢 |

### Other Features / 其他功能
| English | 中文 |
|---------|------|
| Global filters by name, type, liquidity, currency, institution | 全域篩選：依姓名、類型、流動性、幣種、機構篩選 |
| Exchange rate management with history | 匯率管理：設定預設匯率、查看匯率歷史 |
| Export to Excel/CSV | 資料匯出：匯出 Excel/CSV 格式 |

---

## Screenshots / 系統截圖

<!-- Add your screenshots here -->
<!-- 在此添加系統截圖 -->

```
Coming soon / 即將添加
```

---

## System Requirements / 系統需求

- Python 3.10+
- Windows / macOS / Linux

---

## Installation / 安裝指南

### 1. Install Python / 安裝 Python

Download and install Python 3.10+ from [Python Official Website](https://www.python.org/downloads/).

前往 [Python 官網](https://www.python.org/downloads/) 下載並安裝 Python 3.10 或更新版本。

> **Important / 重要**: Check **"Add Python to PATH"** during installation.
>
> 安裝時請勾選 **"Add Python to PATH"**。

### 2. Clone or Download / 下載專案

```bash
git clone <repository-url>
cd assessment_ap
```

Or download the project folder directly. / 或直接下載專案資料夾。

### 3. Install Dependencies / 安裝相依套件

```bash
pip install -r requirements.txt
```

### 4. Configure Settings / 設定配置

Copy the example config file and add your API key:

複製範例設定檔並添加您的 API 金鑰：

```bash
cp assessment_config.example.json assessment_config.json
```

Then edit `assessment_config.json` and replace `YOUR_API_KEY_HERE` with your actual API key.

然後編輯 `assessment_config.json`，將 `YOUR_API_KEY_HERE` 替換為您的實際 API 金鑰。

### 5. Run the Application / 啟動應用程式

**Option A: Using batch file (Windows) / 使用批次檔（Windows）**
```
Double-click run_app.bat
雙擊 run_app.bat
```

**Option B: Using command line / 使用命令列**
```bash
streamlit run streamlit_dashboard.py
```

The application will open in your browser at http://localhost:8501

應用程式會在瀏覽器中自動開啟，預設網址為 http://localhost:8501

---

## Project Structure / 檔案結構

```
assessment_ap/
├── streamlit_dashboard.py  # Main application / 主程式
├── db_operations.py        # Database operations / 資料庫操作
├── database_init.py        # Database initialization / 資料庫初始化
├── ai_advisor.py           # AI advisor module / AI 顧問模組
├── assessment.db                   # SQLite database / SQLite 資料庫
├── assessment_config.json          # Configuration file (create from example) / 設定檔（從範例建立）
├── assessment_config.example.json  # Example config template / 設定檔範例
├── requirements.txt        # Python dependencies / Python 相依套件
├── run_app.bat             # Windows startup script / Windows 啟動批次檔
├── build.bat               # Build script / 建置腳本
├── index.html              # Web entry point / 網頁入口
├── mobile.html             # Mobile web page / 行動版網頁
├── manifest.json           # PWA manifest / PWA 設定檔
├── pwa/                    # PWA assets / PWA 資源
└── README.md               # This file / 說明文件
```

---

## Database Schema / 資料庫結構

### asset_metadata (Asset Master Data / 資產基本資料)
Stores asset definitions (name, institution, type, currency). Supports close/reactivate.

儲存資產項目定義（姓名、機構、類型、幣種）。支援結清/重新啟用功能。

### assets (Asset Inventory Records / 資產盤點記錄)
Stores amount records for each inventory. Links to asset_metadata.

儲存每次盤點的金額記錄。關聯至 asset_metadata。

### stock_metadata (Stock Master Data / 股票基本資料)
Stores stock definitions (symbol, name, market). Supports close/reactivate.

儲存股票項目定義（代號、名稱、股市）。支援結清/重新啟用功能。

### stocks (Stock Position Records / 股票持倉記錄)
Stores stock positions including shares, purchase price, market price, P&L.

儲存股票持倉記錄。包含股數、購買價、市價、盈虧計算。

### exchange_rates (Exchange Rate History / 匯率歷史)
Stores exchange rates used for each inventory.

儲存每次盤點使用的匯率。

---

## Asset Classification / 資產分類

### Liquidity Classification / 流動性分類

| Liquidity / 流動性 | Asset Types / 資產類型 |
|-------------------|----------------------|
| High / 高流動性 | Savings Account / 活儲 |
| Medium / 中流動性 | Time Deposit, Funds, iBrain, Stocks, Wealth Management / 定存、基金、ibrain、股票、理財 |
| Low / 低流動性 | Endowment Insurance, Insurance, Pension / 儲蓄險、保險、退休金 |
| Real Estate / 不動產 | House / 房子 |
| Consumables / 消耗品 | Car / 車子 |

### Risk Classification / 風險分類

| Risk Level / 風險等級 | Asset Types / 資產類型 |
|----------------------|----------------------|
| Low / 低風險 | Savings, Time Deposit, Insurance, Endowment, Pension / 活儲、定存、保險、儲蓄險、退休金 |
| Medium / 中風險 | Funds, iBrain, Wealth Management, House / 基金、ibrain、理財、房子 |
| High / 高風險 | Stocks / 股票 |
| Consumables / 消耗品 | Car / 車子 |

---

## Usage Guide / 使用說明

### First Time Setup / 首次使用

1. Go to "Asset Maintenance" to add asset items

   前往「🗂️ 資產維護」新增資產項目

2. Go to "Asset Inventory" for first inventory

   前往「📝 資產盤點」進行首次盤點

3. If you have stocks, go to "Stock Management" to add positions

   如有股票，前往「💹 股票管理」新增持倉

### Daily Inventory / 日常盤點

1. Go to "Asset Inventory"

   前往「📝 資產盤點」

2. Click "Copy Last Inventory" to quickly load previous data

   點擊「📋 複製上次盤點」快速帶入上次資料

3. Modify changed amounts

   修改有變動的金額

4. Click "Save Inventory"

   點擊「💾 儲存盤點」

### View Analytics / 查看分析

1. Go to "Asset Overview" for total asset summary

   前往「📈 資產總覽」查看總資產概況

2. Go to "Analytics Charts" for detailed analysis

   前往「📊 分析圖表」查看詳細分析

3. Use "Global Filter" on the left sidebar to narrow scope

   使用左側「🔍 全域篩選」縮小範圍

---

## Tech Stack / 技術棧

- **Frontend**: Streamlit, Plotly
- **Backend**: Python, SQLite
- **Data Processing**: Pandas
- **Stock Data**: yfinance
- **Export**: openpyxl (Excel), CSV

---

## License / 授權

This project is for personal use only.

此專案僅供個人使用。
