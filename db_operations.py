# -*- coding: utf-8 -*-
"""
資料庫操作模組
負責所有資料庫的 CRUD 操作
"""

import sqlite3
import pandas as pd
import os
import json
import requests
from datetime import datetime, timedelta

# 設定檔路徑
DB_FILE = "assessment.db"
CONFIG_FILE = "assessment_config.json"


# ==================== 資料庫連接 ====================

def get_db_connection():
    """取得資料庫連接"""
    return sqlite3.connect(DB_FILE, check_same_thread=False)


# ==================== 資料庫初始化 ====================

def init_database():
    """Initialize SQLite database with new schema"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 資產基本資料表 (新增)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS asset_metadata (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            姓名 TEXT NOT NULL,
            機構 TEXT NOT NULL,
            類型 TEXT NOT NULL,
            幣種 TEXT NOT NULL,
            備註 TEXT,
            狀態 TEXT DEFAULT '啟用',
            結清日期 DATE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(姓名, 機構, 類型, 幣種)
        )
    ''')


    # 股票基本資料表
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS stock_metadata (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            代號 TEXT UNIQUE,
            股票名稱 TEXT,
            股市 TEXT,
            幣種 TEXT,
            自動更新 INTEGER DEFAULT 1,
            剩餘股數 REAL DEFAULT 0,
            除息金額 REAL DEFAULT 0,
            狀態 TEXT DEFAULT '啟用',
            結清日期 DATE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    # 檢查並新增 自動更新、剩餘股數、除息金額 欄位（如果不存在）
    cursor.execute("PRAGMA table_info(stock_metadata)")
    columns = [col[1] for col in cursor.fetchall()]
    if '自動更新' not in columns:
        cursor.execute("ALTER TABLE stock_metadata ADD COLUMN 自動更新 INTEGER DEFAULT 1")
    if '剩餘股數' not in columns:
        cursor.execute("ALTER TABLE stock_metadata ADD COLUMN 剩餘股數 REAL DEFAULT 0")
    if '除息金額' not in columns:
        cursor.execute("ALTER TABLE stock_metadata ADD COLUMN 除息金額 REAL DEFAULT 0")
    if '連接銀行賬戶' not in columns:
        cursor.execute("ALTER TABLE stock_metadata ADD COLUMN 連接銀行賬戶 INTEGER DEFAULT NULL")


    # 股票交易記錄表（買入/賣出）
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS stock_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            日期 DATE NOT NULL,
            姓名 TEXT NOT NULL,
            機構 TEXT,
            代號 TEXT NOT NULL,
            股票名稱 TEXT,
            交易類型 TEXT NOT NULL,
            股數 REAL NOT NULL,
            價金 REAL NOT NULL,
            幣種 TEXT DEFAULT '臺幣',
            匯率 REAL DEFAULT 1,
            手續費 REAL DEFAULT 0,
            交易稅 REAL DEFAULT 0,
            臺幣金額 REAL,
            持有成本 REAL DEFAULT 0,
            備註 TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    # 檢查並遷移 stock_transactions 表（舊版使用價格，新版使用價金和持有成本）
    cursor.execute("PRAGMA table_info(stock_transactions)")
    trans_columns = [col[1] for col in cursor.fetchall()]
    if '持有成本' not in trans_columns:
        cursor.execute("ALTER TABLE stock_transactions ADD COLUMN 持有成本 REAL DEFAULT 0")
    if '價金' not in trans_columns and '價格' in trans_columns:
        # 舊版有價格欄位，需要創建價金欄位並遷移資料
        cursor.execute("ALTER TABLE stock_transactions ADD COLUMN 價金 REAL")
        cursor.execute("UPDATE stock_transactions SET 價金 = 股數 * 價格 WHERE 價金 IS NULL")
    if '機構' not in trans_columns:
        cursor.execute("ALTER TABLE stock_transactions ADD COLUMN 機構 TEXT")
    if '賣出前股數' not in trans_columns:
        cursor.execute("ALTER TABLE stock_transactions ADD COLUMN 賣出前股數 REAL DEFAULT 0")
    if '定期定額' not in trans_columns:
        cursor.execute("ALTER TABLE stock_transactions ADD COLUMN 定期定額 INTEGER DEFAULT 0")

    # 遷移：為 stock_initial_holdings 添加機構欄位和連接銀行賬戶
    cursor.execute("PRAGMA table_info(stock_initial_holdings)")
    init_columns = [col[1] for col in cursor.fetchall()]
    if '機構' not in init_columns:
        cursor.execute("ALTER TABLE stock_initial_holdings ADD COLUMN 機構 TEXT")
    if '連接銀行賬戶' not in init_columns:
        cursor.execute("ALTER TABLE stock_initial_holdings ADD COLUMN 連接銀行賬戶 INTEGER DEFAULT NULL")

    # 股票每日收盤價表（新增）
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS stock_daily_prices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            代號 TEXT NOT NULL,
            日期 DATE NOT NULL,
            收盤價 REAL NOT NULL,
            來源 TEXT DEFAULT 'manual',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(代號, 日期)
        )
    ''')

    # 股票初始持倉表（新增）
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS stock_initial_holdings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            姓名 TEXT NOT NULL,
            代號 TEXT NOT NULL,
            股票名稱 TEXT,
            機構 TEXT,
            幣種 TEXT,
            股數 REAL NOT NULL,
            成本單價 REAL NOT NULL,
            總成本 REAL NOT NULL,
            基準日期 DATE NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(姓名, 代號)
        )
    ''')

    # 資產初始記錄表（新增）- 記錄每個資產的初始金額和基準日期
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS asset_initial_holdings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            asset_id INTEGER NOT NULL,
            姓名 TEXT NOT NULL,
            機構 TEXT NOT NULL,
            類型 TEXT NOT NULL,
            幣種 TEXT NOT NULL,
            原幣金額 REAL NOT NULL,
            基準日期 DATE NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(asset_id),
            FOREIGN KEY (asset_id) REFERENCES asset_metadata(id)
        )
    ''')

    # 資產變動記錄表（新增）- 記錄資產的存入/提出/利息等變動
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS asset_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            asset_id INTEGER NOT NULL,
            日期 DATE NOT NULL,
            姓名 TEXT NOT NULL,
            機構 TEXT NOT NULL,
            類型 TEXT NOT NULL,
            幣種 TEXT NOT NULL,
            交易類型 TEXT NOT NULL,
            原幣金額 REAL NOT NULL,
            備註 TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (asset_id) REFERENCES asset_metadata(id)
        )
    ''')

    # 負債基本資料表
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS liability_metadata (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            姓名 TEXT NOT NULL,
            機構 TEXT NOT NULL,
            負債類型 TEXT NOT NULL,
            幣種 TEXT NOT NULL DEFAULT '臺幣',
            原始金額 REAL,
            利率 REAL,
            還款方式 TEXT,
            開始日期 DATE,
            到期日期 DATE,
            還款日 INTEGER,
            每期還款金額 REAL,
            備註 TEXT,
            狀態 TEXT DEFAULT '還款中',
            結清日期 DATE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(姓名, 機構, 負債類型, 開始日期)
        )
    ''')

    # 負債盤點記錄表
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS liabilities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            liability_id INTEGER,
            姓名 TEXT,
            機構 TEXT,
            負債類型 TEXT,
            幣種 TEXT,
            日期 DATE,
            匯率 REAL,
            剩餘本金 REAL,
            臺幣金額 REAL,
            已還本金 REAL,
            已付利息 REAL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (liability_id) REFERENCES liability_metadata(id)
        )
    ''')

    # 民間借貸表（新增）- 記錄個人之間的借貸關係
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS personal_loans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            借貸類型 TEXT NOT NULL,
            對方姓名 TEXT NOT NULL,
            己方姓名 TEXT NOT NULL,
            金額 REAL NOT NULL,
            幣種 TEXT NOT NULL DEFAULT '臺幣',
            借款日期 DATE NOT NULL,
            預計還款日期 DATE,
            年利率 REAL DEFAULT 0,
            已還金額 REAL DEFAULT 0,
            狀態 TEXT DEFAULT '進行中',
            結清日期 DATE,
            備註 TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    # 民間借貸還款記錄表
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS personal_loan_payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            loan_id INTEGER NOT NULL,
            還款日期 DATE NOT NULL,
            還款金額 REAL NOT NULL,
            本金 REAL,
            利息 REAL,
            備註 TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (loan_id) REFERENCES personal_loans(id)
        )
    ''')

    # 人員設定表（每人預設連接銀行賬戶）
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS person_settings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            姓名 TEXT NOT NULL UNIQUE,
            預設連接銀行 INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (預設連接銀行) REFERENCES asset_metadata(id)
        )
    ''')

    # 變更歷史記錄表（審計日誌）
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS change_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            operation TEXT NOT NULL,
            table_name TEXT NOT NULL,
            record_id INTEGER,
            old_values TEXT,
            new_values TEXT,
            changed_fields TEXT,
            related_name TEXT,
            related_institution TEXT,
            related_type TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    # 建立變更歷史索引
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_change_history_table ON change_history(table_name)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_change_history_date ON change_history(created_at)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_change_history_name ON change_history(related_name)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_change_history_operation ON change_history(operation)')

    # 遷移：為 liability_metadata 添加連接銀行賬戶欄位
    cursor.execute("PRAGMA table_info(liability_metadata)")
    liability_columns = [col[1] for col in cursor.fetchall()]
    if '連接銀行賬戶' not in liability_columns:
        cursor.execute("ALTER TABLE liability_metadata ADD COLUMN 連接銀行賬戶 INTEGER DEFAULT NULL")

    conn.commit()
    conn.close()


# ==================== 設定檔操作 ====================

def load_config():
    """載入設定檔"""
    default_config = {
        "匯率": {"美金": 31.393, "英鎊": 41.5584, "人民幣": 4.4371, "臺幣": 1},
        "匯率歷史": {},
        "股票設定": {},
        "選項設定": {
            "機構": ['永豐', '元大', '華南', '國泰', '中銀', '平安', '徽商', '永昌', '勞保', '建行', '長鑫', '龜山', '铃木'],
            "類型": ['活儲', '定存', '基金', 'ibrain', '保險', '理財', '房子', '車子', '儲蓄險', '現金', '退休金'],
            "負債類型": ['房貸', '車貸', '信用卡債', '信用貸款', '學貸', '其他貸款'],
            "還款方式": ['本息均攤', '本金均攤', '循環利息', '到期一次還本']
        }
    }
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                loaded = json.load(f)
                for key in default_config:
                    if key not in loaded:
                        loaded[key] = default_config[key]
                return loaded
        except Exception as e:
            print(f"Error loading config: {e}")
            return default_config
    return default_config


def save_config(config):
    """儲存設定檔"""
    with open(CONFIG_FILE, 'w', encoding='utf-8') as f:
        json.dump(config, f, ensure_ascii=False, indent=2)


# ==================== 匯率相關 ====================

# 匯率快取（避免重複計算）
_rate_cache = {}
_rate_cache_config_hash = None


def _get_config_hash(config):
    """計算設定的 hash 用於快取失效判斷"""
    import hashlib
    rate_str = str(config.get('匯率', {})) + str(len(config.get('匯率歷史', {})))
    return hashlib.md5(rate_str.encode()).hexdigest()[:8]


def clear_rate_cache():
    """清除匯率快取"""
    global _rate_cache, _rate_cache_config_hash
    _rate_cache = {}
    _rate_cache_config_hash = None


def get_rate_for_date(config, date_val, currency):
    """
    取得指定日期的匯率

    查找順序：
    1. 臺幣直接返回 1.0
    2. 精確匹配當日匯率歷史
    3. 向前查找最近日期的匯率歷史
    4. 使用預設匯率

    Args:
        config: 系統設定（包含 '匯率' 和 '匯率歷史'）
        date_val: 日期（字串、datetime 或 date 物件）
        currency: 幣種名稱（如 '美金', '日幣'）

    Returns:
        float: 匯率（1單位外幣 = X 臺幣）
    """
    global _rate_cache, _rate_cache_config_hash

    if currency == '臺幣':
        return 1.0

    # 檢查快取是否需要更新
    config_hash = _get_config_hash(config)
    if config_hash != _rate_cache_config_hash:
        _rate_cache = {}
        _rate_cache_config_hash = config_hash

    # 標準化日期字串
    date_str = None
    if pd.notna(date_val):
        if isinstance(date_val, str):
            date_str = date_val[:10]
        elif hasattr(date_val, 'strftime'):
            date_str = date_val.strftime('%Y-%m-%d')

    # 檢查快取
    cache_key = f"{date_str}:{currency}"
    if cache_key in _rate_cache:
        return _rate_cache[cache_key]

    # Step 1: 精確匹配當日匯率
    if date_str and date_str in config.get('匯率歷史', {}):
        rate = config['匯率歷史'][date_str].get(currency, config['匯率'].get(currency, 1))
        _rate_cache[cache_key] = rate
        return rate

    # Step 2: 向前查找最近日期
    if date_str:
        sorted_dates = sorted(config.get('匯率歷史', {}).keys(), reverse=True)
        for hist_date in sorted_dates:
            if hist_date <= date_str:
                rate = config['匯率歷史'][hist_date].get(currency, config['匯率'].get(currency, 1))
                _rate_cache[cache_key] = rate
                return rate

    # Step 3: 使用預設匯率
    rate = config['匯率'].get(currency, 1)
    _rate_cache[cache_key] = rate
    return rate


def convert_to_twd(amount, currency, config, date_val=None):
    """
    將金額轉換為臺幣

    Args:
        amount: 原幣金額
        currency: 幣種名稱
        config: 系統設定
        date_val: 計算日期（預設為今天）

    Returns:
        tuple: (臺幣金額, 使用的匯率)
    """
    if amount is None or pd.isna(amount):
        return 0.0, 1.0

    if date_val is None:
        date_val = datetime.now().strftime('%Y-%m-%d')

    rate = get_rate_for_date(config, date_val, currency)
    twd_amount = float(amount) * rate

    return twd_amount, rate


# 幣種代碼對照表（中文名稱 -> ISO 代碼）
CURRENCY_CODES = {
    '美金': 'USD',
    '英鎊': 'GBP',
    '人民幣': 'CNY',
    '日幣': 'JPY',
    '日圓': 'JPY',
    '韓元': 'KRW',
    '韓幣': 'KRW',
    '歐元': 'EUR',
    '港幣': 'HKD',
    '澳幣': 'AUD',
    '加幣': 'CAD',
    '新加坡幣': 'SGD',
    '瑞士法郎': 'CHF',
    '泰銖': 'THB',
    '越南盾': 'VND',
    '馬來幣': 'MYR',
    '印尼盾': 'IDR',
    '菲律賓披索': 'PHP',
    '印度盧比': 'INR',
    '紐西蘭幣': 'NZD',
    '南非幣': 'ZAR',
    '墨西哥披索': 'MXN',
    '臺幣': 'TWD'
}


def get_currency_code(currency_name):
    """取得幣種的 ISO 代碼"""
    return CURRENCY_CODES.get(currency_name, currency_name)


def fetch_exchange_rates_from_api(currencies, date_str=None):
    """
    從免費 API 獲取匯率（相對於臺幣 TWD）

    Args:
        currencies: 幣種列表（中文名稱）
        date_str: 日期字串，格式 YYYY-MM-DD，None 表示今天

    Returns:
        dict: {幣種名稱: 匯率} 或 None（失敗時）
    """
    results = {}

    # 將中文幣種轉換為 ISO 代碼
    currency_codes = []
    code_to_name = {}
    for currency in currencies:
        if currency == '臺幣':
            continue
        code = get_currency_code(currency)
        currency_codes.append(code)
        code_to_name[code] = currency

    if not currency_codes:
        return results

    try:
        # 使用 Frankfurter API（免費，無需 API Key）
        # 這個 API 使用歐元為基準，需要轉換
        base_url = "https://api.frankfurter.app"

        if date_str:
            url = f"{base_url}/{date_str}"
        else:
            url = f"{base_url}/latest"

        # 加入 TWD 和所有需要的幣種
        all_codes = currency_codes + ['TWD']
        params = {'to': ','.join(all_codes)}

        response = requests.get(url, params=params, timeout=10)

        if response.status_code == 200:
            data = response.json()
            rates = data.get('rates', {})

            # Frankfurter 以 EUR 為基準，需要轉換為 TWD
            # 注意：Frankfurter 不支援 TWD，如果沒有 TWD 就用備用 API
            if 'TWD' not in rates:
                return fetch_exchange_rates_backup(currencies, date_str)

            twd_rate = rates['TWD']

            if twd_rate > 0:
                for code in currency_codes:
                    if code in rates:
                        # 計算相對於 TWD 的匯率
                        # 例如：1 EUR = X USD, 1 EUR = Y TWD
                        # 所以 1 USD = Y / X TWD
                        foreign_rate = rates[code]
                        if foreign_rate > 0:
                            # TWD per 1 unit of foreign currency
                            rate_to_twd = twd_rate / foreign_rate
                            currency_name = code_to_name[code]
                            results[currency_name] = round(rate_to_twd, 4)

                return results

        # 如果 Frankfurter 失敗，嘗試備用 API
        return fetch_exchange_rates_backup(currencies, date_str)

    except Exception as e:
        print(f"Frankfurter API 錯誤: {e}")
        return fetch_exchange_rates_backup(currencies, date_str)


def fetch_exchange_rates_backup(currencies, date_str=None):
    """
    備用匯率 API（使用 exchangerate.host）
    """
    results = {}

    try:
        # 使用 ExchangeRate-API 的免費端點
        base_url = "https://open.er-api.com/v6/latest/TWD"

        response = requests.get(base_url, timeout=10)

        if response.status_code == 200:
            data = response.json()
            rates = data.get('rates', {})

            for currency in currencies:
                if currency == '臺幣':
                    continue
                code = get_currency_code(currency)
                if code in rates and rates[code] > 0:
                    # API 返回的是 1 TWD = X 外幣，需要取倒數
                    results[currency] = round(1 / rates[code], 4)

            return results

    except Exception as e:
        print(f"備用 API 錯誤: {e}")

    return None


def fetch_bot_historical_rates(currencies, date_str):
    """
    從臺灣銀行獲取歷史匯率

    Args:
        currencies: 幣種列表（中文名稱）
        date_str: 日期字串 YYYY-MM-DD

    Returns:
        dict: {幣種名稱: 匯率} 或 None
    """
    import re

    # 臺灣銀行幣種代碼對照
    BOT_CURRENCY_MAP = {
        '美金': 'USD',
        '英鎊': 'GBP',
        '人民幣': 'CNY',
        '日幣': 'JPY',
        '日圓': 'JPY',
        '歐元': 'EUR',
        '港幣': 'HKD',
        '澳幣': 'AUD',
        '加幣': 'CAD',
        '新加坡幣': 'SGD',
        '瑞士法郎': 'CHF',
        '韓元': 'KRW',
        '泰銖': 'THB',
        '南非幣': 'ZAR',
        '紐西蘭幣': 'NZD',
    }

    # 將 YYYY-MM-DD 轉換為 YYYY/MM/DD 格式（臺銀使用的格式）
    target_date_slash = date_str.replace('-', '/')

    results = {}

    try:
        for currency in currencies:
            if currency == '臺幣':
                continue

            code = BOT_CURRENCY_MAP.get(currency)
            if not code:
                continue

            # 臺灣銀行歷史匯率頁面（最近一個月）
            url = f"https://rate.bot.com.tw/xrt/quote/ltm/{code}"
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            }

            response = requests.get(url, headers=headers, timeout=15)

            if response.status_code == 200:
                # 使用正則表達式直接解析
                # 格式: <td>日期</td>...<td class="rate-content-sight...">即期賣出</td>
                # 每行有: 日期, 幣種, 現金買, 現金賣, 即期買, 即期賣

                # 找到所有行
                rows = re.findall(
                    r'<tr>\s*<td[^>]*><a[^>]*>(\d{4}/\d{2}/\d{2})</a></td>.*?' +
                    r'rate-content-sight[^>]*>([0-9.]+)</td>\s*' +
                    r'<td[^>]*class="rate-content-sight[^>]*>([0-9.]+)</td>',
                    response.text,
                    re.DOTALL
                )

                for row in rows:
                    row_date, sight_buy, sight_sell = row
                    if row_date == target_date_slash:
                        try:
                            # 使用即期賣出價
                            rate = float(sight_sell)
                            if rate > 0:
                                results[currency] = rate
                                break
                        except ValueError:
                            pass

        if results:
            return results

    except Exception as e:
        print(f"臺灣銀行歷史匯率獲取錯誤: {e}")

    return None


def fetch_historical_rate_for_date(currencies, date_str):
    """
    獲取特定日期的歷史匯率（嘗試多個來源）

    Args:
        currencies: 幣種列表
        date_str: 日期字串 YYYY-MM-DD

    Returns:
        dict: {幣種: 匯率} 或 None
    """
    # 先嘗試臺灣銀行
    rates = fetch_bot_historical_rates(currencies, date_str)
    if rates:
        return rates

    # 如果失敗，返回 None（不使用當前匯率代替）
    return None


def fetch_and_save_today_rates(config):
    """
    獲取並儲存今日匯率（每日快照設計）

    策略：
    1. 獲取當前匯率
    2. 儲存到匯率歷史中
    3. 同時更新預設匯率

    Args:
        config: 系統設定

    Returns:
        dict: {'success': bool, 'rates': dict, 'message': str}
    """
    today = datetime.now().strftime('%Y-%m-%d')

    # 獲取設定中的所有幣種（排除臺幣）
    currencies = [c for c in config.get('匯率', {}).keys() if c != '臺幣']

    if not currencies:
        return {'success': False, 'rates': {}, 'message': '沒有需要更新的幣種'}

    # 嘗試獲取當前匯率
    rates = fetch_exchange_rates_from_api(currencies)

    if not rates:
        return {'success': False, 'rates': {}, 'message': 'API 獲取失敗'}

    # 更新預設匯率
    for currency, rate in rates.items():
        config['匯率'][currency] = rate

    # 儲存到匯率歷史
    if '匯率歷史' not in config:
        config['匯率歷史'] = {}

    config['匯率歷史'][today] = rates.copy()

    # 儲存設定
    save_config(config)

    # 清除快取
    clear_rate_cache()

    return {
        'success': True,
        'rates': rates,
        'message': f'已更新 {len(rates)} 個幣種的匯率'
    }


def should_update_rates_today(config):
    """
    檢查今天是否需要更新匯率

    Returns:
        bool: True 如果今天還沒有匯率記錄
    """
    today = datetime.now().strftime('%Y-%m-%d')
    history = config.get('匯率歷史', {})
    return today not in history


def get_missing_rate_dates(config, start_date, end_date=None):
    """
    獲取缺少匯率記錄的日期列表（僅工作日）

    Args:
        config: 系統設定
        start_date: 起始日期
        end_date: 結束日期（預設今天）

    Returns:
        list: 缺少記錄的日期字串列表
    """
    if isinstance(start_date, str):
        start_date = datetime.strptime(start_date, '%Y-%m-%d')
    elif hasattr(start_date, 'year') and not hasattr(start_date, 'hour'):
        # date 物件轉換為 datetime
        start_date = datetime.combine(start_date, datetime.min.time())

    if end_date is None:
        end_date = datetime.now()
    elif isinstance(end_date, str):
        end_date = datetime.strptime(end_date, '%Y-%m-%d')
    elif hasattr(end_date, 'year') and not hasattr(end_date, 'hour'):
        end_date = datetime.combine(end_date, datetime.min.time())

    history = config.get('匯率歷史', {})
    missing = []

    current = start_date
    while current <= end_date:
        # 只檢查工作日（週一到週五）
        if current.weekday() < 5:
            date_str = current.strftime('%Y-%m-%d')
            if date_str not in history:
                missing.append(date_str)
        current += timedelta(days=1)

    return missing


def fill_missing_rate_dates(config, start_date, end_date=None, method='historical'):
    """
    補全缺少的匯率記錄

    策略：
    1. 優先從臺灣銀行獲取真實歷史匯率
    2. 如果獲取失敗，使用前一日的匯率

    Args:
        config: 系統設定
        start_date: 起始日期
        end_date: 結束日期（預設今天）
        method: 'historical'（嘗試獲取真實歷史）或 'nearest'（僅用前一日）

    Returns:
        dict: {
            'filled_count': int,
            'dates': list,
            'from_api': list,  # 從 API 獲取的日期
            'from_nearest': list  # 使用前一日的日期
        }
    """
    missing_dates = get_missing_rate_dates(config, start_date, end_date)

    if not missing_dates:
        return {'filled_count': 0, 'dates': [], 'from_api': [], 'from_nearest': []}

    if '匯率歷史' not in config:
        config['匯率歷史'] = {}

    history = config['匯率歷史']
    currencies = [c for c in config.get('匯率', {}).keys() if c != '臺幣']

    filled_dates = []
    from_api = []
    from_nearest = []

    sorted_dates = sorted(history.keys())

    for date_str in missing_dates:
        rate_data = None

        # 方法1: 嘗試從臺灣銀行獲取真實歷史匯率
        if method == 'historical':
            rate_data = fetch_historical_rate_for_date(currencies, date_str)
            if rate_data:
                from_api.append(date_str)

        # 方法2: 如果 API 失敗，使用前一日匯率
        if not rate_data:
            for hist_date in reversed(sorted_dates):
                if hist_date < date_str:
                    rate_data = history[hist_date].copy()
                    from_nearest.append(date_str)
                    break

            # 如果沒有更早的記錄，使用第一個有記錄的日期
            if rate_data is None and sorted_dates:
                rate_data = history[sorted_dates[0]].copy()
                from_nearest.append(date_str)

            # 如果還是沒有，使用預設匯率
            if rate_data is None:
                rate_data = {k: v for k, v in config.get('匯率', {}).items() if k != '臺幣'}
                from_nearest.append(date_str)

        if rate_data:
            history[date_str] = rate_data
            filled_dates.append(date_str)
            sorted_dates = sorted(history.keys())

    if filled_dates:
        save_config(config)
        clear_rate_cache()

    return {
        'filled_count': len(filled_dates),
        'dates': filled_dates,
        'from_api': from_api,
        'from_nearest': from_nearest
    }


# ==================== 資產基本資料操作 ====================

def load_asset_metadata(include_closed=False):
    """載入資產基本資料"""
    conn = get_db_connection()
    if include_closed:
        df = pd.read_sql_query("SELECT * FROM asset_metadata ORDER BY 姓名, 機構, 類型", conn)
    else:
        df = pd.read_sql_query("SELECT * FROM asset_metadata WHERE 狀態='啟用' ORDER BY 姓名, 機構, 類型", conn)
    conn.close()
    return df


def save_asset_metadata(data):
    """儲存資產基本資料"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO asset_metadata (姓名, 機構, 類型, 幣種, 備註, 狀態)
        VALUES (?, ?, ?, ?, ?, '啟用')
    ''', (data['姓名'], data['機構'], data['類型'], data['幣種'], data.get('備註', '')))
    conn.commit()
    asset_id = cursor.lastrowid
    conn.close()

    # 記錄變更歷史
    log_change_history('INSERT', 'asset_metadata', asset_id, None, data,
                       data.get('姓名'), data.get('機構'), data.get('類型'))
    return asset_id


def update_asset_metadata(asset_id, data):
    """更新資產基本資料"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得舊值
    cursor.execute("SELECT 姓名, 機構, 類型, 幣種, 備註 FROM asset_metadata WHERE id=?", (asset_id,))
    row = cursor.fetchone()
    old_values = {'姓名': row[0], '機構': row[1], '類型': row[2], '幣種': row[3], '備註': row[4]} if row else None

    cursor.execute('''
        UPDATE asset_metadata SET 姓名=?, 機構=?, 類型=?, 幣種=?, 備註=?, updated_at=?
        WHERE id=?
    ''', (data['姓名'], data['機構'], data['類型'], data['幣種'], data.get('備註', ''),
          datetime.now().strftime('%Y-%m-%d %H:%M:%S'), asset_id))
    conn.commit()
    conn.close()

    # 記錄變更歷史
    log_change_history('UPDATE', 'asset_metadata', asset_id, old_values, data,
                       data.get('姓名'), data.get('機構'), data.get('類型'))


def close_asset_metadata(asset_id):
    """結清資產（標記為結清，不刪除）"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得舊值
    cursor.execute("SELECT 姓名, 機構, 類型, 狀態 FROM asset_metadata WHERE id=?", (asset_id,))
    row = cursor.fetchone()
    old_values = {'狀態': row[3]} if row else None
    name, inst, type_ = (row[0], row[1], row[2]) if row else (None, None, None)

    cursor.execute('''
        UPDATE asset_metadata SET 狀態='結清', 結清日期=?, updated_at=?
        WHERE id=?
    ''', (datetime.now().strftime('%Y-%m-%d'), datetime.now().strftime('%Y-%m-%d %H:%M:%S'), asset_id))
    conn.commit()
    conn.close()

    # 記錄變更歷史
    log_change_history('UPDATE', 'asset_metadata', asset_id, old_values,
                       {'狀態': '結清', '結清日期': datetime.now().strftime('%Y-%m-%d')},
                       name, inst, type_)


def reopen_asset_metadata(asset_id):
    """重新啟用已結清的資產"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得舊值
    cursor.execute("SELECT 姓名, 機構, 類型, 狀態, 結清日期 FROM asset_metadata WHERE id=?", (asset_id,))
    row = cursor.fetchone()
    old_values = {'狀態': row[3], '結清日期': row[4]} if row else None
    name, inst, type_ = (row[0], row[1], row[2]) if row else (None, None, None)

    cursor.execute('''
        UPDATE asset_metadata SET 狀態='啟用', 結清日期=NULL, updated_at=?
        WHERE id=?
    ''', (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), asset_id))
    conn.commit()
    conn.close()

    # 記錄變更歷史
    log_change_history('UPDATE', 'asset_metadata', asset_id, old_values,
                       {'狀態': '啟用', '結清日期': None}, name, inst, type_)


def delete_asset_metadata(asset_id):
    """永久刪除資產基本資料（謹慎使用）"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得舊值
    cursor.execute("SELECT 姓名, 機構, 類型, 幣種, 備註, 狀態 FROM asset_metadata WHERE id=?", (asset_id,))
    row = cursor.fetchone()
    old_values = {'姓名': row[0], '機構': row[1], '類型': row[2], '幣種': row[3], '備註': row[4], '狀態': row[5]} if row else None
    name, inst, type_ = (row[0], row[1], row[2]) if row else (None, None, None)

    # 先刪除相關的盤點記錄
    cursor.execute("DELETE FROM assets WHERE asset_id=?", (asset_id,))
    cursor.execute("DELETE FROM asset_metadata WHERE id=?", (asset_id,))
    conn.commit()
    conn.close()

    # 記錄變更歷史
    log_change_history('DELETE', 'asset_metadata', asset_id, old_values, None, name, inst, type_)


# ==================== 資產初始記錄操作 ====================

def load_asset_initial_holdings(asset_id=None):
    """載入資產初始記錄"""
    conn = get_db_connection()
    if asset_id:
        df = pd.read_sql_query(
            "SELECT * FROM asset_initial_holdings WHERE asset_id = ?",
            conn, params=[asset_id]
        )
    else:
        df = pd.read_sql_query("SELECT * FROM asset_initial_holdings ORDER BY 姓名, 機構", conn)
    conn.close()
    return df


def get_asset_initial_holding(asset_id):
    """取得特定資產的初始記錄"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT asset_id, 姓名, 機構, 類型, 幣種, 原幣金額, 基準日期
        FROM asset_initial_holdings WHERE asset_id = ?
    """, (asset_id,))
    result = cursor.fetchone()
    conn.close()
    if result:
        return {
            'asset_id': result[0],
            '姓名': result[1],
            '機構': result[2],
            '類型': result[3],
            '幣種': result[4],
            '原幣金額': result[5],
            '基準日期': result[6]
        }
    return None


def save_asset_initial_holding(data):
    """儲存資產初始記錄"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 檢查是否已存在
    cursor.execute("SELECT id, 原幣金額, 基準日期 FROM asset_initial_holdings WHERE asset_id = ?", (data['asset_id'],))
    existing = cursor.fetchone()
    old_values = {'原幣金額': existing[1], '基準日期': existing[2]} if existing else None
    operation = 'UPDATE' if existing else 'INSERT'

    cursor.execute('''
        INSERT OR REPLACE INTO asset_initial_holdings
        (asset_id, 姓名, 機構, 類型, 幣種, 原幣金額, 基準日期)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (data['asset_id'], data['姓名'], data['機構'], data['類型'],
          data['幣種'], data['原幣金額'], data['基準日期']))
    conn.commit()
    record_id = cursor.lastrowid
    conn.close()

    # 記錄變更歷史
    log_change_history(operation, 'asset_initial_holdings', record_id, old_values, data,
                       data.get('姓名'), data.get('機構'), data.get('類型'))


