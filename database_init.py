# -*- coding: utf-8 -*-
"""
數據庫初始化模組
負責資料庫表的創建和數據遷移
"""

import sqlite3
from datetime import datetime

# 設定檔路徑
DB_FILE = "assessment.db"


def get_db_connection():
    """取得資料庫連接"""
    return sqlite3.connect(DB_FILE, check_same_thread=False)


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

    # 資產盤點記錄表 (原 assets 表，增加 asset_id 關聯)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS assets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            asset_id INTEGER,
            姓名 TEXT,
            機構 TEXT,
            分類 TEXT,
            類型 TEXT,
            幣種 TEXT,
            日期 DATE,
            匯率 REAL,
            原幣金額 REAL,
            臺幣金額 REAL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (asset_id) REFERENCES asset_metadata(id)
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

    # 股票持倉記錄表
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS stocks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            stock_meta_id INTEGER,
            姓名 TEXT,
            機構 TEXT,
            股市 TEXT,
            代號 TEXT,
            股票名稱 TEXT,
            幣種 TEXT,
            股數 REAL,
            購買價 REAL,
            市價 REAL,
            匯率 REAL,
            成本 REAL,
            市值 REAL,
            臺幣成本 REAL,
            臺幣市值 REAL,
            日期 DATE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (stock_meta_id) REFERENCES stock_metadata(id)
        )
    ''')

    # 檢查並新增 stock_meta_id 欄位（如果不存在）
    cursor.execute("PRAGMA table_info(stocks)")
    stock_columns = [col[1] for col in cursor.fetchall()]
    if 'stock_meta_id' not in stock_columns:
        cursor.execute("ALTER TABLE stocks ADD COLUMN stock_meta_id INTEGER")

    # 股票交易記錄表（買入/賣出）
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS stock_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            日期 DATE NOT NULL,
            姓名 TEXT NOT NULL,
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

    conn.commit()
    conn.close()


def migrate_existing_data():
    """將現有資料遷移到新架構（從 assets 表提取唯一資產項目到 asset_metadata）"""
    conn = get_db_connection()
    cursor = conn.cursor()

    # 檢查是否已經有 asset_metadata 資料
    cursor.execute("SELECT COUNT(*) FROM asset_metadata")
    if cursor.fetchone()[0] > 0:
        conn.close()
        return  # 已經遷移過

    # 從 assets 表提取唯一的資產組合
    cursor.execute('''
        SELECT DISTINCT 姓名, 機構, 類型, 幣種 FROM assets
        WHERE 姓名 IS NOT NULL AND 機構 IS NOT NULL
    ''')
    unique_assets = cursor.fetchall()

    for asset in unique_assets:
        姓名, 機構, 類型, 幣種 = asset
        if 姓名 and 機構:
            try:
                cursor.execute('''
                    INSERT OR IGNORE INTO asset_metadata (姓名, 機構, 類型, 幣種, 狀態)
                    VALUES (?, ?, ?, ?, '啟用')
                ''', (姓名, 機構, 類型 or '', 幣種 or '臺幣'))
            except:
                pass

    # 更新 assets 表的 asset_id
    cursor.execute('''
        UPDATE assets SET asset_id = (
            SELECT id FROM asset_metadata
            WHERE asset_metadata.姓名 = assets.姓名
            AND asset_metadata.機構 = assets.機構
            AND asset_metadata.類型 = assets.類型
            AND asset_metadata.幣種 = assets.幣種
        )
        WHERE asset_id IS NULL
    ''')

    conn.commit()
    conn.close()