def delete_asset_initial_holding(asset_id):
    """刪除資產初始記錄"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得舊值
    cursor.execute("SELECT id, 姓名, 機構, 類型, 幣種, 原幣金額, 基準日期 FROM asset_initial_holdings WHERE asset_id = ?", (asset_id,))
    row = cursor.fetchone()
    old_values = {'姓名': row[1], '機構': row[2], '類型': row[3], '幣種': row[4], '原幣金額': row[5], '基準日期': row[6]} if row else None
    record_id = row[0] if row else None
    name, inst, type_ = (row[1], row[2], row[3]) if row else (None, None, None)

    cursor.execute("DELETE FROM asset_initial_holdings WHERE asset_id = ?", (asset_id,))
    conn.commit()
    conn.close()

    # 記錄變更歷史
    if record_id:
        log_change_history('DELETE', 'asset_initial_holdings', record_id, old_values, None, name, inst, type_)


# ==================== 資產交易記錄操作 ====================

def load_asset_transactions(asset_id=None, start_date=None, end_date=None):
    """載入資產交易記錄"""
    conn = get_db_connection()
    query = "SELECT * FROM asset_transactions WHERE 1=1"
    params = []
    if asset_id:
        query += " AND asset_id = ?"
        params.append(asset_id)
    if start_date:
        query += " AND 日期 >= ?"
        params.append(start_date)
    if end_date:
        query += " AND 日期 <= ?"
        params.append(end_date)
    query += " ORDER BY 日期 DESC, id DESC"
    df = pd.read_sql_query(query, conn, params=params if params else None)
    conn.close()
    return df


def save_asset_transaction(data):
    """儲存資產交易記錄"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO asset_transactions
        (asset_id, 日期, 姓名, 機構, 類型, 幣種, 交易類型, 原幣金額, 備註)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (data['asset_id'], data['日期'], data['姓名'], data['機構'],
          data['類型'], data['幣種'], data['交易類型'], data['原幣金額'],
          data.get('備註', '')))
    conn.commit()
    record_id = cursor.lastrowid
    conn.close()

    # 記錄變更歷史
    log_change_history('INSERT', 'asset_transactions', record_id, None, data,
                       data.get('姓名'), data.get('機構'), data.get('交易類型'))


def delete_asset_transaction(transaction_id):
    """刪除資產交易記錄"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得舊值
    cursor.execute("SELECT 姓名, 機構, 類型, 幣種, 交易類型, 原幣金額, 日期, 備註 FROM asset_transactions WHERE id = ?", (transaction_id,))
    row = cursor.fetchone()
    old_values = {'姓名': row[0], '機構': row[1], '類型': row[2], '幣種': row[3], '交易類型': row[4], '原幣金額': row[5], '日期': row[6], '備註': row[7]} if row else None
    name, inst, type_ = (row[0], row[1], row[4]) if row else (None, None, None)

    cursor.execute("DELETE FROM asset_transactions WHERE id = ?", (transaction_id,))
    conn.commit()
    conn.close()

    # 記錄變更歷史
    if old_values:
        log_change_history('DELETE', 'asset_transactions', transaction_id, old_values, None, name, inst, type_)


def calculate_asset_at_date(asset_id, target_date, config):
    """
    計算指定日期的資產金額

    算法：
    1. 首先查找最新的「更新」記錄（在 target_date 當天或之前）
    2. 如果有「更新」記錄，以該記錄的金額為基準
    3. 如果沒有「更新」記錄，查找初始記錄或舊資產盤點記錄
    4. 從基準日期之後到 target_date 之間，應用存入/提出/利息等交易
    5. 返回：原幣金額、臺幣金額、投資本金（基金用）、損益、報酬率
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    # Step 1: 查找最新的「更新」記錄（更新餘額=現值）
    cursor.execute("""
        SELECT 原幣金額, 日期
        FROM asset_transactions
        WHERE asset_id = ? AND 交易類型 = '更新' AND 日期 <= ?
        ORDER BY 日期 DESC, id DESC LIMIT 1
    """, (asset_id, target_date))
    latest_update = cursor.fetchone()

    # 獲取幣種和類型（從 asset_metadata）
    cursor.execute("SELECT 幣種, 類型 FROM asset_metadata WHERE id = ?", (asset_id,))
    meta_row = cursor.fetchone()
    幣種 = meta_row[0] if meta_row else '臺幣'
    資產類型 = meta_row[1] if meta_row else ''

    if latest_update:
        # 有「更新」記錄，以此為基準（這是基金的「現值」）
        原幣金額 = latest_update[0] or 0
        base_date = latest_update[1]
    else:
        # 沒有「更新」記錄，查找初始記錄
        initial = get_asset_initial_holding(asset_id)

        if initial:
            原幣金額 = initial['原幣金額']
            base_date = initial['基準日期']
            幣種 = initial['幣種']
        else:
            # 沒有初始記錄，從0開始計算
            原幣金額 = 0
            base_date = '1900-01-01'

    # Step 2: 獲取 base_date 之後到 target_date 之間的交易記錄（不含「更新」類型）
    cursor.execute("""
        SELECT 交易類型, 原幣金額, 日期
        FROM asset_transactions
        WHERE asset_id = ? AND 日期 > ? AND 日期 <= ? AND 交易類型 != '更新'
        ORDER BY 日期 ASC, id ASC
    """, (asset_id, base_date, target_date))
    transactions = cursor.fetchall()

    # Step 3: 計算投資本金（從頭到 target_date 的所有存入-提出，不含利息）
    # 初始記錄也算作投資本金
    initial = get_asset_initial_holding(asset_id)
    投資本金 = initial['原幣金額'] if initial else 0

    # 獲取所有存入/提出交易（從開始到 target_date）
    cursor.execute("""
        SELECT 交易類型, 原幣金額
        FROM asset_transactions
        WHERE asset_id = ? AND 日期 <= ? AND 交易類型 IN ('存入', '提出', '轉入', '轉出')
        ORDER BY 日期 ASC, id ASC
    """, (asset_id, target_date))
    all_capital_trans = cursor.fetchall()
    conn.close()

    for trans in all_capital_trans:
        交易類型, 交易金額 = trans
        if 交易類型 in ['存入', '轉入']:
            投資本金 += 交易金額
        elif 交易類型 in ['提出', '轉出']:
            投資本金 -= 交易金額

    # Step 4: 應用交易計算現值
    for trans in transactions:
        交易類型, 交易金額, _ = trans
        if 交易類型 in ['存入', '利息', '轉入']:
            原幣金額 += 交易金額
        elif 交易類型 in ['提出', '轉出']:
            原幣金額 -= 交易金額

    # 計算臺幣金額
    匯率 = get_rate_for_date(config, target_date, 幣種)
    臺幣金額 = 原幣金額 * 匯率 if 原幣金額 else 0
    臺幣本金 = 投資本金 * 匯率 if 投資本金 else 0

    # 計算損益和報酬率
    總損益 = 原幣金額 - 投資本金
    臺幣損益 = 臺幣金額 - 臺幣本金
    報酬率 = (總損益 / 投資本金 * 100) if 投資本金 > 0 else 0

    return {
        'asset_id': asset_id,
        '原幣金額': 原幣金額,
        '幣種': 幣種,
        '匯率': 匯率,
        '臺幣金額': 臺幣金額,
        '基準日期': base_date,
        '類型': 資產類型,
        '投資本金': 投資本金,
        '臺幣本金': 臺幣本金,
        '總損益': 總損益,
        '臺幣損益': 臺幣損益,
        '報酬率': 報酬率
    }


def calculate_all_assets_at_date(target_date, config, name=None):
    """計算所有資產在指定日期的金額"""
    # 載入啟用中的資產
    asset_meta = load_asset_metadata(include_closed=False)
    if name:
        asset_meta = asset_meta[asset_meta['姓名'] == name]

    results = []
    for _, asset in asset_meta.iterrows():
        asset_id = asset['id']
        result = calculate_asset_at_date(asset_id, target_date, config)

        # 檢查是否有任何交易記錄或初始記錄
        has_activity = result['原幣金額'] != 0 or result['基準日期'] != '1900-01-01'

        # 也檢查是否有最新交易（不受日期限制）
        if not has_activity:
            latest = get_asset_latest_transaction(asset_id)
            has_activity = latest is not None

        if has_activity:
            results.append({
                'asset_id': asset_id,
                '姓名': asset['姓名'],
                '機構': asset['機構'],
                '類型': asset['類型'],
                '幣種': asset['幣種'],
                '原幣金額': result['原幣金額'],
                '匯率': result['匯率'],
                '臺幣金額': result['臺幣金額'],
                '基準日期': result['基準日期'],
                '投資本金': result['投資本金'],
                '臺幣本金': result['臺幣本金'],
                '總損益': result['總損益'],
                '臺幣損益': result['臺幣損益'],
                '報酬率': result['報酬率']
            })

    return pd.DataFrame(results) if results else pd.DataFrame()


def get_asset_latest_transaction(asset_id):
    """取得資產的最新異動記錄"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 取得最新一筆交易記錄
    cursor.execute("""
        SELECT 日期, 交易類型, 原幣金額
        FROM asset_transactions
        WHERE asset_id = ?
        ORDER BY 日期 DESC, id DESC
        LIMIT 1
    """, (asset_id,))
    latest = cursor.fetchone()

    if not latest:
        conn.close()
        return None

    latest_date, latest_type, latest_amount = latest

    # 如果是「更新」類型，取得前一筆記錄來顯示變化
    prev_amount = None
    if latest_type == '更新':
        cursor.execute("""
            SELECT 原幣金額
            FROM asset_transactions
            WHERE asset_id = ? AND (日期 < ? OR (日期 = ? AND id < (
                SELECT id FROM asset_transactions
                WHERE asset_id = ? ORDER BY 日期 DESC, id DESC LIMIT 1
            )))
            ORDER BY 日期 DESC, id DESC
            LIMIT 1
        """, (asset_id, latest_date, latest_date, asset_id))
        prev = cursor.fetchone()
        if prev:
            prev_amount = prev[0]
        else:
            # 沒有前一筆交易，查初始記錄
            cursor.execute("""
                SELECT 原幣金額 FROM asset_initial_holdings WHERE asset_id = ?
            """, (asset_id,))
            init = cursor.fetchone()
            if init:
                prev_amount = init[0]

    conn.close()

    return {
        '日期': latest_date,
        '交易類型': latest_type,
        '金額': latest_amount,
        '前一金額': prev_amount
    }


# ==================== 股票基本資料操作 ====================

def load_stock_metadata(include_closed=False):
    """載入股票基本資料"""
    conn = get_db_connection()
    if include_closed:
        df = pd.read_sql_query("SELECT * FROM stock_metadata ORDER BY 代號", conn)
    else:
        df = pd.read_sql_query("SELECT * FROM stock_metadata WHERE 狀態='啟用' OR 狀態 IS NULL ORDER BY 代號", conn)
    conn.close()
    return df


def save_stock_metadata_item(data):
    """儲存股票基本資料"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 檢查是否已存在
    cursor.execute("SELECT id, 股票名稱, 股市, 幣種 FROM stock_metadata WHERE 代號 = ?", (data['代號'],))
    existing = cursor.fetchone()
    old_values = {'股票名稱': existing[1], '股市': existing[2], '幣種': existing[3]} if existing else None
    operation = 'UPDATE' if existing else 'INSERT'
    record_id = existing[0] if existing else None

    auto_update = data.get('自動更新', 1)
    remaining_shares = data.get('剩餘股數', 0)
    dividend_amount = data.get('除息金額', 0)
    linked_bank = data.get('連接銀行賬戶', None)
    cursor.execute('''
        INSERT OR REPLACE INTO stock_metadata (代號, 股票名稱, 股市, 幣種, 自動更新, 剩餘股數, 除息金額, 連接銀行賬戶, 狀態)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, '啟用')
    ''', (data['代號'], data['股票名稱'], data['股市'], data['幣種'], auto_update, remaining_shares, dividend_amount, linked_bank))
    conn.commit()
    if not record_id:
        record_id = cursor.lastrowid
    conn.close()

    # 記錄變更歷史
    log_change_history(operation, 'stock_metadata', record_id, old_values, data,
                       None, None, data.get('代號'))


def update_stock_linked_bank(code, asset_id):
    """更新股票連接銀行賬戶"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得舊值
    cursor.execute("SELECT id, 連接銀行賬戶 FROM stock_metadata WHERE 代號=?", (code,))
    row = cursor.fetchone()
    record_id = row[0] if row else None
    old_values = {'連接銀行賬戶': row[1]} if row else None

    cursor.execute('''
        UPDATE stock_metadata SET 連接銀行賬戶=?, updated_at=?
        WHERE 代號=?
    ''', (asset_id, datetime.now().strftime('%Y-%m-%d %H:%M:%S'), code))
    conn.commit()
    conn.close()

    # 記錄變更歷史
    if record_id:
        log_change_history('UPDATE', 'stock_metadata', record_id, old_values,
                           {'連接銀行賬戶': asset_id}, None, None, code)


def update_stock_auto_update(code, auto_update):
    """更新股票自動更新設定"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得舊值
    cursor.execute("SELECT id, 自動更新 FROM stock_metadata WHERE 代號=?", (code,))
    row = cursor.fetchone()
    record_id = row[0] if row else None
    old_values = {'自動更新': row[1]} if row else None

    cursor.execute('''
        UPDATE stock_metadata SET 自動更新=?, updated_at=?
        WHERE 代號=?
    ''', (1 if auto_update else 0, datetime.now().strftime('%Y-%m-%d %H:%M:%S'), code))
    conn.commit()
    conn.close()

    # 記錄變更歷史
    if record_id:
        log_change_history('UPDATE', 'stock_metadata', record_id, old_values,
                           {'自動更新': 1 if auto_update else 0}, None, None, code)


def update_stock_metadata_fields(code, remaining_shares=None, dividend_amount=None):
    """更新股票剩餘股數和除息金額"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得舊值
    cursor.execute("SELECT id, 剩餘股數, 除息金額 FROM stock_metadata WHERE 代號=?", (code,))
    row = cursor.fetchone()
    record_id = row[0] if row else None
    old_values = {'剩餘股數': row[1], '除息金額': row[2]} if row else None

    updates = []
    params = []
    new_values = {}
    if remaining_shares is not None:
        updates.append("剩餘股數=?")
        params.append(remaining_shares)
        new_values['剩餘股數'] = remaining_shares
    if dividend_amount is not None:
        updates.append("除息金額=?")
        params.append(dividend_amount)
        new_values['除息金額'] = dividend_amount
    if updates:
        updates.append("updated_at=?")
        params.append(datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
        params.append(code)
        cursor.execute(f'''
            UPDATE stock_metadata SET {", ".join(updates)}
            WHERE 代號=?
        ''', params)
        conn.commit()

        # 記錄變更歷史
        if record_id and new_values:
            log_change_history('UPDATE', 'stock_metadata', record_id, old_values, new_values, None, None, code)
    conn.close()


def close_stock_metadata(code):
    """結清股票"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得舊值
    cursor.execute("SELECT id, 狀態 FROM stock_metadata WHERE 代號=?", (code,))
    row = cursor.fetchone()
    record_id = row[0] if row else None
    old_values = {'狀態': row[1]} if row else None

    cursor.execute('''
        UPDATE stock_metadata SET 狀態='結清', 結清日期=?, updated_at=?
        WHERE 代號=?
    ''', (datetime.now().strftime('%Y-%m-%d'), datetime.now().strftime('%Y-%m-%d %H:%M:%S'), code))
    conn.commit()
    conn.close()

    # 記錄變更歷史
    if record_id:
        log_change_history('UPDATE', 'stock_metadata', record_id, old_values,
                           {'狀態': '結清', '結清日期': datetime.now().strftime('%Y-%m-%d')}, None, None, code)


def reopen_stock_metadata(code):
    """重新啟用股票"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得舊值
    cursor.execute("SELECT id, 狀態, 結清日期 FROM stock_metadata WHERE 代號=?", (code,))
    row = cursor.fetchone()
    record_id = row[0] if row else None
    old_values = {'狀態': row[1], '結清日期': row[2]} if row else None

    cursor.execute('''
        UPDATE stock_metadata SET 狀態='啟用', 結清日期=NULL, updated_at=?
        WHERE 代號=?
    ''', (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), code))
    conn.commit()
    conn.close()

    # 記錄變更歷史
    if record_id:
        log_change_history('UPDATE', 'stock_metadata', record_id, old_values,
                           {'狀態': '啟用', '結清日期': None}, None, None, code)


def delete_stock_metadata_item(code):
    """刪除股票基本資料"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得舊值
    cursor.execute("SELECT id, 股票名稱, 股市, 幣種, 狀態 FROM stock_metadata WHERE 代號=?", (code,))
    row = cursor.fetchone()
    record_id = row[0] if row else None
    old_values = {'代號': code, '股票名稱': row[1], '股市': row[2], '幣種': row[3], '狀態': row[4]} if row else None

    cursor.execute("DELETE FROM stock_metadata WHERE 代號=?", (code,))
    conn.commit()
    conn.close()

    # 記錄變更歷史
    if record_id:
        log_change_history('DELETE', 'stock_metadata', record_id, old_values, None, None, None, code)


# ==================== 股票交易記錄操作 ====================

def load_stock_transactions(start_date=None, end_date=None, name=None, code=None):
    """載入股票交易記錄"""
    if not os.path.exists(DB_FILE):
        return pd.DataFrame()
    conn = get_db_connection()
    query = "SELECT * FROM stock_transactions WHERE 1=1"
    params = []
    if start_date:
        query += " AND 日期 >= ?"
        params.append(start_date)
    if end_date:
        query += " AND 日期 <= ?"
        params.append(end_date)
    if name:
        query += " AND 姓名 = ?"
        params.append(name)
    if code:
        query += " AND 代號 = ?"
        params.append(code)
    query += " ORDER BY 日期 DESC, id DESC"
    try:
        df = pd.read_sql_query(query, conn, params=params)
    except Exception as e:
        print(f"載入股票交易記錄時發生錯誤: {e}")
        df = pd.DataFrame()
    conn.close()
    if not df.empty and '日期' in df.columns:
        df['日期'] = pd.to_datetime(df['日期'], errors='coerce')
    return df


def save_stock_transaction(data, update_linked_bank=True):
    """儲存股票交易記錄

    Args:
        data: 交易資料
        update_linked_bank: 是否自動更新連接銀行賬戶餘額
    """
    conn = get_db_connection()
    cursor = conn.cursor()
    # 計算臺幣金額（價金已經是總金額）
    twd_amount = data['價金'] * data.get('匯率', 1)
    if data['交易類型'] == '賣出':
        twd_amount -= data.get('手續費', 0) + data.get('交易稅', 0)
    else:
        twd_amount += data.get('手續費', 0)

    # 取得價格（單價），若未提供則從價金/股數計算
    unit_price = data.get('價格', data['價金'] / data['股數'] if data['股數'] > 0 else 0)

    cursor.execute('''
        INSERT INTO stock_transactions (日期, 姓名, 機構, 代號, 股票名稱, 交易類型, 股數, 價格, 價金, 幣種, 匯率, 手續費, 交易稅, 臺幣金額, 持有成本, 賣出前股數, 定期定額, 備註)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (data['日期'], data['姓名'], data.get('機構', ''), data['代號'], data.get('股票名稱', ''),
          data['交易類型'], data['股數'], unit_price, data['價金'], data.get('幣種', '臺幣'),
          data.get('匯率', 1), data.get('手續費', 0), data.get('交易稅', 0),
          twd_amount, data.get('持有成本', 0), data.get('賣出前股數', 0),
          1 if data.get('定期定額', False) else 0, data.get('備註', '')))
    record_id = cursor.lastrowid
    conn.commit()

    # 記錄變更歷史
    log_change_history('INSERT', 'stock_transactions', record_id, None, data,
                       data.get('姓名'), data.get('機構'), data.get('交易類型'))

    # 更新連接銀行賬戶餘額（只處理買入/賣出，不處理更新持倉）
    if update_linked_bank and data['交易類型'] in ['買入', '賣出']:
        # 查詢連接銀行賬戶（優先個別股票設定，其次人員預設）
        # 先查個別股票的設定
        cursor.execute("""
            SELECT 連接銀行賬戶 FROM stock_initial_holdings
            WHERE 姓名 = ? AND 代號 = ?
        """, (data['姓名'], data['代號']))
        result = cursor.fetchone()
        linked_bank_id = result[0] if result and result[0] else None

        # 若無個別設定，查人員預設
        if not linked_bank_id:
            cursor.execute("SELECT 預設連接銀行 FROM person_settings WHERE 姓名 = ?", (data['姓名'],))
            result = cursor.fetchone()
            linked_bank_id = result[0] if result and result[0] else None

        if linked_bank_id:
            # 查詢銀行賬戶資訊
            cursor.execute("SELECT 姓名, 機構, 類型, 幣種 FROM asset_metadata WHERE id = ?", (linked_bank_id,))
            bank_info = cursor.fetchone()

            if bank_info:
                bank_name, bank_org, bank_type, bank_currency = bank_info
                # 計算金額變化（買入=支出負數，賣出=收入正數）
                # 包含手續費和交易稅
                total_cost = data['價金'] + data.get('手續費', 0) + data.get('交易稅', 0)
                if data['交易類型'] == '買入':
                    change_amount = -total_cost  # 買入時銀行減少
                    trans_type = '支出'
                else:  # 賣出
                    change_amount = data['價金'] - data.get('手續費', 0) - data.get('交易稅', 0)  # 賣出扣除費用後
                    trans_type = '收入'

                # 插入資產交易記錄
                cursor.execute('''
                    INSERT INTO asset_transactions
                    (asset_id, 日期, 姓名, 機構, 類型, 幣種, 交易類型, 原幣金額, 備註)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', (linked_bank_id, data['日期'], bank_name, bank_org,
                      bank_type, bank_currency, trans_type, change_amount,
                      f"股票{data['交易類型']}: {data.get('股票名稱', data['代號'])} {data['股數']:.0f}股"))
                conn.commit()

    conn.close()


def delete_stock_transaction(trans_id):
    """刪除股票交易記錄"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得舊值
    cursor.execute("SELECT 日期, 姓名, 機構, 代號, 股票名稱, 交易類型, 股數, 價金 FROM stock_transactions WHERE id=?", (trans_id,))
    row = cursor.fetchone()
    old_values = {'日期': row[0], '姓名': row[1], '機構': row[2], '代號': row[3], '股票名稱': row[4], '交易類型': row[5], '股數': row[6], '價金': row[7]} if row else None
    name, inst, type_ = (row[1], row[2], row[5]) if row else (None, None, None)

    cursor.execute("DELETE FROM stock_transactions WHERE id=?", (trans_id,))
    conn.commit()
    conn.close()

    # 記錄變更歷史
    if old_values:
        log_change_history('DELETE', 'stock_transactions', trans_id, old_values, None, name, inst, type_)


def update_stock_transaction(trans_id, data):
    """更新股票交易記錄"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得舊值
    cursor.execute("SELECT 日期, 姓名, 機構, 代號, 股票名稱, 交易類型, 股數, 價金, 幣種, 匯率, 手續費, 交易稅 FROM stock_transactions WHERE id=?", (trans_id,))
    row = cursor.fetchone()
    old_values = {'日期': row[0], '姓名': row[1], '機構': row[2], '代號': row[3], '股票名稱': row[4], '交易類型': row[5], '股數': row[6], '價金': row[7], '幣種': row[8], '匯率': row[9], '手續費': row[10], '交易稅': row[11]} if row else None

    # 計算臺幣金額
    rate = data.get('匯率', 1)
    twd_amount = data['價金'] * rate
    if data['交易類型'] == '賣出':
        twd_amount -= data.get('手續費', 0) + data.get('交易稅', 0)
    else:
        twd_amount += data.get('手續費', 0)

    # 取得價格（單價），若未提供則從價金/股數計算
    unit_price = data.get('價格', data['價金'] / data['股數'] if data['股數'] > 0 else 0)

    cursor.execute('''
        UPDATE stock_transactions SET
            日期=?, 姓名=?, 機構=?, 代號=?, 股票名稱=?, 交易類型=?,
            股數=?, 價格=?, 價金=?, 幣種=?, 匯率=?, 手續費=?, 交易稅=?,
            臺幣金額=?, 持有成本=?, 賣出前股數=?, 定期定額=?, 備註=?
        WHERE id=?
    ''', (data['日期'], data['姓名'], data.get('機構', ''), data['代號'], data.get('股票名稱', ''),
          data['交易類型'], data['股數'], unit_price, data['價金'], data.get('幣種', '臺幣'),
          data.get('匯率', 1), data.get('手續費', 0), data.get('交易稅', 0),
          twd_amount, data.get('持有成本', 0), data.get('賣出前股數', 0),
          1 if data.get('定期定額', False) else 0, data.get('備註', ''),
          trans_id))
    conn.commit()
    conn.close()

    # 記錄變更歷史
    log_change_history('UPDATE', 'stock_transactions', trans_id, old_values, data,
                       data.get('姓名'), data.get('機構'), data.get('交易類型'))


# ==================== 負債基本資料操作 ====================

def load_liability_metadata(include_closed=False):
    """載入負債基本資料"""
    conn = get_db_connection()
    if include_closed:
        df = pd.read_sql_query("SELECT * FROM liability_metadata ORDER BY 姓名, 機構, 負債類型", conn)
    else:
        df = pd.read_sql_query("SELECT * FROM liability_metadata WHERE 狀態='還款中' ORDER BY 姓名, 機構, 負債類型", conn)
    conn.close()
    return df


def save_liability_metadata(data):
    """儲存負債基本資料"""
    conn = get_db_connection()
    cursor = conn.cursor()
    linked_bank = data.get('連接銀行賬戶', None)
    cursor.execute('''
        INSERT INTO liability_metadata (姓名, 機構, 負債類型, 幣種, 原始金額, 利率, 還款方式, 開始日期, 到期日期, 還款日, 每期還款金額, 備註, 連接銀行賬戶, 狀態)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '還款中')
    ''', (data['姓名'], data['機構'], data['負債類型'], data['幣種'],
          data.get('原始金額', 0), data.get('利率', 0), data.get('還款方式', ''),
          data.get('開始日期', ''), data.get('到期日期', ''), data.get('還款日', 1),
          data.get('每期還款金額', 0), data.get('備註', ''), linked_bank))
    conn.commit()
    liability_id = cursor.lastrowid
    conn.close()

    # 記錄變更歷史
    log_change_history('INSERT', 'liability_metadata', liability_id, None, data,
                       data.get('姓名'), data.get('機構'), data.get('負債類型'))
    return liability_id


def update_liability_metadata(liability_id, data):
    """更新負債基本資料"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得舊值
    cursor.execute("SELECT 姓名, 機構, 負債類型, 幣種, 原始金額, 利率 FROM liability_metadata WHERE id=?", (liability_id,))
    row = cursor.fetchone()
    old_values = {'姓名': row[0], '機構': row[1], '負債類型': row[2], '幣種': row[3], '原始金額': row[4], '利率': row[5]} if row else None

    cursor.execute('''
        UPDATE liability_metadata SET 姓名=?, 機構=?, 負債類型=?, 幣種=?, 原始金額=?, 利率=?,
        還款方式=?, 開始日期=?, 到期日期=?, 還款日=?, 每期還款金額=?, 備註=?, 連接銀行賬戶=?, updated_at=?
        WHERE id=?
    ''', (data['姓名'], data['機構'], data['負債類型'], data['幣種'],
          data.get('原始金額', 0), data.get('利率', 0), data.get('還款方式', ''),
          data.get('開始日期', ''), data.get('到期日期', ''), data.get('還款日', 1),
          data.get('每期還款金額', 0), data.get('備註', ''), data.get('連接銀行賬戶'),
          datetime.now().strftime('%Y-%m-%d %H:%M:%S'), liability_id))
    conn.commit()
    conn.close()

    # 記錄變更歷史
    log_change_history('UPDATE', 'liability_metadata', liability_id, old_values, data,
                       data.get('姓名'), data.get('機構'), data.get('負債類型'))


def update_liability_linked_bank(liability_id, asset_id):
    """更新負債連接銀行賬戶"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得舊值
    cursor.execute("SELECT 姓名, 機構, 負債類型, 連接銀行賬戶 FROM liability_metadata WHERE id=?", (liability_id,))
    row = cursor.fetchone()
    old_values = {'連接銀行賬戶': row[3]} if row else None
    name, inst, type_ = (row[0], row[1], row[2]) if row else (None, None, None)

    cursor.execute('''
        UPDATE liability_metadata SET 連接銀行賬戶=?, updated_at=?
        WHERE id=?
    ''', (asset_id, datetime.now().strftime('%Y-%m-%d %H:%M:%S'), liability_id))
    conn.commit()
    conn.close()

    # 記錄變更歷史
    log_change_history('UPDATE', 'liability_metadata', liability_id, old_values,
                       {'連接銀行賬戶': asset_id}, name, inst, type_)


def get_liability_linked_bank(liability_id):
    """取得負債連接銀行賬戶"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT 連接銀行賬戶 FROM liability_metadata WHERE id = ?", (liability_id,))
    result = cursor.fetchone()
    conn.close()
    return result[0] if result and result[0] else None


def save_liability_payment(data, update_linked_bank=True):
    """儲存負債還款記錄並更新連接銀行賬戶

    Args:
        data: 還款資料 (liability_id, 日期, 還款金額, 本金, 利息, 備註)
        update_linked_bank: 是否自動從連接銀行賬戶扣款
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    # 儲存還款記錄到 personal_loan_payments 表（如果是民間借貸）
    # 或更新 liabilities 表的已還本金/已付利息

    liability_id = data['liability_id']
    payment_date = data['日期']
    payment_amount = data['還款金額']
    principal = data.get('本金', 0)
    interest = data.get('利息', 0)
    memo = data.get('備註', '')

    # 更新負債記錄的已還本金和已付利息
    cursor.execute("""
        SELECT 姓名, 機構, 負債類型, 幣種, 連接銀行賬戶 FROM liability_metadata WHERE id = ?
    """, (liability_id,))
    liability_info = cursor.fetchone()

    if liability_info:
        姓名, 機構, 負債類型, 幣種, linked_bank_id = liability_info

        # 更新連接銀行賬戶餘額
        if update_linked_bank and linked_bank_id:
            cursor.execute("SELECT 姓名, 機構, 類型, 幣種 FROM asset_metadata WHERE id = ?", (linked_bank_id,))
            bank_info = cursor.fetchone()

            if bank_info:
                bank_name, bank_org, bank_type, bank_currency = bank_info
                # 還款 = 銀行支出
                cursor.execute('''
                    INSERT INTO asset_transactions
                    (asset_id, 日期, 姓名, 機構, 類型, 幣種, 交易類型, 原幣金額, 備註)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', (linked_bank_id, payment_date, bank_name, bank_org,
                      bank_type, bank_currency, '支出', -payment_amount,
                      f"負債還款: {機構}-{負債類型} {memo}"))

    conn.commit()
    conn.close()
    return True


def get_liability_last_payment(liability_id):
    """取得負債最近一次還款日期和金額"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得負債資訊
    cursor.execute("SELECT 機構, 負債類型, 連接銀行賬戶 FROM liability_metadata WHERE id = ?", (liability_id,))
    liability_info = cursor.fetchone()

    if not liability_info or not liability_info[2]:
        conn.close()
        return None

    機構, 負債類型, linked_bank_id = liability_info

    # 查詢該銀行帳戶中與此負債相關的最近還款記錄
    cursor.execute("""
        SELECT 日期, ABS(原幣金額) as 金額
        FROM asset_transactions
        WHERE asset_id = ? AND 備註 LIKE ?
        ORDER BY 日期 DESC, id DESC
        LIMIT 1
    """, (linked_bank_id, f"負債還款: {機構}-{負債類型}%"))

    result = cursor.fetchone()
    conn.close()

    if result:
        return {'日期': result[0], '金額': result[1]}
    return None


def get_all_liability_payments_summary():
    """取得所有負債的還款摘要（最近還款日期、累計欠繳月數）"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 取得所有進行中的負債（包含開始日期）
    cursor.execute("""
        SELECT id, 姓名, 機構, 負債類型, 連接銀行賬戶, 還款日, 每期還款金額, 開始日期
        FROM liability_metadata
        WHERE 狀態 = '還款中'
    """)
    liabilities = cursor.fetchall()

    result = []
    today = datetime.now()

    for liability in liabilities:
        liability_id, 姓名, 機構, 負債類型, linked_bank_id, 還款日, 每期還款金額, 開始日期 = liability

        last_payment = None
        total_payments = 0  # 實際已繳次數

        if linked_bank_id:
            # 查詢最近一次還款
            cursor.execute("""
                SELECT 日期, ABS(原幣金額) as 金額
                FROM asset_transactions
                WHERE asset_id = ? AND 備註 LIKE ?
                ORDER BY 日期 DESC, id DESC
                LIMIT 1
            """, (linked_bank_id, f"負債還款: {機構}-{負債類型}%"))
            payment_result = cursor.fetchone()
            if payment_result:
                last_payment = {'日期': payment_result[0], '金額': payment_result[1]}

            # 統計總共繳款次數
            cursor.execute("""
                SELECT COUNT(*) FROM asset_transactions
                WHERE asset_id = ? AND 備註 LIKE ?
            """, (linked_bank_id, f"負債還款: {機構}-{負債類型}%"))
            count_result = cursor.fetchone()
            total_payments = count_result[0] if count_result else 0

        # 計算應繳月數（從開始日期到今天）
        expected_months = 0
        if 開始日期:
            try:
                if isinstance(開始日期, str):
                    start_date = datetime.strptime(開始日期, '%Y-%m-%d')
                else:
                    start_date = 開始日期

                # 計算月份差
                months_diff = (today.year - start_date.year) * 12 + (today.month - start_date.month)

                # 如果今天已經過了還款日，本月也需要繳
                還款日_num = 還款日 or 1
                if today.day >= 還款日_num:
                    expected_months = months_diff + 1
                else:
                    expected_months = months_diff

                # 確保不會是負數（開始日期在未來）
                expected_months = max(0, expected_months)
            except Exception as e:
                print(f"計算負債 {姓名}/{機構} 應繳月數時發生錯誤: {e}")
                expected_months = 0

        # 計算欠繳月數
        unpaid_months = max(0, expected_months - total_payments)

        result.append({
            'id': liability_id,
            '姓名': 姓名,
            '機構': 機構,
            '負債類型': 負債類型,
            '連接銀行賬戶': linked_bank_id,
            '還款日': 還款日,
            '每期還款金額': 每期還款金額,
            '開始日期': 開始日期,
            '最近還款': last_payment,
            '實際繳款次數': total_payments,
            '應繳月數': expected_months,
            '欠繳月數': unpaid_months
        })

    conn.close()
    return result


def close_liability_metadata(liability_id):
    """結清負債（標記為已結清）"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
        UPDATE liability_metadata SET 狀態='已結清', 結清日期=?, updated_at=?
        WHERE id=?
    ''', (datetime.now().strftime('%Y-%m-%d'), datetime.now().strftime('%Y-%m-%d %H:%M:%S'), liability_id))
    conn.commit()
    conn.close()


def reopen_liability_metadata(liability_id):
    """重新啟用已結清的負債"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
        UPDATE liability_metadata SET 狀態='還款中', 結清日期=NULL, updated_at=?
        WHERE id=?
    ''', (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), liability_id))
    conn.commit()
    conn.close()


def delete_liability_metadata(liability_id):
    """永久刪除負債基本資料"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM liabilities WHERE liability_id=?", (liability_id,))
    cursor.execute("DELETE FROM liability_metadata WHERE id=?", (liability_id,))
    conn.commit()
    conn.close()


# ==================== 負債盤點記錄操作 ====================

def load_liabilities():
    """載入負債盤點記錄"""
    if not os.path.exists(DB_FILE):
        return pd.DataFrame()
    conn = get_db_connection()
    df = pd.read_sql_query("""
        SELECT l.*, m.原始金額, m.利率, m.還款方式, m.開始日期 as 貸款開始日, m.到期日期, m.每期還款金額, m.備註, m.狀態 as 負債狀態
        FROM liabilities l
        LEFT JOIN liability_metadata m ON l.liability_id = m.id
        ORDER BY l.日期 DESC, l.id
    """, conn)
    conn.close()
    if not df.empty and '日期' in df.columns:
        df['日期'] = pd.to_datetime(df['日期'], errors='coerce')
    return df


def get_latest_liability_snapshot_date():
    """取得最新負債盤點日期"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT MAX(日期) FROM liabilities")
    result = cursor.fetchone()[0]
    conn.close()
    return result


def get_liability_snapshot_by_date(date_str):
    """取得指定日期的負債盤點資料"""
    conn = get_db_connection()
    df = pd.read_sql_query("""
        SELECT l.*, m.原始金額, m.利率, m.還款方式, m.備註
        FROM liabilities l
        LEFT JOIN liability_metadata m ON l.liability_id = m.id
        WHERE l.日期 = ?
        ORDER BY l.姓名, l.機構, l.負債類型
    """, conn, params=(date_str,))
    conn.close()
    if not df.empty and '日期' in df.columns:
        df['日期'] = pd.to_datetime(df['日期'], errors='coerce')
    return df


def save_liability_record(data):
    """儲存單筆負債盤點記錄"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO liabilities (liability_id, 姓名, 機構, 負債類型, 幣種, 日期, 匯率, 剩餘本金, 臺幣金額, 已還本金, 已付利息)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (data.get('liability_id'), data['姓名'], data['機構'], data['負債類型'], data['幣種'],
          data['日期'], data['匯率'], data['剩餘本金'], data['臺幣金額'],
          data.get('已還本金', 0), data.get('已付利息', 0)))
    conn.commit()
    conn.close()


def save_batch_liability_records(records):
    """批量儲存負債盤點記錄"""
    conn = get_db_connection()
    cursor = conn.cursor()
    for data in records:
        cursor.execute('''
            INSERT INTO liabilities (liability_id, 姓名, 機構, 負債類型, 幣種, 日期, 匯率, 剩餘本金, 臺幣金額, 已還本金, 已付利息)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (data.get('liability_id'), data['姓名'], data['機構'], data['負債類型'], data['幣種'],
              data['日期'], data['匯率'], data['剩餘本金'], data['臺幣金額'],
              data.get('已還本金', 0), data.get('已付利息', 0)))
    conn.commit()
    conn.close()


def update_liability_record(record_id, data):
    """更新負債盤點記錄"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
        UPDATE liabilities SET 剩餘本金=?, 臺幣金額=?, 匯率=?, 已還本金=?, 已付利息=?
        WHERE id=?
    ''', (data['剩餘本金'], data['臺幣金額'], data['匯率'],
          data.get('已還本金', 0), data.get('已付利息', 0), record_id))
    conn.commit()
    conn.close()


def delete_liability_record(record_id):
    """刪除單筆負債盤點記錄"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM liabilities WHERE id=?", (record_id,))
    conn.commit()
    conn.close()


def delete_liability_snapshot_by_date(date_str):
    """刪除指定日期的所有負債盤點記錄"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM liabilities WHERE 日期=?", (date_str,))
    conn.commit()
    conn.close()


def copy_liability_snapshot(from_date, to_date, config):
    """複製負債盤點資料到新日期"""
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT liability_id, 姓名, 機構, 負債類型, 幣種, 剩餘本金, 已還本金, 已付利息
        FROM liabilities WHERE 日期 = ?
    """, (from_date,))
    source_records = cursor.fetchall()

    for record in source_records:
        liability_id, 姓名, 機構, 負債類型, 幣種, 剩餘本金, 已還本金, 已付利息 = record
        匯率 = get_rate_for_date(config, to_date, 幣種)
        臺幣金額 = 剩餘本金 * 匯率 if 剩餘本金 else 0

        cursor.execute('''
            INSERT INTO liabilities (liability_id, 姓名, 機構, 負債類型, 幣種, 日期, 匯率, 剩餘本金, 臺幣金額, 已還本金, 已付利息)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (liability_id, 姓名, 機構, 負債類型, 幣種, to_date, 匯率, 剩餘本金, 臺幣金額, 已還本金, 已付利息))

    conn.commit()
    conn.close()
    return len(source_records)


def get_total_liabilities_by_date(date_str):
    """取得指定日期的總負債金額"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT SUM(臺幣金額) FROM liabilities WHERE 日期 = ?", (date_str,))
    result = cursor.fetchone()[0]
    conn.close()
    return result or 0


# ==================== 股票初始持倉操作 ====================

def load_stock_initial_holdings(name=None):
    """載入股票初始持倉"""
    conn = get_db_connection()
    query = "SELECT * FROM stock_initial_holdings"
    params = []
    if name:
        query += " WHERE 姓名 = ?"
        params.append(name)
    query += " ORDER BY 姓名, 代號"
    df = pd.read_sql_query(query, conn, params=params if params else None)
    conn.close()
    return df


def get_initial_holding(name, code):
    """取得特定股票的初始持倉"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT 股數, 成本單價, 總成本, 基準日期, 股票名稱, 幣種, 機構
        FROM stock_initial_holdings
        WHERE 姓名 = ? AND 代號 = ?
    """, (name, code))
    result = cursor.fetchone()
    conn.close()
    if result:
        return {
            '股數': result[0],
            '成本單價': result[1],
            '總成本': result[2],
            '基準日期': result[3],
            '股票名稱': result[4],
            '幣種': result[5],
            '機構': result[6] or ''
        }
    return None


def save_initial_holding(data):
    """儲存股票初始持倉（新增或更新）"""
    conn = get_db_connection()
    cursor = conn.cursor()
    linked_bank = data.get('連接銀行賬戶', None)
    cursor.execute('''
        INSERT OR REPLACE INTO stock_initial_holdings (姓名, 代號, 股票名稱, 機構, 幣種, 股數, 成本單價, 總成本, 基準日期, 連接銀行賬戶)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (data['姓名'], data['代號'], data.get('股票名稱', ''), data.get('機構', ''),
          data.get('幣種', '臺幣'), data['股數'], data['成本單價'], data['總成本'], data['基準日期'], linked_bank))
    conn.commit()
    conn.close()


def delete_initial_holding(name, code):
    """刪除股票初始持倉"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM stock_initial_holdings WHERE 姓名 = ? AND 代號 = ?", (name, code))
    conn.commit()
    conn.close()


def update_holding_broker(name, code, broker):
    """更新股票持倉的機構"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE stock_initial_holdings
        SET 機構 = ?
        WHERE 姓名 = ? AND 代號 = ?
    """, (broker, name, code))
    conn.commit()
    conn.close()


def update_holding_linked_bank(name, code, asset_id):
    """更新股票持倉的連接銀行賬戶"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE stock_initial_holdings
        SET 連接銀行賬戶 = ?
        WHERE 姓名 = ? AND 代號 = ?
    """, (asset_id, name, code))
    conn.commit()
    conn.close()


def get_holding_linked_bank(name, code):
    """取得股票持倉的連接銀行賬戶（優先個別設定，其次使用人員預設）"""
    conn = get_db_connection()
    cursor = conn.cursor()
    # 先查個別股票的設定
    cursor.execute("""
        SELECT 連接銀行賬戶 FROM stock_initial_holdings
        WHERE 姓名 = ? AND 代號 = ?
    """, (name, code))
    result = cursor.fetchone()
    if result and result[0]:
        conn.close()
        return result[0]
    # 若無個別設定，查人員預設
    cursor.execute("""
        SELECT 預設連接銀行 FROM person_settings
        WHERE 姓名 = ?
    """, (name,))
    result = cursor.fetchone()
    conn.close()
    return result[0] if result and result[0] else None


# ==================== 人員設定操作 ====================

def get_person_default_bank(name):
    """取得人員預設連接銀行賬戶"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT 預設連接銀行 FROM person_settings WHERE 姓名 = ?", (name,))
    result = cursor.fetchone()
    conn.close()
    return result[0] if result and result[0] else None


def set_person_default_bank(name, asset_id):
    """設定人員預設連接銀行賬戶"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO person_settings (姓名, 預設連接銀行, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(姓名) DO UPDATE SET 預設連接銀行 = ?, updated_at = ?
    ''', (name, asset_id, datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
          asset_id, datetime.now().strftime('%Y-%m-%d %H:%M:%S')))
    conn.commit()
    conn.close()


# ==================== 股票每日收盤價操作 ====================

def load_daily_prices(code=None, start_date=None, end_date=None):
    """載入每日收盤價"""
    conn = get_db_connection()
    query = "SELECT * FROM stock_daily_prices WHERE 1=1"
    params = []
    if code:
        query += " AND 代號 = ?"
        params.append(code)
    if start_date:
        query += " AND 日期 >= ?"
        params.append(start_date)
    if end_date:
        query += " AND 日期 <= ?"
        params.append(end_date)
    query += " ORDER BY 代號, 日期 DESC"
    df = pd.read_sql_query(query, conn, params=params if params else None)
    conn.close()
    return df


def get_closing_price(code, date):
    """
    取得指定日期的收盤價
    優先從 stock_daily_prices 表獲取，若無則返回 None
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    # 精確日期匹配
    cursor.execute("""
        SELECT 收盤價 FROM stock_daily_prices
        WHERE 代號 = ? AND 日期 = ?
    """, (code, date))
    result = cursor.fetchone()

    if result:
        conn.close()
        return result[0]

    # 若無精確匹配，找最近的歷史價格（不超過目標日期）
    cursor.execute("""
        SELECT 收盤價, 日期 FROM stock_daily_prices
        WHERE 代號 = ? AND 日期 <= ?
        ORDER BY 日期 DESC
        LIMIT 1
    """, (code, date))
    result = cursor.fetchone()
    conn.close()

    return result[0] if result else None


def get_latest_closing_price(code):
    """取得最新收盤價"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT 收盤價, 日期 FROM stock_daily_prices
        WHERE 代號 = ?
        ORDER BY 日期 DESC
        LIMIT 1
    """, (code,))
    result = cursor.fetchone()
    conn.close()
    return {'收盤價': result[0], '日期': result[1]} if result else None


def save_closing_price(code, date, price, source='manual'):
    """儲存收盤價（新增或更新）"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT OR REPLACE INTO stock_daily_prices (代號, 日期, 收盤價, 來源)
        VALUES (?, ?, ?, ?)
    ''', (code, date, price, source))
    conn.commit()
    conn.close()


def save_batch_closing_prices(prices):
    """批量儲存收盤價"""
    conn = get_db_connection()
    cursor = conn.cursor()
    for p in prices:
        cursor.execute('''
            INSERT OR REPLACE INTO stock_daily_prices (代號, 日期, 收盤價, 來源)
            VALUES (?, ?, ?, ?)
        ''', (p['代號'], p['日期'], p['收盤價'], p.get('來源', 'manual')))
    conn.commit()
    conn.close()


def delete_closing_price(code, date):
    """刪除收盤價"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("DELETE FROM stock_daily_prices WHERE 代號 = ? AND 日期 = ?", (code, date))
    conn.commit()
    conn.close()


# ==================== 持倉計算引擎 ====================

def calculate_holdings_at_date(name, code, target_date):
    """
    計算指定日期的持倉狀態

    算法：
    1. 首先查找最新的「更新」記錄（在 target_date 當天或之前）
    2. 如果有「更新」記錄，以該記錄的股數和成本為基準
    3. 如果沒有「更新」記錄，查找初始持倉
    4. 從基準日期之後到 target_date 之間，應用買入/賣出交易
    5. 返回：股數、總成本、平均成本

    注意：刪除交易記錄後，系統會自動重新計算正確的持有成本
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    # 檢查資料表結構（相容舊版價格欄位）
    cursor.execute("PRAGMA table_info(stock_transactions)")
    columns = [col[1] for col in cursor.fetchall()]

    if '價金' in columns and '價格' in columns:
        amount_expr = "COALESCE(價金, 股數 * 價格)"
    elif '價金' in columns:
        amount_expr = "價金"
    else:
        amount_expr = "股數 * 價格"

    # Step 1: 查找最新的「更新」記錄
    cursor.execute(f"""
        SELECT 股數, 持有成本, 日期
        FROM stock_transactions
        WHERE 姓名 = ? AND 代號 = ? AND 交易類型 = '更新' AND 日期 <= ?
        ORDER BY 日期 DESC, id DESC LIMIT 1
    """, (name, code, target_date))
    latest_update = cursor.fetchone()

    # 獲取股票名稱和幣種
    cursor.execute("SELECT 股票名稱, 幣種 FROM stock_metadata WHERE 代號 = ?", (code,))
    meta_row = cursor.fetchone()
    stock_name = meta_row[0] if meta_row else ''
    currency = meta_row[1] if meta_row else '臺幣'

    # 先獲取初始持倉資料（用於取得機構）
    initial = get_initial_holding(name, code)
    broker = initial.get('機構', '') if initial else ''

    if latest_update:
        # 有「更新」記錄，以此為基準
        shares = latest_update[0] or 0
        total_cost = latest_update[1] or 0
        base_date = latest_update[2]
    else:
        # 沒有「更新」記錄，查找初始持倉
        if initial:
            shares = initial['股數']
            total_cost = initial['總成本']
            base_date = initial['基準日期']
            currency = initial['幣種']
            stock_name = initial['股票名稱']
        else:
            # 無初始持倉，從0開始
            shares = 0
            total_cost = 0
            base_date = '1900-01-01'

    # Step 2: 獲取 base_date 之後到 target_date 之間的交易記錄（不含「更新」類型）
    cursor.execute(f"""
        SELECT 交易類型, 股數, {amount_expr} as 價金, 持有成本, 手續費, 交易稅, 日期
        FROM stock_transactions
        WHERE 姓名 = ? AND 代號 = ? AND 日期 > ? AND 日期 <= ? AND 交易類型 != '更新'
        ORDER BY 日期 ASC, id ASC
    """, (name, code, base_date, target_date))
    transactions = cursor.fetchall()
    conn.close()

    # Step 3: 應用交易
    for trans in transactions:
        trans_type, trans_shares, trans_amount, holding_cost, fee, tax, trans_date = trans

        if trans_type == '買入':
            # 買入：股數增加，成本增加（價金 + 手續費）
            shares += trans_shares
            total_cost += (trans_amount or 0) + (fee or 0)
        elif trans_type == '賣出':
            # 賣出：股數減少，成本按比例減少
            # 不使用交易記錄中的「持有成本」，這樣刪除交易後會自動重算
            if shares > 0 and trans_shares > 0:
                avg_cost = total_cost / shares
                sell_cost = trans_shares * avg_cost
                shares -= trans_shares
                total_cost -= sell_cost
                if total_cost < 0:
                    total_cost = 0
            else:
                shares -= trans_shares
                if shares <= 0:
                    shares = 0
                    total_cost = 0

    # 計算平均成本
    avg_cost = total_cost / shares if shares > 0 else 0

    return {
        '姓名': name,
        '代號': code,
        '股票名稱': stock_name,
        '機構': broker,
        '幣種': currency,
        '股數': shares,
        '總成本': total_cost,
        '平均成本': avg_cost,
        '計算日期': target_date
    }


def calculate_all_holdings_at_date(target_date, name=None):
    """
    計算指定日期的所有持倉狀態

    Args:
        target_date: 目標日期
        name: 可選，指定姓名篩選

    Returns:
        DataFrame 包含所有持倉
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    # 收集所有可能的（姓名, 代號）組合
    # 來源1：初始持倉
    query1 = "SELECT DISTINCT 姓名, 代號 FROM stock_initial_holdings"
    if name:
        query1 += f" WHERE 姓名 = ?"
        cursor.execute(query1, (name,))
    else:
        cursor.execute(query1)
    holdings_pairs = set(cursor.fetchall())

    # 來源2：交易記錄（可能有初始持倉之外的股票）
    query2 = "SELECT DISTINCT 姓名, 代號 FROM stock_transactions WHERE 日期 <= ?"
    if name:
        query2 += " AND 姓名 = ?"
        cursor.execute(query2, (target_date, name))
    else:
        cursor.execute(query2, (target_date,))
    trans_pairs = set(cursor.fetchall())

    conn.close()

    all_pairs = holdings_pairs.union(trans_pairs)

    # 計算每個組合的持倉
    results = []
    for pair_name, pair_code in all_pairs:
        if pair_name and pair_code:
            holding = calculate_holdings_at_date(pair_name, pair_code, target_date)
            if holding['股數'] > 0:  # 只返回有持倉的
                results.append(holding)

    return pd.DataFrame(results) if results else pd.DataFrame()


def calculate_portfolio_value(name, target_date, config=None):
    """
    計算指定日期的持倉總市值

    Args:
        name: 姓名
        target_date: 目標日期
        config: 設定檔（用於匯率）

    Returns:
        dict 包含總成本、總市值、損益等
    """
    holdings_df = calculate_all_holdings_at_date(target_date, name)

    if holdings_df.empty:
        return {
            '姓名': name,
            '日期': target_date,
            '總成本': 0,
            '總市值': 0,
            '損益': 0,
            '損益率': 0,
            '持股明細': []
        }

    total_cost = 0
    total_value = 0
    details = []

    for _, row in holdings_df.iterrows():
        code = row['代號']
        shares = row['股數']
        cost = row['總成本']
        currency = row['幣種']

        # 獲取收盤價
        price = get_closing_price(code, target_date)
        market_value = shares * price if price else 0

        # 匯率換算
        rate = 1
        if config and currency != '臺幣':
            rate = get_rate_for_date(config, target_date, currency)

        twd_cost = cost * rate
        twd_value = market_value * rate

        total_cost += twd_cost
        total_value += twd_value

        details.append({
            '代號': code,
            '股票名稱': row['股票名稱'],
            '幣種': currency,
            '股數': shares,
            '平均成本': row['平均成本'],
            '市價': price,
            '成本': cost,
            '市值': market_value,
            '臺幣成本': twd_cost,
            '臺幣市值': twd_value,
            '損益': twd_value - twd_cost,
            '損益率': ((twd_value - twd_cost) / twd_cost * 100) if twd_cost > 0 else 0
        })

    profit = total_value - total_cost
    profit_rate = (profit / total_cost * 100) if total_cost > 0 else 0

    return {
        '姓名': name,
        '日期': target_date,
        '總成本': total_cost,
        '總市值': total_value,
        '損益': profit,
        '損益率': profit_rate,
        '持股明細': details
    }


# ==================== 交易決策分析 ====================

def analyze_transaction_impact(trans_id):
    """
    分析單筆交易的影響

    計算如果這筆交易沒有執行，現在的持倉會是什麼狀態
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    # 檢查資料表結構
    cursor.execute("PRAGMA table_info(stock_transactions)")
    columns = [col[1] for col in cursor.fetchall()]

    # 獲取這筆交易的資訊（相容舊版價格欄位）
    if '價金' in columns and '價格' in columns:
        cursor.execute("""
            SELECT 日期, 姓名, 代號, 股票名稱, 交易類型, 股數,
                   COALESCE(價金, 股數 * 價格) as 價金, 幣種, 匯率
            FROM stock_transactions WHERE id = ?
        """, (trans_id,))
    elif '價金' in columns:
        cursor.execute("""
            SELECT 日期, 姓名, 代號, 股票名稱, 交易類型, 股數, 價金, 幣種, 匯率
            FROM stock_transactions WHERE id = ?
        """, (trans_id,))
    else:
        cursor.execute("""
            SELECT 日期, 姓名, 代號, 股票名稱, 交易類型, 股數, 股數 * 價格 as 價金, 幣種, 匯率
            FROM stock_transactions WHERE id = ?
        """, (trans_id,))
    trans = cursor.fetchone()
    conn.close()

    if not trans:
        return None

    日期, 姓名, 代號, 股票名稱, 交易類型, 股數, 價金, 幣種, 匯率 = trans

    # 確保價金有值
    if 價金 is None:
        價金 = 0

    # 計算今天的實際持倉
    today = datetime.now().strftime('%Y-%m-%d')
    actual_holding = calculate_holdings_at_date(姓名, 代號, today)

    # 計算假設沒有這筆交易的持倉
    hypothetical_shares = actual_holding['股數']
    hypothetical_cost = actual_holding['總成本']

    if 交易類型 == '買入':
        # 如果沒買入，股數和成本都會減少
        hypothetical_shares -= 股數
        hypothetical_cost -= 價金
    elif 交易類型 == '賣出':
        # 如果沒賣出，股數會增加
        hypothetical_shares += 股數
        # 成本需要重新計算（這裡簡化處理）

    # 獲取當前價格
    current_price = get_closing_price(代號, today) or 0

    actual_value = actual_holding['股數'] * current_price
    hypothetical_value = hypothetical_shares * current_price

    # 計算交易單價
    交易單價 = 價金 / 股數 if 股數 > 0 else 0

    # 計算該筆交易的損益分析
    if 交易類型 == '買入':
        # 買入後股價變化 = (現價 - 買入價) × 股數
        交易損益 = (current_price - 交易單價) * 股數
        損益說明 = "帳面獲利" if 交易損益 >= 0 else "帳面虧損"
    else:  # 賣出
        # 賣出的機會成本 = (現價 - 賣出價) × 股數
        # 正數表示：如果沒賣會多賺（賣錯了）
        # 負數表示：賣出避免了損失（賣對了）
        交易損益 = (current_price - 交易單價) * 股數
        if 交易損益 > 0:
            損益說明 = "錯過的漲幅"
        elif 交易損益 < 0:
            損益說明 = "避免的損失"
        else:
            損益說明 = "持平"

    return {
        '交易id': trans_id,
        '交易日期': 日期,
        '交易類型': 交易類型,
        '交易股數': 股數,
        '交易價金': 價金,
        '交易單價': 交易單價,
        '股票代號': 代號,
        '股票名稱': 股票名稱,
        '實際股數': actual_holding['股數'],
        '假設股數': hypothetical_shares,
        '當前股價': current_price,
        '交易損益': 交易損益,
        '損益說明': 損益說明,
        '實際市值': actual_value,
        '假設市值': hypothetical_value,
        '差異': actual_value - hypothetical_value,
        # 決策評價基於該筆交易本身
        # 買入：現價 > 買價 = 正確（股票漲了）
        # 賣出：現價 < 賣價 = 正確（避免了下跌）
        '決策評價': '正確' if (交易類型 == '買入' and 交易損益 >= 0) or
                        (交易類型 == '賣出' and 交易損益 <= 0) else '待檢討'
    }


def calculate_sell_profit(trans_id):
    """
    計算單筆賣出交易的獲利/虧損

    獲利 = 賣出收入 - 賣出成本（從持有成本欄位）
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT 日期, 姓名, 代號, 股票名稱, 股數, 價金, 持有成本, 手續費, 交易稅, 幣種, 匯率
        FROM stock_transactions
        WHERE id = ? AND 交易類型 = '賣出'
    """, (trans_id,))
    trans = cursor.fetchone()
    conn.close()

    if not trans:
        return None

    日期, 姓名, 代號, 股票名稱, 股數, 價金, 持有成本, 手續費, 交易稅, 幣種, 匯率 = trans

    # 賣出收入（扣除費用）
    sell_income = 價金 - (手續費 or 0) - (交易稅 or 0)

    # 賣出成本（使用持有成本欄位記錄的賣出前成本 - 賣出後持有成本）
    # 這裡簡化：假設持有成本欄位是賣出後的剩餘成本
    # 實際的賣出成本需要從交易前後的成本差計算

    return {
        '交易id': trans_id,
        '交易日期': 日期,
        '股票代號': 代號,
        '股票名稱': 股票名稱,
        '賣出股數': 股數,
        '賣出價金': 價金,
        '手續費': 手續費 or 0,
        '交易稅': 交易稅 or 0,
        '淨收入': sell_income,
        '幣種': 幣種,
        '匯率': 匯率
    }


def get_profit_summary_by_stock(name=None, start_date=None, end_date=None):
    """
    取得各股票的獲利匯總（包含初始持倉）
    """
    conn = get_db_connection()
    cursor = conn.cursor()

    # 檢查資料表結構（相容舊版價格欄位）
    cursor.execute("PRAGMA table_info(stock_transactions)")
    columns = [col[1] for col in cursor.fetchall()]

    if '價金' in columns and '價格' in columns:
        amount_expr = "COALESCE(價金, 股數 * 價格)"
    elif '價金' in columns:
        amount_expr = "價金"
    else:
        amount_expr = "股數 * 價格"

    # 查詢交易記錄
    query = f"""
        SELECT 姓名, 代號, 股票名稱,
               SUM(CASE WHEN 交易類型='買入' THEN 股數 ELSE 0 END) as 交易買入股數,
               SUM(CASE WHEN 交易類型='賣出' THEN 股數 ELSE 0 END) as 總賣出股數,
               SUM(CASE WHEN 交易類型='買入' THEN {amount_expr} + COALESCE(手續費, 0) ELSE 0 END) as 交易買入成本,
               SUM(CASE WHEN 交易類型='賣出' THEN {amount_expr} - COALESCE(手續費, 0) - COALESCE(交易稅, 0) ELSE 0 END) as 總賣出收入
        FROM stock_transactions
        WHERE 1=1
    """
    params = []

    if name:
        query += " AND 姓名 = ?"
        params.append(name)
    if start_date:
        query += " AND 日期 >= ?"
        params.append(start_date)
    if end_date:
        query += " AND 日期 <= ?"
        params.append(end_date)

    query += " GROUP BY 姓名, 代號, 股票名稱"

    trans_df = pd.read_sql_query(query, conn, params=params if params else None)

    # 查詢初始持倉
    init_query = "SELECT 姓名, 代號, 股票名稱, 股數 as 初始股數, 總成本 as 初始成本 FROM stock_initial_holdings WHERE 1=1"
    init_params = []
    if name:
        init_query += " AND 姓名 = ?"
        init_params.append(name)

    init_df = pd.read_sql_query(init_query, conn, params=init_params if init_params else None)
    conn.close()

    # 合併交易記錄和初始持倉
    if trans_df.empty and init_df.empty:
        return pd.DataFrame()

    if trans_df.empty:
        # 只有初始持倉，沒有交易
        result_df = init_df.copy()
        result_df['交易買入股數'] = 0
        result_df['總賣出股數'] = 0
        result_df['交易買入成本'] = 0
        result_df['總賣出收入'] = 0
    elif init_df.empty:
        # 只有交易，沒有初始持倉
        result_df = trans_df.copy()
        result_df['初始股數'] = 0
        result_df['初始成本'] = 0
    else:
        # 合併
        result_df = pd.merge(
            trans_df, init_df,
            on=['姓名', '代號'],
            how='outer',
            suffixes=('', '_init')
        )
        # 填充空值
        result_df['交易買入股數'] = result_df['交易買入股數'].fillna(0)
        result_df['總賣出股數'] = result_df['總賣出股數'].fillna(0)
        result_df['交易買入成本'] = result_df['交易買入成本'].fillna(0)
        result_df['總賣出收入'] = result_df['總賣出收入'].fillna(0)
        result_df['初始股數'] = result_df['初始股數'].fillna(0)
        result_df['初始成本'] = result_df['初始成本'].fillna(0)
        # 使用交易記錄的股票名稱，若無則用初始持倉的
        if '股票名稱_init' in result_df.columns:
            result_df['股票名稱'] = result_df['股票名稱'].fillna(result_df['股票名稱_init'])
            result_df = result_df.drop(columns=['股票名稱_init'])

    # 計算總買入股數和總買入成本（包含初始持倉）
    result_df['總買入股數'] = result_df['初始股數'] + result_df['交易買入股數']
    result_df['總買入成本'] = result_df['初始成本'] + result_df['交易買入成本']

    # 按代號和股票名稱分組（移除姓名維度）
    final_df = result_df.groupby(['代號', '股票名稱']).agg({
        '總買入股數': 'sum',
        '總賣出股數': 'sum',
        '總買入成本': 'sum',
        '總賣出收入': 'sum'
    }).reset_index()

    return final_df


# ==================== 民間借貸管理 ====================

def load_personal_loans(include_closed=False, loan_type=None, person=None):
    """載入民間借貸記錄"""
    conn = get_db_connection()
    query = "SELECT * FROM personal_loans WHERE 1=1"
    params = []

    if not include_closed:
        query += " AND 狀態 = '進行中'"
    if loan_type:
        query += " AND 借貸類型 = ?"
        params.append(loan_type)
    if person:
        query += " AND (對方姓名 = ? OR 己方姓名 = ?)"
        params.append(person)
        params.append(person)

    query += " ORDER BY 借款日期 DESC"

    df = pd.read_sql_query(query, conn, params=params if params else None)
    conn.close()
    return df


def get_personal_loan(loan_id):
    """取得單筆借貸記錄"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM personal_loans WHERE id = ?", (loan_id,))
    row = cursor.fetchone()
    conn.close()

    if row:
        columns = ['id', '借貸類型', '對方姓名', '己方姓名', '金額', '幣種',
                   '借款日期', '預計還款日期', '年利率', '已還金額', '狀態',
                   '結清日期', '備註', 'created_at', 'updated_at']
        return dict(zip(columns, row))
    return None


def save_personal_loan(data):
    """新增民間借貸記錄"""
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO personal_loans (借貸類型, 對方姓名, 己方姓名, 金額, 幣種,
                                    借款日期, 預計還款日期, 年利率, 已還金額, 狀態, 備註)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        data['借貸類型'],
        data['對方姓名'],
        data['己方姓名'],
        data['金額'],
        data.get('幣種', '臺幣'),
        data['借款日期'],
        data.get('預計還款日期'),
        data.get('年利率', 0),
        data.get('已還金額', 0),
        data.get('狀態', '進行中'),
        data.get('備註', '')
    ))
    loan_id = cursor.lastrowid
    conn.commit()
    conn.close()

    # 記錄變更歷史
    log_change_history('INSERT', 'personal_loans', loan_id, None, data,
                       data.get('己方姓名'), data.get('對方姓名'), data.get('借貸類型'))
    return loan_id


def update_personal_loan(loan_id, data):
    """更新民間借貸記錄"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得舊值
    cursor.execute("SELECT 借貸類型, 對方姓名, 己方姓名, 金額, 幣種, 年利率, 狀態 FROM personal_loans WHERE id = ?", (loan_id,))
    row = cursor.fetchone()
    old_values = {'借貸類型': row[0], '對方姓名': row[1], '己方姓名': row[2], '金額': row[3], '幣種': row[4], '年利率': row[5], '狀態': row[6]} if row else None
    name = row[2] if row else None

    update_fields = []
    params = []

    for field in ['借貸類型', '對方姓名', '己方姓名', '金額', '幣種',
                  '借款日期', '預計還款日期', '年利率', '已還金額', '狀態',
                  '結清日期', '備註']:
        if field in data:
            update_fields.append(f"{field} = ?")
            params.append(data[field])

    if update_fields:
        update_fields.append("updated_at = CURRENT_TIMESTAMP")
        params.append(loan_id)
        cursor.execute(f'''
            UPDATE personal_loans SET {', '.join(update_fields)} WHERE id = ?
        ''', params)
        conn.commit()

        # 記錄變更歷史
        log_change_history('UPDATE', 'personal_loans', loan_id, old_values, data,
                           name, data.get('對方姓名'), data.get('借貸類型'))
    conn.close()


def close_personal_loan(loan_id):
    """結清借貸"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得舊值
    cursor.execute("SELECT 己方姓名, 對方姓名, 借貸類型, 狀態 FROM personal_loans WHERE id = ?", (loan_id,))
    row = cursor.fetchone()
    old_values = {'狀態': row[3]} if row else None
    name, other, type_ = (row[0], row[1], row[2]) if row else (None, None, None)

    cursor.execute('''
        UPDATE personal_loans
        SET 狀態 = '已結清', 結清日期 = DATE('now'), updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
    ''', (loan_id,))
    conn.commit()
    conn.close()

    # 記錄變更歷史
    log_change_history('UPDATE', 'personal_loans', loan_id, old_values,
                       {'狀態': '已結清', '結清日期': datetime.now().strftime('%Y-%m-%d')},
                       name, other, type_)


def reopen_personal_loan(loan_id):
    """重新啟用借貸"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得舊值
    cursor.execute("SELECT 己方姓名, 對方姓名, 借貸類型, 狀態, 結清日期 FROM personal_loans WHERE id = ?", (loan_id,))
    row = cursor.fetchone()
    old_values = {'狀態': row[3], '結清日期': row[4]} if row else None
    name, other, type_ = (row[0], row[1], row[2]) if row else (None, None, None)

    cursor.execute('''
        UPDATE personal_loans
        SET 狀態 = '進行中', 結清日期 = NULL, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
    ''', (loan_id,))
    conn.commit()
    conn.close()

    # 記錄變更歷史
    log_change_history('UPDATE', 'personal_loans', loan_id, old_values,
                       {'狀態': '進行中', '結清日期': None}, name, other, type_)


def delete_personal_loan(loan_id):
    """刪除借貸記錄"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得舊值
    cursor.execute("SELECT 借貸類型, 對方姓名, 己方姓名, 金額, 幣種, 狀態 FROM personal_loans WHERE id = ?", (loan_id,))
    row = cursor.fetchone()
    old_values = {'借貸類型': row[0], '對方姓名': row[1], '己方姓名': row[2], '金額': row[3], '幣種': row[4], '狀態': row[5]} if row else None
    name, other, type_ = (row[2], row[1], row[0]) if row else (None, None, None)

    # 先刪除還款記錄
    cursor.execute("DELETE FROM personal_loan_payments WHERE loan_id = ?", (loan_id,))
    # 再刪除借貸記錄
    cursor.execute("DELETE FROM personal_loans WHERE id = ?", (loan_id,))
    conn.commit()
    conn.close()

    # 記錄變更歷史
    if old_values:
        log_change_history('DELETE', 'personal_loans', loan_id, old_values, None, name, other, type_)


def load_loan_payments(loan_id):
    """載入借貸還款記錄"""
    conn = get_db_connection()
    query = "SELECT * FROM personal_loan_payments WHERE loan_id = ? ORDER BY 還款日期 DESC"
    df = pd.read_sql_query(query, conn, params=(loan_id,))
    conn.close()
    return df


def load_all_loan_payments():
    """載入全部借貸還款記錄"""
    conn = get_db_connection()
    query = "SELECT * FROM personal_loan_payments ORDER BY 還款日期 DESC"
    df = pd.read_sql_query(query, conn)
    conn.close()
    return df


def save_loan_payment(data):
    """新增還款記錄"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 取得借貸資訊以記錄歷史
    cursor.execute("SELECT 己方姓名, 對方姓名 FROM personal_loans WHERE id = ?", (data['loan_id'],))
    loan_info = cursor.fetchone()
    name, other = (loan_info[0], loan_info[1]) if loan_info else (None, None)

    cursor.execute('''
        INSERT INTO personal_loan_payments (loan_id, 還款日期, 還款金額, 本金, 利息, 備註)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (
        data['loan_id'],
        data['還款日期'],
        data['還款金額'],
        data.get('本金', data['還款金額']),
        data.get('利息', 0),
        data.get('備註', '')
    ))
    payment_id = cursor.lastrowid

    # 更新借貸的已還金額
    cursor.execute('''
        UPDATE personal_loans
        SET 已還金額 = 已還金額 + ?, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
    ''', (data['還款金額'], data['loan_id']))

    conn.commit()
    conn.close()

    # 記錄變更歷史
    log_change_history('INSERT', 'personal_loan_payments', payment_id, None, data, name, other, '還款')
    return payment_id


def delete_loan_payment(payment_id):
    """刪除還款記錄"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 先取得還款資訊
    cursor.execute("SELECT loan_id, 還款日期, 還款金額, 本金, 利息, 備註 FROM personal_loan_payments WHERE id = ?", (payment_id,))
    row = cursor.fetchone()
    old_values = {'loan_id': row[0], '還款日期': row[1], '還款金額': row[2], '本金': row[3], '利息': row[4], '備註': row[5]} if row else None

    if row:
        loan_id, _, amount, _, _, _ = row

        # 取得借貸資訊
        cursor.execute("SELECT 己方姓名, 對方姓名 FROM personal_loans WHERE id = ?", (loan_id,))
        loan_info = cursor.fetchone()
        name, other = (loan_info[0], loan_info[1]) if loan_info else (None, None)

        # 刪除還款記錄
        cursor.execute("DELETE FROM personal_loan_payments WHERE id = ?", (payment_id,))
        # 更新借貸的已還金額
        cursor.execute('''
            UPDATE personal_loans
            SET 已還金額 = 已還金額 - ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        ''', (amount, loan_id))

        conn.commit()
        conn.close()

        # 記錄變更歷史
        log_change_history('DELETE', 'personal_loan_payments', payment_id, old_values, None, name, other, '還款')
    else:
        conn.close()


def get_loan_summary(person=None, config=None):
    """取得借貸匯總（用於資產分析），考慮幣種匯率"""
    conn = get_db_connection()
    today_str = datetime.now().strftime('%Y-%m-%d')

    # 借出統計 - 需要按幣種分別計算
    lend_query = """
        SELECT 幣種, 金額, 已還金額, 狀態
        FROM personal_loans
        WHERE 借貸類型 = '借出'
    """
    if person:
        lend_query += " AND 己方姓名 = ?"

    lend_df = pd.read_sql_query(lend_query, conn, params=(person,) if person else None)

    # 借入統計
    borrow_query = """
        SELECT 幣種, 金額, 已還金額, 狀態
        FROM personal_loans
        WHERE 借貸類型 = '借入'
    """
    if person:
        borrow_query += " AND 己方姓名 = ?"

    borrow_df = pd.read_sql_query(borrow_query, conn, params=(person,) if person else None)

    conn.close()

    # 計算借出金額（考慮匯率）
    lend_total = 0
    lend_active = 0
    lend_count = 0

    if not lend_df.empty:
        for _, row in lend_df.iterrows():
            currency = row.get('幣種', '臺幣')
            rate = get_rate_for_date(config, today_str, currency) if config else 1
            amount_twd = row['金額'] * rate
            lend_total += amount_twd
            if row['狀態'] == '進行中':
                remaining = (row['金額'] - (row['已還金額'] or 0)) * rate
                lend_active += remaining
                lend_count += 1

    # 計算借入金額（考慮匯率）
    borrow_total = 0
    borrow_active = 0
    borrow_count = 0

    if not borrow_df.empty:
        for _, row in borrow_df.iterrows():
            currency = row.get('幣種', '臺幣')
            rate = get_rate_for_date(config, today_str, currency) if config else 1
            amount_twd = row['金額'] * rate
            borrow_total += amount_twd
            if row['狀態'] == '進行中':
                remaining = (row['金額'] - (row['已還金額'] or 0)) * rate
                borrow_active += remaining
                borrow_count += 1

    return {
        '借出總額': lend_total,
        '借出進行中': lend_active,
        '借出筆數': lend_count,
        '借入總額': borrow_total,
        '借入進行中': borrow_active,
        '借入筆數': borrow_count,
    }


def get_loan_summary_at_date(target_date, person=None, config=None):
    """取得指定日期的借貸匯總（用於歷史差異分析）"""
    conn = get_db_connection()

    if isinstance(target_date, str):
        date_str = target_date
    else:
        date_str = target_date.strftime('%Y-%m-%d')

    # 借出統計 - 在目標日期時已存在且未結清的借貸
    lend_query = """
        SELECT l.id, l.幣種, l.金額, l.狀態, l.結清日期
        FROM personal_loans l
        WHERE l.借貸類型 = '借出'
          AND l.借款日期 <= ?
          AND (l.結清日期 IS NULL OR l.結清日期 > ?)
    """
    params = [date_str, date_str]
    if person:
        lend_query += " AND l.己方姓名 = ?"
        params.append(person)

    lend_df = pd.read_sql_query(lend_query, conn, params=params)

    # 借入統計
    borrow_query = """
        SELECT l.id, l.幣種, l.金額, l.狀態, l.結清日期
        FROM personal_loans l
        WHERE l.借貸類型 = '借入'
          AND l.借款日期 <= ?
          AND (l.結清日期 IS NULL OR l.結清日期 > ?)
    """
    borrow_params = [date_str, date_str]
    if person:
        borrow_query += " AND l.己方姓名 = ?"
        borrow_params.append(person)

    borrow_df = pd.read_sql_query(borrow_query, conn, params=borrow_params)

    # 計算借出金額（考慮到目標日期為止的還款）
    lend_active = 0
    lend_count = 0

    if not lend_df.empty:
        for _, row in lend_df.iterrows():
            loan_id = row['id']
            currency = row.get('幣種', '臺幣')
            rate = get_rate_for_date(config, date_str, currency) if config else 1

            # 查詢到目標日期為止的還款總額
            repaid_query = """
                SELECT COALESCE(SUM(還款金額), 0) as total_repaid
                FROM personal_loan_payments
                WHERE loan_id = ? AND 還款日期 <= ?
            """
            repaid_result = pd.read_sql_query(repaid_query, conn, params=[loan_id, date_str])
            repaid = repaid_result['total_repaid'].iloc[0] if not repaid_result.empty else 0

            remaining = (row['金額'] - repaid) * rate
            if remaining > 0:
                lend_active += remaining
                lend_count += 1

    # 計算借入金額
    borrow_active = 0
    borrow_count = 0

    if not borrow_df.empty:
        for _, row in borrow_df.iterrows():
            loan_id = row['id']
            currency = row.get('幣種', '臺幣')
            rate = get_rate_for_date(config, date_str, currency) if config else 1

            # 查詢到目標日期為止的還款總額
            repaid_query = """
                SELECT COALESCE(SUM(還款金額), 0) as total_repaid
                FROM personal_loan_payments
                WHERE loan_id = ? AND 還款日期 <= ?
            """
            repaid_result = pd.read_sql_query(repaid_query, conn, params=[loan_id, date_str])
            repaid = repaid_result['total_repaid'].iloc[0] if not repaid_result.empty else 0

            remaining = (row['金額'] - repaid) * rate
            if remaining > 0:
                borrow_active += remaining
                borrow_count += 1

    conn.close()

    return {
        '借出進行中': lend_active,
        '借出筆數': lend_count,
        '借入進行中': borrow_active,
        '借入筆數': borrow_count,
    }


# ==================== 變更歷史記錄操作 ====================

def log_change_history(operation, table_name, record_id, old_values=None, new_values=None,
                       related_name=None, related_institution=None, related_type=None):
    """
    記錄變更歷史

    Args:
        operation: 操作類型 ('INSERT', 'UPDATE', 'DELETE')
        table_name: 表名
        record_id: 記錄 ID
        old_values: 舊值（字典或 None）
        new_values: 新值（字典或 None）
        related_name: 相關姓名（方便查詢）
        related_institution: 相關機構
        related_type: 相關類型
    """
    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        # 計算變更的欄位
        changed_fields = None
        if operation == 'UPDATE' and old_values and new_values:
            changed = []
            for key in new_values:
                if key in old_values and old_values[key] != new_values[key]:
                    changed.append(key)
            changed_fields = ','.join(changed) if changed else None

        # 序列化為 JSON
        old_json = json.dumps(old_values, ensure_ascii=False, default=str) if old_values else None
        new_json = json.dumps(new_values, ensure_ascii=False, default=str) if new_values else None

        cursor.execute('''
            INSERT INTO change_history
            (operation, table_name, record_id, old_values, new_values, changed_fields,
             related_name, related_institution, related_type)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (operation, table_name, record_id, old_json, new_json, changed_fields,
              related_name, related_institution, related_type))

        conn.commit()
        conn.close()
    except Exception as e:
        # 歷史記錄失敗不應影響主操作
        print(f"Warning: Failed to log change history: {e}")


def load_change_history(table_name=None, related_name=None, start_date=None, end_date=None,
                        operation=None, limit=500):
    """
    載入變更歷史記錄

    Args:
        table_name: 篩選特定表
        related_name: 篩選特定姓名
        start_date: 開始日期
        end_date: 結束日期
        operation: 篩選特定操作類型
        limit: 返回筆數限制
    """
    conn = get_db_connection()
    query = "SELECT * FROM change_history WHERE 1=1"
    params = []

    if table_name:
        query += " AND table_name = ?"
        params.append(table_name)
    if related_name:
        query += " AND related_name = ?"
        params.append(related_name)
    if start_date:
        query += " AND DATE(created_at) >= ?"
        params.append(start_date)
    if end_date:
        query += " AND DATE(created_at) <= ?"
        params.append(end_date)
    if operation:
        query += " AND operation = ?"
        params.append(operation)

    query += f" ORDER BY created_at DESC LIMIT {limit}"

    df = pd.read_sql_query(query, conn, params=params if params else None)
    conn.close()
    return df


def get_record_history(table_name, record_id):
    """取得特定記錄的完整變更歷史"""
    conn = get_db_connection()
    df = pd.read_sql_query('''
        SELECT * FROM change_history
        WHERE table_name = ? AND record_id = ?
        ORDER BY created_at DESC
    ''', conn, params=[table_name, record_id])
    conn.close()
    return df


def get_change_history_stats():
    """取得變更歷史統計"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 按表統計
    cursor.execute('''
        SELECT table_name, operation, COUNT(*) as count
        FROM change_history
        GROUP BY table_name, operation
        ORDER BY table_name, operation
    ''')
    stats = cursor.fetchall()

    # 總計
    cursor.execute("SELECT COUNT(*) FROM change_history")
    total = cursor.fetchone()[0]

    conn.close()
    return {'by_table': stats, 'total': total}
