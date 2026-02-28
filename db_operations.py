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

from db_config import DB_FILE, CONFIG_FILE, get_db_connection  # noqa: F401

# 股票資料模組 (多市場支援)
try:
    from stock_data import get_stock_price, get_stock_history, detect_market, get_market_display_name
    STOCK_DATA_AVAILABLE = True
except ImportError:
    STOCK_DATA_AVAILABLE = False
    # 備用: 直接使用 yfinance
    try:
        import yfinance as yf
    except ImportError:
        yf = None

# DB_FILE and CONFIG_FILE imported from db_config


# ==================== SQL 安全性: 欄位/表格白名單 ====================

# 允許動態查詢的表格名稱
ALLOWED_TABLES = frozenset([
    'asset_metadata', 'assets', 'stock_metadata', 'stock_transactions',
    'stock_initial_holdings', 'liability_metadata', 'liability_records',
    'personal_loans', 'personal_loan_changes', 'credit_cards', 'credit_card_bills',
    'exchange_rates', 'change_history', 'system_users', 'stock_tags',
    'foreign_currency_transactions', 'ai_analysis_history', 'holdings_snapshots',
    'stock_recurring_plans', 'stock_recurring_executions'
])

# 允許動態更新的欄位名稱 (按表格分組)
ALLOWED_COLUMNS = {
    'personal_loans': frozenset([
        'loan_type', 'other_name', 'owner_name', 'amount', 'currency',
        'loan_date', 'expected_repayment_date', 'annual_rate', 'paid_amount',
        'status', 'closed_date', 'notes', 'updated_at'
    ]),
    'foreign_currency_transactions': frozenset([
        'name', 'transaction_type', 'foreign_currency', 'foreign_amount',
        'exchange_rate', 'twd_amount', 'transaction_date', 'bank_account_id',
        'foreign_account_id', 'notes'
    ]),
    'asset_metadata': frozenset(['name']),
    'stock_transactions': frozenset(['name']),
    'stock_initial_holdings': frozenset(['name']),
    'liability_metadata': frozenset(['name']),
    'credit_cards': frozenset(['name']),
}


def validate_table_name(table_name):
    """驗證表格名稱是否在白名單中"""
    if table_name not in ALLOWED_TABLES:
        raise ValueError(f"Invalid table name: {table_name}")
    return table_name


def validate_column_name(column_name, table_name=None):
    """驗證欄位名稱是否在白名單中"""
    if table_name and table_name in ALLOWED_COLUMNS:
        if column_name not in ALLOWED_COLUMNS[table_name]:
            raise ValueError(f"Invalid column name '{column_name}' for table '{table_name}'")
    return column_name


def build_update_clause(data, allowed_fields, table_name=None):
    """
    安全地建構 UPDATE SET 子句

    Args:
        data: 包含要更新欄位的字典
        allowed_fields: 允許的欄位清單
        table_name: 表格名稱 (用於額外驗證)

    Returns:
        tuple: (update_clause_parts, params) - SET 子句片段和參數值
    """
    update_fields = []
    params = []

    for field in allowed_fields:
        if field in data:
            # 驗證欄位名稱
            validate_column_name(field, table_name)
            update_fields.append(f"{field} = ?")
            params.append(data[field])

    return update_fields, params


# ==================== 資料庫連接 ====================

# get_db_connection imported from db_config


def _get_schema_version(conn):
    """取得目前 schema 版本"""
    try:
        cursor = conn.execute("SELECT version FROM schema_version ORDER BY version DESC LIMIT 1")
        row = cursor.fetchone()
        return row[0] if row else 0
    except sqlite3.OperationalError:
        return 0


def _set_schema_version(conn, version):
    """設定 schema 版本"""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS schema_version (
            version INTEGER PRIMARY KEY,
            applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            description TEXT
        )
    """)
    conn.execute("INSERT OR IGNORE INTO schema_version (version, description) VALUES (?, ?)",
                 (version, f"Migration v{version}"))


def _run_migrations():
    """執行資料庫遷移（基於版本號，跳過已套用的遷移）"""
    conn = get_db_connection()
    current_version = _get_schema_version(conn)

    try:
        # Migration 1: Add stock_name to holdings_snapshots
        if current_version < 1:
            try:
                conn.execute("PRAGMA table_info(holdings_snapshots)")
                columns = [col[1] for col in conn.execute("PRAGMA table_info(holdings_snapshots)").fetchall()]
                if columns and 'stock_name' not in columns:
                    conn.execute("ALTER TABLE holdings_snapshots ADD COLUMN stock_name TEXT")
            except sqlite3.OperationalError:
                pass  # Table may not exist yet
            _set_schema_version(conn, 1)
            conn.commit()

        # Migration 2: Create stock_recurring_plans and stock_recurring_executions
        if current_version < 2:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS stock_recurring_plans (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    code TEXT NOT NULL,
                    stock_name TEXT,
                    institution TEXT,
                    frequency TEXT NOT NULL DEFAULT '每月',
                    purchase_day INTEGER DEFAULT 1,
                    amount_per_purchase REAL NOT NULL,
                    currency TEXT NOT NULL DEFAULT '臺幣',
                    fee_rate REAL DEFAULT 0,
                    fee_discount REAL DEFAULT 1.0,
                    fee_minimum REAL DEFAULT 0,
                    linked_bank_id INTEGER,
                    start_date DATE NOT NULL,
                    end_date DATE,
                    next_execution_date DATE,
                    last_executed_date DATE,
                    status TEXT NOT NULL DEFAULT '啟用',
                    notes TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS stock_recurring_executions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    plan_id INTEGER NOT NULL,
                    execution_date DATE NOT NULL,
                    status TEXT NOT NULL,
                    transaction_id INTEGER,
                    shares REAL,
                    price REAL,
                    amount REAL,
                    fee REAL,
                    error_message TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (plan_id) REFERENCES stock_recurring_plans(id)
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_recurring_plans_name ON stock_recurring_plans(name)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_recurring_plans_status ON stock_recurring_plans(status)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_recurring_plans_next ON stock_recurring_plans(next_execution_date)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_recurring_executions_plan ON stock_recurring_executions(plan_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_recurring_executions_date ON stock_recurring_executions(execution_date)")
            _set_schema_version(conn, 2)
            conn.commit()

        # Migration 3: Create user_relationships, analysis_groups, analysis_group_members
        if current_version < 3:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS user_relationships (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    base_user_id INTEGER NOT NULL,
                    related_user_id INTEGER NOT NULL,
                    relationship_type TEXT NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (base_user_id) REFERENCES system_users(id),
                    FOREIGN KEY (related_user_id) REFERENCES system_users(id),
                    UNIQUE(base_user_id, related_user_id)
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS analysis_groups (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    description TEXT,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS analysis_group_members (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    group_id INTEGER NOT NULL,
                    user_id INTEGER NOT NULL,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    FOREIGN KEY (group_id) REFERENCES analysis_groups(id) ON DELETE CASCADE,
                    FOREIGN KEY (user_id) REFERENCES system_users(id),
                    UNIQUE(group_id, user_id)
                )
            """)
            conn.execute("CREATE INDEX IF NOT EXISTS idx_user_rel_base ON user_relationships(base_user_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_user_rel_related ON user_relationships(related_user_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_group_members_group ON analysis_group_members(group_id)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_group_members_user ON analysis_group_members(user_id)")
            _set_schema_version(conn, 3)
            conn.commit()

        # Migration 4: Add purchase_days column to stock_recurring_plans
        if current_version < 4:
            try:
                conn.execute(
                    "ALTER TABLE stock_recurring_plans ADD COLUMN purchase_days TEXT"
                )
            except sqlite3.OperationalError:
                pass  # column already exists
            # Migrate existing single-day values
            conn.execute("""
                UPDATE stock_recurring_plans
                SET purchase_days = CAST(purchase_day AS TEXT)
                WHERE purchase_days IS NULL OR purchase_days = ''
            """)
            _set_schema_version(conn, 4)
            conn.commit()
    except Exception as e:
        conn.rollback()
        print(f"Warning: Migration failed: {e}")
    finally:
        conn.close()

# 模組載入時執行遷移
try:
    _run_migrations()
except Exception:
    pass  # 資料庫可能尚未初始化


class DatabaseConnection:
    """
    資料庫連接 Context Manager

    用法:
        with DatabaseConnection() as (conn, cursor):
            cursor.execute("SELECT * FROM table")
            result = cursor.fetchall()
        # 連接會自動提交並關閉

        # 如果只需要連接（不自動提交）:
        with DatabaseConnection(auto_commit=False) as (conn, cursor):
            cursor.execute("...")
            conn.commit()  # 手動提交
    """

    def __init__(self, auto_commit: bool = True):
        """
        初始化資料庫連接管理器

        Args:
            auto_commit: 是否在退出時自動提交（預設為 True）
        """
        self.auto_commit = auto_commit
        self.conn = None
        self.cursor = None

    def __enter__(self):
        """進入 context，取得連接和游標"""
        self.conn = get_db_connection()
        self.cursor = self.conn.cursor()
        return self.conn, self.cursor

    def __exit__(self, exc_type, exc_val, exc_tb):
        """退出 context，處理提交和關閉"""
        if exc_type is None:
            # 沒有異常，根據設定決定是否提交
            if self.auto_commit:
                self.conn.commit()
        else:
            # 有異常，回滾
            self.conn.rollback()

        # 關閉連接
        if self.cursor:
            self.cursor.close()
        if self.conn:
            self.conn.close()

        # 返回 False 讓異常繼續傳播
        return False


# ==================== 資料庫初始化 ====================

def init_database():
    """Initialize SQLite database with new schema"""
    with DatabaseConnection() as (conn, cursor):

        # 資產基本資料表 (新增)
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS asset_metadata (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                institution TEXT NOT NULL,
                type TEXT NOT NULL,
                currency TEXT NOT NULL,
                notes TEXT,
                status TEXT DEFAULT '啟用',
                closed_date DATE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(name, institution, type, currency)
            )
        ''')


        # 股票基本資料表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS stock_metadata (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT UNIQUE,
                stock_name TEXT,
                stock_market TEXT,
                currency TEXT,
                auto_update INTEGER DEFAULT 1,
                remaining_shares REAL DEFAULT 0,
                dividend_amount REAL DEFAULT 0,
                status TEXT DEFAULT '啟用',
                closed_date DATE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 檢查並新增欄位（如果不存在）- 兼容中英文欄位名
        cursor.execute("PRAGMA table_info(stock_metadata)")
        columns = [col[1] for col in cursor.fetchall()]
        if 'auto_update' not in columns and '自動更新' not in columns:
            cursor.execute("ALTER TABLE stock_metadata ADD COLUMN auto_update INTEGER DEFAULT 1")
        if 'remaining_shares' not in columns and '剩餘股數' not in columns:
            cursor.execute("ALTER TABLE stock_metadata ADD COLUMN remaining_shares REAL DEFAULT 0")
        if 'dividend_amount' not in columns and '除息金額' not in columns:
            cursor.execute("ALTER TABLE stock_metadata ADD COLUMN dividend_amount REAL DEFAULT 0")
        if 'linked_bank_account' not in columns and '連接銀行賬戶' not in columns:
            cursor.execute("ALTER TABLE stock_metadata ADD COLUMN linked_bank_account INTEGER DEFAULT NULL")


        # 股票交易記錄表（買入/賣出）
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS stock_transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                date DATE NOT NULL,
                name TEXT NOT NULL,
                institution TEXT,
                code TEXT NOT NULL,
                stock_name TEXT,
                transaction_type TEXT NOT NULL,
                shares REAL NOT NULL,
                amount REAL NOT NULL,
                currency TEXT DEFAULT '臺幣',
                exchange_rate REAL DEFAULT 1,
                fee REAL DEFAULT 0,
                tax REAL DEFAULT 0,
                twd_amount REAL,
                holding_cost REAL DEFAULT 0,
                notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 檢查並遷移 stock_transactions 表（舊版使用價格，新版使用價金和持有成本）
        cursor.execute("PRAGMA table_info(stock_transactions)")
        trans_columns = [col[1] for col in cursor.fetchall()]
        if 'holding_cost' not in trans_columns and '持有成本' not in trans_columns:
            cursor.execute("ALTER TABLE stock_transactions ADD COLUMN holding_cost REAL DEFAULT 0")
        if 'amount' not in trans_columns and '價金' not in trans_columns and '價格' in trans_columns:
            # 舊版有價格欄位，需要創建價金欄位並遷移資料
            cursor.execute("ALTER TABLE stock_transactions ADD COLUMN amount REAL")
            cursor.execute("UPDATE stock_transactions SET amount = shares * 價格 WHERE amount IS NULL")
        if 'institution' not in trans_columns and '機構' not in trans_columns:
            cursor.execute("ALTER TABLE stock_transactions ADD COLUMN institution TEXT")
        if 'shares_before_sell' not in trans_columns and '賣出前股數' not in trans_columns:
            cursor.execute("ALTER TABLE stock_transactions ADD COLUMN shares_before_sell REAL DEFAULT 0")

        # 遷移：為 stock_initial_holdings 添加機構欄位和連接銀行賬戶
        cursor.execute("PRAGMA table_info(stock_initial_holdings)")
        init_columns = [col[1] for col in cursor.fetchall()]
        if 'institution' not in init_columns and '機構' not in init_columns:
            cursor.execute("ALTER TABLE stock_initial_holdings ADD COLUMN institution TEXT")
        if 'linked_bank_account' not in init_columns and '連接銀行賬戶' not in init_columns:
            cursor.execute("ALTER TABLE stock_initial_holdings ADD COLUMN linked_bank_account INTEGER DEFAULT NULL")

        # 股票每日收盤價表（新增）
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS stock_daily_prices (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                code TEXT NOT NULL,
                date DATE NOT NULL,
                close_price REAL NOT NULL,
                source TEXT DEFAULT 'manual',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(code, date)
            )
        ''')

        # 股票初始持倉表（新增）
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS stock_initial_holdings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                code TEXT NOT NULL,
                stock_name TEXT,
                institution TEXT,
                currency TEXT,
                shares REAL NOT NULL,
                cost_per_share REAL NOT NULL,
                total_cost REAL NOT NULL,
                base_date DATE NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(name, code)
            )
        ''')

        # 股票除權息記錄表（新增）
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS stock_dividends (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                code TEXT NOT NULL,
                stock_name TEXT,
                institution TEXT,
                ex_dividend_date DATE NOT NULL,
                payment_date DATE,
                dividend_type TEXT NOT NULL,
                amount_per_share REAL DEFAULT 0,
                stock_per_share REAL DEFAULT 0,
                holding_shares REAL NOT NULL,
                cash_amount REAL DEFAULT 0,
                stock_amount REAL DEFAULT 0,
                withholding_tax REAL DEFAULT 0,
                linked_bank_account INTEGER,
                bank_transaction_id INTEGER,
                currency TEXT DEFAULT '臺幣',
                notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (linked_bank_account) REFERENCES asset_metadata(id)
            )
        ''')

        # 資產初始記錄表（新增）- 記錄每個資產的初始金額和基準日期
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS asset_initial_holdings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                asset_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                institution TEXT NOT NULL,
                type TEXT NOT NULL,
                currency TEXT NOT NULL,
                original_amount REAL NOT NULL,
                base_date DATE NOT NULL,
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
                date DATE NOT NULL,
                name TEXT NOT NULL,
                institution TEXT NOT NULL,
                type TEXT NOT NULL,
                currency TEXT NOT NULL,
                transaction_type TEXT NOT NULL,
                original_amount REAL NOT NULL,
                notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (asset_id) REFERENCES asset_metadata(id)
            )
        ''')

        # 負債基本資料表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS liability_metadata (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                institution TEXT NOT NULL,
                liability_type TEXT NOT NULL,
                currency TEXT NOT NULL DEFAULT '臺幣',
                principal REAL,
                interest_rate REAL,
                repayment_method TEXT,
                start_date DATE,
                end_date DATE,
                payment_day INTEGER,
                periodic_payment REAL,
                notes TEXT,
                status TEXT DEFAULT '還款中',
                closed_date DATE,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(name, institution, liability_type, start_date)
            )
        ''')

        # 負債盤點記錄表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS liabilities (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                liability_id INTEGER,
                name TEXT,
                institution TEXT,
                liability_type TEXT,
                currency TEXT,
                date DATE,
                exchange_rate REAL,
                remaining_principal REAL,
                twd_amount REAL,
                paid_principal REAL,
                paid_interest REAL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (liability_id) REFERENCES liability_metadata(id)
            )
        ''')

        # 民間借貸表（新增）- 記錄個人之間的借貸關係
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS personal_loans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                loan_type TEXT NOT NULL,
                counterparty TEXT NOT NULL,
                owner_name TEXT NOT NULL,
                amount REAL NOT NULL,
                currency TEXT NOT NULL DEFAULT '臺幣',
                loan_date DATE NOT NULL,
                expected_repay_date DATE,
                annual_rate REAL DEFAULT 0,
                paid_amount REAL DEFAULT 0,
                status TEXT DEFAULT '進行中',
                closed_date DATE,
                notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 民間借貸還款記錄表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS personal_loan_payments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                loan_id INTEGER NOT NULL,
                payment_date DATE NOT NULL,
                payment_amount REAL NOT NULL,
                principal REAL,
                interest REAL,
                notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (loan_id) REFERENCES personal_loans(id)
            )
        ''')

        # 民間借貸金額變更歷史表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS personal_loan_changes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                loan_id INTEGER NOT NULL,
                change_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                changed_field TEXT NOT NULL,
                old_value TEXT,
                new_value TEXT,
                change_reason TEXT,
                FOREIGN KEY (loan_id) REFERENCES personal_loans(id)
            )
        ''')

        # 遷移：為 personal_loan_changes 添加 change_date 欄位（舊資料庫可能沒有）
        cursor.execute("PRAGMA table_info(personal_loan_changes)")
        loan_changes_columns = [col[1] for col in cursor.fetchall()]
        if 'change_date' not in loan_changes_columns:
            cursor.execute("ALTER TABLE personal_loan_changes ADD COLUMN change_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP")

        # 外幣交易記錄表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS foreign_currency_transactions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                transaction_type TEXT NOT NULL,
                foreign_currency TEXT NOT NULL,
                foreign_amount REAL NOT NULL,
                exchange_rate REAL NOT NULL,
                twd_amount REAL NOT NULL,
                transaction_date DATE NOT NULL,
                bank_account_id INTEGER,
                foreign_account_id INTEGER,
                notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (bank_account_id) REFERENCES asset_metadata(id),
                FOREIGN KEY (foreign_account_id) REFERENCES asset_metadata(id)
            )
        ''')

        # 遷移：foreign_currency_transactions 中文欄位名轉英文
        try:
            cursor.execute("PRAGMA table_info(foreign_currency_transactions)")
            columns = [col[1] for col in cursor.fetchall()]
            if '姓名' in columns:
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS foreign_currency_transactions_new (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT NOT NULL,
                        transaction_type TEXT NOT NULL,
                        foreign_currency TEXT NOT NULL,
                        foreign_amount REAL NOT NULL,
                        exchange_rate REAL NOT NULL,
                        twd_amount REAL NOT NULL,
                        transaction_date DATE NOT NULL,
                        bank_account_id INTEGER,
                        foreign_account_id INTEGER,
                        notes TEXT,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        FOREIGN KEY (bank_account_id) REFERENCES asset_metadata(id),
                        FOREIGN KEY (foreign_account_id) REFERENCES asset_metadata(id)
                    )
                ''')
                cursor.execute('''
                    INSERT INTO foreign_currency_transactions_new (id, name, transaction_type, foreign_currency, foreign_amount, exchange_rate, twd_amount, transaction_date, bank_account_id, foreign_account_id, notes, created_at)
                    SELECT id, 姓名, 交易類型, 外幣幣種, 外幣金額, 匯率, 台幣金額, 交易日期, 銀行帳戶_id, 外幣帳戶_id, 備註, created_at
                    FROM foreign_currency_transactions
                ''')
                cursor.execute("DROP TABLE foreign_currency_transactions")
                cursor.execute("ALTER TABLE foreign_currency_transactions_new RENAME TO foreign_currency_transactions")
                print("已完成 foreign_currency_transactions 欄位名稱遷移（中文->英文）")
        except sqlite3.OperationalError as e:
            if 'no such column' not in str(e):
                print(f"foreign_currency_transactions 遷移錯誤: {e}")

        # 人員設定表（每人預設連接銀行賬戶）
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS person_settings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                default_bank_id INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (default_bank_id) REFERENCES asset_metadata(id)
            )
        ''')

        # 人員股票連接銀行表（支持多個銀行賬戶）
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS person_stock_banks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                institution TEXT NOT NULL,
                asset_id INTEGER NOT NULL,
                is_default INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (asset_id) REFERENCES asset_metadata(id),
                UNIQUE(name, institution, asset_id)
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

        # ========== 效能優化索引 ==========
        # 資產相關索引
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_asset_meta_status ON asset_metadata(status)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_asset_meta_name ON asset_metadata(name)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_asset_trans_asset_date ON asset_transactions(asset_id, date)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_asset_trans_date ON asset_transactions(date)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_asset_initial_asset ON asset_initial_holdings(asset_id)')

        # 股票相關索引（stock_metadata 是全局表，無姓名欄位）
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_stock_meta_status ON stock_metadata(status)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_stock_meta_code ON stock_metadata(code)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_stock_trans_date ON stock_transactions(date)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_stock_trans_name_code ON stock_transactions(name, code)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_stock_trans_code ON stock_transactions(code)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_stock_initial_name_code ON stock_initial_holdings(name, code)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_stock_prices_code_date ON stock_daily_prices(code, date)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_stock_dividends_code ON stock_dividends(code)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_stock_dividends_name ON stock_dividends(name)')

        # 負債相關索引
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_liability_status ON liability_metadata(status)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_liability_name ON liability_metadata(name)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_personal_loans_status ON personal_loans(status)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_personal_loans_self_name ON personal_loans(owner_name)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_personal_loans_other_name ON personal_loans(counterparty)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_loan_payments_loan ON personal_loan_payments(loan_id)')

        # 信用卡相關索引
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_credit_cards_name ON credit_cards(name)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_credit_card_bills_card ON credit_card_bills(card_id)')

        # 遷移：為 liability_metadata 添加連接銀行賬戶欄位
        cursor.execute("PRAGMA table_info(liability_metadata)")
        liability_columns = [col[1] for col in cursor.fetchall()]
        if 'linked_bank_account' not in liability_columns and '連接銀行賬戶' not in liability_columns:
            cursor.execute("ALTER TABLE liability_metadata ADD COLUMN linked_bank_account INTEGER DEFAULT NULL")

        # 信用卡基本資料表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS credit_cards (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                bank TEXT NOT NULL,
                card_name TEXT,
                last_four_digits TEXT,
                billing_day INTEGER,
                payment_day INTEGER,
                linked_bank_account INTEGER,
                status TEXT DEFAULT '使用中',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (linked_bank_account) REFERENCES asset_metadata(id),
                UNIQUE(name, bank, last_four_digits)
            )
        ''')

        # 信用卡帳單表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS credit_card_bills (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                card_id INTEGER NOT NULL,
                billing_month TEXT NOT NULL,
                amount_due REAL NOT NULL,
                amount_paid REAL DEFAULT 0,
                payment_date DATE,
                status TEXT DEFAULT '未繳',
                notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (card_id) REFERENCES credit_cards(id),
                UNIQUE(card_id, billing_month)
            )
        ''')

        # 信用卡帳單金額變更歷史表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS credit_card_bill_changes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                bill_id INTEGER NOT NULL,
                change_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                old_amount REAL NOT NULL,
                new_amount REAL NOT NULL,
                change_amount REAL NOT NULL,
                change_reason TEXT,
                FOREIGN KEY (bill_id) REFERENCES credit_card_bills(id)
            )
        ''')

        # 遷移：為 credit_cards 添加幣種欄位
        try:
            cursor.execute("ALTER TABLE credit_cards ADD COLUMN currency TEXT DEFAULT '臺幣'")
        except sqlite3.OperationalError:
            pass  # 欄位已存在

        # 遷移：credit_card_bills 中文欄位名轉英文
        try:
            cursor.execute("PRAGMA table_info(credit_card_bills)")
            columns = [col[1] for col in cursor.fetchall()]
            if '應繳金額' in columns:
                # 舊表有中文欄位，需要遷移
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS credit_card_bills_new (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        card_id INTEGER NOT NULL,
                        billing_month TEXT NOT NULL,
                        amount_due REAL NOT NULL,
                        amount_paid REAL DEFAULT 0,
                        payment_date DATE,
                        status TEXT DEFAULT '未繳',
                        notes TEXT,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        FOREIGN KEY (card_id) REFERENCES credit_cards(id),
                        UNIQUE(card_id, billing_month)
                    )
                ''')
                cursor.execute('''
                    INSERT INTO credit_card_bills_new (id, card_id, billing_month, amount_due, amount_paid, payment_date, status, notes, created_at, updated_at)
                    SELECT id, card_id, 帳單年月, 應繳金額, COALESCE(已繳金額, 0), 繳款日期, COALESCE(狀態, '未繳'), 備註, created_at, updated_at
                    FROM credit_card_bills
                ''')
                cursor.execute("DROP TABLE credit_card_bills")
                cursor.execute("ALTER TABLE credit_card_bills_new RENAME TO credit_card_bills")
                print("已完成 credit_card_bills 欄位名稱遷移（中文->英文）")
        except sqlite3.OperationalError as e:
            if 'no such column' not in str(e):
                print(f"credit_card_bills 遷移錯誤: {e}")

        # 遷移：credit_card_bill_changes 中文欄位名轉英文
        try:
            cursor.execute("PRAGMA table_info(credit_card_bill_changes)")
            columns = [col[1] for col in cursor.fetchall()]
            if '變更日期' in columns:
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS credit_card_bill_changes_new (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        bill_id INTEGER NOT NULL,
                        change_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        old_amount REAL NOT NULL,
                        new_amount REAL NOT NULL,
                        change_amount REAL NOT NULL,
                        change_reason TEXT,
                        FOREIGN KEY (bill_id) REFERENCES credit_card_bills(id)
                    )
                ''')
                cursor.execute('''
                    INSERT INTO credit_card_bill_changes_new (id, bill_id, change_date, old_amount, new_amount, change_amount, change_reason)
                    SELECT id, bill_id, 變更日期, 原金額, 新金額, 變更金額, 變更原因
                    FROM credit_card_bill_changes
                ''')
                cursor.execute("DROP TABLE credit_card_bill_changes")
                cursor.execute("ALTER TABLE credit_card_bill_changes_new RENAME TO credit_card_bill_changes")
                print("已完成 credit_card_bill_changes 欄位名稱遷移（中文->英文）")
        except sqlite3.OperationalError as e:
            if 'no such column' not in str(e):
                print(f"credit_card_bill_changes 遷移錯誤: {e}")

        # 遷移：credit_cards 中文欄位名轉英文
        try:
            cursor.execute("PRAGMA table_info(credit_cards)")
            columns = [col[1] for col in cursor.fetchall()]
            if '姓名' in columns:
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS credit_cards_new (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        name TEXT NOT NULL,
                        bank TEXT NOT NULL,
                        card_name TEXT,
                        last_four_digits TEXT,
                        billing_day INTEGER,
                        payment_day INTEGER,
                        linked_bank_account INTEGER,
                        currency TEXT DEFAULT '臺幣',
                        status TEXT DEFAULT '使用中',
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        FOREIGN KEY (linked_bank_account) REFERENCES asset_metadata(id),
                        UNIQUE(name, bank, last_four_digits)
                    )
                ''')
                cursor.execute('''
                    INSERT INTO credit_cards_new (id, name, bank, card_name, last_four_digits, billing_day, payment_day, linked_bank_account, currency, status, created_at, updated_at)
                    SELECT id, 姓名, 銀行, 卡片名稱, 卡號末四碼, 結帳日, 繳款日, 連接銀行賬戶, COALESCE(幣種, '臺幣'), COALESCE(狀態, '使用中'), created_at, updated_at
                    FROM credit_cards
                ''')
                cursor.execute("DROP TABLE credit_cards")
                cursor.execute("ALTER TABLE credit_cards_new RENAME TO credit_cards")
                print("已完成 credit_cards 欄位名稱遷移（中文->英文）")
        except sqlite3.OperationalError as e:
            if 'no such column' not in str(e):
                print(f"credit_cards 遷移錯誤: {e}")

        # 股票標籤定義表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS stock_tags (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tag_name TEXT NOT NULL UNIQUE,
                color TEXT DEFAULT '#6c757d',
                category TEXT DEFAULT '自訂',
                sort_order INTEGER DEFAULT 0,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 股票標籤對應表（多對多關係）
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS stock_tag_mapping (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                stock_code TEXT NOT NULL,
                tag_id INTEGER NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (tag_id) REFERENCES stock_tags(id) ON DELETE CASCADE,
                UNIQUE(stock_code, tag_id)
            )
        ''')

        # 股票標籤相關索引
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_stock_tag_mapping_code ON stock_tag_mapping(stock_code)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_stock_tag_mapping_tag ON stock_tag_mapping(tag_id)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_stock_tags_category ON stock_tags(category)')

        # 遷移：stock_tags 中文欄位名轉英文
        try:
            cursor.execute("PRAGMA table_info(stock_tags)")
            columns = [col[1] for col in cursor.fetchall()]
            if '標籤名稱' in columns:
                cursor.execute('''
                    CREATE TABLE IF NOT EXISTS stock_tags_new (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        tag_name TEXT NOT NULL UNIQUE,
                        color TEXT DEFAULT '#6c757d',
                        category TEXT DEFAULT '自訂',
                        sort_order INTEGER DEFAULT 0,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    )
                ''')
                cursor.execute('''
                    INSERT INTO stock_tags_new (id, tag_name, color, category, sort_order, created_at)
                    SELECT id, 標籤名稱, 顏色, 分類, 排序, created_at
                    FROM stock_tags
                ''')
                cursor.execute("DROP TABLE stock_tags")
                cursor.execute("ALTER TABLE stock_tags_new RENAME TO stock_tags")
                print("已完成 stock_tags 欄位名稱遷移（中文->英文）")
        except sqlite3.OperationalError as e:
            if 'no such column' not in str(e):
                print(f"stock_tags 遷移錯誤: {e}")

        # 遷移：將 stock_tags 中的 category='type' 改為 '類型'
        try:
            cursor.execute("UPDATE stock_tags SET category = '類型' WHERE category = 'type'")
            if cursor.rowcount > 0:
                print(f"已將 {cursor.rowcount} 筆 stock_tags category 從 'type' 更新為 '類型'")
        except sqlite3.OperationalError as e:
            print(f"stock_tags category 遷移錯誤: {e}")

        # 差異備註表（用於記錄資產變動說明）
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS diff_notes (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                record_type TEXT NOT NULL,
                record_id TEXT NOT NULL,
                start_date TEXT NOT NULL,
                end_date TEXT NOT NULL,
                note TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(record_type, record_id, start_date, end_date)
            )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_diff_notes_dates ON diff_notes(start_date, end_date)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_diff_notes_record ON diff_notes(record_type, record_id)')

        # 系統設定表（key-value 格式儲存各種設定）
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS system_settings (
                key TEXT PRIMARY KEY,
                value TEXT,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # AI 分析歷史記錄表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS ai_analysis_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                analysis_date DATE NOT NULL,
                analysis_time TIMESTAMP NOT NULL,
                name TEXT,
                ai_provider TEXT NOT NULL,
                ai_model TEXT,
                holdings_count INTEGER,
                total_cost REAL,
                total_market_value REAL,
                total_profit_loss REAL,
                search_news INTEGER DEFAULT 0,
                analysis_result TEXT NOT NULL,
                holdings_snapshot TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_ai_analysis_date ON ai_analysis_history(analysis_date)')
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_ai_analysis_name ON ai_analysis_history(name)')

        # 初始化預設標籤（如果表是空的）
        cursor.execute("SELECT COUNT(*) FROM stock_tags")
        if cursor.fetchone()[0] == 0:
            default_tags = [
                # 類型
                ('ETF', '#17a2b8', 'type', 1),
                ('個股', '#6c757d', 'type', 2),
                ('債券ETF', '#20c997', 'type', 3),
                # 產業
                ('半導體', '#e83e8c', '產業', 10),
                ('金融', '#fd7e14', '產業', 11),
                ('電子', '#007bff', '產業', 12),
                ('傳產', '#6f42c1', '產業', 13),
                ('生技', '#28a745', '產業', 14),
                # 特性
                ('高股息', '#dc3545', '特性', 20),
                ('權值股', '#ffc107', '特性', 21),
                ('成長股', '#17a2b8', '特性', 22),
                # 市場
                ('台股', '#28a745', '市場', 30),
                ('美股', '#007bff', '市場', 31),
                ('港股', '#dc3545', '市場', 32),
            ]
            cursor.executemany(
                "INSERT INTO stock_tags (tag_name, color, category, sort_order) VALUES (?, ?, ?, ?)",
                default_tags
            )



# ==================== 設定檔操作 ====================

def load_config():
    """載入設定檔"""
    default_config = {
        "exchange_rate": {"美金": 31.393, "英鎊": 41.5584, "人民幣": 4.4371, "臺幣": 1},
        "exchange_rate_history": {},
        "stock_settings": {},
        "chart_settings": {
            "pnl_color_convention": "taiwan",
            "y_axis_start_percent": 90
        },
        "options": {
            "institution": ['永豐', '元大', '華南', '國泰', '中銀', '平安', '徽商', '永昌', '勞保', '建行', '長鑫', '龜山', '铃木'],
            "type": ['活儲', '定存', '基金', 'ibrain', '保險', '理財', '房子', '車子', '儲蓄險', '現金', '退休金'],
            "liability_type": ['房貸', '車貸', '信用卡債', '信用貸款', '學貸', '其他貸款'],
            "repayment_method": ['本息均攤', '本金均攤', '循環利息', '到期一次還本']
        },
        "language_settings": {
            "language": "zh_TW"
        },
        "relationship_types": {
            "family": ['父親', '母親', '配偶', '兒子', '女兒', '兄弟', '姊妹'],
            "custom": []
        }
    }
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
                loaded = json.load(f)

                # 遷移舊的中文 key 到英文 key
                _migrate_config_keys(loaded)

                for key in default_config:
                    if key not in loaded:
                        loaded[key] = default_config[key]
                # Ensure relationship_types defaults
                if 'relationship_types' not in loaded:
                    loaded['relationship_types'] = {
                        'family': ['父親', '母親', '配偶', '兒子', '女兒', '兄弟', '姊妹'],
                        'custom': []
                    }
                return loaded
        except Exception as e:
            print(f"Error loading config: {e}")
            return default_config
    return default_config


def _migrate_config_keys(config):
    """遷移設定檔中的中文 key 到英文 key"""
    # 遷移 '選項設定' -> 'options'
    if '選項設定' in config and 'options' not in config:
        old_options = config['選項設定']
        config['options'] = {
            'institution': old_options.get('機構', old_options.get('institution', [])),
            'type': old_options.get('類型', old_options.get('type', [])),
            'liability_type': old_options.get('liability_type', []),
            'repayment_method': old_options.get('repayment_method', [])
        }

    # 遷移 '語言設定' -> 'language_settings'
    if '語言設定' in config and 'language_settings' not in config:
        config['language_settings'] = config['語言設定']

    # 遷移 'AI設定' -> 'ai_settings'
    if 'AI設定' in config and 'ai_settings' not in config:
        config['ai_settings'] = config['AI設定']

    # 遷移 '圖表設定' -> 'chart_settings'
    if '圖表設定' in config and 'chart_settings' not in config:
        old_chart = config['圖表設定']
        config['chart_settings'] = {
            'pnl_color_convention': old_chart.get('盈虧顏色慣例', old_chart.get('pnl_color_convention', 'taiwan')),
            'y_axis_start_percent': old_chart.get('Y軸起始百分比', old_chart.get('y_axis_start_percent', 90))
        }

    # 遷移 '預設顯示幣種' -> 'default_display_currency'
    if '預設顯示幣種' in config and 'default_display_currency' not in config:
        config['default_display_currency'] = config['預設顯示幣種']

    # 遷移 '匯率設定' -> 'exchange_settings'
    if '匯率設定' in config and 'exchange_settings' not in config:
        old_ex = config['匯率設定']
        config['exchange_settings'] = {
            'start_date': old_ex.get('起始日期', old_ex.get('start_date', '2024-01-01'))
        }

    # 遷移 '股票設定' -> 'stock_settings'
    if '股票設定' in config and 'stock_settings' not in config:
        config['stock_settings'] = config['股票設定']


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
    rate_str = str(config.get('exchange_rate', {})) + str(len(config.get('exchange_rate_history', {})))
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
        config: 系統設定（包含 'exchange_rate' 和 'exchange_rate_history'）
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
    if date_str and date_str in config.get('exchange_rate_history', {}):
        rate = config['exchange_rate_history'][date_str].get(currency, config['exchange_rate'].get(currency, 1))
        _rate_cache[cache_key] = rate
        return rate

    # Step 2: 向前查找最近日期
    if date_str:
        sorted_dates = sorted(config.get('exchange_rate_history', {}).keys(), reverse=True)
        for hist_date in sorted_dates:
            if hist_date <= date_str:
                rate = config['exchange_rate_history'][hist_date].get(currency, config['exchange_rate'].get(currency, 1))
                _rate_cache[cache_key] = rate
                return rate

    # Step 3: 使用預設匯率
    rate = config['exchange_rate'].get(currency, 1)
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
    currencies = [c for c in config.get('exchange_rate', {}).keys() if c != '臺幣']

    if not currencies:
        return {'success': False, 'rates': {}, 'message': '沒有需要更新的幣種'}

    # 嘗試獲取當前匯率
    rates = fetch_exchange_rates_from_api(currencies)

    if not rates:
        return {'success': False, 'rates': {}, 'message': 'API 獲取失敗'}

    # 更新預設匯率
    for currency, rate in rates.items():
        config['exchange_rate'][currency] = rate

    # 儲存到匯率歷史
    if 'exchange_rate_history' not in config:
        config['exchange_rate_history'] = {}

    config['exchange_rate_history'][today] = rates.copy()

    # 儲存設定
    save_config(config)

    # 清除快取
    clear_rate_cache()

    return {
        'success': True,
        'rates': rates,
        'message': f'已更新 {len(rates)} 個幣種的匯率'
    }


def is_after_market_close():
    """
    檢查現在是否已過收盤時間（下午5點後）

    Returns:
        bool: True 如果現在時間是下午5點後
    """
    now = datetime.now()
    return now.hour >= 17


def should_update_rates_today(config):
    """
    檢查今天是否需要更新匯率
    條件：下午5點後且今天還沒有更新過

    Returns:
        bool: True 如果需要更新
    """
    if not is_after_market_close():
        return False
    today = datetime.now().strftime('%Y-%m-%d')
    history = config.get('exchange_rate_history', {})
    return today not in history


def should_update_stocks_today(config):
    """
    檢查今天是否需要更新股票價格
    條件：下午5點後且今天還沒有更新過

    Returns:
        bool: True 如果需要更新
    """
    if not is_after_market_close():
        return False
    today = datetime.now().strftime('%Y-%m-%d')
    last_update = config.get('stock_settings', {}).get('last_price_update', '')
    return last_update != today


def get_auto_update_stocks():
    """
    獲取所有啟用自動更新的股票列表

    Returns:
        list: [{'code': str, 'stock_market': str}, ...]
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("""
            SELECT DISTINCT code, stock_market
            FROM stock_metadata
            WHERE auto_update = 1 AND status = '啟用'
        """)
        stocks = [{'code': row[0], 'stock_market': row[1]} for row in cursor.fetchall()]
    return stocks


def update_all_stock_prices(config):
    """
    更新所有啟用自動更新的股票價格

    Returns:
        dict: {'success': bool, 'updated': int, 'failed': int, 'message': str}
    """
    stocks = get_auto_update_stocks()
    if not stocks:
        return {'success': True, 'updated': 0, 'failed': 0, 'message': '沒有需要更新的股票'}

    today = datetime.now().strftime('%Y-%m-%d')
    updated = 0
    failed = 0

    for stock in stocks:
        code = stock['code']
        try:
            price = fetch_yahoo_price(code)
            if price and price > 0:
                save_closing_price(code, today, price, source='yahoo')
                updated += 1
            else:
                failed += 1
        except Exception as e:
            print(f"更新 {code} 價格失敗: {e}")
            failed += 1

    # 更新最後更新日期到設定檔
    if 'stock_settings' not in config:
        config['stock_settings'] = {}
    config['stock_settings']['last_price_update'] = today

    return {
        'success': True,
        'updated': updated,
        'failed': failed,
        'message': f'已更新 {updated} 支股票價格' + (f'，{failed} 支失敗' if failed > 0 else '')
    }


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

    history = config.get('exchange_rate_history', {})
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

    if 'exchange_rate_history' not in config:
        config['exchange_rate_history'] = {}

    history = config['exchange_rate_history']
    currencies = [c for c in config.get('exchange_rate', {}).keys() if c != '臺幣']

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
                rate_data = {k: v for k, v in config.get('exchange_rate', {}).items() if k != '臺幣'}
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
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        if include_closed:
            df = pd.read_sql_query("SELECT * FROM asset_metadata ORDER BY name, institution, type", conn)
        else:
            df = pd.read_sql_query("SELECT * FROM asset_metadata WHERE status='啟用' ORDER BY name, institution, type", conn)
    return df


def save_asset_metadata(data):
    """儲存資產基本資料"""
    with DatabaseConnection() as (conn, cursor):
        cursor.execute('''
            INSERT INTO asset_metadata (name, institution, type, currency, notes, status)
            VALUES (?, ?, ?, ?, ?, '啟用')
        ''', (data['name'], data['institution'], data['type'], data['currency'], data.get('notes', '')))
        asset_id = cursor.lastrowid

    # 記錄變更歷史
    log_change_history('INSERT', 'asset_metadata', asset_id, None, data,
                       data.get('name'), data.get('institution'), data.get('type'))
    return asset_id


def update_asset_metadata(asset_id, data):
    """更新資產基本資料"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得舊值
        cursor.execute("SELECT name, institution, type, currency, notes FROM asset_metadata WHERE id=?", (asset_id,))
        row = cursor.fetchone()
        old_values = {'name': row[0], 'institution': row[1], 'type': row[2], 'currency': row[3], 'notes': row[4]} if row else None

        cursor.execute('''
            UPDATE asset_metadata SET name=?, institution=?, type=?, currency=?, notes=?, updated_at=?
            WHERE id=?
        ''', (data['name'], data['institution'], data['type'], data['currency'], data.get('notes', ''),
              datetime.now().strftime('%Y-%m-%d %H:%M:%S'), asset_id))

    # 記錄變更歷史
    log_change_history('UPDATE', 'asset_metadata', asset_id, old_values, data,
                       data.get('name'), data.get('institution'), data.get('type'))


def close_asset_metadata(asset_id):
    """結清資產（標記為結清，不刪除）"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得舊值
        cursor.execute("SELECT name, institution, type, status FROM asset_metadata WHERE id=?", (asset_id,))
        row = cursor.fetchone()
        old_values = {'status': row[3]} if row else None
        name, inst, type_ = (row[0], row[1], row[2]) if row else (None, None, None)

        cursor.execute('''
            UPDATE asset_metadata SET status='結清', closed_date=?, updated_at=?
            WHERE id=?
        ''', (datetime.now().strftime('%Y-%m-%d'), datetime.now().strftime('%Y-%m-%d %H:%M:%S'), asset_id))

    # 記錄變更歷史
    log_change_history('UPDATE', 'asset_metadata', asset_id, old_values,
                       {'status': '結清', 'closed_date': datetime.now().strftime('%Y-%m-%d')},
                       name, inst, type_)


def reopen_asset_metadata(asset_id):
    """重新啟用已結清的資產"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得舊值
        cursor.execute("SELECT name, institution, type, status, closed_date FROM asset_metadata WHERE id=?", (asset_id,))
        row = cursor.fetchone()
        old_values = {'status': row[3], 'closed_date': row[4]} if row else None
        name, inst, type_ = (row[0], row[1], row[2]) if row else (None, None, None)

        cursor.execute('''
            UPDATE asset_metadata SET status='啟用', closed_date=NULL, updated_at=?
            WHERE id=?
        ''', (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), asset_id))

    # 記錄變更歷史
    log_change_history('UPDATE', 'asset_metadata', asset_id, old_values,
                       {'status': '啟用', 'closed_date': None}, name, inst, type_)


def delete_asset_metadata(asset_id):
    """永久刪除資產基本資料（謹慎使用）"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得舊值
        cursor.execute("SELECT name, institution, type, currency, notes, status FROM asset_metadata WHERE id=?", (asset_id,))
        row = cursor.fetchone()
        old_values = {'name': row[0], 'institution': row[1], 'type': row[2], 'currency': row[3], 'notes': row[4], 'status': row[5]} if row else None
        name, inst, type_ = (row[0], row[1], row[2]) if row else (None, None, None)

        # 先刪除相關的交易記錄和初始持倉
        cursor.execute("DELETE FROM asset_transactions WHERE asset_id=?", (asset_id,))
        cursor.execute("DELETE FROM asset_initial_holdings WHERE asset_id=?", (asset_id,))
        cursor.execute("DELETE FROM asset_metadata WHERE id=?", (asset_id,))

    # 記錄變更歷史
    log_change_history('DELETE', 'asset_metadata', asset_id, old_values, None, name, inst, type_)


# ==================== 資產初始記錄操作 ====================

def load_asset_initial_holdings(asset_id=None):
    """載入資產初始記錄"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        if asset_id:
            df = pd.read_sql_query(
                "SELECT * FROM asset_initial_holdings WHERE asset_id = ?",
                conn, params=[asset_id]
            )
        else:
            df = pd.read_sql_query("SELECT * FROM asset_initial_holdings ORDER BY name, institution", conn)
    return df


def get_asset_initial_holding(asset_id):
    """取得特定資產的初始記錄"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("""
            SELECT asset_id, name, institution, type, currency, original_amount, base_date
            FROM asset_initial_holdings WHERE asset_id = ?
        """, (asset_id,))
        result = cursor.fetchone()
    if result:
        return {
            'asset_id': result[0],
            'name': result[1],
            'institution': result[2],
            'type': result[3],
            'currency': result[4],
            'original_amount': result[5],
            'base_date': result[6]
        }
    return None


def save_asset_initial_holding(data):
    """儲存資產初始記錄"""
    with DatabaseConnection() as (conn, cursor):

        # 檢查是否已存在
        cursor.execute("SELECT id, original_amount, base_date FROM asset_initial_holdings WHERE asset_id = ?", (data['asset_id'],))
        existing = cursor.fetchone()
        old_values = {'original_amount': existing[1], 'base_date': existing[2]} if existing else None
        operation = 'UPDATE' if existing else 'INSERT'

        cursor.execute('''
            INSERT OR REPLACE INTO asset_initial_holdings
            (asset_id, name, institution, type, currency, original_amount, base_date)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', (data['asset_id'], data['name'], data['institution'], data['type'],
              data['currency'], data['original_amount'], data['base_date']))
        record_id = cursor.lastrowid

    # 記錄變更歷史
    log_change_history(operation, 'asset_initial_holdings', record_id, old_values, data,
                       data.get('name'), data.get('institution'), data.get('type'))

    # 初始記錄變更後，該日期之後的快照需重新計算
    # 比較新舊 base_date，使用較早的日期
    old_base_date = old_values.get('base_date') if old_values else None
    new_base_date = data.get('base_date')
    invalidate_date = min(old_base_date, new_base_date) if old_base_date and new_base_date else (old_base_date or new_base_date)
    if invalidate_date:
        delete_asset_snapshots(after_date=invalidate_date)


def delete_asset_initial_holding(asset_id):
    """刪除資產初始記錄"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得舊值
        cursor.execute("SELECT id, name, institution, type, currency, original_amount, base_date FROM asset_initial_holdings WHERE asset_id = ?", (asset_id,))
        row = cursor.fetchone()
        old_values = {'name': row[1], 'institution': row[2], 'type': row[3], 'currency': row[4], 'original_amount': row[5], 'base_date': row[6]} if row else None
        record_id = row[0] if row else None
        name, inst, type_ = (row[1], row[2], row[3]) if row else (None, None, None)
        base_date = row[6] if row else None

        cursor.execute("DELETE FROM asset_initial_holdings WHERE asset_id = ?", (asset_id,))

    # 記錄變更歷史
    if record_id:
        log_change_history('DELETE', 'asset_initial_holdings', record_id, old_values, None, name, inst, type_)

    # 刪除初始記錄後，該日期之後的快照需重新計算
    if base_date:
        delete_asset_snapshots(after_date=base_date)


# ==================== 資產交易記錄操作 ====================

def load_asset_transactions(asset_id=None, start_date=None, end_date=None):
    """載入資產交易記錄"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        query = "SELECT * FROM asset_transactions WHERE 1=1"
        params = []
        if asset_id:
            query += " AND asset_id = ?"
            params.append(asset_id)
        if start_date:
            query += " AND date >= ?"
            params.append(start_date)
        if end_date:
            query += " AND date <= ?"
            params.append(end_date)
        query += " ORDER BY date DESC, id DESC"
        df = pd.read_sql_query(query, conn, params=params if params else None)
    return df


def save_asset_transaction(data):
    """儲存資產交易記錄"""
    with DatabaseConnection() as (conn, cursor):
        cursor.execute('''
            INSERT INTO asset_transactions
            (asset_id, date, name, institution, type, currency, transaction_type, original_amount, investment_principal, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (data['asset_id'], data['date'], data['name'], data['institution'],
              data['type'], data['currency'], data['transaction_type'], data['original_amount'],
              data.get('investment_principal'), data.get('notes', '')))
        record_id = cursor.lastrowid

    # 記錄變更歷史
    log_change_history('INSERT', 'asset_transactions', record_id, None, data,
                       data.get('name'), data.get('institution'), data.get('transaction_type'))

    # 新增交易後，該日期之後的快照需重新計算
    delete_asset_snapshots(after_date=data.get('date'))


def delete_asset_transaction(transaction_id):
    """刪除資產交易記錄"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得舊值
        cursor.execute("SELECT name, institution, type, currency, transaction_type, original_amount, date, notes FROM asset_transactions WHERE id = ?", (transaction_id,))
        row = cursor.fetchone()
        old_values = {'name': row[0], 'institution': row[1], 'type': row[2], 'currency': row[3], 'transaction_type': row[4], 'original_amount': row[5], 'date': row[6], 'notes': row[7]} if row else None
        name, inst, type_ = (row[0], row[1], row[4]) if row else (None, None, None)
        trans_date = row[6] if row else None

        cursor.execute("DELETE FROM asset_transactions WHERE id = ?", (transaction_id,))

    # 記錄變更歷史
    if old_values:
        log_change_history('DELETE', 'asset_transactions', transaction_id, old_values, None, name, inst, type_)

    # 刪除交易後，該日期之後的快照需重新計算
    if trans_date:
        delete_asset_snapshots(after_date=trans_date)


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
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        # Step 1: 查找最新的「更新」記錄（更新餘額=現值）
        cursor.execute("""
            SELECT id, original_amount, date, investment_principal
            FROM asset_transactions
            WHERE asset_id = ? AND transaction_type = '更新' AND date <= ?
            ORDER BY date DESC, id DESC LIMIT 1
        """, (asset_id, target_date))
        latest_update = cursor.fetchone()

        # 獲取幣種和類型（從 asset_metadata）
        cursor.execute("SELECT currency, type FROM asset_metadata WHERE id = ?", (asset_id,))
        meta_row = cursor.fetchone()
        currency = meta_row[0] if meta_row else '臺幣'
        asset_type = meta_row[1] if meta_row else ''

        if latest_update:
            # 有「更新」記錄，以此為基準（這是基金的「現值」）
            update_id = latest_update[0]
            orig_amount = latest_update[1] or 0
            base_date = latest_update[2]
            stored_principal = latest_update[3]  # 從交易記錄讀取投資本金
        else:
            # 沒有「更新」記錄，查找初始記錄
            update_id = 0
            initial = get_asset_initial_holding(asset_id)

            if initial:
                if initial['base_date'] > target_date:
                    # 初始記錄的基準日期在目標日期之後，該資產尚不存在
                    orig_amount = 0
                    base_date = initial['base_date']
                    currency = initial['currency']
                else:
                    orig_amount = initial['original_amount']
                    base_date = initial['base_date']
                    currency = initial['currency']
            else:
                # 沒有初始記錄，從0開始計算
                orig_amount = 0
                base_date = '1900-01-01'

        # Step 2: 獲取 base_date 之後到 target_date 之間的交易記錄（不含「更新」類型）
        # 同一天的交易需要用 id 判斷是否在更新之後
        cursor.execute("""
            SELECT transaction_type, original_amount, date
            FROM asset_transactions
            WHERE asset_id = ?
              AND ((date > ? AND date <= ?) OR (date = ? AND id > ?))
              AND transaction_type != '更新'
            ORDER BY date ASC, id ASC
        """, (asset_id, base_date, target_date, base_date, update_id))
        transactions = cursor.fetchall()

        # Step 3: 計算投資本金
        if latest_update and stored_principal is not None:
            # 「更新」記錄中已存有投資本金，以此為基準
            inv_principal = stored_principal
            # 加上「更新」之後到 target_date 之間的存入/提出
            cursor.execute("""
                SELECT transaction_type, original_amount
                FROM asset_transactions
                WHERE asset_id = ?
                  AND ((date > ? AND date <= ?) OR (date = ? AND id > ?))
                  AND transaction_type IN ('存入', '提出', '轉入', '轉出')
                ORDER BY date ASC, id ASC
            """, (asset_id, base_date, target_date, base_date, update_id))
            post_update_capital = cursor.fetchall()
        else:
            # 沒有儲存的投資本金，從初始記錄開始累計
            initial = get_asset_initial_holding(asset_id)
            if initial and initial['base_date'] <= target_date:
                inv_principal = initial['original_amount']
            else:
                inv_principal = 0
            # 獲取所有存入/提出交易（從開始到 target_date）
            cursor.execute("""
                SELECT transaction_type, original_amount
                FROM asset_transactions
                WHERE asset_id = ? AND date <= ? AND transaction_type IN ('存入', '提出', '轉入', '轉出')
                ORDER BY date ASC, id ASC
            """, (asset_id, target_date))
            post_update_capital = cursor.fetchall()

    # Process capital transactions outside the with block
    for trans in post_update_capital:
        trans_type, trans_amount = trans
        if trans_type in ['存入', '轉入']:
            inv_principal += trans_amount
        elif trans_type in ['提出', '轉出']:
            inv_principal -= trans_amount

    # Step 4: 應用交易計算現值
    for trans in transactions:
        trans_type, trans_amount, _ = trans
        if trans_type in ['存入', '利息', '轉入', '收入']:
            orig_amount += trans_amount
        elif trans_type in ['提出', '轉出']:
            orig_amount -= trans_amount
        elif trans_type == '支出':
            # 支出類型：金額已經是負數，直接加上
            orig_amount += trans_amount

    # 計算臺幣金額
    rate = get_rate_for_date(config, target_date, currency)
    twd_amount = orig_amount * rate if orig_amount else 0
    twd_principal = inv_principal * rate if inv_principal else 0

    # 計算損益和報酬率
    total_pnl = orig_amount - inv_principal
    twd_pnl = twd_amount - twd_principal
    return_rate = (total_pnl / inv_principal * 100) if inv_principal > 0 else 0

    return {
        'asset_id': asset_id,
        'original_amount': orig_amount,
        'currency': currency,
        'exchange_rate': rate,
        'twd_amount': twd_amount,
        'base_date': base_date,
        'type': asset_type,
        'investment_principal': inv_principal,
        'twd_principal': twd_principal,
        'total_profit_loss': total_pnl,
        'twd_profit_loss': twd_pnl,
        'return_rate': return_rate
    }


def calculate_all_assets_at_date(target_date, config, name=None):
    """
    計算所有資產在指定日期的金額（優化版：批次查詢）

    優化：使用 3 個批次查詢取代 N*6 個個別查詢
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        # 批次查詢 1: 載入啟用中的資產基本資料
        if name:
            asset_meta = pd.read_sql_query(
                "SELECT * FROM asset_metadata WHERE status='啟用' AND name = ? ORDER BY id",
                conn, params=[name]
            )
        else:
            asset_meta = pd.read_sql_query(
                "SELECT * FROM asset_metadata WHERE status='啟用' ORDER BY id",
                conn
            )

        if asset_meta.empty:
            return pd.DataFrame()

        asset_ids = asset_meta['id'].tolist()

        # 批次查詢 2: 載入所有相關的初始記錄
        placeholders = ','.join(['?'] * len(asset_ids))
        initial_df = pd.read_sql_query(
            f"SELECT * FROM asset_initial_holdings WHERE asset_id IN ({placeholders})",
            conn, params=asset_ids
        )
        # 轉換為字典方便查詢
        initial_map = {}
        for _, row in initial_df.iterrows():
            initial_map[row['asset_id']] = {
                'original_amount': row['original_amount'],
                'base_date': row['base_date'],
                'currency': row['currency']
            }

        # 批次查詢 3: 載入所有相關的交易記錄（到 target_date 為止）
        trans_df = pd.read_sql_query(
            f"""SELECT * FROM asset_transactions
                WHERE asset_id IN ({placeholders}) AND date <= ?
                ORDER BY asset_id, date ASC, id ASC""",
            conn, params=asset_ids + [target_date]
        )

        # 批次查詢 4: 檢查有無任何交易記錄（用於 has_activity 判斷）
        all_trans_df = pd.read_sql_query(
            f"SELECT DISTINCT asset_id FROM asset_transactions WHERE asset_id IN ({placeholders})",
            conn, params=asset_ids
        )
        assets_with_transactions = set(all_trans_df['asset_id'].tolist())

    # 在記憶體中處理每個資產
    results = []
    for _, asset in asset_meta.iterrows():
        asset_id = asset['id']
        currency = asset['currency']
        asset_type = asset['type']

        # 取得該資產的交易記錄
        asset_trans = trans_df[trans_df['asset_id'] == asset_id]

        # Step 1: 查找最新的「更新」記錄
        update_trans = asset_trans[asset_trans['transaction_type'] == '更新']
        if not update_trans.empty:
            latest_update = update_trans.iloc[-1]  # 已按日期排序，取最後一筆
            update_id = latest_update['id']
            orig_amount = latest_update['original_amount'] or 0
            base_date = latest_update['date']
            stored_principal = latest_update.get('investment_principal')
            if pd.isna(stored_principal):
                stored_principal = None
        else:
            update_id = 0
            initial = initial_map.get(asset_id)
            if initial:
                if initial['base_date'] > target_date:
                    # 初始記錄的基準日期在目標日期之後，該資產尚不存在
                    orig_amount = 0
                    base_date = initial['base_date']
                    currency = initial['currency']
                else:
                    orig_amount = initial['original_amount']
                    base_date = initial['base_date']
                    currency = initial['currency']
            else:
                orig_amount = 0
                base_date = '1900-01-01'

        # Step 2: 獲取 base_date 之後的交易記錄（不含「更新」類型）
        if update_id > 0:
            # 同一天的交易需要用 id 判斷是否在更新之後
            after_base = asset_trans[
                ((asset_trans['date'] > base_date) |
                 ((asset_trans['date'] == base_date) & (asset_trans['id'] > update_id))) &
                (asset_trans['transaction_type'] != '更新')
            ]
        else:
            after_base = asset_trans[
                (asset_trans['date'] > base_date) &
                (asset_trans['transaction_type'] != '更新')
            ]

        # Step 3: 計算投資本金
        capital_types = ['存入', '提出', '轉入', '轉出']
        if not update_trans.empty and stored_principal is not None:
            # 「更新」記錄中已存有投資本金，以此為基準
            inv_principal = stored_principal
            # 加上「更新」之後的存入/提出
            if update_id > 0:
                post_capital = asset_trans[
                    ((asset_trans['date'] > base_date) |
                     ((asset_trans['date'] == base_date) & (asset_trans['id'] > update_id))) &
                    (asset_trans['transaction_type'].isin(capital_types))
                ]
            else:
                post_capital = asset_trans[
                    (asset_trans['date'] > base_date) &
                    (asset_trans['transaction_type'].isin(capital_types))
                ]
            for _, trans in post_capital.iterrows():
                if trans['transaction_type'] in ['存入', '轉入']:
                    inv_principal += trans['original_amount']
                elif trans['transaction_type'] in ['提出', '轉出']:
                    inv_principal -= trans['original_amount']
        else:
            # 沒有儲存的投資本金，從初始記錄開始累計
            initial = initial_map.get(asset_id)
            if initial and initial['base_date'] <= target_date:
                inv_principal = initial['original_amount']
            else:
                inv_principal = 0
            capital_trans = asset_trans[asset_trans['transaction_type'].isin(capital_types)]
            for _, trans in capital_trans.iterrows():
                if trans['transaction_type'] in ['存入', '轉入']:
                    inv_principal += trans['original_amount']
                elif trans['transaction_type'] in ['提出', '轉出']:
                    inv_principal -= trans['original_amount']

        # Step 4: 應用交易計算現值
        for _, trans in after_base.iterrows():
            trans_type = trans['transaction_type']
            trans_amount = trans['original_amount']
            if trans_type in ['存入', '利息', '轉入', '收入']:
                orig_amount += trans_amount
            elif trans_type in ['提出', '轉出']:
                orig_amount -= trans_amount
            elif trans_type == '支出':
                orig_amount += trans_amount  # 支出金額已經是負數

        # 計算臺幣金額
        rate = get_rate_for_date(config, target_date, currency)
        twd_amount = orig_amount * rate if orig_amount else 0
        twd_principal = inv_principal * rate if inv_principal else 0

        # 計算損益和報酬率
        total_pnl = orig_amount - inv_principal
        twd_pnl = twd_amount - twd_principal
        return_rate = (total_pnl / inv_principal * 100) if inv_principal > 0 else 0

        # 檢查是否有任何活動
        has_activity = (orig_amount != 0 or base_date != '1900-01-01' or
                       asset_id in assets_with_transactions or
                       asset_id in initial_map)

        if has_activity:
            results.append({
                'asset_id': asset_id,
                'name': asset['name'],
                'institution': asset['institution'],
                'type': asset['type'],
                'currency': asset['currency'],
                'original_amount': orig_amount,
                'exchange_rate': rate,
                'twd_amount': twd_amount,
                'base_date': base_date,
                'investment_principal': inv_principal,
                'twd_principal': twd_principal,
                'total_profit_loss': total_pnl,
                'twd_profit_loss': twd_pnl,
                'return_rate': return_rate
            })

    return pd.DataFrame(results) if results else pd.DataFrame()


def get_asset_latest_transaction(asset_id):
    """取得資產的最新異動記錄"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        # 取得最新一筆交易記錄
        cursor.execute("""
            SELECT date, transaction_type, original_amount
            FROM asset_transactions
            WHERE asset_id = ?
            ORDER BY date DESC, id DESC
            LIMIT 1
        """, (asset_id,))
        latest = cursor.fetchone()

        if not latest:
            return None

        latest_date, latest_type, latest_amount = latest

        # 如果是「更新」類型，取得前一筆記錄來顯示變化
        prev_amount = None
        if latest_type == '更新':
            cursor.execute("""
                SELECT original_amount
                FROM asset_transactions
                WHERE asset_id = ? AND (date < ? OR (date = ? AND id < (
                    SELECT id FROM asset_transactions
                    WHERE asset_id = ? ORDER BY date DESC, id DESC LIMIT 1
                )))
                ORDER BY date DESC, id DESC
                LIMIT 1
            """, (asset_id, latest_date, latest_date, asset_id))
            prev = cursor.fetchone()
            if prev:
                prev_amount = prev[0]
            else:
                # 沒有前一筆交易，查初始記錄
                cursor.execute("""
                    SELECT original_amount FROM asset_initial_holdings WHERE asset_id = ?
                """, (asset_id,))
                init = cursor.fetchone()
                if init:
                    prev_amount = init[0]

    return {
        'date': latest_date,
        'transaction_type': latest_type,
        'amount': latest_amount,
        'prev_amount': prev_amount
    }


# ==================== 股票基本資料操作 ====================

def load_stock_metadata(include_closed=False):
    """載入股票基本資料"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        if include_closed:
            df = pd.read_sql_query("SELECT * FROM stock_metadata ORDER BY code", conn)
        else:
            df = pd.read_sql_query("SELECT * FROM stock_metadata WHERE status='啟用' OR status IS NULL ORDER BY code", conn)
    return df


def save_stock_metadata_item(data):
    """儲存股票基本資料"""
    with DatabaseConnection() as (conn, cursor):

        # 檢查是否已存在
        cursor.execute("SELECT id, stock_name, stock_market, currency FROM stock_metadata WHERE code = ?", (data['code'],))
        existing = cursor.fetchone()
        old_values = {'stock_name': existing[1], 'stock_market': existing[2], 'currency': existing[3]} if existing else None
        operation = 'UPDATE' if existing else 'INSERT'
        record_id = existing[0] if existing else None

        auto_update = data.get('auto_update', 1)
        remaining_shares = data.get('remaining_shares', 0)
        dividend_amount = data.get('dividend_amount', 0)
        linked_bank = data.get('linked_bank_account', None)
        cursor.execute('''
            INSERT OR REPLACE INTO stock_metadata (code, stock_name, stock_market, currency, auto_update, remaining_shares, dividend_amount, linked_bank_account, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, '啟用')
        ''', (data['code'], data['stock_name'], data['stock_market'], data['currency'], auto_update, remaining_shares, dividend_amount, linked_bank))
        if not record_id:
            record_id = cursor.lastrowid

    # 記錄變更歷史
    log_change_history(operation, 'stock_metadata', record_id, old_values, data,
                       None, None, data.get('code'))


def update_stock_linked_bank(code, asset_id):
    """更新股票連接銀行賬戶"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得舊值
        cursor.execute("SELECT id, linked_bank_account FROM stock_metadata WHERE code=?", (code,))
        row = cursor.fetchone()
        record_id = row[0] if row else None
        old_values = {'linked_bank_account': row[1]} if row else None

        cursor.execute('''
            UPDATE stock_metadata SET linked_bank_account=?, updated_at=?
            WHERE code=?
        ''', (asset_id, datetime.now().strftime('%Y-%m-%d %H:%M:%S'), code))

    # 記錄變更歷史
    if record_id:
        log_change_history('UPDATE', 'stock_metadata', record_id, old_values,
                           {'linked_bank_account': asset_id}, None, None, code)


def update_stock_auto_update(code, auto_update):
    """更新股票自動更新設定"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得舊值
        cursor.execute("SELECT id, auto_update FROM stock_metadata WHERE code=?", (code,))
        row = cursor.fetchone()
        record_id = row[0] if row else None
        old_values = {'auto_update': row[1]} if row else None

        cursor.execute('''
            UPDATE stock_metadata SET auto_update=?, updated_at=?
            WHERE code=?
        ''', (1 if auto_update else 0, datetime.now().strftime('%Y-%m-%d %H:%M:%S'), code))

    # 記錄變更歷史
    if record_id:
        log_change_history('UPDATE', 'stock_metadata', record_id, old_values,
                           {'auto_update': 1 if auto_update else 0}, None, None, code)


def update_stock_metadata_fields(code, remaining_shares=None, dividend_amount=None):
    """更新股票剩餘股數和除息金額"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得舊值
        cursor.execute("SELECT id, remaining_shares, dividend_amount FROM stock_metadata WHERE code=?", (code,))
        row = cursor.fetchone()
        record_id = row[0] if row else None
        old_values = {'remaining_shares': row[1], 'dividend_amount': row[2]} if row else None

        updates = []
        params = []
        new_values = {}
        if remaining_shares is not None:
            updates.append("remaining_shares=?")
            params.append(remaining_shares)
            new_values['remaining_shares'] = remaining_shares
        if dividend_amount is not None:
            updates.append("dividend_amount=?")
            params.append(dividend_amount)
            new_values['dividend_amount'] = dividend_amount
        if updates:
            updates.append("updated_at=?")
            params.append(datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
            params.append(code)
            cursor.execute(f'''
                UPDATE stock_metadata SET {", ".join(updates)}
                WHERE code=?
            ''', params)

            # 記錄變更歷史
            if record_id and new_values:
                log_change_history('UPDATE', 'stock_metadata', record_id, old_values, new_values, None, None, code)


def close_stock_metadata(code):
    """結清股票"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得舊值
        cursor.execute("SELECT id, status FROM stock_metadata WHERE code=?", (code,))
        row = cursor.fetchone()
        record_id = row[0] if row else None
        old_values = {'status': row[1]} if row else None

        cursor.execute('''
            UPDATE stock_metadata SET status='結清', closed_date=?, updated_at=?
            WHERE code=?
        ''', (datetime.now().strftime('%Y-%m-%d'), datetime.now().strftime('%Y-%m-%d %H:%M:%S'), code))

    # 記錄變更歷史
    if record_id:
        log_change_history('UPDATE', 'stock_metadata', record_id, old_values,
                           {'status': '結清', 'closed_date': datetime.now().strftime('%Y-%m-%d')}, None, None, code)


def reopen_stock_metadata(code):
    """重新啟用股票"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得舊值
        cursor.execute("SELECT id, status, closed_date FROM stock_metadata WHERE code=?", (code,))
        row = cursor.fetchone()
        record_id = row[0] if row else None
        old_values = {'status': row[1], 'closed_date': row[2]} if row else None

        cursor.execute('''
            UPDATE stock_metadata SET status='啟用', closed_date=NULL, updated_at=?
            WHERE code=?
        ''', (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), code))

    # 記錄變更歷史
    if record_id:
        log_change_history('UPDATE', 'stock_metadata', record_id, old_values,
                           {'status': '啟用', 'closed_date': None}, None, None, code)


def delete_stock_metadata_item(code):
    """刪除股票基本資料"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得舊值
        cursor.execute("SELECT id, stock_name, stock_market, currency, status FROM stock_metadata WHERE code=?", (code,))
        row = cursor.fetchone()
        record_id = row[0] if row else None
        old_values = {'code': code, 'stock_name': row[1], 'stock_market': row[2], 'currency': row[3], 'status': row[4]} if row else None

        cursor.execute("DELETE FROM stock_metadata WHERE code=?", (code,))

    # 記錄變更歷史
    if record_id:
        log_change_history('DELETE', 'stock_metadata', record_id, old_values, None, None, None, code)


# ==================== 股票標籤操作 ====================

def load_stock_tags():
    """載入所有股票標籤"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        df = pd.read_sql_query("SELECT * FROM stock_tags ORDER BY sort_order, tag_name", conn)
    return df


def load_stock_tags_by_category():
    """按分類載入股票標籤"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        df = pd.read_sql_query("SELECT * FROM stock_tags ORDER BY category, sort_order, tag_name", conn)
    # 轉換為按分類分組的字典
    result = {}
    for _, row in df.iterrows():
        category = row['category']
        if category not in result:
            result[category] = []
        result[category].append({
            'id': row['id'],
            'tag_name': row['tag_name'],
            'color': row['color'],
            'sort_order': row['sort_order']
        })
    return result


def save_stock_tag(tag_name, color='#6c757d', category='自訂', sort_order=0):
    """新增或更新股票標籤"""
    with DatabaseConnection() as (conn, cursor):
        cursor.execute('''
            INSERT OR REPLACE INTO stock_tags (tag_name, color, category, sort_order)
            VALUES (?, ?, ?, ?)
        ''', (tag_name, color, category, sort_order))
        tag_id = cursor.lastrowid
    return tag_id


def update_stock_tag(tag_id, tag_name=None, color=None, category=None, sort_order=None):
    """更新股票標籤"""
    with DatabaseConnection() as (conn, cursor):

        updates = []
        params = []
        if tag_name is not None:
            updates.append("tag_name = ?")
            params.append(tag_name)
        if color is not None:
            updates.append("color = ?")
            params.append(color)
        if category is not None:
            updates.append("category = ?")
            params.append(category)
        if sort_order is not None:
            updates.append("sort_order = ?")
            params.append(sort_order)

        if updates:
            params.append(tag_id)
            cursor.execute(f"UPDATE stock_tags SET {', '.join(updates)} WHERE id = ?", params)


def delete_stock_tag(tag_id):
    """刪除股票標籤（會同時刪除相關的對應關係）"""
    with DatabaseConnection() as (conn, cursor):
        # 先刪除對應關係
        cursor.execute("DELETE FROM stock_tag_mapping WHERE tag_id = ?", (tag_id,))
        # 再刪除標籤
        cursor.execute("DELETE FROM stock_tags WHERE id = ?", (tag_id,))


def get_stock_tags(stock_code):
    """取得指定股票的所有標籤"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        df = pd.read_sql_query('''
            SELECT t.id, t.tag_name, t.color, t.category, t.sort_order
            FROM stock_tags t
            JOIN stock_tag_mapping m ON t.id = m.tag_id
            WHERE m.stock_code = ?
            ORDER BY t.sort_order, t.tag_name
        ''', conn, params=(stock_code,))
    return df


def set_stock_tags(stock_code, tag_ids):
    """設定股票的標籤（會清除舊的並設定新的）"""
    with DatabaseConnection() as (conn, cursor):
        # 清除舊的對應關係
        cursor.execute("DELETE FROM stock_tag_mapping WHERE stock_code = ?", (stock_code,))
        # 新增新的對應關係
        for tag_id in tag_ids:
            cursor.execute('''
                INSERT OR IGNORE INTO stock_tag_mapping (stock_code, tag_id)
                VALUES (?, ?)
            ''', (stock_code, tag_id))


def add_stock_tag(stock_code, tag_id):
    """為股票新增一個標籤"""
    with DatabaseConnection() as (conn, cursor):
        cursor.execute('''
            INSERT OR IGNORE INTO stock_tag_mapping (stock_code, tag_id)
            VALUES (?, ?)
        ''', (stock_code, tag_id))


def remove_stock_tag(stock_code, tag_id):
    """移除股票的一個標籤"""
    with DatabaseConnection() as (conn, cursor):
        cursor.execute("DELETE FROM stock_tag_mapping WHERE stock_code = ? AND tag_id = ?", (stock_code, tag_id))


def get_stocks_by_tag(tag_id):
    """取得擁有指定標籤的所有股票代號"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("SELECT stock_code FROM stock_tag_mapping WHERE tag_id = ?", (tag_id,))
        result = [row[0] for row in cursor.fetchall()]
    return result


def get_all_stock_tags_mapping():
    """取得所有股票的標籤對應（用於批量顯示）"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        df = pd.read_sql_query('''
            SELECT m.stock_code, t.id as tag_id, t.tag_name, t.color
            FROM stock_tag_mapping m
            JOIN stock_tags t ON m.tag_id = t.id
            ORDER BY m.stock_code, t.sort_order
        ''', conn)

    # 轉換為 {stock_code: [tags]} 格式
    result = {}
    for _, row in df.iterrows():
        code = row['stock_code']
        if code not in result:
            result[code] = []
        result[code].append({
            'id': row['tag_id'],
            'tag_name': row['tag_name'],
            'color': row['color']
        })
    return result


def calculate_holdings_by_tag_at_date(target_date, tag_category=None, name=None, config=None):
    """
    計算指定日期按標籤分組的持倉狀態

    Args:
        target_date: 目標日期 (YYYY-MM-DD 格式)
        tag_category: 標籤分類 (None=全部, '類型', '產業', '特性', '市場' 等)
        name: 可選，指定姓名篩選
        config: 設定檔（用於匯率）

    Returns:
        DataFrame 包含: 標籤名稱, 顏色, 台幣成本, 台幣市值, 盈虧, 盈虧率
    """
    # 1. 獲取所有持倉
    holdings_df = calculate_all_holdings_at_date(target_date, name, config)
    if holdings_df.empty:
        return pd.DataFrame()

    # 2. 獲取所有股票標籤映射
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        tags_df = pd.read_sql_query('''
            SELECT m.stock_code, t.id as tag_id, t.tag_name, t.color, t.category
            FROM stock_tag_mapping m
            JOIN stock_tags t ON m.tag_id = t.id
            ORDER BY m.stock_code, t.sort_order
        ''', conn)

    # 3. 如果指定了標籤分類，過濾標籤
    if tag_category:
        tags_df = tags_df[tags_df['category'] == tag_category]

    # 4. 轉換為 {stock_code: [(tag_name, color), ...]} 格式
    stock_tags_map = {}
    for _, row in tags_df.iterrows():
        code = row['stock_code']
        if code not in stock_tags_map:
            stock_tags_map[code] = []
        stock_tags_map[code].append({
            'tag_name': row['tag_name'],
            'color': row['color']
        })

    # 5. 計算每檔股票的台幣市值並按標籤聚合
    from db_operations import get_rate_for_date, get_closing_price

    tag_aggregation = {}  # {tag_name: {'color': color, '台幣成本': 0, '台幣市值': 0}}

    for _, row in holdings_df.iterrows():
        code = row['code']
        shares = row['shares']
        cost = row['total_cost']
        currency = row.get('currency', '臺幣')

        # 獲取收盤價
        price = get_closing_price(code, target_date)
        if price is None:
            avg_cost = cost / shares if shares > 0 else 0
            price = avg_cost

        market_value = shares * price

        # 匯率換算
        rate = 1
        if config and currency != '臺幣':
            rate = get_rate_for_date(config, target_date, currency)

        _twd = row.get('twd_total_cost')
        twd_cost = _twd if (_twd and pd.notna(_twd)) else (cost * rate)
        twd_value = market_value * rate

        # 獲取該股票的標籤
        stock_tag_list = stock_tags_map.get(code, [{'tag_name': '無標籤', 'color': '#cccccc'}])

        # 按標籤數量平均分配（一個股票可能有多個標籤）
        tag_count = len(stock_tag_list)
        for tag_info in stock_tag_list:
            tag_name = tag_info['tag_name']
            tag_color = tag_info['color']

            if tag_name not in tag_aggregation:
                tag_aggregation[tag_name] = {
                    'color': tag_color,
                    '台幣成本': 0,
                    '台幣市值': 0
                }

            # 平均分配到各標籤
            tag_aggregation[tag_name]['台幣成本'] += twd_cost / tag_count
            tag_aggregation[tag_name]['台幣市值'] += twd_value / tag_count

    # 6. 轉換為 DataFrame
    result = []
    for tag_name, data in tag_aggregation.items():
        pnl = data['台幣市值'] - data['台幣成本']
        pnl_rate = (pnl / data['台幣成本'] * 100) if data['台幣成本'] > 0 else 0

        result.append({
            'tag_name': tag_name,
            'color': data['color'],
            '台幣成本': data['台幣成本'],
            '台幣市值': data['台幣市值'],
            '盈虧': pnl,
            '盈虧率': pnl_rate
        })

    return pd.DataFrame(result) if result else pd.DataFrame()


def get_holdings_detail_by_tag(target_date, tag_category=None, name=None, config=None):
    """
    取得指定日期各標籤下的個股持倉明細

    Args:
        target_date: 目標日期 (YYYY-MM-DD 格式)
        tag_category: 標籤分類 (None=全部, '類型', '產業', '特性', '市場' 等)
        name: 可選，指定姓名篩選
        config: 設定檔（用於匯率）

    Returns:
        dict: {tag_name: DataFrame[code, stock_name, shares, cost, market_value, pnl, pnl_rate]}
    """
    # 1. 獲取所有持倉
    holdings_df = calculate_all_holdings_at_date(target_date, name, config)
    if holdings_df.empty:
        return {}

    # 2. 獲取所有股票標籤映射
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        tags_df = pd.read_sql_query('''
            SELECT m.stock_code, t.id as tag_id, t.tag_name, t.color, t.category
            FROM stock_tag_mapping m
            JOIN stock_tags t ON m.tag_id = t.id
            ORDER BY m.stock_code, t.sort_order
        ''', conn)

    # 3. 如果指定了標籤分類，過濾標籤
    if tag_category:
        tags_df = tags_df[tags_df['category'] == tag_category]

    # 4. 建立 {stock_code: [tag_name, ...]} 映射
    stock_tags_map = {}
    for _, row in tags_df.iterrows():
        code = row['stock_code']
        if code not in stock_tags_map:
            stock_tags_map[code] = []
        stock_tags_map[code].append(row['tag_name'])

    # 5. 計算每檔股票的明細並按標籤分組
    tag_holdings = {}  # {tag_name: [stock_info, ...]}

    for _, row in holdings_df.iterrows():
        code = row['code']
        stock_name = row.get('stock_name', code)
        shares = row['shares']
        cost = row['total_cost']
        currency = row.get('currency', '臺幣')

        # 獲取收盤價
        price = get_closing_price(code, target_date)
        if price is None:
            avg_cost = cost / shares if shares > 0 else 0
            price = avg_cost

        market_value = shares * price

        # 匯率換算
        rate = 1
        if config and currency != '臺幣':
            rate = get_rate_for_date(config, target_date, currency)

        _twd = row.get('twd_total_cost')
        twd_cost = _twd if (_twd and pd.notna(_twd)) else (cost * rate)
        twd_value = market_value * rate
        pnl = twd_value - twd_cost
        pnl_rate = (pnl / twd_cost * 100) if twd_cost > 0 else 0

        stock_info = {
            'code': code,
            'stock_name': stock_name,
            'shares': shares,
            'avg_cost': cost / shares if shares > 0 else 0,
            'current_price': price,
            'twd_cost': twd_cost,
            'twd_value': twd_value,
            'pnl': pnl,
            'pnl_rate': pnl_rate
        }

        # 獲取該股票的標籤
        stock_tag_list = stock_tags_map.get(code, ['無標籤'])

        for tag_name in stock_tag_list:
            if tag_name not in tag_holdings:
                tag_holdings[tag_name] = []
            tag_holdings[tag_name].append(stock_info)

    # 6. 轉換為 {tag_name: DataFrame} 格式
    result = {}
    for tag_name, stocks in tag_holdings.items():
        df = pd.DataFrame(stocks)
        # 按市值降序排序
        df = df.sort_values('twd_value', ascending=False)
        result[tag_name] = df

    return result


def calculate_holdings_time_series_by_tag(start_date, end_date, tag_category=None,
                                          name=None, granularity='month', config=None):
    """
    計算日期範圍內按標籤分組的持倉時間序列

    Args:
        start_date: 開始日期 (YYYY-MM-DD 格式)
        end_date: 結束日期 (YYYY-MM-DD 格式)
        tag_category: 標籤分類 (None=全部, '類型', '產業', '特性', '市場' 等)
        name: 可選，指定姓名篩選
        granularity: 時間粒度 ('day', 'week', 'month')
        config: 設定檔（用於匯率）

    Returns:
        DataFrame 包含: 日期, 標籤名稱, 顏色, 台幣成本, 台幣市值, 盈虧, 盈虧率
    """
    from datetime import datetime, timedelta

    # 1. 根據粒度生成日期列表
    start_dt = datetime.strptime(start_date, '%Y-%m-%d') if isinstance(start_date, str) else start_date
    end_dt = datetime.strptime(end_date, '%Y-%m-%d') if isinstance(end_date, str) else end_date

    date_list = []
    current = start_dt

    if granularity == 'day':
        # 每日
        while current <= end_dt:
            date_list.append(current.strftime('%Y-%m-%d'))
            current += timedelta(days=1)
    elif granularity == 'week':
        # 每週末（週日）
        # 先找到第一個週日
        days_until_sunday = (6 - current.weekday()) % 7
        if days_until_sunday == 0 and current.weekday() != 6:
            days_until_sunday = 7
        current += timedelta(days=days_until_sunday)
        while current <= end_dt:
            date_list.append(current.strftime('%Y-%m-%d'))
            current += timedelta(days=7)
        # 確保包含結束日期
        if not date_list or date_list[-1] != end_dt.strftime('%Y-%m-%d'):
            date_list.append(end_dt.strftime('%Y-%m-%d'))
    else:  # month
        # 每月底
        import calendar
        while current <= end_dt:
            # 獲取當月最後一天
            last_day = calendar.monthrange(current.year, current.month)[1]
            month_end = datetime(current.year, current.month, last_day)
            if month_end <= end_dt:
                date_list.append(month_end.strftime('%Y-%m-%d'))
            # 移到下個月
            if current.month == 12:
                current = datetime(current.year + 1, 1, 1)
            else:
                current = datetime(current.year, current.month + 1, 1)
        # 確保包含結束日期（如果不是月底）
        if not date_list or date_list[-1] != end_dt.strftime('%Y-%m-%d'):
            date_list.append(end_dt.strftime('%Y-%m-%d'))

    # 去重並排序
    date_list = sorted(list(set(date_list)))

    # 2. 為每個日期計算標籤持倉
    all_results = []
    for date_str in date_list:
        tag_df = calculate_holdings_by_tag_at_date(date_str, tag_category, name, config)
        if not tag_df.empty:
            tag_df['date'] = date_str
            all_results.append(tag_df)

    # 3. 合併所有結果
    if all_results:
        result_df = pd.concat(all_results, ignore_index=True)
        # 重新排列欄位順序
        cols = ['date', 'tag_name', 'color', '台幣成本', '台幣市值', '盈虧', '盈虧率']
        result_df = result_df[[c for c in cols if c in result_df.columns]]
        return result_df
    else:
        return pd.DataFrame()


# ==================== 差異備註操作 ====================

def get_diff_note(record_type, record_id, start_date, end_date):
    """取得特定差異的備註"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute('''
            SELECT note FROM diff_notes
            WHERE record_type = ? AND record_id = ? AND start_date = ? AND end_date = ?
        ''', (record_type, str(record_id), start_date, end_date))
        row = cursor.fetchone()
    return row[0] if row else ''


def save_diff_note(record_type, record_id, start_date, end_date, note):
    """儲存或更新差異備註"""
    with DatabaseConnection() as (conn, cursor):
        cursor.execute('''
            INSERT INTO diff_notes (record_type, record_id, start_date, end_date, note, updated_at)
            VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(record_type, record_id, start_date, end_date)
            DO UPDATE SET note = excluded.note, updated_at = CURRENT_TIMESTAMP
        ''', (record_type, str(record_id), start_date, end_date, note))


def load_diff_notes(start_date, end_date):
    """載入指定日期範圍的所有差異備註"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        df = pd.read_sql_query('''
            SELECT * FROM diff_notes
            WHERE start_date = ? AND end_date = ?
        ''', conn, params=(start_date, end_date))
    return df


def get_diff_notes_dict(start_date, end_date):
    """取得指定日期範圍的差異備註（以字典形式）"""
    df = load_diff_notes(start_date, end_date)
    result = {}
    for _, row in df.iterrows():
        key = f"{row['record_type']}_{row['record_id']}"
        result[key] = row['note']
    return result


def delete_diff_note(record_type, record_id, start_date, end_date):
    """刪除差異備註"""
    with DatabaseConnection() as (conn, cursor):
        cursor.execute('''
            DELETE FROM diff_notes
            WHERE record_type = ? AND record_id = ? AND start_date = ? AND end_date = ?
        ''', (record_type, str(record_id), start_date, end_date))


# ==================== 股票交易記錄操作 ====================

def load_stock_transactions(start_date=None, end_date=None, name=None, code=None):
    """載入股票交易記錄"""
    if not os.path.exists(DB_FILE):
        return pd.DataFrame()
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        query = "SELECT * FROM stock_transactions WHERE 1=1"
        params = []
        if start_date:
            query += " AND date >= ?"
            params.append(start_date)
        if end_date:
            query += " AND date <= ?"
            params.append(end_date)
        if name:
            query += " AND name = ?"
            params.append(name)
        if code:
            query += " AND code = ?"
            params.append(code)
        query += " ORDER BY date DESC, id DESC"
        df = pd.read_sql_query(query, conn, params=params)
    if not df.empty and 'date' in df.columns:
        df['date'] = pd.to_datetime(df['date'], errors='coerce')

    return df


def save_stock_transaction(data, update_linked_bank=True, specified_bank_id=None):
    """儲存股票交易記錄

    Args:
        data: 交易資料
        update_linked_bank: 是否自動更新連接銀行賬戶餘額
        specified_bank_id: 指定的連接銀行ID（若提供則優先使用）
    """
    with DatabaseConnection() as (conn, cursor):
        # 計算臺幣金額（價金已經是總金額）
        twd_amount = data['amount'] * data.get('exchange_rate', 1)
        if data['transaction_type'] == '賣出':
            twd_amount -= data.get('fee', 0) + data.get('tax', 0)
        else:
            twd_amount += data.get('fee', 0)

        # 取得價格（單價），若未提供則從價金/股數計算
        unit_price = data.get('價格', data['amount'] / data['shares'] if data['shares'] > 0 else 0)

        cursor.execute('''
            INSERT INTO stock_transactions (date, name, institution, code, stock_name, transaction_type, shares, price, amount, currency, exchange_rate, fee, tax, twd_amount, holding_cost, shares_before_sell, is_regular_investment, is_dividend_reinvest, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (data['date'], data['name'], data.get('institution', ''), data['code'], data.get('stock_name', ''),
              data['transaction_type'], data['shares'], unit_price, data['amount'], data.get('currency', '臺幣'),
              data.get('exchange_rate', 1), data.get('fee', 0), data.get('tax', 0),
              twd_amount, data.get('holding_cost', 0), data.get('shares_before_sell', 0),
              1 if data.get('is_regular_investment', False) else 0,
              1 if data.get('is_dividend_reinvest', False) else 0, data.get('notes', '')))
        record_id = cursor.lastrowid

        # 記錄變更歷史
        log_change_history('INSERT', 'stock_transactions', record_id, None, data,
                           data.get('name'), data.get('institution'), data.get('transaction_type'))

        # 更新連接銀行賬戶餘額（只處理買入/賣出，不處理更新持倉）
        if update_linked_bank and data['transaction_type'] in ['買入', '賣出']:
            linked_bank_id = None

            # 優先使用指定的銀行ID
            if specified_bank_id:
                linked_bank_id = specified_bank_id
            else:
                # 查詢連接銀行賬戶（優先券商設定，其次個別股票設定，最後人員預設）
                # 先查券商設定（person_stock_banks）
                broker = data.get('institution', '')
                if broker:
                    cursor.execute("""
                        SELECT asset_id FROM person_stock_banks
                        WHERE name = ? AND institution = ? AND is_default = 1
                    """, (data['name'], broker))
                    result = cursor.fetchone()
                    if result:
                        linked_bank_id = result[0]
                    else:
                        # 沒有預設，取第一個
                        cursor.execute("""
                            SELECT asset_id FROM person_stock_banks
                            WHERE name = ? AND institution = ?
                            ORDER BY id LIMIT 1
                        """, (data['name'], broker))
                        result = cursor.fetchone()
                        linked_bank_id = result[0] if result else None

                # 若無券商設定，查個別股票的設定
                if not linked_bank_id:
                    cursor.execute("""
                        SELECT linked_bank_account FROM stock_initial_holdings
                        WHERE name = ? AND code = ?
                    """, (data['name'], data['code']))
                    result = cursor.fetchone()
                    linked_bank_id = result[0] if result and result[0] else None

                # 若無個別設定，查人員預設
                if not linked_bank_id:
                    cursor.execute("SELECT default_bank_id FROM person_settings WHERE name = ?", (data['name'],))
                    result = cursor.fetchone()
                    linked_bank_id = result[0] if result and result[0] else None

            if linked_bank_id:
                # 查詢銀行賬戶資訊
                cursor.execute("SELECT name, institution, type, currency FROM asset_metadata WHERE id = ?", (linked_bank_id,))
                bank_info = cursor.fetchone()

                if bank_info:
                    bank_name, bank_org, bank_type, bank_currency = bank_info
                    # 計算金額變化（買入=支出負數，賣出=收入正數）
                    # 包含手續費和交易稅
                    total_cost = data['amount'] + data.get('fee', 0) + data.get('tax', 0)
                    if data['transaction_type'] == '買入':
                        change_amount = -total_cost  # 買入時銀行減少
                        trans_type = '支出'
                    else:  # 賣出
                        change_amount = data['amount'] - data.get('fee', 0) - data.get('tax', 0)  # 賣出扣除費用後
                        trans_type = '收入'

                    # 插入資產交易記錄
                    note = f"股票{data['transaction_type']}: {data.get('stock_name', data['code'])} {data['shares']:.0f}股"
                    cursor.execute('''
                        INSERT INTO asset_transactions
                        (asset_id, date, name, institution, type, currency, transaction_type, original_amount, notes)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ''', (linked_bank_id, data['date'], bank_name, bank_org,
                          bank_type, bank_currency, trans_type, change_amount, note))
                    asset_trans_id = cursor.lastrowid

                    # 記錄銀行交易的變更歷史
                    bank_trans_data = {
                        'asset_id': linked_bank_id,
                        'date': data['date'],
                        'name': bank_name,
                        'institution': bank_org,
                        'type': bank_type,
                        'currency': bank_currency,
                        'transaction_type': trans_type,
                        'original_amount': change_amount,
                        'notes': note
                    }
                    log_change_history('INSERT', 'asset_transactions', asset_trans_id, None, bank_trans_data,
                                       bank_name, bank_org, f"股票{data['transaction_type']}連動")


    # 新增交易後，該日期之後的快照需重新計算
    delete_holdings_snapshots(after_date=data.get('date'))


def delete_stock_transaction(trans_id):
    """刪除股票交易記錄"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得舊值
        cursor.execute("SELECT date, name, institution, code, stock_name, transaction_type, shares, amount FROM stock_transactions WHERE id=?", (trans_id,))
        row = cursor.fetchone()
        old_values = {'date': row[0], 'name': row[1], 'institution': row[2], 'code': row[3], 'stock_name': row[4], 'transaction_type': row[5], 'shares': row[6], 'amount': row[7]} if row else None
        name, inst, type_ = (row[1], row[2], row[5]) if row else (None, None, None)
        trans_date = row[0] if row else None

        cursor.execute("DELETE FROM stock_transactions WHERE id=?", (trans_id,))

    # 記錄變更歷史
    if old_values:
        log_change_history('DELETE', 'stock_transactions', trans_id, old_values, None, name, inst, type_)

    # 刪除交易後，該日期之後的快照需重新計算
    if trans_date:
        delete_holdings_snapshots(after_date=trans_date)


def update_stock_transaction(trans_id, data):
    """更新股票交易記錄"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得舊值
        cursor.execute("SELECT date, name, institution, code, stock_name, transaction_type, shares, amount, currency, exchange_rate, fee, tax FROM stock_transactions WHERE id=?", (trans_id,))
        row = cursor.fetchone()
        old_values = {'date': row[0], 'name': row[1], 'institution': row[2], 'code': row[3], 'stock_name': row[4], 'transaction_type': row[5], 'shares': row[6], 'amount': row[7], 'currency': row[8], 'exchange_rate': row[9], 'fee': row[10], 'tax': row[11]} if row else None

        # 計算臺幣金額
        rate = data.get('exchange_rate', 1)
        twd_amount = data['amount'] * rate
        if data['transaction_type'] == '賣出':
            twd_amount -= data.get('fee', 0) + data.get('tax', 0)
        else:
            twd_amount += data.get('fee', 0)

        # 取得價格（單價），若未提供則從價金/股數計算
        unit_price = data.get('price', data['amount'] / data['shares'] if data['shares'] > 0 else 0)

        cursor.execute('''
            UPDATE stock_transactions SET
                date=?, name=?, institution=?, code=?, stock_name=?, transaction_type=?,
                shares=?, price=?, amount=?, currency=?, exchange_rate=?, fee=?, tax=?,
                twd_amount=?, holding_cost=?, shares_before_sell=?, is_regular_investment=?, is_dividend_reinvest=?, notes=?
            WHERE id=?
        ''', (data['date'], data['name'], data.get('institution', ''), data['code'], data.get('stock_name', ''),
              data['transaction_type'], data['shares'], unit_price, data['amount'], data.get('currency', '臺幣'),
              data.get('exchange_rate', 1), data.get('fee', 0), data.get('tax', 0),
              twd_amount, data.get('holding_cost', 0), data.get('shares_before_sell', 0),
              1 if data.get('is_regular_investment', False) else 0,
              1 if data.get('is_dividend_reinvest', False) else 0, data.get('notes', ''),
              trans_id))

    # 記錄變更歷史
    log_change_history('UPDATE', 'stock_transactions', trans_id, old_values, data,
                       data.get('name'), data.get('institution'), data.get('transaction_type'))

    # 更新交易後，較早日期之後的快照需重新計算
    old_date = old_values.get('date') if old_values else None
    new_date = data.get('date')
    invalidate_date = min(old_date, new_date) if old_date and new_date else (old_date or new_date)
    if invalidate_date:
        delete_holdings_snapshots(after_date=invalidate_date)


# ==================== 股票除權息操作 ====================

def load_stock_dividends(name=None, code=None, start_date=None, end_date=None, dividend_type=None):
    """載入除權息記錄"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        query = "SELECT * FROM stock_dividends WHERE 1=1"
        params = []

        if name:
            query += " AND name = ?"
            params.append(name)
        if code:
            query += " AND code = ?"
            params.append(code)
        if start_date:
            query += " AND ex_dividend_date >= ?"
            params.append(start_date)
        if end_date:
            query += " AND ex_dividend_date <= ?"
            params.append(end_date)
        if dividend_type:
            query += " AND dividend_type = ?"
            params.append(dividend_type)

        query += " ORDER BY ex_dividend_date DESC, id DESC"
        df = pd.read_sql_query(query, conn, params=params if params else None)

    return df


def save_stock_dividend(data, auto_bank_deposit=True):
    """
    儲存除權息記錄

    Args:
        data: dict with name, code, ex_dividend_date, dividend_type, etc.
        auto_bank_deposit: Whether to auto-create bank transaction for cash dividends

    Returns:
        record_id
    """
    with DatabaseConnection() as (conn, cursor):

        # 計算發放金額和配發股數
        holding_shares = data.get('holding_shares', 0)
        amount_per_share = data.get('amount_per_share', 0)
        stock_per_share = data.get('stock_per_share', data.get('shares_per_share', 0))
        cash_amount = holding_shares * amount_per_share if amount_per_share > 0 else data.get('cash_amount', data.get('payout_amount', 0))
        stock_amount = holding_shares * stock_per_share if stock_per_share > 0 else data.get('stock_amount', data.get('allotted_shares', 0))

        cursor.execute('''
            INSERT INTO stock_dividends
            (name, code, stock_name, institution, ex_dividend_date, payment_date, dividend_type,
             amount_per_share, stock_per_share, holding_shares, cash_amount, stock_amount, withholding_tax,
             linked_bank_account, currency, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (data['name'], data['code'], data.get('stock_name', ''), data.get('institution', ''),
              data['ex_dividend_date'], data.get('payment_date'), data['dividend_type'],
              amount_per_share, stock_per_share, holding_shares, cash_amount, stock_amount,
              data.get('withholding_tax', 0), data.get('linked_bank_account'),
              data.get('currency', '臺幣'), data.get('notes', '')))

        dividend_id = cursor.lastrowid

        # 自動產生銀行入帳（現金股利）
        bank_trans_id = None
        if auto_bank_deposit and data['dividend_type'] == '現金股利':
            linked_bank_id = data.get('linked_bank_account')
            if linked_bank_id:
                bank_trans_id = create_dividend_bank_transaction(
                    dividend_id=dividend_id,
                    linked_bank_id=linked_bank_id,
                    payment_date=data.get('payment_date') or data['ex_dividend_date'],
                    stock_name=data.get('stock_name', ''),
                    code=data['code'],
                    net_amount=cash_amount - data.get('withholding_tax', 0),
                    currency=data.get('currency', '臺幣')
                )
                # 更新銀行交易ID
                cursor.execute("UPDATE stock_dividends SET bank_transaction_id = ? WHERE id = ?",
                              (bank_trans_id, dividend_id))


    # 記錄變更歷史
    log_change_history('INSERT', 'stock_dividends', dividend_id, None, data,
                       data.get('name'), data.get('institution'), data.get('除權息類型'))

    return dividend_id


def create_dividend_bank_transaction(dividend_id, linked_bank_id, payment_date,
                                     stock_name, code, net_amount, currency='臺幣'):
    """為現金股利建立銀行入帳交易"""
    with DatabaseConnection() as (conn, cursor):

        # 取得銀行帳戶資訊
        cursor.execute("SELECT name, institution, type, currency FROM asset_metadata WHERE id = ?",
                      (linked_bank_id,))
        bank_info = cursor.fetchone()
        if not bank_info:
            return None

        bank_name, bank_org, bank_type, bank_currency = bank_info

        # 建立銀行交易記錄
        備註 = f"現金股利: {stock_name} ({code})"
        cursor.execute('''
            INSERT INTO asset_transactions
            (asset_id, date, name, institution, type, currency, transaction_type, original_amount, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (linked_bank_id, payment_date, bank_name, bank_org,
              bank_type, bank_currency, '收入', net_amount, 備註))

        trans_id = cursor.lastrowid

    return trans_id


def update_stock_dividend(dividend_id, data):
    """更新除權息記錄"""
    with DatabaseConnection() as (conn, cursor):

        # 取得舊值
        cursor.execute("SELECT * FROM stock_dividends WHERE id = ?", (dividend_id,))
        row = cursor.fetchone()
        if not row:
            return False

        columns = [desc[0] for desc in cursor.description]
        old_values = dict(zip(columns, row))
        old_bank_trans_id = old_values.get('bank_transaction_id')

        # 重新計算發放金額和配發股數
        holding_shares = data.get('holding_shares', old_values['holding_shares'])
        amount_per_share = data.get('amount_per_share', old_values['amount_per_share'])
        stock_per_share = data.get('stock_per_share', old_values['stock_per_share'])
        cash_amount = holding_shares * amount_per_share if amount_per_share > 0 else data.get('cash_amount', 0)
        stock_amount = holding_shares * stock_per_share if stock_per_share > 0 else data.get('stock_amount', 0)

        cursor.execute('''
            UPDATE stock_dividends SET
                name=?, code=?, stock_name=?, institution=?, ex_dividend_date=?, payment_date=?,
                dividend_type=?, amount_per_share=?, stock_per_share=?, holding_shares=?, cash_amount=?,
                stock_amount=?, withholding_tax=?, linked_bank_account=?, currency=?, notes=?
            WHERE id=?
        ''', (data.get('name', old_values['name']),
              data.get('code', old_values['code']),
              data.get('stock_name', old_values['stock_name']),
              data.get('institution', old_values['institution']),
              data.get('ex_dividend_date', old_values['ex_dividend_date']),
              data.get('payment_date', old_values['payment_date']),
              data.get('dividend_type', old_values['dividend_type']),
              amount_per_share, stock_per_share, holding_shares, cash_amount, stock_amount,
              data.get('withholding_tax', old_values['withholding_tax']),
              data.get('linked_bank_account', old_values['linked_bank_account']),
              data.get('currency', old_values['currency']),
              data.get('notes', old_values['notes']),
              dividend_id))

        # 更新關聯的銀行交易
        if old_bank_trans_id and data.get('dividend_type', old_values['dividend_type']) == '現金股利':
            net_amount = cash_amount - data.get('withholding_tax', old_values['withholding_tax'])
            cursor.execute('''
                UPDATE asset_transactions SET
                    date=?, original_amount=?, notes=?
                WHERE id=?
            ''', (data.get('payment_date') or data.get('ex_dividend_date', old_values['ex_dividend_date']),
                  net_amount,
                  f"現金股利: {data.get('stock_name', old_values['stock_name'])} ({data.get('code', old_values['code'])})",
                  old_bank_trans_id))

    # 記錄變更歷史
    log_change_history('UPDATE', 'stock_dividends', dividend_id, old_values, data,
                       data.get('name'), data.get('institution'), data.get('dividend_type'))

    return True


def delete_stock_dividend(dividend_id, delete_bank_trans=True):
    """刪除除權息記錄（含連動銀行交易）"""
    with DatabaseConnection() as (conn, cursor):

        # 取得除權息記錄和關聯的銀行交易ID
        cursor.execute("SELECT * FROM stock_dividends WHERE id = ?", (dividend_id,))
        row = cursor.fetchone()
        if not row:
            return False

        columns = [desc[0] for desc in cursor.description]
        old_values = dict(zip(columns, row))
        bank_trans_id = old_values.get('bank_transaction_id')

        # 刪除除權息記錄
        cursor.execute("DELETE FROM stock_dividends WHERE id = ?", (dividend_id,))

        # 刪除關聯的銀行交易
        if delete_bank_trans and bank_trans_id:
            cursor.execute("DELETE FROM asset_transactions WHERE id = ?", (bank_trans_id,))

    # 記錄變更歷史
    log_change_history('DELETE', 'stock_dividends', dividend_id, old_values, None,
                       old_values.get('name'), old_values.get('institution'), old_values.get('dividend_type'))

    return True


def get_stock_dividends_summary(name=None, code=None, year=None):
    """取得除權息年度統計"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        query = """
            SELECT
                name, code, stock_name,
                SUM(CASE WHEN dividend_type='現金股利' THEN cash_amount ELSE 0 END) as cash_dividend_total,
                SUM(CASE WHEN dividend_type='現金股利' THEN withholding_tax ELSE 0 END) as withholding_tax_total,
                SUM(CASE WHEN dividend_type='股票股利' THEN stock_amount ELSE 0 END) as stock_dividend_total,
                COUNT(*) as count
            FROM stock_dividends
            WHERE 1=1
        """
        params = []

        if name:
            query += " AND name = ?"
            params.append(name)
        if code:
            query += " AND code = ?"
            params.append(code)
        if year:
            query += " AND strftime('%Y', ex_dividend_date) = ?"
            params.append(str(year))

        query += " GROUP BY name, code, stock_name ORDER BY cash_dividend_total DESC"

        df = pd.read_sql_query(query, conn, params=params if params else None)
    return df


# ==================== 現金流分析操作 ====================

# 現金帳戶類型（排除投資、借貸）
CASH_ACCOUNT_TYPES = ['活儲', '定存', '股票現金', '活儲帳戶', '定期存款', '數位帳戶', '外幣帳戶']

# 收入類交易
INCOME_TRANS_TYPES = ['存入', '利息', '轉入', '收入']

# 支出類交易
EXPENSE_TRANS_TYPES = ['提出', '轉出', '支出']


def load_cash_account_transactions(start_date=None, end_date=None, name=None, asset_id=None):
    """
    載入現金/儲蓄帳戶交易記錄

    Args:
        start_date: 起始日期
        end_date: 結束日期
        name: 篩選姓名
        asset_id: 篩選特定帳戶

    Returns:
        DataFrame: 現金帳戶交易記錄
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        # 先取得現金類帳戶 ID
        cash_query = """
            SELECT id FROM asset_metadata
            WHERE status = '啟用'
        """
        cash_params = []

        # 帳戶類型篩選 - 使用 LIKE 進行模糊匹配
        type_conditions = " AND (" + " OR ".join(["type LIKE ?" for _ in CASH_ACCOUNT_TYPES]) + ")"
        cash_query += type_conditions
        cash_params.extend([f"%{t}%" for t in CASH_ACCOUNT_TYPES])

        if name:
            cash_query += " AND name = ?"
            cash_params.append(name)

        if asset_id:
            cash_query += " AND id = ?"
            cash_params.append(asset_id)

        cursor.execute(cash_query, cash_params)
        cash_account_ids = [row[0] for row in cursor.fetchall()]

        if not cash_account_ids:
            return pd.DataFrame()

        # 查詢這些帳戶的交易記錄
        placeholders = ','.join(['?' for _ in cash_account_ids])
        query = f"""
            SELECT t.id, t.asset_id, t.date, t.name, t.transaction_type, t.original_amount, t.notes, t.created_at,
                   m.institution, m.type, m.currency AS account_currency
            FROM asset_transactions t
            JOIN asset_metadata m ON t.asset_id = m.id
            WHERE t.asset_id IN ({placeholders})
        """
        params = list(cash_account_ids)

        if start_date:
            query += " AND t.date >= ?"
            params.append(start_date)

        if end_date:
            query += " AND t.date <= ?"
            params.append(end_date)

        query += " ORDER BY t.date DESC, t.id DESC"

        df = pd.read_sql_query(query, conn, params=params)

    return df


def get_cashflow_summary_by_period(period='month', start_date=None, end_date=None,
                                    name=None, asset_id=None, config=None,
                                    include_credit_cards=True):
    """
    按期間分組計算現金流摘要

    Args:
        period: 'week', 'month' 或 'year'
        start_date: 起始日期
        end_date: 結束日期
        name: 篩選姓名
        asset_id: 篩選帳戶
        config: 設定（用於匯率換算）
        include_credit_cards: 是否包含信用卡帳單支出（僅適用於 month/year）

    Returns:
        DataFrame: 包含期間、收入、支出、淨額（均為臺幣）
    """
    # 載入交易記錄
    transactions = load_cash_account_transactions(
        start_date=start_date,
        end_date=end_date,
        name=name,
        asset_id=asset_id
    )

    has_transactions = not transactions.empty

    if has_transactions:
        # 確保日期格式
        transactions['date'] = pd.to_datetime(transactions['date'])

        # 根據期間分組
        if period == 'week':
            # 使用 ISO 週格式：YYYY-Www（例如 2024-W01）
            transactions['期間'] = transactions['date'].dt.strftime('%G-W%V')
        elif period == 'month':
            transactions['期間'] = transactions['date'].dt.strftime('%Y-%m')
        else:  # year
            transactions['期間'] = transactions['date'].dt.strftime('%Y')

        # 匯率換算 - 根據帳戶幣種和日期取得匯率
        def convert_to_twd_amount(row):
            # 使用帳戶幣種（來自 asset_metadata）
            currency = row.get('account_currency', '臺幣')
            amount = row['original_amount']
            date_val = row['date']

            # 臺幣直接返回
            if currency in ['臺幣', 'TWD', None, '']:
                return amount

            # 取得匯率並換算
            if config:
                rate = get_rate_for_date(config, date_val, currency)
                return amount * rate
            else:
                # 無 config 時使用預設匯率
                default_rates = {'美金': 31.5, '美元': 31.5, 'USD': 31.5,
                               '日幣': 0.21, '日圓': 0.21, 'JPY': 0.21,
                               '人民幣': 4.35, 'CNY': 4.35,
                               '港幣': 4.0, 'HKD': 4.0,
                               '英鎊': 40.0, 'GBP': 40.0}
                rate = default_rates.get(currency, 1.0)
                return amount * rate

        transactions['twd_amount'] = transactions.apply(convert_to_twd_amount, axis=1)

        # 分類收支
        def classify_amount(row):
            trans_type = row['transaction_type']
            amount = abs(row['twd_amount'])

            if trans_type in INCOME_TRANS_TYPES:
                return amount, 0
            elif trans_type in EXPENSE_TRANS_TYPES:
                # 支出類：原幣金額可能已是負數
                return 0, amount
            else:
                return 0, 0  # 更新類不計入

        transactions[['收入金額', '支出金額']] = transactions.apply(
            classify_amount, axis=1, result_type='expand'
        )

        # 按期間彙總
        summary = transactions.groupby('期間').agg({
            '收入金額': 'sum',
            '支出金額': 'sum'
        }).reset_index()
        summary.columns = ['期間', '收入', '支出']
    else:
        summary = pd.DataFrame(columns=['期間', '收入', '支出'])

    # 加入信用卡帳單支出（僅適用於 month/year，週分析不含信用卡）
    if include_credit_cards and period in ['month', 'year']:
        cc_bills = load_credit_card_bills(name=name)
        if not cc_bills.empty:
            # 篩選日期範圍
            if start_date:
                cc_bills = cc_bills[cc_bills['billing_month'] >= start_date[:7]]
            if end_date:
                cc_bills = cc_bills[cc_bills['billing_month'] <= end_date[:7]]

            if not cc_bills.empty:
                # 根據期間分組
                if period == 'month':
                    cc_bills['period'] = cc_bills['billing_month']
                else:  # year
                    cc_bills['period'] = cc_bills['billing_month'].str[:4]

                # 按期間彙總信用卡支出（使用應繳金額）
                cc_summary = cc_bills.groupby('period').agg({
                    'amount_due': 'sum'
                }).reset_index()
                cc_summary.columns = ['期間', 'cc_expense']

                # 合併到主摘要
                if summary.empty:
                    summary = pd.DataFrame({'期間': cc_summary['期間'], '收入': 0, '支出': cc_summary['cc_expense']})
                else:
                    summary = summary.merge(cc_summary, on='期間', how='outer').fillna(0)
                    summary['支出'] = summary['支出'] + summary.get('cc_expense', 0)
                    if 'cc_expense' in summary.columns:
                        summary = summary.drop(columns=['cc_expense'])

    if summary.empty:
        return pd.DataFrame(columns=['期間', '收入', '支出', '淨額'])

    summary['淨額'] = summary['收入'] - summary['支出']

    # 排序
    summary = summary.sort_values('期間').reset_index(drop=True)

    return summary


def get_cash_accounts(name=None, include_closed=False):
    """
    取得現金類帳戶列表

    Args:
        name: 篩選姓名
        include_closed: 是否包含已結清帳戶

    Returns:
        DataFrame: 現金帳戶列表
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        query = "SELECT * FROM asset_metadata WHERE 1=1"
        params = []

        # 帳戶類型篩選
        type_conditions = " AND (" + " OR ".join(["type LIKE ?" for _ in CASH_ACCOUNT_TYPES]) + ")"
        query += type_conditions
        params.extend([f"%{t}%" for t in CASH_ACCOUNT_TYPES])

        if not include_closed:
            query += " AND status = '啟用'"

        if name:
            query += " AND name = ?"
            params.append(name)

        query += " ORDER BY name, institution, type"

        df = pd.read_sql_query(query, conn, params=params)
    return df


# ==================== 負債基本資料操作 ====================

def load_liability_metadata(include_closed=False):
    """載入負債基本資料"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        if include_closed:
            df = pd.read_sql_query("SELECT * FROM liability_metadata ORDER BY name, institution, liability_type", conn)
        else:
            df = pd.read_sql_query("SELECT * FROM liability_metadata WHERE status='還款中' ORDER BY name, institution, liability_type", conn)
    return df


def save_liability_metadata(data):
    """儲存負債基本資料"""
    with DatabaseConnection() as (conn, cursor):
        linked_bank = data.get('linked_bank_account', None)
        cursor.execute('''
            INSERT INTO liability_metadata (name, institution, liability_type, currency, principal, interest_rate, repayment_method, start_date, end_date, payment_day, periodic_payment, notes, linked_bank_account, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '還款中')
        ''', (data['name'], data['institution'], data['liability_type'], data['currency'],
              data.get('principal', 0), data.get('interest_rate', 0), data.get('repayment_method', ''),
              data.get('start_date', ''), data.get('end_date', ''), data.get('payment_day', 1),
              data.get('periodic_payment', 0), data.get('notes', ''), linked_bank))
        liability_id = cursor.lastrowid

    # 記錄變更歷史
    log_change_history('INSERT', 'liability_metadata', liability_id, None, data,
                       data.get('name'), data.get('institution'), data.get('liability_type'))
    return liability_id


def update_liability_metadata(liability_id, data):
    """更新負債基本資料"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得舊值
        cursor.execute("SELECT name, institution, liability_type, currency, principal, interest_rate FROM liability_metadata WHERE id=?", (liability_id,))
        row = cursor.fetchone()
        old_values = {'name': row[0], 'institution': row[1], 'liability_type': row[2], 'currency': row[3], 'principal': row[4], 'interest_rate': row[5]} if row else None

        cursor.execute('''
            UPDATE liability_metadata SET name=?, institution=?, liability_type=?, currency=?, principal=?, interest_rate=?,
            repayment_method=?, start_date=?, end_date=?, payment_day=?, periodic_payment=?, notes=?, linked_bank_account=?, updated_at=?
            WHERE id=?
        ''', (data['name'], data['institution'], data['liability_type'], data['currency'],
              data.get('principal', 0), data.get('interest_rate', 0), data.get('repayment_method', ''),
              data.get('start_date', ''), data.get('end_date', ''), data.get('payment_day', 1),
              data.get('periodic_payment', 0), data.get('notes', ''), data.get('linked_bank_account'),
              datetime.now().strftime('%Y-%m-%d %H:%M:%S'), liability_id))

    # 記錄變更歷史
    log_change_history('UPDATE', 'liability_metadata', liability_id, old_values, data,
                       data.get('name'), data.get('institution'), data.get('liability_type'))


def update_liability_linked_bank(liability_id, asset_id):
    """更新負債連接銀行賬戶"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得舊值
        cursor.execute("SELECT name, institution, liability_type, linked_bank_account FROM liability_metadata WHERE id=?", (liability_id,))
        row = cursor.fetchone()
        old_values = {'linked_bank_account': row[3]} if row else None
        name, inst, type_ = (row[0], row[1], row[2]) if row else (None, None, None)

        cursor.execute('''
            UPDATE liability_metadata SET linked_bank_account=?, updated_at=?
            WHERE id=?
        ''', (asset_id, datetime.now().strftime('%Y-%m-%d %H:%M:%S'), liability_id))

    # 記錄變更歷史
    log_change_history('UPDATE', 'liability_metadata', liability_id, old_values,
                       {'linked_bank_account': asset_id}, name, inst, type_)


def get_liability_linked_bank(liability_id):
    """取得負債連接銀行賬戶"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("SELECT linked_bank_account FROM liability_metadata WHERE id = ?", (liability_id,))
        result = cursor.fetchone()
    return result[0] if result and result[0] else None


def save_liability_payment(data, update_linked_bank=True):
    """儲存負債還款記錄並更新連接銀行賬戶

    Args:
        data: 還款資料 (liability_id, 日期, 還款金額, 本金, 利息, 備註)
        update_linked_bank: 是否自動從連接銀行賬戶扣款
    """
    with DatabaseConnection() as (conn, cursor):

        # 儲存還款記錄到 personal_loan_payments 表（如果是民間借貸）
        # 或更新 liabilities 表的已還本金/已付利息

        liability_id = data['liability_id']
        payment_date = data['date']
        payment_amount = data['payment_amount']
        principal = data.get('principal_amount', 0)
        interest = data.get('interest_amount', 0)
        memo = data.get('notes', '')

        # 更新負債記錄的已還本金和已付利息
        cursor.execute("""
            SELECT name, institution, liability_type, currency, linked_bank_account FROM liability_metadata WHERE id = ?
        """, (liability_id,))
        liability_info = cursor.fetchone()

        if liability_info:
            姓名, 機構, 負債類型, 幣種, linked_bank_id = liability_info

            # 更新連接銀行賬戶餘額
            if update_linked_bank and linked_bank_id:
                cursor.execute("SELECT name, institution, type, currency FROM asset_metadata WHERE id = ?", (linked_bank_id,))
                bank_info = cursor.fetchone()

                if bank_info:
                    bank_name, bank_org, bank_type, bank_currency = bank_info
                    # 還款 = 銀行支出
                    cursor.execute('''
                        INSERT INTO asset_transactions
                        (asset_id, date, name, institution, type, currency, transaction_type, original_amount, notes)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ''', (linked_bank_id, payment_date, bank_name, bank_org,
                          bank_type, bank_currency, '支出', -payment_amount,
                          f"負債還款: {機構}-{負債類型} {memo}"))

    return True


def get_liability_last_payment(liability_id):
    """取得負債最近一次還款日期和金額"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        # 先取得負債資訊
        cursor.execute("SELECT institution, liability_type, linked_bank_account FROM liability_metadata WHERE id = ?", (liability_id,))
        liability_info = cursor.fetchone()

        if not liability_info or not liability_info[2]:
            return None

        機構, 負債類型, linked_bank_id = liability_info

        # 查詢該銀行帳戶中與此負債相關的最近還款記錄
        cursor.execute("""
            SELECT date, ABS(original_amount) as amount
            FROM asset_transactions
            WHERE asset_id = ? AND notes LIKE ?
            ORDER BY date DESC, id DESC
            LIMIT 1
        """, (linked_bank_id, f"負債還款: {機構}-{負債類型}%"))

        result = cursor.fetchone()

    if result:
        return {'date': result[0], 'amount': result[1]}
    return None


def get_all_liability_payments_summary():
    """取得所有負債的還款摘要（最近還款日期、累計欠繳月數）"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        # 取得所有進行中的負債（包含開始日期）
        cursor.execute("""
            SELECT id, name, institution, liability_type, linked_bank_account, payment_day, periodic_payment, start_date
            FROM liability_metadata
            WHERE status = '還款中'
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
                    SELECT date, ABS(original_amount) as amount
                    FROM asset_transactions
                    WHERE asset_id = ? AND notes LIKE ?
                    ORDER BY date DESC, id DESC
                    LIMIT 1
                """, (linked_bank_id, f"負債還款: {機構}-{負債類型}%"))
                payment_result = cursor.fetchone()
                if payment_result:
                    last_payment = {'date': payment_result[0], 'amount': payment_result[1]}

                # 統計總共繳款次數
                cursor.execute("""
                    SELECT COUNT(*) FROM asset_transactions
                    WHERE asset_id = ? AND notes LIKE ?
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
                'name': 姓名,
                'institution': 機構,
                'liability_type': 負債類型,
                'linked_bank_account': linked_bank_id,
                'payment_day': 還款日,
                'periodic_payment': 每期還款金額,
                'start_date': 開始日期,
                'last_payment': last_payment,
                'actual_payment_count': total_payments,
                'expected_months': expected_months,
                'unpaid_months': unpaid_months
            })

    return result


def close_liability_metadata(liability_id):
    """結清負債（標記為已結清）"""
    with DatabaseConnection() as (conn, cursor):
        cursor.execute('''
            UPDATE liability_metadata SET status='已結清', closed_date=?, updated_at=?
            WHERE id=?
        ''', (datetime.now().strftime('%Y-%m-%d'), datetime.now().strftime('%Y-%m-%d %H:%M:%S'), liability_id))


def reopen_liability_metadata(liability_id):
    """重新啟用已結清的負債"""
    with DatabaseConnection() as (conn, cursor):
        cursor.execute('''
            UPDATE liability_metadata SET status='還款中', closed_date=NULL, updated_at=?
            WHERE id=?
        ''', (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), liability_id))


def delete_liability_metadata(liability_id):
    """永久刪除負債基本資料"""
    with DatabaseConnection() as (conn, cursor):
        cursor.execute("DELETE FROM liabilities WHERE liability_id=?", (liability_id,))
        cursor.execute("DELETE FROM liability_metadata WHERE id=?", (liability_id,))


# ==================== 負債盤點記錄操作 ====================

def load_liabilities():
    """載入負債盤點記錄"""
    if not os.path.exists(DB_FILE):
        return pd.DataFrame()
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        df = pd.read_sql_query("""
            SELECT l.*, m.principal, m.interest_rate, m.repayment_method, m.start_date as loan_start_date, m.end_date, m.periodic_payment, m.notes, m.status as liability_status
            FROM liabilities l
            LEFT JOIN liability_metadata m ON l.liability_id = m.id
            ORDER BY l.date DESC, l.id
        """, conn)
    if not df.empty and 'date' in df.columns:
        df['date'] = pd.to_datetime(df['date'], errors='coerce')
    return df


def get_latest_liability_snapshot_date():
    """取得最新負債盤點日期"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("SELECT MAX(date) FROM liabilities")
        result = cursor.fetchone()[0]
    return result


def get_liability_snapshot_by_date(date_str):
    """取得指定日期的負債盤點資料"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        df = pd.read_sql_query("""
            SELECT l.*, m.principal, m.interest_rate, m.repayment_method, m.notes
            FROM liabilities l
            LEFT JOIN liability_metadata m ON l.liability_id = m.id
            WHERE l.date = ?
            ORDER BY l.name, l.institution, l.liability_type
        """, conn, params=(date_str,))
    if not df.empty and 'date' in df.columns:
        df['date'] = pd.to_datetime(df['date'], errors='coerce')
    return df


def save_liability_record(data):
    """儲存單筆負債盤點記錄"""
    with DatabaseConnection() as (conn, cursor):
        cursor.execute('''
            INSERT INTO liabilities (liability_id, name, institution, liability_type, currency, date, exchange_rate, remaining_principal, twd_amount, paid_principal, paid_interest)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (data.get('liability_id'), data['name'], data['institution'], data['liability_type'], data['currency'],
              data['date'], data['exchange_rate'], data['remaining_principal'], data['twd_amount'],
              data.get('paid_principal', 0), data.get('paid_interest', 0)))


def save_batch_liability_records(records):
    """批量儲存負債盤點記錄"""
    with DatabaseConnection() as (conn, cursor):
        for data in records:
            cursor.execute('''
                INSERT INTO liabilities (liability_id, name, institution, liability_type, currency, date, exchange_rate, remaining_principal, twd_amount, paid_principal, paid_interest)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (data.get('liability_id'), data['name'], data['institution'], data['liability_type'], data['currency'],
                  data['date'], data['exchange_rate'], data['remaining_principal'], data['twd_amount'],
                  data.get('paid_principal', 0), data.get('paid_interest', 0)))


def update_liability_record(record_id, data):
    """更新負債盤點記錄"""
    with DatabaseConnection() as (conn, cursor):
        cursor.execute('''
            UPDATE liabilities SET remaining_principal=?, twd_amount=?, exchange_rate=?, paid_principal=?, paid_interest=?
            WHERE id=?
        ''', (data['remaining_principal'], data['twd_amount'], data['exchange_rate'],
              data.get('paid_principal', 0), data.get('paid_interest', 0), record_id))


def delete_liability_record(record_id):
    """刪除單筆負債盤點記錄"""
    with DatabaseConnection() as (conn, cursor):
        cursor.execute("DELETE FROM liabilities WHERE id=?", (record_id,))


def delete_liability_snapshot_by_date(date_str):
    """刪除指定日期的所有負債盤點記錄"""
    with DatabaseConnection() as (conn, cursor):
        cursor.execute("DELETE FROM liabilities WHERE date=?", (date_str,))


def copy_liability_snapshot(from_date, to_date, config):
    """複製負債盤點資料到新日期"""
    with DatabaseConnection() as (conn, cursor):

        cursor.execute("""
            SELECT liability_id, name, institution, liability_type, currency, remaining_principal, paid_principal, paid_interest
            FROM liabilities WHERE date = ?
        """, (from_date,))
        source_records = cursor.fetchall()

        for record in source_records:
            liability_id, name, institution, liability_type, currency, remaining_principal, paid_principal, paid_interest = record
            exchange_rate = get_rate_for_date(config, to_date, currency)
            twd_amount = remaining_principal * exchange_rate if remaining_principal else 0

            cursor.execute('''
                INSERT INTO liabilities (liability_id, name, institution, liability_type, currency, date, exchange_rate, remaining_principal, twd_amount, paid_principal, paid_interest)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (liability_id, name, institution, liability_type, currency, to_date, exchange_rate, remaining_principal, twd_amount, paid_principal, paid_interest))

    return len(source_records)


def get_total_liabilities_by_date(date_str):
    """取得指定日期的總負債金額"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("SELECT SUM(twd_amount) FROM liabilities WHERE date = ?", (date_str,))
        result = cursor.fetchone()[0]
    return result or 0


# ==================== 股票初始持倉操作 ====================

def load_stock_initial_holdings(name=None):
    """載入股票初始持倉"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        query = "SELECT * FROM stock_initial_holdings"
        params = []
        if name:
            query += " WHERE name = ?"
            params.append(name)
        query += " ORDER BY name, code"
        df = pd.read_sql_query(query, conn, params=params if params else None)
    return df


def get_initial_holding(name, code):
    """取得特定股票的初始持倉"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("""
            SELECT shares, cost_per_share, total_cost, base_date, stock_name, currency, institution
            FROM stock_initial_holdings
            WHERE name = ? AND code = ?
        """, (name, code))
        result = cursor.fetchone()
    if result:
        return {
            'shares': result[0],
            'cost_per_share': result[1],
            'total_cost': result[2],
            'base_date': result[3],
            'stock_name': result[4],
            'currency': result[5],
            'institution': result[6] or ''
        }
    return None


def save_initial_holding(data):
    """儲存股票初始持倉（新增或更新）"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得舊的 base_date（如有）
        cursor.execute("SELECT base_date FROM stock_initial_holdings WHERE name = ? AND code = ?", (data['name'], data['code']))
        old_row = cursor.fetchone()
        old_base_date = old_row[0] if old_row else None

        linked_bank = data.get('linked_bank_account', None)
        cursor.execute('''
            INSERT OR REPLACE INTO stock_initial_holdings (name, code, stock_name, institution, currency, shares, cost_per_share, total_cost, base_date, linked_bank_account)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (data['name'], data['code'], data.get('stock_name', ''), data.get('institution', ''),
              data.get('currency', '臺幣'), data['shares'], data['cost_per_share'], data['total_cost'], data['base_date'], linked_bank))

    # 初始持倉變更後，該日期之後的快照需重新計算
    new_base_date = data.get('base_date')
    invalidate_date = min(old_base_date, new_base_date) if old_base_date and new_base_date else (old_base_date or new_base_date)
    if invalidate_date:
        delete_holdings_snapshots(after_date=invalidate_date)


def delete_initial_holding(name, code):
    """刪除股票初始持倉"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得 base_date
        cursor.execute("SELECT base_date FROM stock_initial_holdings WHERE name = ? AND code = ?", (name, code))
        row = cursor.fetchone()
        base_date = row[0] if row else None

        cursor.execute("DELETE FROM stock_initial_holdings WHERE name = ? AND code = ?", (name, code))

    # 刪除初始持倉後，該日期之後的快照需重新計算
    if base_date:
        delete_holdings_snapshots(after_date=base_date)


def update_holding_broker(name, code, broker):
    """更新股票持倉的機構"""
    with DatabaseConnection() as (conn, cursor):
        cursor.execute("""
            UPDATE stock_initial_holdings
            SET institution = ?
            WHERE name = ? AND code = ?
        """, (broker, name, code))


def update_holding_linked_bank(name, code, asset_id):
    """更新股票持倉的連接銀行賬戶"""
    with DatabaseConnection() as (conn, cursor):
        cursor.execute("""
            UPDATE stock_initial_holdings
            SET linked_bank_account = ?
            WHERE name = ? AND code = ?
        """, (asset_id, name, code))


def get_holding_linked_bank(name, code):
    """取得股票持倉的連接銀行賬戶（優先個別設定，其次使用人員預設）"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        # 先查個別股票的設定
        cursor.execute("""
            SELECT linked_bank_account FROM stock_initial_holdings
            WHERE name = ? AND code = ?
        """, (name, code))
        result = cursor.fetchone()
        if result and result[0]:
            return result[0]
        # 若無個別設定，查人員預設
        cursor.execute("SELECT default_bank_id FROM person_settings WHERE name = ?", (name,))
        result = cursor.fetchone()
    return result[0] if result and result[0] else None


# ==================== 人員設定操作 ====================

def get_person_default_bank(name):
    """取得人員預設連接銀行賬戶"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("SELECT default_bank_id FROM person_settings WHERE name = ?", (name,))
        result = cursor.fetchone()
    return result[0] if result and result[0] else None


def set_person_default_bank(name, asset_id):
    """設定人員預設連接銀行賬戶"""
    with DatabaseConnection() as (conn, cursor):
        cursor.execute('''
            INSERT INTO person_settings (name, default_bank_id, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET default_bank_id = ?, updated_at = ?
        ''', (name, asset_id, datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
              asset_id, datetime.now().strftime('%Y-%m-%d %H:%M:%S')))


# ==================== 系統設定操作 ====================

def get_system_setting(key, default=None):
    """取得系統設定值

    Args:
        key: 設定鍵值
        default: 預設值（若無設定時回傳）

    Returns:
        設定值（字串），若無則回傳 default
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("SELECT value FROM system_settings WHERE key = ?", (key,))
        result = cursor.fetchone()
    return result[0] if result else default


def set_system_setting(key, value):
    """儲存系統設定值

    Args:
        key: 設定鍵值
        value: 設定值
    """
    with DatabaseConnection() as (conn, cursor):
        cursor.execute('''
            INSERT INTO system_settings (key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET value = ?, updated_at = ?
        ''', (key, str(value), datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
              str(value), datetime.now().strftime('%Y-%m-%d %H:%M:%S')))


# ==================== 人員股票連接銀行操作 ====================

def get_person_stock_banks(name, broker=None):
    """取得人員的股票連接銀行賬戶列表

    Args:
        name: 姓名
        broker: 機構（券商），若指定則只返回該機構的銀行

    Returns:
        list: [{'id': int, 'asset_id': int, 'institution': str, '銀行名稱': str, 'is_default': bool}, ...]
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        if broker:
            cursor.execute('''
                SELECT psb.id, psb.asset_id, psb.institution, psb.is_default,
                       am.institution AS bank_institution, am.type AS bank_type
                FROM person_stock_banks psb
                JOIN asset_metadata am ON psb.asset_id = am.id
                WHERE psb.name = ? AND psb.institution = ?
                ORDER BY psb.is_default DESC, psb.id ASC
            ''', (name, broker))
        else:
            cursor.execute('''
                SELECT psb.id, psb.asset_id, psb.institution, psb.is_default,
                       am.institution AS bank_institution, am.type AS bank_type
                FROM person_stock_banks psb
                JOIN asset_metadata am ON psb.asset_id = am.id
                WHERE psb.name = ?
                ORDER BY psb.institution, psb.is_default DESC, psb.id ASC
            ''', (name,))

        results = []
        for row in cursor.fetchall():
            results.append({
                'id': row[0],
                'asset_id': row[1],
                'institution': row[2],
                'is_default': bool(row[3]),
                '銀行名稱': f"{row[4]}-{row[5]}"
            })

    return results


def add_person_stock_bank(name, broker, asset_id, is_default=False):
    """添加人員股票連接銀行

    Args:
        name: 姓名
        broker: 機構（券商）
        asset_id: 銀行賬戶 ID
        is_default: 是否設為該人的預設賬戶（每人只能有一個預設）

    Returns:
        bool: 是否成功
    """
    try:
        with DatabaseConnection() as (conn, cursor):
            # 如果設為預設，先將該人的所有賬戶設為非預設（每人只能有一個預設）
            if is_default:
                cursor.execute('''
                    UPDATE person_stock_banks
                    SET is_default = 0
                    WHERE name = ?
                ''', (name,))

            cursor.execute('''
                INSERT INTO person_stock_banks (name, institution, asset_id, is_default)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(name, institution, asset_id) DO UPDATE SET is_default = ?
            ''', (name, broker, asset_id, 1 if is_default else 0, 1 if is_default else 0))

        return True
    except Exception as e:
        print(f"添加股票連接銀行失敗: {e}")
        return False


def remove_person_stock_bank(name, broker, asset_id):
    """移除人員股票連接銀行

    Args:
        name: 姓名
        broker: 機構（券商）
        asset_id: 銀行賬戶 ID

    Returns:
        bool: 是否成功
    """
    with DatabaseConnection() as (conn, cursor):

        cursor.execute('''
            DELETE FROM person_stock_banks
            WHERE name = ? AND institution = ? AND asset_id = ?
        ''', (name, broker, asset_id))

        deleted = cursor.rowcount > 0
    return deleted


def set_person_stock_bank_default(name, asset_id):
    """設定人員的預設股票連接銀行（每人只能有一個預設）

    Args:
        name: 姓名
        asset_id: 銀行賬戶 ID

    Returns:
        bool: 是否成功
    """
    with DatabaseConnection() as (conn, cursor):

        # 先將該人的所有賬戶設為非預設
        cursor.execute('''
            UPDATE person_stock_banks
            SET is_default = 0
            WHERE name = ?
        ''', (name,))

        # 設定指定賬戶為預設
        cursor.execute('''
            UPDATE person_stock_banks
            SET is_default = 1
            WHERE name = ? AND asset_id = ?
        ''', (name, asset_id))

        updated = cursor.rowcount > 0
    return updated


def get_person_stock_bank_for_transaction(name, broker):
    """取得用於股票交易的連接銀行（優先預設，其次第一個）

    Args:
        name: 姓名
        broker: 機構（券商）

    Returns:
        int or None: 銀行賬戶 ID
    """
    banks = get_person_stock_banks(name, broker)
    if not banks:
        # 沒有設定，返回人員預設銀行
        return get_person_default_bank(name)

    # 找預設的
    for bank in banks:
        if bank['is_default']:
            return bank['asset_id']

    # 沒有預設，返回第一個
    return banks[0]['asset_id'] if banks else None


def get_person_brokers(name):
    """取得人員已設定的所有券商機構

    Args:
        name: 姓名

    Returns:
        list: 機構名稱列表
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        cursor.execute('''
            SELECT DISTINCT institution FROM person_stock_banks
            WHERE name = ?
            ORDER BY institution
        ''', (name,))

        results = [row[0] for row in cursor.fetchall()]
    return results


# ==================== 股票每日收盤價操作 ====================

def load_daily_prices(code=None, start_date=None, end_date=None):
    """載入每日收盤價"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        query = "SELECT * FROM stock_daily_prices WHERE 1=1"
        params = []
        if code:
            query += " AND code = ?"
            params.append(code)
        if start_date:
            query += " AND date >= ?"
            params.append(start_date)
        if end_date:
            query += " AND date <= ?"
            params.append(end_date)
        query += " ORDER BY code, date DESC"
        df = pd.read_sql_query(query, conn, params=params if params else None)
    return df


def get_closing_price(code, date):
    """
    取得指定日期的收盤價
    優先從 stock_daily_prices 表獲取，若無則返回 None
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        # 精確日期匹配
        cursor.execute("""
            SELECT close_price FROM stock_daily_prices
            WHERE code = ? AND date = ?
        """, (code, date))
        result = cursor.fetchone()

        if result:
            return result[0]

        # 若無精確匹配，找最近的歷史價格（不超過目標日期）
        cursor.execute("""
            SELECT close_price, date FROM stock_daily_prices
            WHERE code = ? AND date <= ?
            ORDER BY date DESC
            LIMIT 1
        """, (code, date))
        result = cursor.fetchone()

    return result[0] if result else None


def get_closing_prices_batch(codes, date):
    """
    批次取得多支股票在指定日期的收盤價（優化版：單一查詢）

    Args:
        codes: 股票代號列表
        date: 目標日期

    Returns:
        dict: {code: price} 對應表
    """
    if not codes:
        return {}

    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        placeholders = ','.join(['?' for _ in codes])

        # 使用 window function 取得每個 code 在目標日期前（含）的最新價格
        cursor.execute(f"""
            SELECT code, close_price FROM (
                SELECT code, close_price, date,
                       ROW_NUMBER() OVER (PARTITION BY code ORDER BY date DESC) as rn
                FROM stock_daily_prices
                WHERE code IN ({placeholders}) AND date <= ?
            ) WHERE rn = 1
        """, codes + [date])

        result = {row[0]: row[1] for row in cursor.fetchall()}

    return result


def get_stock_market(code):
    """取得股票的stock_market資訊"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("SELECT stock_market FROM stock_metadata WHERE code = ?", (code,))
        result = cursor.fetchone()
    return result[0] if result else 'TW'  # 預設台股


def fetch_yahoo_price(code, market=None):
    """
    取得股票最新價格（支援多市場、多資料來源）

    Args:
        code: 股票代號
        market: stock_market（TW/US/HK/CN/JP 等）- 可選，會自動識別

    Returns:
        收盤價或 None
    """
    try:
        # 使用新的多資料來源模組
        if STOCK_DATA_AVAILABLE:
            price, detected_market, source = get_stock_price(code)
            if price:
                return round(price, 2)
            return None

        # 備用: 使用 yfinance
        if yf is None:
            return None

        if market is None:
            market = get_stock_market(code)

        market_upper = market.upper() if market else 'TW'
        if market_upper in ['TW', 'TPE', '台股']:
            yahoo_symbol = f"{code}.TW"
        elif market_upper in ['HK', '港股']:
            yahoo_symbol = f"{code}.HK"
        elif market_upper in ['CN', '陸股', 'SS', 'SZ', 'SH']:
            yahoo_symbol = f"{code}.SS"
        elif market_upper in ['JP', '日股', 'TSE']:
            yahoo_symbol = f"{code}.T"
        else:
            yahoo_symbol = code

        ticker = yf.Ticker(yahoo_symbol)
        hist = ticker.history(period="5d")

        if hist.empty:
            return None

        close_price = hist['Close'].iloc[-1]
        return round(close_price, 2)

    except Exception:
        return None


def get_current_price_with_fallback(code, date=None):
    """
    取得股票當前價格，優先從本地資料庫，無則從 Yahoo Finance 取得

    Args:
        code: 股票代號
        date: 目標日期（預設為今天）

    Returns:
        價格或 0
    """
    if date is None:
        date = datetime.now().strftime('%Y-%m-%d')

    # 優先從本地資料庫取得
    price = get_closing_price(code, date)
    if price and price > 0:
        return price

    # 從 Yahoo Finance 取得
    yahoo_price = fetch_yahoo_price(code)
    if yahoo_price:
        # 儲存到本地資料庫以供日後使用
        save_closing_price(code, date, yahoo_price, source='yahoo')
        return yahoo_price

    return 0


def get_latest_closing_price(code):
    """取得最新收盤價"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("""
            SELECT close_price, date FROM stock_daily_prices
            WHERE code = ?
            ORDER BY date DESC
            LIMIT 1
        """, (code,))
        result = cursor.fetchone()
    return {'close_price': result[0], 'date': result[1]} if result else None


def save_closing_price(code, date, price, source='manual'):
    """儲存收盤價（新增或更新）"""
    with DatabaseConnection() as (conn, cursor):
        cursor.execute('''
            INSERT OR REPLACE INTO stock_daily_prices (code, date, close_price, source)
            VALUES (?, ?, ?, ?)
        ''', (code, date, price, source))


def save_batch_closing_prices(prices):
    """批量儲存收盤價"""
    with DatabaseConnection() as (conn, cursor):
        for p in prices:
            cursor.execute('''
                INSERT OR REPLACE INTO stock_daily_prices (code, date, close_price, source)
                VALUES (?, ?, ?, ?)
            ''', (p['code'], p['date'], p['close_price'], p.get('source', 'manual')))


def delete_closing_price(code, date):
    """刪除收盤價"""
    with DatabaseConnection() as (conn, cursor):
        cursor.execute("DELETE FROM stock_daily_prices WHERE code = ? AND date = ?", (code, date))


# ==================== 持倉計算引擎 ====================

def calculate_holdings_at_date(name, code, target_date, config=None):
    """
    計算指定日期的持倉狀態

    算法：
    1. 首先查找最新的「更新」記錄（在 target_date 當天或之前）
    2. 如果有「更新」記錄，以該記錄的股數和成本為基準
    3. 如果沒有「更新」記錄，查找初始持倉
    4. 從基準日期之後到 target_date 之間，應用買入/賣出交易
    5. 返回：股數、總成本、平均成本、台幣總成本、台幣平均成本

    注意：刪除交易記錄後，系統會自動重新計算正確的持有成本
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        # 檢查資料表結構（相容舊版價格欄位）
        cursor.execute("PRAGMA table_info(stock_transactions)")
        columns = [col[1] for col in cursor.fetchall()]

        if 'amount' in columns and 'price' in columns:
            amount_expr = "COALESCE(amount, shares * price)"
        elif 'amount' in columns:
            amount_expr = "amount"
        else:
            amount_expr = "shares * price"

        # Step 1: 查找最新的「更新」記錄
        cursor.execute(f"""
            SELECT shares, holding_cost, date
            FROM stock_transactions
            WHERE name = ? AND code = ? AND transaction_type = '更新' AND date <= ?
            ORDER BY date DESC, id DESC LIMIT 1
        """, (name, code, target_date))
        latest_update = cursor.fetchone()

        # 獲取stock_name和幣種
        cursor.execute("SELECT stock_name, currency FROM stock_metadata WHERE code = ?", (code,))
        meta_row = cursor.fetchone()
        stock_name = meta_row[0] if meta_row else ''
        currency = meta_row[1] if meta_row else '臺幣'

        # 先獲取初始持倉資料（用於取得機構和建立日期）
        initial = get_initial_holding(name, code)
        broker = initial.get('institution', '') if initial else ''
        creation_date = initial.get('base_date', '') if initial else ''

        # 如果初始持倉沒有機構，嘗試從交易記錄取得
        if not broker:
            cursor.execute("""
                SELECT institution FROM stock_transactions
                WHERE name = ? AND code = ? AND institution IS NOT NULL AND institution != ''
                ORDER BY date ASC LIMIT 1
            """, (name, code))
            broker_row = cursor.fetchone()
            broker = broker_row[0] if broker_row else ''

        # 如果沒有建立日期，取最早交易日期
        if not creation_date:
            cursor.execute("""
                SELECT MIN(date) FROM stock_transactions
                WHERE name = ? AND code = ?
            """, (name, code))
            date_row = cursor.fetchone()
            creation_date = date_row[0] if date_row and date_row[0] else ''

        if latest_update:
            # 有「更新」記錄，以此為基準
            shares = latest_update[0] or 0
            total_cost = latest_update[1] or 0
            base_date = latest_update[2]
            # 更新記錄的台幣成本：用更新日期匯率轉換
            if config and currency != '臺幣':
                update_rate = get_rate_for_date(config, base_date, currency)
                twd_total_cost = total_cost * update_rate
            else:
                twd_total_cost = total_cost
        else:
            # 沒有「更新」記錄，查找初始持倉
            if initial:
                shares = initial['shares']
                total_cost = initial['total_cost']
                base_date = initial['base_date']
                currency = initial['currency']
                stock_name = initial['stock_name']
                # 初始持有的台幣成本：用 base_date 匯率轉換
                if config and currency != '臺幣':
                    init_rate = get_rate_for_date(config, base_date, currency)
                    twd_total_cost = total_cost * init_rate
                else:
                    twd_total_cost = total_cost
            else:
                # 無初始持倉，從0開始
                shares = 0
                total_cost = 0
                twd_total_cost = 0
                base_date = '1900-01-01'

        # Step 2: 獲取 base_date 之後到 target_date 之間的交易記錄（不含「更新」類型）
        cursor.execute(f"""
            SELECT transaction_type, shares, {amount_expr} as amount, holding_cost, fee, tax, date, twd_amount, exchange_rate
            FROM stock_transactions
            WHERE name = ? AND code = ? AND date > ? AND date <= ? AND transaction_type != '更新'
            ORDER BY date ASC, id ASC
        """, (name, code, base_date, target_date))
        transactions = cursor.fetchall()

        # Step 4: 查詢 base_date 之後到 target_date 之間的股票股利
        cursor.execute("""
            SELECT stock_amount, ex_dividend_date
            FROM stock_dividends
            WHERE name = ? AND code = ? AND dividend_type = '股票股利'
              AND ex_dividend_date > ? AND ex_dividend_date <= ?
            ORDER BY ex_dividend_date ASC, id ASC
        """, (name, code, base_date, target_date))
        stock_dividends = cursor.fetchall()

    # Step 3: 應用交易
    original_shares = shares  # 記錄配股前股數
    for trans in transactions:
        trans_type, trans_shares, trans_amount, holding_cost, fee, tax, trans_date, twd_amount, exchange_rate = trans

        if trans_type == '買入':
            # 買入：股數增加，成本增加（價金 + 手續費）
            shares += trans_shares
            total_cost += (trans_amount or 0) + (fee or 0)
            # 台幣成本：優先使用交易記錄的 twd_amount，否則用匯率換算
            if twd_amount:
                twd_total_cost += twd_amount
            else:
                twd_total_cost += (trans_amount or 0) * (exchange_rate or 1) + (fee or 0)
        elif trans_type == '賣出':
            # 賣出：股數減少，成本按比例減少
            # 不使用交易記錄中的「持有成本」，這樣刪除交易後會自動重算
            if shares > 0 and trans_shares > 0:
                sell_ratio = trans_shares / shares
                avg_cost = total_cost / shares
                sell_cost = trans_shares * avg_cost
                shares -= trans_shares
                total_cost -= sell_cost
                twd_total_cost -= sell_ratio * twd_total_cost  # 台幣成本按比例扣除
                if total_cost < 0:
                    total_cost = 0
                if twd_total_cost < 0:
                    twd_total_cost = 0
            else:
                shares -= trans_shares
                if shares <= 0:
                    shares = 0
                    total_cost = 0
                    twd_total_cost = 0

    # Step 4: 應用股票股利（配股）

    total_bonus_shares = 0
    for (bonus_shares, div_date) in stock_dividends:
        if bonus_shares and bonus_shares > 0:
            shares += bonus_shares
            total_bonus_shares += bonus_shares
            # 總成本不變，平均成本自動下降（台股做法）

    # 計算平均成本
    avg_cost = total_cost / shares if shares > 0 else 0

    return {
        'name': name,
        'code': code,
        'stock_name': stock_name,
        'institution': broker,
        'currency': currency,
        '建立日期': creation_date,
        'shares': shares,
        '原始股數': shares - total_bonus_shares,  # 配股前股數
        '配股總數': total_bonus_shares,  # 累計配股數
        'total_cost': total_cost,
        'avg_cost': avg_cost,
        'twd_total_cost': twd_total_cost,
        'twd_avg_cost': twd_total_cost / shares if shares > 0 else 0,
        '計算日期': target_date
    }


def calculate_all_holdings_at_date(target_date, name=None, config=None):
    """
    計算指定日期的所有持倉狀態（優化版：單一連接批次查詢）

    Args:
        target_date: 目標日期
        name: 可選，指定姓名篩選

    Returns:
        DataFrame 包含所有持倉
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        # 收集所有可能的（姓名, 代號）組合
        query1 = "SELECT DISTINCT name, code FROM stock_initial_holdings"
        if name:
            query1 += " WHERE name = ?"
            cursor.execute(query1, (name,))
        else:
            cursor.execute(query1)
        holdings_pairs = set(cursor.fetchall())

        query2 = "SELECT DISTINCT name, code FROM stock_transactions WHERE date <= ?"
        if name:
            query2 += " AND name = ?"
            cursor.execute(query2, (target_date, name))
        else:
            cursor.execute(query2, (target_date,))
        trans_pairs = set(cursor.fetchall())

        all_pairs = holdings_pairs.union(trans_pairs)

        if not all_pairs:
            return pd.DataFrame()

        # 批次預載入所有需要的資料（單一連接）
        codes = list(set(code for _, code in all_pairs))
        placeholders = ','.join(['?' for _ in codes])

        # 1. 預載入所有股票 metadata
        cursor.execute(f"SELECT code, stock_name, currency FROM stock_metadata WHERE code IN ({placeholders})", codes)
        metadata = {row[0]: {'stock_name': row[1], 'currency': row[2]} for row in cursor.fetchall()}

        # 2. 預載入所有初始持倉
        cursor.execute(f"""
            SELECT name, code, shares, total_cost, base_date, currency, stock_name, institution
            FROM stock_initial_holdings WHERE code IN ({placeholders})
        """, codes)
        initial_holdings = {}
        for row in cursor.fetchall():
            key = (row[0], row[1])  # (name, code)
            initial_holdings[key] = {
                'shares': row[2], 'total_cost': row[3], 'base_date': row[4],
                'currency': row[5], 'stock_name': row[6], 'institution': row[7]
            }

        # 3. 預載入所有最新「更新」記錄
        cursor.execute(f"""
            SELECT name, code, shares, holding_cost, date,
                   ROW_NUMBER() OVER (PARTITION BY name, code ORDER BY date DESC, id DESC) as rn
            FROM stock_transactions
            WHERE code IN ({placeholders}) AND transaction_type = '更新' AND date <= ?
        """, codes + [target_date])
        latest_updates = {}
        for row in cursor.fetchall():
            if row[5] == 1:  # rn == 1 表示最新
                key = (row[0], row[1])
                latest_updates[key] = {'shares': row[2], 'holding_cost': row[3], 'date': row[4]}

        # 4. 預載入所有交易記錄（不含「更新」）
        cursor.execute(f"""
            SELECT name, code, transaction_type, shares,
                   COALESCE(amount, shares * price) as amount, holding_cost, fee, tax, date, institution,
                   twd_amount, exchange_rate
            FROM stock_transactions
            WHERE code IN ({placeholders}) AND date <= ? AND transaction_type != '更新'
            ORDER BY date ASC, id ASC
        """, codes + [target_date])
        all_transactions = {}
        for row in cursor.fetchall():
            key = (row[0], row[1])
            if key not in all_transactions:
                all_transactions[key] = []
            all_transactions[key].append({
                'type': row[2], 'shares': row[3], 'amount': row[4],
                'holding_cost': row[5], 'fee': row[6], 'tax': row[7], 'date': row[8], 'institution': row[9],
                'twd_amount': row[10], 'exchange_rate': row[11]
            })

        # 5. 預載入所有股票股利
        cursor.execute(f"""
            SELECT name, code, stock_amount, ex_dividend_date
            FROM stock_dividends
            WHERE code IN ({placeholders}) AND dividend_type = '股票股利' AND ex_dividend_date <= ?
            ORDER BY ex_dividend_date ASC, id ASC
        """, codes + [target_date])
        all_dividends = {}
        for row in cursor.fetchall():
            key = (row[0], row[1])
            if key not in all_dividends:
                all_dividends[key] = []
            all_dividends[key].append({'stock_amount': row[2], 'date': row[3]})

    # 計算每個組合的持倉（純記憶體運算）
    results = []
    for pair_name, pair_code in all_pairs:
        if not pair_name or not pair_code:
            continue

        key = (pair_name, pair_code)
        meta = metadata.get(pair_code, {})
        stock_name = meta.get('stock_name', '')
        currency = meta.get('currency', '臺幣')

        initial = initial_holdings.get(key)
        broker = initial.get('institution', '') if initial else ''
        creation_date = initial.get('base_date', '') if initial else ''

        # 決定基準點
        latest_update = latest_updates.get(key)
        if latest_update:
            shares = latest_update['shares'] or 0
            total_cost = latest_update['holding_cost'] or 0
            base_date = latest_update['date']
            # 更新記錄的台幣成本：用更新日期匯率轉換
            if config and currency != '臺幣':
                update_rate = get_rate_for_date(config, base_date, currency)
                twd_total_cost = total_cost * update_rate
            else:
                twd_total_cost = total_cost
        elif initial:
            shares = initial['shares']
            total_cost = initial['total_cost']
            base_date = initial['base_date']
            currency = initial.get('currency', currency)
            stock_name = initial.get('stock_name', stock_name)
            # 初始持有的台幣成本：用 base_date 匯率轉換
            if config and currency != '臺幣':
                init_rate = get_rate_for_date(config, base_date, currency)
                twd_total_cost = total_cost * init_rate
            else:
                twd_total_cost = total_cost
        else:
            shares = 0
            total_cost = 0
            twd_total_cost = 0
            base_date = '1900-01-01'

        # 應用交易
        transactions = all_transactions.get(key, [])
        for trans in transactions:
            if trans['date'] <= base_date:
                continue
            # 取得機構（如果之前沒有）
            if not broker and trans.get('institution'):
                broker = trans['institution']
            # 取得最早日期
            if not creation_date:
                creation_date = trans['date']

            if trans['type'] == '買入':
                shares += trans['shares']
                total_cost += (trans['amount'] or 0) + (trans['fee'] or 0)
                # 台幣成本：優先使用交易記錄的 twd_amount，否則用匯率換算
                twd_amount = trans.get('twd_amount')
                exchange_rate = trans.get('exchange_rate')
                if twd_amount:
                    twd_total_cost += twd_amount
                else:
                    twd_total_cost += (trans['amount'] or 0) * (exchange_rate or 1) + (trans['fee'] or 0)
            elif trans['type'] == '賣出':
                if shares > 0 and trans['shares'] > 0:
                    sell_ratio = trans['shares'] / shares
                    avg_cost = total_cost / shares
                    sell_cost = trans['shares'] * avg_cost
                    shares -= trans['shares']
                    total_cost -= sell_cost
                    twd_total_cost -= sell_ratio * twd_total_cost  # 台幣成本按比例扣除
                    if total_cost < 0:
                        total_cost = 0
                    if twd_total_cost < 0:
                        twd_total_cost = 0
                else:
                    shares -= trans['shares']
                    if shares <= 0:
                        shares = 0
                        total_cost = 0
                        twd_total_cost = 0

        # 應用股票股利
        total_bonus_shares = 0
        dividends = all_dividends.get(key, [])
        for div in dividends:
            if div['date'] <= base_date:
                continue
            if div['stock_amount'] and div['stock_amount'] > 0:
                shares += div['stock_amount']
                total_bonus_shares += div['stock_amount']

        if shares > 0:
            avg_cost = total_cost / shares if shares > 0 else 0
            results.append({
                'name': pair_name,
                'code': pair_code,
                'stock_name': stock_name,
                'institution': broker,
                'currency': currency,
                '建立日期': creation_date,
                'shares': shares,
                '原始股數': shares - total_bonus_shares,
                '配股總數': total_bonus_shares,
                'total_cost': total_cost,
                'avg_cost': avg_cost,
                'twd_total_cost': twd_total_cost,
                'twd_avg_cost': twd_total_cost / shares if shares > 0 else 0,
                '計算日期': target_date
            })

    return pd.DataFrame(results) if results else pd.DataFrame()


# ==================== 持倉快照（加速時間序列分析）====================

def save_holdings_snapshot(date, holdings_df):
    """
    儲存指定日期的持倉快照

    Args:
        date: 日期字串 (YYYY-MM-DD)
        holdings_df: calculate_all_holdings_at_date 的結果
    """
    if holdings_df.empty:
        return

    with DatabaseConnection() as (conn, cursor):

        # 使用 INSERT OR REPLACE 來更新或插入
        for _, row in holdings_df.iterrows():
            cursor.execute("""
                INSERT OR REPLACE INTO holdings_snapshots
                (date, name, code, stock_name, shares, total_cost, avg_cost, currency, institution, twd_total_cost, twd_avg_cost)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                date,
                row['name'],
                row['code'],
                row.get('stock_name', ''),
                row['shares'],
                row['total_cost'],
                row['avg_cost'],
                row.get('currency', '臺幣'),
                row.get('institution', ''),
                row.get('twd_total_cost', None),
                row.get('twd_avg_cost', None)
            ))



def load_holdings_snapshot(date, name=None):
    """
    載入指定日期的持倉快照

    Args:
        date: 日期字串 (YYYY-MM-DD)
        name: 姓名（可選，不指定則載入所有人）

    Returns:
        DataFrame 或 None（如果快照不存在）
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        if name:
            query = """
                SELECT name, code, stock_name, shares, total_cost, avg_cost, currency, institution, twd_total_cost, twd_avg_cost
                FROM holdings_snapshots
                WHERE date = ? AND name = ?
            """
            params = (date, name)
        else:
            query = """
                SELECT name, code, stock_name, shares, total_cost, avg_cost, currency, institution, twd_total_cost, twd_avg_cost
                FROM holdings_snapshots
                WHERE date = ?
            """
            params = (date,)

        df = pd.read_sql_query(query, conn, params=params)

    if df.empty:
        return None
    return df


def has_holdings_snapshot(date):
    """檢查指定日期是否有持倉快照"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("SELECT 1 FROM holdings_snapshots WHERE date = ? LIMIT 1", (date,))
        result = cursor.fetchone()
    return result is not None


def delete_holdings_snapshots(before_date=None, after_date=None):
    """
    刪除持倉快照

    Args:
        before_date: 刪除此日期之前的快照
        after_date: 刪除此日期及之後的快照（當交易修改時需重算）
    """
    with DatabaseConnection() as (conn, cursor):

        if after_date:
            cursor.execute("DELETE FROM holdings_snapshots WHERE date >= ?", (after_date,))
        elif before_date:
            cursor.execute("DELETE FROM holdings_snapshots WHERE date < ?", (before_date,))
        else:
            cursor.execute("DELETE FROM holdings_snapshots")



def get_or_calculate_holdings(date, name=None, config=None):
    """
    取得指定日期的持倉（優先使用快照，無則計算並儲存）

    Args:
        date: 日期字串 (YYYY-MM-DD)
        name: 姓名（可選）
        config: 設定檔（可選，用於計算台幣成本）

    Returns:
        DataFrame
    """
    # 嘗試載入快照
    snapshot = load_holdings_snapshot(date, name)
    if snapshot is not None:
        return snapshot

    # 計算並儲存快照
    holdings_df = calculate_all_holdings_at_date(date, name, config)
    if not holdings_df.empty:
        save_holdings_snapshot(date, holdings_df)

    return holdings_df


# ==================== 資產快照（加速時間序列分析）====================

def save_asset_snapshot(date, assets_df):
    """
    儲存指定日期的資產快照

    Args:
        date: 日期字串 (YYYY-MM-DD)
        assets_df: calculate_all_assets_at_date 的結果
    """
    if assets_df.empty:
        return

    with DatabaseConnection() as (conn, cursor):

        for _, row in assets_df.iterrows():
            cursor.execute("""
                INSERT OR REPLACE INTO asset_snapshots
                (date, asset_id, name, institution, type, currency, original_amount,
                 exchange_rate, twd_amount, base_date, investment_principal, twd_principal,
                 total_profit_loss, twd_profit_loss, return_rate)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                date,
                row['asset_id'],
                row['name'],
                row['institution'],
                row.get('type', ''),
                row['currency'],
                row['original_amount'],
                row['exchange_rate'],
                row['twd_amount'],
                row.get('base_date', ''),
                row.get('investment_principal', 0),
                row.get('twd_principal', 0),
                row.get('total_profit_loss', 0),
                row.get('twd_profit_loss', 0),
                row.get('return_rate', 0)
            ))



def load_asset_snapshot(date, name=None):
    """
    載入指定日期的資產快照

    Args:
        date: 日期字串 (YYYY-MM-DD)
        name: 姓名（可選）

    Returns:
        DataFrame 或 None（如果快照不存在）
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        if name:
            query = """
                SELECT asset_id, name, institution, type, currency, original_amount,
                       exchange_rate, twd_amount, base_date, investment_principal,
                       twd_principal, total_profit_loss, twd_profit_loss, return_rate
                FROM asset_snapshots
                WHERE date = ? AND name = ?
            """
            params = (date, name)
        else:
            query = """
                SELECT asset_id, name, institution, type, currency, original_amount,
                       exchange_rate, twd_amount, base_date, investment_principal,
                       twd_principal, total_profit_loss, twd_profit_loss, return_rate
                FROM asset_snapshots
                WHERE date = ?
            """
            params = (date,)

        df = pd.read_sql_query(query, conn, params=params)

    if df.empty:
        return None
    return df


def has_asset_snapshot(date):
    """檢查指定日期是否有資產快照"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("SELECT 1 FROM asset_snapshots WHERE date = ? LIMIT 1", (date,))
        result = cursor.fetchone()
    return result is not None


def delete_asset_snapshots(before_date=None, after_date=None):
    """
    刪除資產快照

    Args:
        before_date: 刪除此日期之前的快照
        after_date: 刪除此日期及之後的快照（當交易修改時需重算）
    """
    with DatabaseConnection() as (conn, cursor):

        if after_date:
            cursor.execute("DELETE FROM asset_snapshots WHERE date >= ?", (after_date,))
        elif before_date:
            cursor.execute("DELETE FROM asset_snapshots WHERE date < ?", (before_date,))
        else:
            cursor.execute("DELETE FROM asset_snapshots")



def get_earliest_record_date():
    """
    取得最早的初始記錄日期（資產和股票）

    Returns:
        str: 最早日期 (YYYY-MM-DD) 或 None
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        dates = []

        # 資產初始記錄
        cursor.execute("SELECT MIN(base_date) FROM asset_initial_holdings WHERE base_date IS NOT NULL AND base_date != ''")
        result = cursor.fetchone()
        if result and result[0]:
            dates.append(result[0])

        # 股票初始記錄
        cursor.execute("SELECT MIN(base_date) FROM stock_initial_holdings WHERE base_date IS NOT NULL AND base_date != ''")
        result = cursor.fetchone()
        if result and result[0]:
            dates.append(result[0])

        # 資產交易記錄
        cursor.execute("SELECT MIN(date) FROM asset_transactions WHERE date IS NOT NULL AND date != ''")
        result = cursor.fetchone()
        if result and result[0]:
            dates.append(result[0])

        # 股票交易記錄
        cursor.execute("SELECT MIN(date) FROM stock_transactions WHERE date IS NOT NULL AND date != ''")
        result = cursor.fetchone()
        if result and result[0]:
            dates.append(result[0])


    if dates:
        return min(dates)
    return None


def get_existing_snapshot_dates():
    """
    取得所有已存在完整快照的日期
    如果用戶有資產和股票，需要兩者都有快照才算完整
    如果用戶只有其中一種，則只需要該種快照即可

    Returns:
        set: 日期字串集合
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        # 取得資產快照日期
        cursor.execute("SELECT DISTINCT date FROM asset_snapshots")
        asset_dates = set(row[0] for row in cursor.fetchall())

        # 取得持倉快照日期
        cursor.execute("SELECT DISTINCT date FROM holdings_snapshots")
        holdings_dates = set(row[0] for row in cursor.fetchall())

        # 檢查用戶是否有資產和股票資料
        cursor.execute("SELECT COUNT(*) FROM asset_metadata WHERE status != '已結清'")
        has_assets = cursor.fetchone()[0] > 0

        cursor.execute("SELECT COUNT(*) FROM stock_initial_holdings")
        has_stocks_init = cursor.fetchone()[0] > 0
        cursor.execute("SELECT COUNT(*) FROM stock_transactions")
        has_stocks_trans = cursor.fetchone()[0] > 0
        has_stocks = has_stocks_init or has_stocks_trans


    # 根據用戶有的資料類型決定"完整"的定義
    if has_assets and has_stocks:
        # 需要兩者都有快照
        return asset_dates & holdings_dates
    elif has_assets:
        return asset_dates
    elif has_stocks:
        return holdings_dates
    else:
        return set()


def get_missing_snapshot_dates(start_date=None, end_date=None, interval='monthly'):
    """
    取得缺少快照的日期列表

    Args:
        start_date: 起始日期（預設為最早記錄日期）
        end_date: 結束日期（預設為今天）
        interval: 'daily', 'weekly', 'monthly', 'month_end'

    Returns:
        list: 缺少快照的日期列表
    """
    if start_date is None:
        start_date = get_earliest_record_date()
        if start_date is None:
            return []

    if end_date is None:
        end_date = datetime.now().strftime('%Y-%m-%d')

    # 轉換為 date 物件
    if isinstance(start_date, str):
        start_dt = datetime.strptime(start_date, '%Y-%m-%d').date()
    else:
        start_dt = start_date

    if isinstance(end_date, str):
        end_dt = datetime.strptime(end_date, '%Y-%m-%d').date()
    else:
        end_dt = end_date

    # 生成應該有快照的日期列表
    target_dates = []
    current = start_dt

    if interval == 'daily':
        while current <= end_dt:
            target_dates.append(current.strftime('%Y-%m-%d'))
            current += timedelta(days=1)
    elif interval == 'weekly':
        while current <= end_dt:
            target_dates.append(current.strftime('%Y-%m-%d'))
            current += timedelta(days=7)
    elif interval == 'month_end':
        # 每月最後一天
        while current <= end_dt:
            # 移到下個月第一天再減一天
            if current.month == 12:
                next_month = current.replace(year=current.year + 1, month=1, day=1)
            else:
                next_month = current.replace(month=current.month + 1, day=1)
            month_end = next_month - timedelta(days=1)
            if month_end <= end_dt:
                target_dates.append(month_end.strftime('%Y-%m-%d'))
            current = next_month
    else:  # monthly - 每月同一天
        while current <= end_dt:
            target_dates.append(current.strftime('%Y-%m-%d'))
            if current.month == 12:
                current = current.replace(year=current.year + 1, month=1)
            else:
                try:
                    current = current.replace(month=current.month + 1)
                except ValueError:
                    # 處理月底日期
                    if current.month == 12:
                        next_month = current.replace(year=current.year + 1, month=1, day=1)
                    else:
                        next_month = current.replace(month=current.month + 1, day=1)
                    current = next_month - timedelta(days=1)

    # 確保今天在列表中
    today_str = end_dt.strftime('%Y-%m-%d')
    if today_str not in target_dates:
        target_dates.append(today_str)

    # 找出缺少的日期
    existing = get_existing_snapshot_dates()
    missing = [d for d in target_dates if d not in existing]

    return sorted(missing)


def batch_calculate_snapshots(dates, config, progress_callback=None):
    """
    批次計算並儲存多個日期的快照

    Args:
        dates: 日期列表
        config: 系統設定
        progress_callback: 進度回調函數 (current, total, date)

    Returns:
        dict: {'success': int, 'failed': int, 'skipped': int, 'dates': list}
    """
    success = 0
    failed = 0
    skipped = 0
    processed_dates = []

    for i, date in enumerate(dates):
        try:
            saved_any = False

            # 計算資產
            assets_df = calculate_all_assets_at_date(date, config)
            if not assets_df.empty:
                save_asset_snapshot(date, assets_df)
                saved_any = True

            # 計算股票
            holdings_df = calculate_all_holdings_at_date(date, config=config)
            if not holdings_df.empty:
                save_holdings_snapshot(date, holdings_df)
                saved_any = True

            if saved_any:
                success += 1
                processed_dates.append(date)
            else:
                skipped += 1

            if progress_callback:
                progress_callback(i + 1, len(dates), date)

        except Exception as e:
            print(f"計算 {date} 快照失敗: {e}")
            failed += 1

    return {
        'success': success,
        'failed': failed,
        'skipped': skipped,
        'dates': processed_dates
    }


def invalidate_snapshots_after(date):
    """
    當歷史資料被修改時，使該日期之後的快照失效

    Args:
        date: 被修改的交易日期
    """
    delete_asset_snapshots(after_date=date)
    delete_holdings_snapshots(after_date=date)


def get_or_calculate_assets(date, config, name=None, force_recalc=False):
    """
    取得指定日期的資產（優先使用快照，無則計算並儲存）

    Args:
        date: 日期字串 (YYYY-MM-DD)
        config: 系統設定
        name: 姓名（可選）
        force_recalc: 強制重新計算

    Returns:
        DataFrame
    """
    if not force_recalc:
        # 嘗試載入快照
        snapshot = load_asset_snapshot(date, name)
        if snapshot is not None:
            return snapshot

    # 計算並儲存快照
    assets_df = calculate_all_assets_at_date(date, config, name)
    if not assets_df.empty:
        save_asset_snapshot(date, assets_df)

    return assets_df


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
    holdings_df = calculate_all_holdings_at_date(target_date, name, config)

    if holdings_df.empty:
        return {
            'name': name,
            'date': target_date,
            'total_cost': 0,
            '總市值': 0,
            '損益': 0,
            '損益率': 0,
            '持股明細': []
        }

    total_cost = 0
    total_value = 0
    details = []

    for _, row in holdings_df.iterrows():
        code = row['code']
        shares = row['shares']
        cost = row['total_cost']
        currency = row['currency']

        # 獲取收盤價（優先本地資料庫，無則從 Yahoo Finance）
        price = get_current_price_with_fallback(code, target_date)
        market_value = shares * price if price else 0

        # 匯率換算
        rate = 1
        if config and currency != '臺幣':
            rate = get_rate_for_date(config, target_date, currency)

        _twd = row.get('twd_total_cost')
        twd_cost = _twd if (_twd and pd.notna(_twd)) else (cost * rate)
        twd_value = market_value * rate

        total_cost += twd_cost
        total_value += twd_value

        details.append({
            'code': code,
            'stock_name': row['stock_name'],
            'currency': currency,
            'shares': shares,
            'avg_cost': row['avg_cost'],
            'market_price': price,
            'cost': cost,
            'market_value': market_value,
            'twd_cost': twd_cost,
            'twd_market_value': twd_value,
            '損益': twd_value - twd_cost,
            '損益率': ((twd_value - twd_cost) / twd_cost * 100) if twd_cost > 0 else 0
        })

    profit = total_value - total_cost
    profit_rate = (profit / total_cost * 100) if total_cost > 0 else 0

    return {
        'name': name,
        'date': target_date,
        'total_cost': total_cost,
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
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        # 檢查資料表結構
        cursor.execute("PRAGMA table_info(stock_transactions)")
        columns = [col[1] for col in cursor.fetchall()]

        # 獲取這筆交易的資訊（相容舊版價格欄位）
        if 'amount' in columns and 'price' in columns:
            cursor.execute("""
                SELECT date, name, code, stock_name, transaction_type, shares,
                       COALESCE(amount, shares * price) as amount, currency, exchange_rate
                FROM stock_transactions WHERE id = ?
            """, (trans_id,))
        elif 'amount' in columns:
            cursor.execute("""
                SELECT date, name, code, stock_name, transaction_type, shares, amount, currency, exchange_rate
                FROM stock_transactions WHERE id = ?
            """, (trans_id,))
        else:
            cursor.execute("""
                SELECT date, name, code, stock_name, transaction_type, shares, shares * price as amount, currency, exchange_rate
                FROM stock_transactions WHERE id = ?
            """, (trans_id,))
        trans = cursor.fetchone()

    if not trans:
        return None

    trans_date, trans_name, trans_code, stock_name, trans_type, trans_shares, trans_amount, trans_currency, trans_rate = trans

    # 確保價金有值
    if trans_amount is None:
        trans_amount = 0

    # 計算今天的實際持倉
    today = datetime.now().strftime('%Y-%m-%d')
    actual_holding = calculate_holdings_at_date(trans_name, trans_code, today)

    # 計算假設沒有這筆交易的持倉
    hypothetical_shares = actual_holding['shares']
    hypothetical_cost = actual_holding['total_cost']

    if trans_type == '買入':
        # 如果沒買入，股數和成本都會減少
        hypothetical_shares -= trans_shares
        hypothetical_cost -= trans_amount
    elif trans_type == '賣出':
        # 如果沒賣出，股數會增加
        hypothetical_shares += trans_shares
        # 成本需要重新計算（這裡簡化處理）

    # 獲取當前價格
    current_price = get_current_price_with_fallback(trans_code, today)

    actual_value = actual_holding['shares'] * current_price
    hypothetical_value = hypothetical_shares * current_price

    # 計算交易單價
    unit_price = trans_amount / trans_shares if trans_shares > 0 else 0

    # 檢查是否有有效的當前價格
    price_valid = current_price is not None and current_price > 0

    # 計算該筆交易的損益分析
    if price_valid:
        if trans_type == '買入':
            # 買入後股價變化 = (現價 - 買入價) × 股數
            trans_profit = (current_price - unit_price) * trans_shares
            profit_desc = "帳面獲利" if trans_profit >= 0 else "帳面虧損"
        else:  # 賣出
            # 賣出的機會成本 = (現價 - 賣出價) × 股數
            # 正數表示：如果沒賣會多賺（賣錯了）
            # 負數表示：賣出避免了損失（賣對了）
            trans_profit = (current_price - unit_price) * trans_shares
            if trans_profit > 0:
                profit_desc = "錯過的漲幅"
            elif trans_profit < 0:
                profit_desc = "避免的損失"
            else:
                profit_desc = "持平"

        decision_eval = '正確' if (trans_type == '買入' and trans_profit >= 0) or \
                        (trans_type == '賣出' and trans_profit <= 0) else '待檢討'
    else:
        # 無法取得當前價格，無法計算
        trans_profit = None
        profit_desc = "無法取得股價"
        decision_eval = '無法評價'

    return {
        '交易id': trans_id,
        '交易日期': trans_date,
        'transaction_type': trans_type,
        '交易股數': trans_shares,
        '交易價金': trans_amount,
        '交易單價': unit_price,
        '股票代號': trans_code,
        'stock_name': stock_name,
        '實際股數': actual_holding['shares'],
        '假設股數': hypothetical_shares,
        '當前股價': current_price,
        '交易損益': trans_profit,
        '損益說明': profit_desc,
        '實際市值': actual_value,
        '假設市值': hypothetical_value,
        '差異': actual_value - hypothetical_value,
        '價格有效': price_valid,
        '決策評價': decision_eval
    }


def calculate_sell_profit(trans_id):
    """
    計算單筆賣出交易的獲利/虧損

    獲利 = 賣出收入 - 賣出成本（從持有成本欄位）
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        cursor.execute("""
            SELECT date, name, code, stock_name, shares, amount, holding_cost, fee, tax, currency, exchange_rate
            FROM stock_transactions
            WHERE id = ? AND transaction_type = '賣出'
        """, (trans_id,))
        trans = cursor.fetchone()

    if not trans:
        return None

    trans_date, trans_name, trans_code, stock_name, trans_shares, trans_amount, holding_cost, trans_fee, trans_tax, trans_currency, trans_rate = trans

    # 賣出收入（扣除費用）
    sell_income = trans_amount - (trans_fee or 0) - (trans_tax or 0)

    # 賣出成本（使用持有成本欄位記錄的賣出前成本 - 賣出後持有成本）
    # 這裡簡化：假設持有成本欄位是賣出後的剩餘成本
    # 實際的賣出成本需要從交易前後的成本差計算

    return {
        '交易id': trans_id,
        '交易日期': trans_date,
        '股票代號': trans_code,
        'stock_name': stock_name,
        '賣出股數': trans_shares,
        '賣出價金': trans_amount,
        'fee': trans_fee or 0,
        'tax': trans_tax or 0,
        '淨收入': sell_income,
        'currency': trans_currency,
        'exchange_rate': trans_rate
    }


def get_profit_summary_by_stock(name=None, start_date=None, end_date=None):
    """
    取得各股票的獲利匯總（包含初始持倉）
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        # 檢查資料表結構（相容舊版價格欄位）
        cursor.execute("PRAGMA table_info(stock_transactions)")
        columns = [col[1] for col in cursor.fetchall()]

        if 'amount' in columns and 'price' in columns:
            amount_expr = "COALESCE(amount, shares * price)"
        elif 'amount' in columns:
            amount_expr = "amount"
        else:
            amount_expr = "shares * price"

        # 查詢交易記錄
        query = f"""
            SELECT name, code, stock_name,
                   SUM(CASE WHEN transaction_type='買入' THEN shares ELSE 0 END) as buy_shares,
                   SUM(CASE WHEN transaction_type='賣出' THEN shares ELSE 0 END) as sell_shares,
                   SUM(CASE WHEN transaction_type='買入' THEN {amount_expr} + COALESCE(fee, 0) ELSE 0 END) as buy_cost,
                   SUM(CASE WHEN transaction_type='賣出' THEN {amount_expr} - COALESCE(fee, 0) - COALESCE(tax, 0) ELSE 0 END) as sell_income
            FROM stock_transactions
            WHERE 1=1
        """
        params = []

        if name:
            query += " AND name = ?"
            params.append(name)
        if start_date:
            query += " AND date >= ?"
            params.append(start_date)
        if end_date:
            query += " AND date <= ?"
            params.append(end_date)

        query += " GROUP BY name, code, stock_name"

        trans_df = pd.read_sql_query(query, conn, params=params if params else None)

        # 查詢初始持倉
        init_query = "SELECT name, code, stock_name, shares as init_shares, total_cost as init_cost FROM stock_initial_holdings WHERE 1=1"
        init_params = []
        if name:
            init_query += " AND name = ?"
            init_params.append(name)

        init_df = pd.read_sql_query(init_query, conn, params=init_params if init_params else None)

    # 合併交易記錄和初始持倉
    if trans_df.empty and init_df.empty:
        return pd.DataFrame()

    if trans_df.empty:
        # 只有初始持倉，沒有交易
        result_df = init_df.copy()
        result_df['buy_shares'] = 0
        result_df['sell_shares'] = 0
        result_df['buy_cost'] = 0
        result_df['sell_income'] = 0
    elif init_df.empty:
        # 只有交易，沒有初始持倉
        result_df = trans_df.copy()
        result_df['init_shares'] = 0
        result_df['init_cost'] = 0
    else:
        # 合併
        result_df = pd.merge(
            trans_df, init_df,
            on=['name', 'code'],
            how='outer',
            suffixes=('', '_init')
        )
        # 填充空值
        result_df['buy_shares'] = result_df['buy_shares'].fillna(0)
        result_df['sell_shares'] = result_df['sell_shares'].fillna(0)
        result_df['buy_cost'] = result_df['buy_cost'].fillna(0)
        result_df['sell_income'] = result_df['sell_income'].fillna(0)
        result_df['init_shares'] = result_df['init_shares'].fillna(0)
        result_df['init_cost'] = result_df['init_cost'].fillna(0)
        # 使用交易記錄的stock_name，若無則用初始持倉的
        if 'stock_name_init' in result_df.columns:
            result_df['stock_name'] = result_df['stock_name'].fillna(result_df['stock_name_init'])
            result_df = result_df.drop(columns=['stock_name_init'])

    # 計算總買入股數和總買入成本（包含初始持倉）
    result_df['total_buy_shares'] = result_df['init_shares'] + result_df['buy_shares']
    result_df['total_buy_cost'] = result_df['init_cost'] + result_df['buy_cost']

    # 按代號和stock_name分組（移除姓名維度）
    final_df = result_df.groupby(['code', 'stock_name']).agg({
        'total_buy_shares': 'sum',
        'sell_shares': 'sum',
        'total_buy_cost': 'sum',
        'sell_income': 'sum'
    }).reset_index()

    return final_df


# ==================== 民間借貸管理 ====================

def load_personal_loans(include_closed=False, loan_type=None, person=None):
    """載入民間借貸記錄"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        query = "SELECT * FROM personal_loans WHERE 1=1"
        params = []

        if not include_closed:
            query += " AND status = '進行中'"
        if loan_type:
            query += " AND loan_type = ?"
            params.append(loan_type)
        if person:
            query += " AND (other_name = ? OR owner_name = ?)"
            params.append(person)
            params.append(person)

        query += " ORDER BY loan_date DESC"

        df = pd.read_sql_query(query, conn, params=params if params else None)

    return df


def get_personal_loan(loan_id):
    """取得單筆借貸記錄"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("SELECT * FROM personal_loans WHERE id = ?", (loan_id,))
        row = cursor.fetchone()

    if row:
        columns = ['id', 'loan_type', 'counterparty', 'owner_name', 'amount', 'currency',
                   'loan_date', 'expected_repay_date', 'annual_rate', 'paid_amount', 'status',
                   'closed_date', 'notes', 'created_at', 'updated_at']
        return dict(zip(columns, row))
    return None


def save_personal_loan(data):
    """新增民間借貸記錄"""
    with DatabaseConnection() as (conn, cursor):
        cursor.execute('''
            INSERT INTO personal_loans (loan_type, other_name, owner_name, amount, currency,
                                        loan_date, expected_repayment_date, annual_rate, paid_amount, status, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            data['loan_type'],
            data.get('other_name', ''),
            data.get('owner_name', ''),
            data.get('amount', 0),
            data.get('currency', '臺幣'),
            data.get('loan_date', ''),
            data.get('expected_repayment_date'),
            data.get('annual_rate', 0),
            data.get('paid_amount', 0),
            data.get('status', '進行中'),
            data.get('notes', '')
        ))
        loan_id = cursor.lastrowid

    # 記錄變更歷史
    log_change_history('INSERT', 'personal_loans', loan_id, None, data,
                       data.get('owner_name'), data.get('other_name'), data.get('loan_type'))
    return loan_id


def update_personal_loan(loan_id, data, change_reason=None):
    """更新民間借貸記錄"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得舊值（包含更多欄位用於變更追蹤）
        cursor.execute("""SELECT loan_type, other_name, owner_name, amount, currency, annual_rate, status,
                          paid_amount, loan_date, expected_repayment_date FROM personal_loans WHERE id = ?""", (loan_id,))
        row = cursor.fetchone()
        if not row:
            return

        old_values = {
            'loan_type': row[0], 'other_name': row[1], 'owner_name': row[2],
            'amount': row[3], 'currency': row[4], 'annual_rate': row[5], 'status': row[6],
            'paid_amount': row[7], 'loan_date': row[8], 'expected_repayment_date': row[9]
        }
        name = row[2]

        # 追蹤重要欄位的變更
        tracked_fields = ['amount', 'annual_rate', 'paid_amount', 'status', 'expected_repayment_date']

        # 使用安全的欄位驗證建構 UPDATE 子句
        allowed_fields = ['loan_type', 'other_name', 'owner_name', 'amount', 'currency',
                          'loan_date', 'expected_repayment_date', 'annual_rate', 'paid_amount', 'status',
                          'closed_date', 'notes']
        update_fields, params = build_update_clause(data, allowed_fields, 'personal_loans')

        if update_fields:
            update_fields.append("updated_at = CURRENT_TIMESTAMP")
            params.append(loan_id)
            cursor.execute(f'''
                UPDATE personal_loans SET {', '.join(update_fields)} WHERE id = ?
            ''', params)

            # 記錄重要欄位變更到 personal_loan_changes 表
            for field in tracked_fields:
                if field in data:
                    old_val = old_values.get(field)
                    new_val = data[field]
                    # 比較值是否有變化
                    if str(old_val) != str(new_val):
                        cursor.execute('''
                            INSERT INTO personal_loan_changes
                            (loan_id, changed_field, old_value, new_value, change_reason)
                            VALUES (?, ?, ?, ?, ?)
                        ''', (loan_id, field, str(old_val) if old_val is not None else '',
                              str(new_val) if new_val is not None else '', change_reason or ''))

    # 記錄變更歷史
    if row and update_fields:
        log_change_history('UPDATE', 'personal_loans', loan_id, old_values, data,
                           name, data.get('counterparty'), data.get('loan_type'))


def close_personal_loan(loan_id):
    """結清借貸"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得舊值
        cursor.execute("SELECT owner_name, counterparty, loan_type, status FROM personal_loans WHERE id = ?", (loan_id,))
        row = cursor.fetchone()
        old_values = {'status': row[3]} if row else None
        name, other, type_ = (row[0], row[1], row[2]) if row else (None, None, None)

        cursor.execute('''
            UPDATE personal_loans
            SET status = '已結清', closed_date = DATE('now'), updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        ''', (loan_id,))

    # 記錄變更歷史
    log_change_history('UPDATE', 'personal_loans', loan_id, old_values,
                       {'status': '已結清', 'closed_date': datetime.now().strftime('%Y-%m-%d')},
                       name, other, type_)


def reopen_personal_loan(loan_id):
    """重新啟用借貸"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得舊值
        cursor.execute("SELECT owner_name, counterparty, loan_type, status, closed_date FROM personal_loans WHERE id = ?", (loan_id,))
        row = cursor.fetchone()
        old_values = {'status': row[3], 'closed_date': row[4]} if row else None
        name, other, type_ = (row[0], row[1], row[2]) if row else (None, None, None)

        cursor.execute('''
            UPDATE personal_loans
            SET status = '進行中', closed_date = NULL, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        ''', (loan_id,))

    # 記錄變更歷史
    log_change_history('UPDATE', 'personal_loans', loan_id, old_values,
                       {'status': '進行中', 'closed_date': None}, name, other, type_)


def delete_personal_loan(loan_id):
    """刪除借貸記錄"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得舊值
        cursor.execute("SELECT loan_type, counterparty, owner_name, amount, currency, status FROM personal_loans WHERE id = ?", (loan_id,))
        row = cursor.fetchone()
        old_values = {'loan_type': row[0], 'counterparty': row[1], 'owner_name': row[2], 'amount': row[3], 'currency': row[4], 'status': row[5]} if row else None
        name, other, type_ = (row[2], row[1], row[0]) if row else (None, None, None)

        # 先刪除還款記錄
        cursor.execute("DELETE FROM personal_loan_payments WHERE loan_id = ?", (loan_id,))
        # 再刪除借貸記錄
        cursor.execute("DELETE FROM personal_loans WHERE id = ?", (loan_id,))

    # 記錄變更歷史
    if old_values:
        log_change_history('DELETE', 'personal_loans', loan_id, old_values, None, name, other, type_)


def load_loan_payments(loan_id):
    """載入借貸還款記錄"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        query = "SELECT * FROM personal_loan_payments WHERE loan_id = ? ORDER BY payment_date DESC"
        df = pd.read_sql_query(query, conn, params=(loan_id,))
    return df


def load_all_loan_payments():
    """載入全部借貸還款記錄"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        query = "SELECT * FROM personal_loan_payments ORDER BY payment_date DESC"
        df = pd.read_sql_query(query, conn)
    return df


def load_personal_loan_changes(loan_id):
    """載入借貸金額變更歷史"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        query = """
            SELECT id, loan_id, change_date, changed_field, old_value, new_value, change_reason
            FROM personal_loan_changes
            WHERE loan_id = ?
            ORDER BY change_date DESC
        """
        df = pd.read_sql_query(query, conn, params=(loan_id,))
    return df


def save_loan_payment(data):
    """新增還款記錄"""
    with DatabaseConnection() as (conn, cursor):

        # 取得借貸資訊以記錄歷史
        cursor.execute("SELECT owner_name, counterparty FROM personal_loans WHERE id = ?", (data['loan_id'],))
        loan_info = cursor.fetchone()
        name, other = (loan_info[0], loan_info[1]) if loan_info else (None, None)

        cursor.execute('''
            INSERT INTO personal_loan_payments (loan_id, payment_date, payment_amount, principal_amount, interest_amount, notes)
            VALUES (?, ?, ?, ?, ?, ?)
        ''', (
            data['loan_id'],
            data.get('payment_date', ''),
            data.get('payment_amount', 0),
            data.get('principal_amount', data.get('payment_amount', 0)),
            data.get('interest_amount', 0),
            data.get('notes', '')
        ))
        payment_id = cursor.lastrowid

        # 更新借貸的已還金額
        cursor.execute('''
            UPDATE personal_loans
            SET paid_amount = paid_amount + ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        ''', (data.get('payment_amount', 0), data['loan_id']))


    # 記錄變更歷史
    log_change_history('INSERT', 'personal_loan_payments', payment_id, None, data, name, other, '還款')
    return payment_id


def delete_loan_payment(payment_id):
    """刪除還款記錄"""
    with DatabaseConnection() as (conn, cursor):

        # 先取得還款資訊
        cursor.execute("SELECT loan_id, payment_date, payment_amount, principal_amount, interest_amount, notes FROM personal_loan_payments WHERE id = ?", (payment_id,))
        row = cursor.fetchone()
        old_values = {'loan_id': row[0], 'payment_date': row[1], 'payment_amount': row[2], 'principal_amount': row[3], 'interest_amount': row[4], 'notes': row[5]} if row else None

        if row:
            loan_id, _, amount, _, _, _ = row

            # 取得借貸資訊
            cursor.execute("SELECT owner_name, counterparty FROM personal_loans WHERE id = ?", (loan_id,))
            loan_info = cursor.fetchone()
            name, other = (loan_info[0], loan_info[1]) if loan_info else (None, None)

            # 刪除還款記錄
            cursor.execute("DELETE FROM personal_loan_payments WHERE id = ?", (payment_id,))
            # 更新借貸的已還金額
            cursor.execute('''
                UPDATE personal_loans
                SET paid_amount = paid_amount - ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
            ''', (amount, loan_id))

    # 記錄變更歷史
    if row:
        log_change_history('DELETE', 'personal_loan_payments', payment_id, old_values, None, name, other, '還款')


def get_loan_summary(person=None, config=None):
    """取得借貸匯總（用於資產分析），考慮幣種匯率"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        today_str = datetime.now().strftime('%Y-%m-%d')

        # 借出統計 - 需要按幣種分別計算
        lend_query = """
            SELECT currency, amount, paid_amount, status
            FROM personal_loans
            WHERE loan_type = '借出'
        """
        if person:
            lend_query += " AND owner_name = ?"

        lend_df = pd.read_sql_query(lend_query, conn, params=(person,) if person else None)

        # 借入統計
        borrow_query = """
            SELECT currency, amount, paid_amount, status
            FROM personal_loans
            WHERE loan_type = '借入'
        """
        if person:
            borrow_query += " AND owner_name = ?"

        borrow_df = pd.read_sql_query(borrow_query, conn, params=(person,) if person else None)


    # 計算借出金額（考慮匯率）
    lend_total = 0
    lend_active = 0
    lend_count = 0

    if not lend_df.empty:
        for _, row in lend_df.iterrows():
            currency = row.get('currency', '臺幣')
            rate = get_rate_for_date(config, today_str, currency) if config else 1
            amount_twd = row['amount'] * rate
            lend_total += amount_twd
            if row['status'] == '進行中':
                remaining = (row['amount'] - (row['paid_amount'] or 0)) * rate
                lend_active += remaining
                lend_count += 1

    # 計算借入金額（考慮匯率）
    borrow_total = 0
    borrow_active = 0
    borrow_count = 0

    if not borrow_df.empty:
        for _, row in borrow_df.iterrows():
            currency = row.get('currency', '臺幣')
            rate = get_rate_for_date(config, today_str, currency) if config else 1
            amount_twd = row['amount'] * rate
            borrow_total += amount_twd
            if row['status'] == '進行中':
                remaining = (row['amount'] - (row['paid_amount'] or 0)) * rate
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
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        if isinstance(target_date, str):
            date_str = target_date
        else:
            date_str = target_date.strftime('%Y-%m-%d')

        # 借出統計 - 在目標日期時已存在且未結清的借貸
        lend_query = """
            SELECT l.id, l.currency, l.amount, l.status, l.closed_date
            FROM personal_loans l
            WHERE l.loan_type = '借出'
              AND l.loan_date <= ?
              AND (l.closed_date IS NULL OR l.closed_date > ?)
        """
        params = [date_str, date_str]
        if person:
            lend_query += " AND l.owner_name = ?"
            params.append(person)

        lend_df = pd.read_sql_query(lend_query, conn, params=params)

        # 借入統計
        borrow_query = """
            SELECT l.id, l.currency, l.amount, l.status, l.closed_date
            FROM personal_loans l
            WHERE l.loan_type = '借入'
              AND l.loan_date <= ?
              AND (l.closed_date IS NULL OR l.closed_date > ?)
        """
        borrow_params = [date_str, date_str]
        if person:
            borrow_query += " AND l.owner_name = ?"
            borrow_params.append(person)

        borrow_df = pd.read_sql_query(borrow_query, conn, params=borrow_params)

        # 計算借出金額（考慮到目標日期為止的還款）
        lend_active = 0
        lend_count = 0

        if not lend_df.empty:
            for _, row in lend_df.iterrows():
                loan_id = row['id']
                currency = row.get('currency', '臺幣')
                rate = get_rate_for_date(config, date_str, currency) if config else 1

                # 查詢到目標日期為止的還款總額
                repaid_query = """
                    SELECT COALESCE(SUM(payment_amount), 0) as total_repaid
                    FROM personal_loan_payments
                    WHERE loan_id = ? AND payment_date <= ?
                """
                repaid_result = pd.read_sql_query(repaid_query, conn, params=[loan_id, date_str])
                repaid = repaid_result['total_repaid'].iloc[0] if not repaid_result.empty else 0

                remaining = (row['amount'] - repaid) * rate
                if remaining > 0:
                    lend_active += remaining
                    lend_count += 1

        # 計算借入金額
        borrow_active = 0
        borrow_count = 0

        if not borrow_df.empty:
            for _, row in borrow_df.iterrows():
                loan_id = row['id']
                currency = row.get('currency', '臺幣')
                rate = get_rate_for_date(config, date_str, currency) if config else 1

                # 查詢到目標日期為止的還款總額
                repaid_query = """
                    SELECT COALESCE(SUM(payment_amount), 0) as total_repaid
                    FROM personal_loan_payments
                    WHERE loan_id = ? AND payment_date <= ?
                """
                repaid_result = pd.read_sql_query(repaid_query, conn, params=[loan_id, date_str])
                repaid = repaid_result['total_repaid'].iloc[0] if not repaid_result.empty else 0

                remaining = (row['amount'] - repaid) * rate
                if remaining > 0:
                    borrow_active += remaining
                    borrow_count += 1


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
        with DatabaseConnection() as (conn, cursor):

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
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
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

        query += " ORDER BY created_at DESC LIMIT ?"
        params.append(int(limit))

        df = pd.read_sql_query(query, conn, params=params)
    return df


def get_record_history(table_name, record_id):
    """取得特定記錄的完整變更歷史"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        df = pd.read_sql_query('''
            SELECT * FROM change_history
            WHERE table_name = ? AND record_id = ?
            ORDER BY created_at DESC
        ''', conn, params=[table_name, record_id])
    return df


def get_change_history_stats():
    """取得變更歷史統計"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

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

    return {'by_table': stats, 'total': total}


# ==================== 信用卡操作 ====================

def load_credit_cards(name=None, include_closed=False):
    """載入信用卡列表

    Args:
        name: 姓名篩選
        include_closed: 是否包含已停用的卡

    Returns:
        DataFrame: 信用卡列表
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        query = "SELECT * FROM credit_cards WHERE 1=1"
        params = []

        if name:
            query += " AND name = ?"
            params.append(name)
        if not include_closed:
            query += " AND status = '使用中'"

        query += " ORDER BY name, bank, card_name"
        df = pd.read_sql_query(query, conn, params=params if params else None)
    return df


def get_credit_card(card_id):
    """取得單張信用卡資料

    Args:
        card_id: 信用卡 ID

    Returns:
        dict or None: 信用卡資料
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("SELECT * FROM credit_cards WHERE id = ?", (card_id,))
        row = cursor.fetchone()

    if row:
        columns = ['id', 'name', 'bank', 'card_name', 'last_four_digits', 'billing_day', 'payment_day', 'linked_bank_account', 'status', 'created_at', 'updated_at', 'currency']
        # 處理舊資料可能沒有幣種欄位
        if len(row) < len(columns):
            row = row + ('臺幣',)
        return dict(zip(columns, row))
    return None


def save_credit_card(data):
    """新增信用卡

    Args:
        data: 信用卡資料字典

    Returns:
        int: 新增的信用卡 ID
    """
    with DatabaseConnection() as (conn, cursor):

        cursor.execute('''
            INSERT INTO credit_cards (name, bank, card_name, last_four_digits, billing_day, payment_day, linked_bank_account, currency, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, '使用中')
        ''', (data['name'], data['bank'], data.get('card_name', ''),
              data.get('last_four_digits', ''), data.get('billing_day'), data.get('payment_day'),
              data.get('linked_bank_account'), data.get('currency', '臺幣')))

        card_id = cursor.lastrowid

    # 記錄變更歷史
    log_change_history('INSERT', 'credit_cards', card_id, None, data,
                       data.get('name'), data.get('bank'), '信用卡')
    return card_id


def update_credit_card(card_id, data):
    """更新信用卡資料

    Args:
        card_id: 信用卡 ID
        data: 更新的資料
    """
    with DatabaseConnection() as (conn, cursor):

        # 取得舊值
        old_card = get_credit_card(card_id)

        cursor.execute('''
            UPDATE credit_cards SET
                name = ?, bank = ?, card_name = ?, last_four_digits = ?,
                billing_day = ?, payment_day = ?, linked_bank_account = ?, currency = ?,
                updated_at = ?
            WHERE id = ?
        ''', (data['name'], data['bank'], data.get('card_name', ''),
              data.get('last_four_digits', ''), data.get('billing_day'), data.get('payment_day'),
              data.get('linked_bank_account'), data.get('currency', '臺幣'),
              datetime.now().strftime('%Y-%m-%d %H:%M:%S'), card_id))


    # 記錄變更歷史
    log_change_history('UPDATE', 'credit_cards', card_id, old_card, data,
                       data.get('name'), data.get('bank'), '信用卡')


def delete_credit_card(card_id):
    """刪除信用卡（同時刪除相關帳單）

    Args:
        card_id: 信用卡 ID
    """
    with DatabaseConnection() as (conn, cursor):

        # 取得舊值
        old_card = get_credit_card(card_id)

        # 刪除相關帳單
        cursor.execute("DELETE FROM credit_card_bills WHERE card_id = ?", (card_id,))

        # 刪除信用卡
        cursor.execute("DELETE FROM credit_cards WHERE id = ?", (card_id,))


    # 記錄變更歷史
    if old_card:
        log_change_history('DELETE', 'credit_cards', card_id, old_card, None,
                           old_card.get('name'), old_card.get('bank'), '信用卡')


def close_credit_card(card_id):
    """停用信用卡

    Args:
        card_id: 信用卡 ID
    """
    with DatabaseConnection() as (conn, cursor):
        cursor.execute('''
            UPDATE credit_cards SET status = '已停用', updated_at = ?
            WHERE id = ?
        ''', (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), card_id))


def reopen_credit_card(card_id):
    """重新啟用信用卡

    Args:
        card_id: 信用卡 ID
    """
    with DatabaseConnection() as (conn, cursor):
        cursor.execute('''
            UPDATE credit_cards SET status = '使用中', updated_at = ?
            WHERE id = ?
        ''', (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), card_id))


# ==================== 信用卡帳單操作 ====================

def load_credit_card_bills(card_id=None, name=None, status=None, year_month=None):
    """載入信用卡帳單

    Args:
        card_id: 信用卡 ID
        name: 姓名篩選
        status: 狀態篩選（未繳/已繳/部分繳款）
        year_month: 帳單年月篩選（格式：YYYY-MM）

    Returns:
        DataFrame: 帳單列表
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        query = '''
            SELECT b.*, c.name, c.bank, c.card_name, c.last_four_digits
            FROM credit_card_bills b
            JOIN credit_cards c ON b.card_id = c.id
            WHERE 1=1
        '''
        params = []

        if card_id:
            query += " AND b.card_id = ?"
            params.append(card_id)
        if name:
            query += " AND c.name = ?"
            params.append(name)
        if status:
            query += " AND b.status = ?"
            params.append(status)
        if year_month:
            query += " AND b.billing_month = ?"
            params.append(year_month)

        query += " ORDER BY b.billing_month DESC, c.name, c.bank"
        df = pd.read_sql_query(query, conn, params=params if params else None)
    return df


def get_credit_card_bill(bill_id):
    """取得單筆帳單

    Args:
        bill_id: 帳單 ID

    Returns:
        dict or None: 帳單資料
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute('''
            SELECT b.*, c.name, c.bank, c.card_name
            FROM credit_card_bills b
            JOIN credit_cards c ON b.card_id = c.id
            WHERE b.id = ?
        ''', (bill_id,))
        row = cursor.fetchone()

    if row:
        columns = ['id', 'card_id', 'billing_month', 'amount_due', 'amount_paid', 'payment_date', 'status', 'notes', 'created_at', 'updated_at', 'name', 'bank', 'card_name']
        return dict(zip(columns, row))
    return None


def save_credit_card_bill(data):
    """新增信用卡帳單

    Args:
        data: 帳單資料字典（card_id, billing_month, amount_due, notes）

    Returns:
        int: 新增的帳單 ID
    """
    with DatabaseConnection() as (conn, cursor):

        cursor.execute('''
            INSERT INTO credit_card_bills (card_id, billing_month, amount_due, amount_paid, status, notes)
            VALUES (?, ?, ?, 0, '未繳', ?)
        ''', (data['card_id'], data['billing_month'], data['amount_due'], data.get('notes', '')))

        bill_id = cursor.lastrowid
    return bill_id


def update_credit_card_bill(bill_id, data, change_reason=None):
    """更新帳單資料

    Args:
        bill_id: 帳單 ID
        data: 更新的資料
        change_reason: 變更原因（可選）
    """
    with DatabaseConnection() as (conn, cursor):

        # 取得原金額
        cursor.execute("SELECT amount_due FROM credit_card_bills WHERE id = ?", (bill_id,))
        row = cursor.fetchone()
        old_amount = row[0] if row else 0
        new_amount = data['amount_due']

        # 更新帳單
        cursor.execute('''
            UPDATE credit_card_bills SET
                amount_due = ?, notes = ?, updated_at = ?
            WHERE id = ?
        ''', (new_amount, data.get('notes', ''),
              datetime.now().strftime('%Y-%m-%d %H:%M:%S'), bill_id))

        # 如果金額有變動，記錄變更歷史
        if old_amount != new_amount:
            cursor.execute('''
                INSERT INTO credit_card_bill_changes
                (bill_id, old_amount, new_amount, change_amount, change_reason)
                VALUES (?, ?, ?, ?, ?)
            ''', (bill_id, old_amount, new_amount, new_amount - old_amount, change_reason or ''))



def pay_credit_card_bill(bill_id, amount, pay_date=None, linked_bank_id=None, create_bank_transaction=True):
    """繳納信用卡帳單

    Args:
        bill_id: 帳單 ID
        amount: 繳款金額
        pay_date: 繳款日期（預設今天）
        linked_bank_id: 連接的銀行帳戶 ID（用於自動扣款）
        create_bank_transaction: 是否建立銀行交易記錄

    Returns:
        dict: {'success': bool, 'fully_paid': bool, 'bank_transaction_created': bool}
    """
    if pay_date is None:
        pay_date = datetime.now().strftime('%Y-%m-%d')

    with DatabaseConnection() as (conn, cursor):

        # 取得帳單資料（包含信用卡資訊）
        cursor.execute('''
            SELECT b.amount_due, b.amount_paid, b.billing_month, c.name, c.bank, c.card_name, c.linked_bank_account
            FROM credit_card_bills b
            JOIN credit_cards c ON b.card_id = c.id
            WHERE b.id = ?
        ''', (bill_id,))
        row = cursor.fetchone()

        if not row:
            return {'success': False, 'fully_paid': False, 'bank_transaction_created': False}

        bill_amount_due, bill_amount_paid, billing_month, card_name_owner, card_bank, card_name_label, card_linked_bank = row
        new_amount_paid = (bill_amount_paid or 0) + amount

        # 判斷狀態
        if new_amount_paid >= bill_amount_due:
            bill_status = '已繳'
        elif new_amount_paid > 0:
            bill_status = '部分繳款'
        else:
            bill_status = '未繳'

        # 更新帳單
        cursor.execute('''
            UPDATE credit_card_bills SET
                amount_paid = ?, payment_date = ?, status = ?, updated_at = ?
            WHERE id = ?
        ''', (new_amount_paid, pay_date, bill_status,
              datetime.now().strftime('%Y-%m-%d %H:%M:%S'), bill_id))

    # 建立銀行交易記錄（扣款）
    bank_transaction_created = False
    actual_bank_id = linked_bank_id or card_linked_bank

    if create_bank_transaction and actual_bank_id:
        # 取得銀行帳戶資訊
        asset_meta = load_asset_metadata()
        bank_asset = asset_meta[asset_meta['id'] == actual_bank_id]

        if not bank_asset.empty:
            bank_row = bank_asset.iloc[0]
            card_identifier = f"{card_bank}"
            if card_name_label:
                card_identifier += f"({card_name_label})"

            notes_text = f"信用卡繳款：{card_identifier} {billing_month}"
            if bill_status == '部分繳款':
                notes_text += f"（部分繳款）"

            save_asset_transaction({
                'asset_id': int(actual_bank_id),
                'date': pay_date,
                'name': bank_row['name'],
                'institution': bank_row['institution'],
                'type': bank_row['type'],
                'currency': bank_row['currency'],
                'transaction_type': '支出',
                'original_amount': -amount,  # 負數表示支出
                'notes': notes_text
            })
            bank_transaction_created = True

    return {
        'success': True,
        'fully_paid': bill_status == '已繳',
        'bank_transaction_created': bank_transaction_created
    }


def load_credit_card_bill_changes(bill_id):
    """載入帳單金額變更歷史

    Args:
        bill_id: 帳單 ID

    Returns:
        DataFrame: 變更歷史記錄
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        df = pd.read_sql_query('''
            SELECT * FROM credit_card_bill_changes
            WHERE bill_id = ?
            ORDER BY change_date DESC
        ''', conn, params=[bill_id])
    return df


def load_all_credit_card_bill_changes(name=None, card_id=None, start_date=None, end_date=None):
    """載入所有帳單金額變更歷史

    Args:
        name: 篩選姓名
        card_id: 篩選信用卡 ID
        start_date: 起始日期
        end_date: 結束日期

    Returns:
        DataFrame: 變更歷史記錄（包含帳單和信用卡資訊）
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        query = '''
            SELECT
                c.id, c.bill_id, c.change_date, c.old_amount, c.new_amount, c.change_amount, c.change_reason,
                b.billing_month, b.amount_due as current_amount_due,
                cc.name, cc.bank, cc.card_name, cc.last_four_digits
            FROM credit_card_bill_changes c
            JOIN credit_card_bills b ON c.bill_id = b.id
            JOIN credit_cards cc ON b.card_id = cc.id
            WHERE 1=1
        '''
        params = []

        if name:
            query += " AND cc.name = ?"
            params.append(name)

        if card_id:
            query += " AND cc.id = ?"
            params.append(card_id)

        if start_date:
            query += " AND c.change_date >= ?"
            params.append(start_date)

        if end_date:
            query += " AND c.change_date <= ?"
            params.append(end_date)

        query += " ORDER BY c.change_date DESC"

        df = pd.read_sql_query(query, conn, params=params)
    return df


def get_credit_card_linked_bank(card_id):
    """取得信用卡連接的銀行帳戶

    Args:
        card_id: 信用卡 ID

    Returns:
        dict or None: 銀行帳戶資訊
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute('''
            SELECT c.linked_bank_account, a.name, a.institution, a.type, a.currency
            FROM credit_cards c
            LEFT JOIN asset_metadata a ON c.linked_bank_account = a.id
            WHERE c.id = ?
        ''', (card_id,))
        row = cursor.fetchone()

    if row and row[0]:
        return {
            'id': row[0],
            'name': row[1],
            'institution': row[2],
            'type': row[3],
            'currency': row[4]
        }
    return None


def delete_credit_card_bill(bill_id):
    """刪除帳單

    Args:
        bill_id: 帳單 ID
    """
    with DatabaseConnection() as (conn, cursor):
        cursor.execute("DELETE FROM credit_card_bills WHERE id = ?", (bill_id,))


def get_unpaid_credit_card_total(name=None, as_of_date=None, include_future=True, config=None):
    """取得未繳信用卡帳單總額（換算為臺幣，使用當日匯率）

    Args:
        name: 姓名篩選
        as_of_date: 截止日期（用於計算匯率和過濾帳單年月）
        include_future: 是否包含未來月份的帳單（預設 True，用於資產總覽顯示所有未繳負債）
        config: 設定檔（用於取得匯率，若未提供則自動載入）

    Returns:
        float: 未繳金額總計（臺幣，應繳金額 - 已繳金額，使用當日匯率換算）
    """
    if config is None:
        config = load_config()

    # 決定匯率計算日期
    if as_of_date:
        rate_date = as_of_date
    else:
        rate_date = datetime.now().strftime('%Y-%m-%d')

    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        # 取得每筆未繳帳單及其幣種
        query = '''
            SELECT (b.amount_due - COALESCE(b.amount_paid, 0)) as unpaid_amount,
                   COALESCE(c.currency, '臺幣') as currency
            FROM credit_card_bills b
            JOIN credit_cards c ON b.card_id = c.id
            WHERE b.status != '已繳' AND c.status = '使用中'
        '''
        params = []

        if name:
            query += " AND c.name = ?"
            params.append(name)
        if as_of_date and not include_future:
            # 只有在 include_future=False 時才過濾帳單年月
            query += " AND b.billing_month <= ?"
            params.append(as_of_date[:7] if len(as_of_date) > 7 else as_of_date)

        cursor.execute(query, params)
        rows = cursor.fetchall()

    # 計算總額（換算為臺幣，使用當日匯率）
    total_twd = 0
    for row in rows:
        unpaid, currency = row
        if unpaid and unpaid > 0:
            rate = get_rate_for_date(config, rate_date, currency)
            total_twd += unpaid * rate

    return total_twd


def get_credit_card_summary(name=None):
    """取得信用卡摘要（用於儀表板顯示）

    Args:
        name: 姓名篩選

    Returns:
        dict: 摘要資料
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        # 查詢基本統計
        query_base = '''
            SELECT
                COUNT(DISTINCT c.id) as card_count,
                COUNT(b.id) as bill_count,
                SUM(CASE WHEN b.status != '已繳' THEN b.amount_due - COALESCE(b.amount_paid, 0) ELSE 0 END) as unpaid_total
            FROM credit_cards c
            LEFT JOIN credit_card_bills b ON c.id = b.card_id
            WHERE c.status = '使用中'
        '''
        params = []

        if name:
            query_base += " AND c.name = ?"
            params.append(name)

        cursor.execute(query_base, params)
        row = cursor.fetchone()

        result = {
            'card_count': row[0] or 0,
            'bill_count': row[1] or 0,
            'unpaid_total': row[2] or 0
        }

    return result


# ==================== 外幣交易管理 ====================

def load_foreign_currency_transactions(name=None, currency=None, trans_type=None,
                                        start_date=None, end_date=None):
    """載入外幣交易記錄

    Args:
        name: 篩選姓名
        currency: 篩選幣種
        trans_type: 篩選交易類型 (買入/賣出)
        start_date: 起始日期
        end_date: 結束日期

    Returns:
        DataFrame: 外幣交易記錄
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        query = '''
            SELECT f.*,
                   b.institution as bank_name,
                   fc.institution as foreign_account_name
            FROM foreign_currency_transactions f
            LEFT JOIN asset_metadata b ON f.bank_account_id = b.id
            LEFT JOIN asset_metadata fc ON f.foreign_account_id = fc.id
            WHERE 1=1
        '''
        params = []

        if name:
            query += " AND f.name = ?"
            params.append(name)

        if currency:
            query += " AND f.foreign_currency = ?"
            params.append(currency)

        if trans_type:
            query += " AND f.transaction_type = ?"
            params.append(trans_type)

        if start_date:
            query += " AND f.transaction_date >= ?"
            params.append(start_date)

        if end_date:
            query += " AND f.transaction_date <= ?"
            params.append(end_date)

        query += " ORDER BY f.transaction_date DESC, f.id DESC"

        df = pd.read_sql_query(query, conn, params=params)

    return df


def save_foreign_currency_transaction(data, create_bank_transactions=True):
    """新增外幣交易記錄

    Args:
        data: dict 包含交易資料
        create_bank_transactions: bool 是否建立銀行轉帳記錄

    Returns:
        dict: {'trans_id': int, 'twd_trans_created': bool, 'fc_trans_created': bool}
    """
    with DatabaseConnection() as (conn, cursor):

        cursor.execute('''
            INSERT INTO foreign_currency_transactions
            (name, transaction_type, foreign_currency, foreign_amount, exchange_rate, twd_amount, transaction_date, bank_account_id, foreign_account_id, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            data['name'],
            data['transaction_type'],
            data['foreign_currency'],
            data['foreign_amount'],
            data['exchange_rate'],
            data['twd_amount'],
            data['transaction_date'],
            data.get('bank_account_id'),
            data.get('foreign_account_id'),
            data.get('notes', '')
        ))

        trans_id = cursor.lastrowid

    log_change_history('INSERT', 'foreign_currency_transactions', trans_id, None, data, data['name'])

    twd_trans_created = False
    fc_trans_created = False

    # 建立銀行轉帳記錄
    if create_bank_transactions:
        trans_type = data['transaction_type']
        trans_date = data['transaction_date']
        twd_amount = data['twd_amount']
        fc_amount = data['foreign_amount']
        fc_currency = data['foreign_currency']
        twd_account_id = data.get('bank_account_id')
        fc_account_id = data.get('foreign_account_id')
        note = f"外幣{trans_type} {fc_amount:,.2f} {fc_currency} @ {data['exchange_rate']:.4f}"

        if trans_type == '買入':
            # 買入外幣：台幣帳戶轉出，外幣帳戶轉入
            if twd_account_id:
                save_asset_transaction({
                    'asset_id': twd_account_id,
                    'date': trans_date,
                    'transaction_type': '轉出',
                    'original_amount': twd_amount,
                    'notes': note
                })
                twd_trans_created = True

            if fc_account_id:
                save_asset_transaction({
                    'asset_id': fc_account_id,
                    'date': trans_date,
                    'transaction_type': '轉入',
                    'original_amount': fc_amount,
                    'notes': note
                })
                fc_trans_created = True

        elif trans_type == '賣出':
            # 賣出外幣：外幣帳戶轉出，台幣帳戶轉入
            if fc_account_id:
                save_asset_transaction({
                    'asset_id': fc_account_id,
                    'date': trans_date,
                    'transaction_type': '轉出',
                    'original_amount': fc_amount,
                    'notes': note
                })
                fc_trans_created = True

            if twd_account_id:
                save_asset_transaction({
                    'asset_id': twd_account_id,
                    'date': trans_date,
                    'transaction_type': '轉入',
                    'original_amount': twd_amount,
                    'notes': note
                })
                twd_trans_created = True

    return {
        'trans_id': trans_id,
        'twd_trans_created': twd_trans_created,
        'fc_trans_created': fc_trans_created
    }


def update_foreign_currency_transaction(trans_id, data):
    """更新外幣交易記錄

    Args:
        trans_id: 交易記錄 ID
        data: dict 包含更新資料
    """
    with DatabaseConnection() as (conn, cursor):

        # 取得舊值
        cursor.execute("SELECT name, transaction_type, foreign_currency, foreign_amount, exchange_rate, twd_amount FROM foreign_currency_transactions WHERE id = ?", (trans_id,))
        row = cursor.fetchone()
        old_values = {'name': row[0], 'transaction_type': row[1], 'foreign_currency': row[2], 'foreign_amount': row[3], 'exchange_rate': row[4], 'twd_amount': row[5]} if row else None
        name = row[0] if row else None

        # 使用安全的欄位驗證建構 UPDATE 子句
        allowed_fields = ['name', 'transaction_type', 'foreign_currency', 'foreign_amount', 'exchange_rate', 'twd_amount',
                          'transaction_date', 'bank_account_id', 'foreign_account_id', 'notes']
        update_fields, params = build_update_clause(data, allowed_fields, 'foreign_currency_transactions')

        if update_fields:
            params.append(trans_id)
            cursor.execute(f'''
                UPDATE foreign_currency_transactions SET {', '.join(update_fields)} WHERE id = ?
            ''', params)

            log_change_history('UPDATE', 'foreign_currency_transactions', trans_id, old_values, data, name)



def delete_foreign_currency_transaction(trans_id):
    """刪除外幣交易記錄

    Args:
        trans_id: 交易記錄 ID
    """
    with DatabaseConnection() as (conn, cursor):

        # 取得舊值
        cursor.execute("SELECT name, transaction_type, foreign_currency, foreign_amount, exchange_rate, twd_amount FROM foreign_currency_transactions WHERE id = ?", (trans_id,))
        row = cursor.fetchone()
        old_values = {'name': row[0], 'transaction_type': row[1], 'foreign_currency': row[2], 'foreign_amount': row[3], 'exchange_rate': row[4], 'twd_amount': row[5]} if row else None
        name = row[0] if row else None

        cursor.execute("DELETE FROM foreign_currency_transactions WHERE id = ?", (trans_id,))

    if old_values:
        log_change_history('DELETE', 'foreign_currency_transactions', trans_id, old_values, None, name)


def get_foreign_currency_summary(name=None, currency=None):
    """取得外幣交易摘要

    Args:
        name: 篩選姓名
        currency: 篩選幣種

    Returns:
        dict: 外幣交易摘要
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        query = '''
            SELECT
                foreign_currency,
                SUM(CASE WHEN transaction_type = '買入' THEN foreign_amount ELSE 0 END) as buy_foreign,
                SUM(CASE WHEN transaction_type = '買入' THEN twd_amount ELSE 0 END) as buy_twd,
                SUM(CASE WHEN transaction_type = '賣出' THEN foreign_amount ELSE 0 END) as sell_foreign,
                SUM(CASE WHEN transaction_type = '賣出' THEN twd_amount ELSE 0 END) as sell_twd,
                COUNT(*) as trans_count
            FROM foreign_currency_transactions
            WHERE 1=1
        '''
        params = []

        if name:
            query += " AND name = ?"
            params.append(name)

        if currency:
            query += " AND foreign_currency = ?"
            params.append(currency)

        query += " GROUP BY foreign_currency"

        cursor.execute(query, params)
        rows = cursor.fetchall()

        result = {}
        for row in rows:
            currency_code = row[0]
            buy_foreign = row[1] or 0
            buy_twd = row[2] or 0
            sell_foreign = row[3] or 0
            sell_twd = row[4] or 0
            count = row[5] or 0

            # 計算持有量和平均成本
            holding = buy_foreign - sell_foreign
            avg_cost = buy_twd / buy_foreign if buy_foreign > 0 else 0

            result[currency_code] = {
                'buy_foreign': buy_foreign,
                'buy_twd': buy_twd,
                'sell_foreign': sell_foreign,
                'sell_twd': sell_twd,
                'holding': holding,
                'avg_buy_rate': avg_cost,
                'trans_count': count
            }

    return result


def get_foreign_currency_profit_analysis(name=None, currency=None, current_rates=None):
    """外幣獲利分析

    Args:
        name: 篩選姓名
        currency: 篩選幣種
        current_rates: dict 當前匯率 {幣種: 匯率}

    Returns:
        dict: 獲利分析結果
    """
    summary = get_foreign_currency_summary(name, currency)

    if current_rates is None:
        current_rates = {}

    analysis = {}
    for curr, data in summary.items():
        holding = data['holding']
        avg_cost = data['avg_buy_rate']
        current_rate = current_rates.get(curr, avg_cost)

        # 已實現損益 = 賣出收入 - 賣出外幣 * 平均成本
        realized_profit = data['sell_twd'] - (data['sell_foreign'] * avg_cost) if data['sell_foreign'] > 0 else 0

        # 未實現損益 = 持有量 * (當前匯率 - 平均成本)
        unrealized_profit = holding * (current_rate - avg_cost) if holding > 0 else 0

        # 持有市值
        market_value = holding * current_rate

        analysis[curr] = {
            **data,
            'current_rate': current_rate,
            'market_value': market_value,
            'realized_profit': realized_profit,
            'unrealized_profit': unrealized_profit,
            'total_profit': realized_profit + unrealized_profit
        }

    return analysis


# ==================== 系統使用者管理 ====================

def ensure_system_users_table():
    """確保 system_users 資料表存在"""
    with DatabaseConnection() as (conn, cursor):

        # 建立資料表
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS system_users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                sort_order INTEGER DEFAULT 0,
                status TEXT DEFAULT '啟用',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')

        # 遷移：system_users 中文欄位名轉英文
        cursor.execute("PRAGMA table_info(system_users)")
        columns = [col[1] for col in cursor.fetchall()]
        if '姓名' in columns:
            cursor.execute('''
                CREATE TABLE IF NOT EXISTS system_users_new (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL UNIQUE,
                    sort_order INTEGER DEFAULT 0,
                    status TEXT DEFAULT '啟用',
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                )
            ''')
            cursor.execute('''
                INSERT INTO system_users_new (id, name, sort_order, status, created_at, updated_at)
                SELECT id, 姓名, 排序, 狀態, created_at, updated_at
                FROM system_users
            ''')
            cursor.execute("DROP TABLE system_users")
            cursor.execute("ALTER TABLE system_users_new RENAME TO system_users")
            print("已完成 system_users 欄位名稱遷移（中文->英文）")



def load_system_users(include_inactive=False):
    """載入系統使用者列表

    Args:
        include_inactive: 是否包含停用的使用者

    Returns:
        DataFrame 包含使用者資料
    """
    # 確保資料表存在
    ensure_system_users_table()

    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        query = "SELECT * FROM system_users"
        if not include_inactive:
            query += " WHERE status = '啟用'"
        query += " ORDER BY sort_order, id"

        df = pd.read_sql_query(query, conn)
    return df


def get_system_user_names(include_inactive=False):
    """取得系統使用者姓名列表

    Args:
        include_inactive: 是否包含停用的使用者

    Returns:
        list: 姓名列表
    """
    df = load_system_users(include_inactive)
    if df.empty:
        return []
    return df['name'].tolist()


def get_system_user_names_with_all(include_inactive=False, all_option='全部'):
    """取得帶有「全部」選項的使用者姓名列表

    Args:
        include_inactive: 是否包含停用的使用者
        all_option: 「全部」選項的文字

    Returns:
        list: 包含「全部」選項的姓名列表
    """
    names = get_system_user_names(include_inactive)
    return [all_option] + names


def add_system_user(name, sort_order=None):
    """新增系統使用者

    Args:
        name: 姓名
        sort_order: 排序（可選，預設為最大值+1）

    Returns:
        tuple: (success, message, user_id)
    """
    try:
        with DatabaseConnection() as (conn, cursor):
            # 檢查是否已存在
            cursor.execute("SELECT id FROM system_users WHERE name = ?", (name,))
            if cursor.fetchone():
                return False, f"使用者 '{name}' 已存在", None

            # 如果沒有指定排序，取得最大排序值+1
            if sort_order is None:
                cursor.execute("SELECT MAX(sort_order) FROM system_users")
                max_sort = cursor.fetchone()[0]
                sort_order = (max_sort or 0) + 1

            cursor.execute(
                "INSERT INTO system_users (name, sort_order) VALUES (?, ?)",
                (name, sort_order)
            )
            user_id = cursor.lastrowid
        return True, f"使用者 '{name}' 新增成功", user_id

    except Exception as e:
        return False, f"新增失敗: {str(e)}", None


def update_system_user(user_id, name=None, sort_order=None, status=None):
    """更新系統使用者

    Args:
        user_id: 使用者ID
        name: 新姓名（可選）
        sort_order: 新排序（可選）
        status: 新狀態（可選）

    Returns:
        tuple: (success, message)
    """
    try:
        with DatabaseConnection() as (conn, cursor):
            # 取得原始資料
            cursor.execute("SELECT name, sort_order, status FROM system_users WHERE id = ?", (user_id,))
            row = cursor.fetchone()
            if not row:
                return False, "使用者不存在"

            old_name, old_sort, old_status = row

            # 如果要更新姓名，檢查新姓名是否已存在
            if name and name != old_name:
                cursor.execute("SELECT id FROM system_users WHERE name = ? AND id != ?", (name, user_id))
                if cursor.fetchone():
                    return False, f"姓名 '{name}' 已被使用"

            # 建立更新語句
            updates = []
            params = []

            if name and name != old_name:
                updates.append("name = ?")
                params.append(name)

            if sort_order is not None and sort_order != old_sort:
                updates.append("sort_order = ?")
                params.append(sort_order)

            if status and status != old_status:
                updates.append("status = ?")
                params.append(status)

            if not updates:
                return True, "沒有需要更新的內容"

            updates.append("updated_at = CURRENT_TIMESTAMP")
            params.append(user_id)

            query = f"UPDATE system_users SET {', '.join(updates)} WHERE id = ?"
            cursor.execute(query, params)
        return True, "更新成功"

    except Exception as e:
        return False, f"更新失敗: {str(e)}"


def delete_system_user(user_id):
    """刪除系統使用者（實際上是停用）

    Args:
        user_id: 使用者ID

    Returns:
        tuple: (success, message)
    """
    return update_system_user(user_id, status='停用')


def check_user_has_data(name):
    """檢查使用者是否有關聯資料

    Args:
        name: 姓名

    Returns:
        dict: 各資料表的記錄數
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        result = {}

        # 檢查各資料表
        tables_columns = [
            ('asset_metadata', 'name'),
            ('stock_transactions', 'name'),
            ('stock_initial_holdings', 'name'),
            ('liability_metadata', 'name'),
            ('personal_loans', 'owner_name'),
            ('credit_cards', 'name'),
        ]

        for table, column in tables_columns:
            try:
                # 驗證表格和欄位名稱在白名單中
                validate_table_name(table)
                validate_column_name(column, table)
                cursor.execute(f"SELECT COUNT(*) FROM {table} WHERE {column} = ?", (name,))
                count = cursor.fetchone()[0]
                if count > 0:
                    result[table] = count
            except (sqlite3.OperationalError, ValueError):
                pass  # 表或欄位不存在或驗證失敗，跳過

    return result


# ==================== 使用者關係管理 ====================

def add_relationship(base_user_id, related_user_id, relationship_type):
    """新增使用者關係

    Args:
        base_user_id: 基準使用者 ID
        related_user_id: 相關使用者 ID
        relationship_type: 關係類型

    Returns:
        tuple: (success: bool, message: str)
    """
    if base_user_id == related_user_id:
        return False, "不能與自己建立關係"

    with DatabaseConnection() as (conn, cursor):
        try:
            cursor.execute(
                "INSERT INTO user_relationships (base_user_id, related_user_id, relationship_type) VALUES (?, ?, ?)",
                (base_user_id, related_user_id, relationship_type)
            )
            return True, "關係已新增"
        except sqlite3.IntegrityError:
            return False, "此關係已存在"


def get_relationships(base_user_id):
    """取得使用者的所有關係

    Args:
        base_user_id: 基準使用者 ID

    Returns:
        list[dict]: 關係列表，每筆包含 id, related_user_id, related_user_name, relationship_type
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("""
            SELECT r.id, r.related_user_id, u.name AS related_user_name, r.relationship_type
            FROM user_relationships r
            JOIN system_users u ON r.related_user_id = u.id
            WHERE r.base_user_id = ?
            ORDER BY r.id
        """, (base_user_id,))
        columns = [desc[0] for desc in cursor.description]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]


def delete_relationship(relationship_id):
    """刪除使用者關係

    Args:
        relationship_id: 關係記錄 ID

    Returns:
        tuple: (success: bool, message: str)
    """
    with DatabaseConnection() as (conn, cursor):
        cursor.execute("DELETE FROM user_relationships WHERE id = ?", (relationship_id,))
        if cursor.rowcount > 0:
            return True, "關係已刪除"
        return False, "找不到此關係"


# ==================== 分析群組管理 ====================

def create_analysis_group(name, description=None):
    """建立分析群組
    Returns:
        tuple: (success: bool, message: str, group_id: int or None)
    """
    with DatabaseConnection() as (conn, cursor):
        try:
            cursor.execute(
                "INSERT INTO analysis_groups (name, description) VALUES (?, ?)",
                (name, description)
            )
            return True, "群組已建立", cursor.lastrowid
        except sqlite3.IntegrityError:
            return False, "群組名稱已存在", None


def get_analysis_groups():
    """取得所有分析群組
    Returns:
        list[dict]: 群組列表
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("SELECT * FROM analysis_groups ORDER BY id")
        columns = [desc[0] for desc in cursor.description]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]


def update_analysis_group(group_id, name=None, description=None):
    """更新分析群組
    Returns:
        tuple: (success: bool, message: str)
    """
    updates = []
    params = []
    if name is not None:
        updates.append("name = ?")
        params.append(name)
    if description is not None:
        updates.append("description = ?")
        params.append(description)
    if not updates:
        return False, "沒有變更"

    updates.append("updated_at = CURRENT_TIMESTAMP")
    params.append(group_id)

    with DatabaseConnection() as (conn, cursor):
        try:
            cursor.execute(
                f"UPDATE analysis_groups SET {', '.join(updates)} WHERE id = ?",
                params
            )
            return True, "群組已更新"
        except sqlite3.IntegrityError:
            return False, "群組名稱已存在"


def delete_analysis_group(group_id):
    """刪除分析群組（同時刪除成員）
    Returns:
        tuple: (success: bool, message: str)
    """
    with DatabaseConnection() as (conn, cursor):
        cursor.execute("DELETE FROM analysis_group_members WHERE group_id = ?", (group_id,))
        cursor.execute("DELETE FROM analysis_groups WHERE id = ?", (group_id,))
        if cursor.rowcount > 0:
            return True, "群組已刪除"
        return False, "找不到此群組"


def add_group_member(group_id, user_id):
    """新增群組成員
    Returns:
        tuple: (success: bool, message: str)
    """
    with DatabaseConnection() as (conn, cursor):
        try:
            cursor.execute(
                "INSERT INTO analysis_group_members (group_id, user_id) VALUES (?, ?)",
                (group_id, user_id)
            )
            return True, "成員已新增"
        except sqlite3.IntegrityError:
            return False, "此成員已在群組中"


def remove_group_member(group_id, user_id):
    """移除群組成員
    Returns:
        tuple: (success: bool, message: str)
    """
    with DatabaseConnection() as (conn, cursor):
        cursor.execute(
            "DELETE FROM analysis_group_members WHERE group_id = ? AND user_id = ?",
            (group_id, user_id)
        )
        if cursor.rowcount > 0:
            return True, "成員已移除"
        return False, "找不到此成員"


def get_group_members(group_id):
    """取得群組成員列表
    Returns:
        list[dict]: 成員列表，包含 user_id, name
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("""
            SELECT u.id AS user_id, u.name
            FROM analysis_group_members m
            JOIN system_users u ON m.user_id = u.id
            WHERE m.group_id = ?
            ORDER BY u.sort_order, u.id
        """, (group_id,))
        columns = [desc[0] for desc in cursor.description]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]


def get_groups_with_members():
    """取得所有群組及其成員
    Returns:
        list[dict]: 群組列表，每筆包含 members 子列表
    """
    groups = get_analysis_groups()
    for group in groups:
        group['members'] = get_group_members(group['id'])
    return groups


# ==================== AI 分析歷史記錄 ====================

def save_ai_analysis(data):
    """
    儲存 AI 分析結果

    Args:
        data: dict 包含:
            - analysis_date, analysis_time, name, ai_provider, ai_model
            - holdings_count, total_cost, total_market_value, total_profit_loss
            - search_news, analysis_result, holdings_snapshot

    Returns:
        int: 新記錄的 ID
    """
    with DatabaseConnection() as (conn, cursor):

        cursor.execute('''
            INSERT INTO ai_analysis_history
            (analysis_date, analysis_time, name, ai_provider, ai_model, holdings_count, total_cost, total_market_value, total_profit_loss, search_news, analysis_result, holdings_snapshot)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ''', (
            data.get('analysis_date'),
            data.get('analysis_time'),
            data.get('name'),
            data.get('ai_provider'),
            data.get('ai_model'),
            data.get('holdings_count', 0),
            data.get('total_cost', 0),
            data.get('total_market_value', 0),
            data.get('total_profit_loss', 0),
            data.get('search_news', 0),
            data.get('analysis_result', ''),
            data.get('holdings_snapshot', '')
        ))

        record_id = cursor.lastrowid

    return record_id


def load_ai_analysis_history(name=None, start_date=None, end_date=None, limit=50):
    """
    載入 AI 分析歷史記錄

    Args:
        name: 篩選姓名（可選）
        start_date: 起始日期（可選）
        end_date: 結束日期（可選）
        limit: 最大筆數（預設 50）

    Returns:
        DataFrame: 分析歷史列表
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        query = "SELECT * FROM ai_analysis_history WHERE 1=1"
        params = []

        if name:
            query += " AND name = ?"
            params.append(name)
        if start_date:
            query += " AND analysis_date >= ?"
            params.append(str(start_date))
        if end_date:
            query += " AND analysis_date <= ?"
            params.append(str(end_date))

        query += " ORDER BY analysis_date DESC, analysis_time DESC LIMIT ?"
        params.append(int(limit))

        df = pd.read_sql_query(query, conn, params=params)

    return df


def get_ai_analysis_by_id(analysis_id):
    """
    根據 ID 取得單筆分析記錄

    Args:
        analysis_id: 分析記錄 ID

    Returns:
        dict: 完整分析記錄（包含分析結果內容），若無則返回 None
    """
    with DatabaseConnection(auto_commit=False) as (conn, cursor):

        cursor.execute("SELECT * FROM ai_analysis_history WHERE id = ?", (analysis_id,))
        row = cursor.fetchone()

        if row:
            columns = [description[0] for description in cursor.description]
            result = dict(zip(columns, row))
        else:
            result = None

    return result


def delete_ai_analysis(analysis_id):
    """
    刪除分析記錄

    Args:
        analysis_id: 分析記錄 ID

    Returns:
        bool: 是否成功刪除
    """
    with DatabaseConnection() as (conn, cursor):

        cursor.execute("DELETE FROM ai_analysis_history WHERE id = ?", (analysis_id,))
        affected = cursor.rowcount


    return affected > 0


# ==================== 定期定額 (DCA) 操作 ====================

def load_recurring_plans(name=None, status=None, include_inactive=False):
    """載入定期定額計畫"""
    if not os.path.exists(DB_FILE):
        return pd.DataFrame()
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        query = "SELECT * FROM stock_recurring_plans WHERE 1=1"
        params = []
        if name:
            query += " AND name = ?"
            params.append(name)
        if status:
            query += " AND status = ?"
            params.append(status)
        elif not include_inactive:
            query += " AND status != '結清'"
        query += " ORDER BY status ASC, next_execution_date ASC, id DESC"
        df = pd.read_sql_query(query, conn, params=params)
    return df


def get_recurring_plan(plan_id):
    """取得單一定期定額計畫"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("SELECT * FROM stock_recurring_plans WHERE id = ?", (plan_id,))
        row = cursor.fetchone()
        if row:
            columns = [desc[0] for desc in cursor.description]
            return dict(zip(columns, row))
    return None


def save_recurring_plan(data):
    """儲存定期定額計畫

    Args:
        data: 計畫資料 dict

    Returns:
        int: plan_id
    """
    from constants import RecurringFrequency
    # 統一 purchase_days 格式（若傳 list 則轉字串）
    purchase_days_for_calc = data.get('purchase_days', str(data.get('purchase_day', 1)))
    if isinstance(purchase_days_for_calc, (list, tuple)):
        purchase_days_for_calc = ','.join(str(d) for d in sorted(purchase_days_for_calc))
    # 計算首次執行日期
    next_date = calculate_next_execution_date(
        data.get('frequency', RecurringFrequency.MONTHLY),
        purchase_days_for_calc,
        None,
        data['start_date']
    )

    # 統一 purchase_days 儲存格式
    purchase_days_val = data.get('purchase_days', str(data.get('purchase_day', 1)))
    if isinstance(purchase_days_val, (list, tuple)):
        purchase_days_val = ','.join(str(d) for d in sorted(purchase_days_val))

    with DatabaseConnection() as (conn, cursor):
        cursor.execute("""
            INSERT INTO stock_recurring_plans
            (name, code, stock_name, institution, frequency, purchase_day, purchase_days,
             amount_per_purchase, currency, fee_rate, fee_discount, fee_minimum,
             linked_bank_id, start_date, end_date, next_execution_date, status, notes)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            data['name'], data['code'], data.get('stock_name', ''),
            data.get('institution', ''), data.get('frequency', '每月'),
            data.get('purchase_day', 1), purchase_days_val, data['amount_per_purchase'],
            data.get('currency', '臺幣'), data.get('fee_rate', 0),
            data.get('fee_discount', 1.0), data.get('fee_minimum', 0),
            data.get('linked_bank_id'), data['start_date'],
            data.get('end_date'), next_date,
            data.get('status', '啟用'), data.get('notes', '')
        ))
        plan_id = cursor.lastrowid
        log_change_history('INSERT', 'stock_recurring_plans', plan_id, None, data,
                           data.get('name'), data.get('institution'))
    return plan_id


def update_recurring_plan(plan_id, data):
    """更新定期定額計畫"""
    from constants import RecurringFrequency
    plan = get_recurring_plan(plan_id)
    if not plan:
        return

    # 如果頻率或扣款日改變，重新計算 next_execution_date
    freq_changed = data.get('frequency', plan['frequency']) != plan['frequency']
    # 支援 purchase_days（多日）或舊式 purchase_day
    old_days = plan.get('purchase_days') or str(plan.get('purchase_day', 1))
    new_days = data.get('purchase_days', old_days)
    if isinstance(new_days, (list, tuple)):
        new_days = ','.join(str(d) for d in sorted(new_days))
    day_changed = new_days != old_days
    if freq_changed or day_changed:
        data['next_execution_date'] = calculate_next_execution_date(
            data.get('frequency', plan['frequency']),
            new_days,
            plan.get('last_executed_date'),
            plan['start_date']
        )

    set_clauses = []
    params = []
    allowed_fields = [
        'name', 'code', 'stock_name', 'institution', 'frequency', 'purchase_day', 'purchase_days',
        'amount_per_purchase', 'currency', 'fee_rate', 'fee_discount', 'fee_minimum',
        'linked_bank_id', 'start_date', 'end_date', 'next_execution_date', 'status', 'notes'
    ]
    for field in allowed_fields:
        if field in data:
            set_clauses.append(f"{field} = ?")
            params.append(data[field])

    if not set_clauses:
        return

    set_clauses.append("updated_at = CURRENT_TIMESTAMP")
    params.append(plan_id)

    with DatabaseConnection() as (conn, cursor):
        cursor.execute(
            f"UPDATE stock_recurring_plans SET {', '.join(set_clauses)} WHERE id = ?",
            params
        )
        log_change_history('UPDATE', 'stock_recurring_plans', plan_id, plan, data,
                           plan.get('name'), plan.get('institution'))


def pause_recurring_plan(plan_id):
    """暫停定期定額計畫"""
    update_recurring_plan(plan_id, {'status': '暫停'})


def resume_recurring_plan(plan_id):
    """恢復定期定額計畫"""
    from constants import RecurringFrequency
    plan = get_recurring_plan(plan_id)
    if not plan:
        return
    # 重新計算 next_execution_date
    purchase_days_val = plan.get('purchase_days') or str(plan.get('purchase_day', 1))
    next_date = calculate_next_execution_date(
        plan['frequency'], purchase_days_val,
        plan.get('last_executed_date'), plan['start_date']
    )
    update_recurring_plan(plan_id, {'status': '啟用', 'next_execution_date': next_date})


def close_recurring_plan(plan_id):
    """結清定期定額計畫"""
    update_recurring_plan(plan_id, {'status': '結清'})


def delete_recurring_plan(plan_id):
    """刪除定期定額計畫（級聯刪除 executions，不刪已建交易）"""
    plan = get_recurring_plan(plan_id)
    with DatabaseConnection() as (conn, cursor):
        cursor.execute("DELETE FROM stock_recurring_executions WHERE plan_id = ?", (plan_id,))
        cursor.execute("DELETE FROM stock_recurring_plans WHERE id = ?", (plan_id,))
        if plan:
            log_change_history('DELETE', 'stock_recurring_plans', plan_id, plan, None,
                               plan.get('name'), plan.get('institution'))


def is_market_trading_day(market, target_date=None):
    """判斷指定市場在該日期是否為交易日

    檢查順序：
    1. 週末 → 所有市場休市
    2. 市場專屬假日 → 從 config['market_holidays'] 查詢
    3. 預設為交易日
    """
    if target_date is None:
        target_date = datetime.now().date()
    elif isinstance(target_date, str):
        target_date = datetime.strptime(target_date, '%Y-%m-%d').date()

    # 週末休市
    if target_date.weekday() >= 5:
        return False

    # 檢查市場假日
    config = load_config()
    holidays = config.get('market_holidays', {}).get(market, [])
    date_str = target_date.strftime('%Y-%m-%d')
    if date_str in holidays:
        return False

    return True


def _parse_purchase_days(purchase_day_or_days):
    """將 purchase_day(int) 或 purchase_days(str) 解析為排序後的 int list"""
    if isinstance(purchase_day_or_days, (int, float)):
        return [int(purchase_day_or_days)]
    if isinstance(purchase_day_or_days, str):
        parts = [p.strip() for p in purchase_day_or_days.split(',') if p.strip()]
        return sorted(int(p) for p in parts if p.isdigit())
    if isinstance(purchase_day_or_days, (list, tuple)):
        return sorted(int(d) for d in purchase_day_or_days)
    return [1]


def calculate_next_execution_date(frequency, purchase_day, last_date, start_date):
    """計算下次執行日期

    Args:
        frequency: 頻率 (每月/每週/每季)
        purchase_day: 扣款日 — int、逗號分隔字串 '1,15' 或 list；每月頻率支援多值
        last_date: 上次執行日期
        start_date: 計畫開始日期

    Returns:
        str: 下次執行日期 (YYYY-MM-DD)
    """
    import calendar

    if isinstance(start_date, str):
        start_date = datetime.strptime(start_date, '%Y-%m-%d').date()
    if isinstance(last_date, str) and last_date:
        last_date = datetime.strptime(last_date, '%Y-%m-%d').date()

    base_date = last_date if last_date else start_date

    if frequency == '每週':
        day_val = _parse_purchase_days(purchase_day)[0]  # 週頻率仍單值
        target_weekday = (day_val - 1) % 7
        if last_date:
            next_date = base_date + timedelta(days=7)
            days_ahead = target_weekday - next_date.weekday()
            if days_ahead < 0:
                days_ahead += 7
            next_date = next_date + timedelta(days=days_ahead)
        else:
            next_date = base_date
            days_ahead = target_weekday - next_date.weekday()
            if days_ahead < 0:
                days_ahead += 7
            next_date = next_date + timedelta(days=days_ahead)
            if next_date < start_date:
                next_date += timedelta(days=7)

    elif frequency == '每季':
        day_val = _parse_purchase_days(purchase_day)[0]  # 季頻率仍單值
        if last_date:
            month = base_date.month + 3
            year = base_date.year + (month - 1) // 12
            month = (month - 1) % 12 + 1
        else:
            month = base_date.month
            year = base_date.year
        max_day = calendar.monthrange(year, month)[1]
        day = min(day_val, max_day)
        next_date = base_date.replace(year=year, month=month, day=day)
        if next_date <= base_date and last_date is None:
            month += 3
            if month > 12:
                year += (month - 1) // 12
                month = (month - 1) % 12 + 1
            max_day = calendar.monthrange(year, month)[1]
            day = min(day_val, max_day)
            next_date = next_date.replace(year=year, month=month, day=day)

    else:  # 每月 — 支援多日
        days = _parse_purchase_days(purchase_day)
        if not days:
            days = [1]

        if last_date:
            # 在本月找下一個比 last_date.day 大的日期
            last_day = last_date.day
            next_day_val = next((d for d in days if d > last_day), None)
            if next_day_val is not None:
                max_day = calendar.monthrange(last_date.year, last_date.month)[1]
                actual_day = min(next_day_val, max_day)
                next_date = last_date.replace(day=actual_day)
            else:
                # 進入下個月，取 days 的第一個
                month = last_date.month + 1
                year = last_date.year + (month - 1) // 12
                month = (month - 1) % 12 + 1
                max_day = calendar.monthrange(year, month)[1]
                actual_day = min(days[0], max_day)
                next_date = last_date.replace(year=year, month=month, day=actual_day)
        else:
            # 首次：從 start_date 開始找第一個 >= start_date.day 的 day
            base_day = base_date.day
            next_day_val = next((d for d in days if d >= base_day), None)
            if next_day_val is not None:
                max_day = calendar.monthrange(base_date.year, base_date.month)[1]
                actual_day = min(next_day_val, max_day)
                next_date = base_date.replace(day=actual_day)
            else:
                month = base_date.month + 1
                year = base_date.year + (month - 1) // 12
                month = (month - 1) % 12 + 1
                max_day = calendar.monthrange(year, month)[1]
                actual_day = min(days[0], max_day)
                next_date = base_date.replace(year=year, month=month, day=actual_day)

    # 確保不早於開始日期
    if next_date < start_date:
        next_date = start_date

    return next_date.strftime('%Y-%m-%d')


def get_due_recurring_plans(target_date=None):
    """取得到期的定期定額計畫"""
    if target_date is None:
        target_date = datetime.now().strftime('%Y-%m-%d')
    elif hasattr(target_date, 'strftime'):
        target_date = target_date.strftime('%Y-%m-%d')

    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("""
            SELECT * FROM stock_recurring_plans
            WHERE status = '啟用'
              AND next_execution_date <= ?
              AND (end_date IS NULL OR end_date >= ?)
        """, (target_date, target_date))
        columns = [desc[0] for desc in cursor.description]
        rows = cursor.fetchall()
    return [dict(zip(columns, row)) for row in rows]


def execute_recurring_plan(plan_id, execution_date=None, stock_price=None):
    """執行單一定期定額計畫

    Returns:
        dict: {success, transaction_id, message}
    """
    plan = get_recurring_plan(plan_id)
    if not plan:
        return {'success': False, 'transaction_id': None, 'message': '計畫不存在'}

    if execution_date is None:
        execution_date = datetime.now().strftime('%Y-%m-%d')
    elif hasattr(execution_date, 'strftime'):
        execution_date = execution_date.strftime('%Y-%m-%d')

    # 防止重複執行：同一 plan+date 已有「已執行」記錄則跳過
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("""
            SELECT id FROM stock_recurring_executions
            WHERE plan_id = ? AND execution_date = ? AND status = '已執行'
        """, (plan_id, execution_date))
        if cursor.fetchone():
            return {'success': False, 'transaction_id': None, 'message': '今日已執行過'}

    # 查詢股票市場
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        cursor.execute("SELECT stock_market FROM stock_metadata WHERE code = ?", (plan['code'],))
        result = cursor.fetchone()
        market = result[0] if result else 'TW'

    # 檢查市場是否交易日 — 靜默跳過，不記錄，等待開市日執行
    if not is_market_trading_day(market, execution_date):
        return {'success': False, 'transaction_id': None,
                'skipped_silently': True,
                'message': f'市場休市 ({market})，等待開市日執行'}

    # 取得股價
    if stock_price is None:
        latest = get_latest_closing_price(plan['code'])
        if latest:
            stock_price = latest['close_price']
        else:
            # 嘗試即時取得
            if STOCK_DATA_AVAILABLE:
                try:
                    price_info = get_stock_price(plan['code'])
                    if price_info and price_info.get('price'):
                        stock_price = price_info['price']
                except Exception:
                    pass

    if not stock_price or stock_price <= 0:
        # 記錄失敗
        with DatabaseConnection() as (conn, cursor):
            cursor.execute("""
                INSERT INTO stock_recurring_executions
                (plan_id, execution_date, status, error_message)
                VALUES (?, ?, '失敗', '無法取得股價')
            """, (plan_id, execution_date))
        return {'success': False, 'transaction_id': None, 'message': '無法取得股價'}

    # 計算股數和手續費（整數股，未滿一股不買）
    amount = plan['amount_per_purchase']
    shares = int(amount / stock_price)
    if shares == 0:
        purchase_days_val = plan.get('purchase_days') or str(plan.get('purchase_day', 1))
        next_date = calculate_next_execution_date(
            plan['frequency'], purchase_days_val, execution_date, plan['start_date']
        )
        with DatabaseConnection() as (conn, cursor):
            cursor.execute("""
                INSERT INTO stock_recurring_executions
                (plan_id, execution_date, status, error_message)
                VALUES (?, ?, '跳過', '金額不足一股')
            """, (plan_id, execution_date))
            cursor.execute("""
                UPDATE stock_recurring_plans
                SET next_execution_date = ?, last_executed_date = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (next_date, execution_date, plan_id))
        return {'success': False, 'transaction_id': None, 'message': f'金額不足一股（{amount} < {stock_price}）'}
    fee = amount * plan.get('fee_rate', 0) * plan.get('fee_discount', 1.0)
    if plan.get('fee_minimum', 0) > 0 and fee < plan['fee_minimum']:
        fee = plan['fee_minimum']
    fee = round(fee, 0)

    # 建立交易記錄
    transaction_data = {
        'date': execution_date,
        'name': plan['name'],
        'institution': plan.get('institution', ''),
        'code': plan['code'],
        'stock_name': plan.get('stock_name', ''),
        'transaction_type': '買入',
        'shares': shares,
        'price': stock_price,
        'amount': amount,
        'currency': plan.get('currency', '臺幣'),
        'exchange_rate': 1,
        'fee': fee,
        'tax': 0,
        'is_regular_investment': True,
        'notes': f"定期定額自動執行 (計畫#{plan_id})"
    }

    try:
        save_stock_transaction(transaction_data,
                               update_linked_bank=bool(plan.get('linked_bank_id')),
                               specified_bank_id=plan.get('linked_bank_id'))

        # 取得剛建立的交易 ID
        with DatabaseConnection(auto_commit=False) as (conn, cursor):
            cursor.execute("""
                SELECT id FROM stock_transactions
                WHERE name = ? AND code = ? AND date = ?
                ORDER BY id DESC LIMIT 1
            """, (plan['name'], plan['code'], execution_date))
            tx_result = cursor.fetchone()
            transaction_id = tx_result[0] if tx_result else None

        # 記錄執行記錄
        with DatabaseConnection() as (conn, cursor):
            cursor.execute("""
                INSERT INTO stock_recurring_executions
                (plan_id, execution_date, status, transaction_id, shares, price, amount, fee)
                VALUES (?, ?, '已執行', ?, ?, ?, ?, ?)
            """, (plan_id, execution_date, transaction_id, shares, stock_price, amount, fee))

        # 更新 next_execution_date 和 last_executed_date
        purchase_days_val = plan.get('purchase_days') or str(plan.get('purchase_day', 1))
        next_date = calculate_next_execution_date(
            plan['frequency'], purchase_days_val, execution_date, plan['start_date']
        )
        with DatabaseConnection() as (conn, cursor):
            cursor.execute("""
                UPDATE stock_recurring_plans
                SET next_execution_date = ?, last_executed_date = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (next_date, execution_date, plan_id))

        return {
            'success': True,
            'transaction_id': transaction_id,
            'message': f"成功買入 {plan['code']} {shares}股 @ {stock_price}"
        }

    except Exception as e:
        # 記錄失敗
        with DatabaseConnection() as (conn, cursor):
            cursor.execute("""
                INSERT INTO stock_recurring_executions
                (plan_id, execution_date, status, error_message)
                VALUES (?, ?, '失敗', ?)
            """, (plan_id, execution_date, str(e)))
        return {'success': False, 'transaction_id': None, 'message': f'執行失敗: {e}'}


def execute_all_due_plans(target_date=None):
    """執行所有到期的定期定額計畫

    Returns:
        dict: {success, executed, skipped, failed, message}
    """
    plans = get_due_recurring_plans(target_date)
    executed = 0
    skipped = 0
    failed = 0
    messages = []

    for plan in plans:
        result = execute_recurring_plan(plan['id'], target_date)
        if result.get('skipped_silently'):
            continue  # 靜默跳過，不計入任何統計
        if result['success']:
            executed += 1
        else:
            failed += 1
        messages.append(f"{plan['code']}: {result['message']}")

    total = len(plans)
    if total == 0:
        msg = '沒有待執行的定期定額計畫'
    else:
        msg = f"定期定額執行完成：成功 {executed}、跳過 {skipped}、失敗 {failed}"

    return {
        'success': failed == 0,
        'executed': executed,
        'skipped': skipped,
        'failed': failed,
        'total': total,
        'message': msg,
        'details': messages
    }


def should_execute_recurring_plans(config):
    """檢查是否需要執行定期定額計畫（每日一次）"""
    today = datetime.now().strftime('%Y-%m-%d')
    last_check = config.get('stock_settings', {}).get('last_recurring_check', '')
    return last_check != today


def load_recurring_executions(plan_id=None, start_date=None, end_date=None, status=None):
    """載入定期定額執行記錄"""
    if not os.path.exists(DB_FILE):
        return pd.DataFrame()
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        query = """
            SELECT e.*, p.code, p.stock_name, p.name as plan_name, p.linked_bank_id
            FROM stock_recurring_executions e
            JOIN stock_recurring_plans p ON e.plan_id = p.id
            WHERE 1=1
        """
        params = []
        if plan_id:
            query += " AND e.plan_id = ?"
            params.append(plan_id)
        if start_date:
            query += " AND e.execution_date >= ?"
            params.append(start_date)
        if end_date:
            query += " AND e.execution_date <= ?"
            params.append(end_date)
        if status:
            query += " AND e.status = ?"
            params.append(status)
        query += " ORDER BY e.execution_date DESC, e.id DESC"
        df = pd.read_sql_query(query, conn, params=params)
    return df


def get_recurring_plan_summary(plan_id):
    """取得定期定額計畫統計摘要"""
    with DatabaseConnection(auto_commit=False) as (conn, cursor):
        # 執行次數統計
        cursor.execute("""
            SELECT
                COUNT(*) as total_executions,
                SUM(CASE WHEN status = '已執行' THEN 1 ELSE 0 END) as executed_count,
                SUM(CASE WHEN status = '跳過' THEN 1 ELSE 0 END) as skipped_count,
                SUM(CASE WHEN status = '失敗' THEN 1 ELSE 0 END) as failed_count,
                SUM(CASE WHEN status = '已執行' THEN amount ELSE 0 END) as total_invested,
                SUM(CASE WHEN status = '已執行' THEN shares ELSE 0 END) as total_shares,
                AVG(CASE WHEN status = '已執行' THEN price ELSE NULL END) as avg_price,
                SUM(CASE WHEN status = '已執行' THEN fee ELSE 0 END) as total_fee,
                MIN(CASE WHEN status = '已執行' THEN execution_date ELSE NULL END) as first_execution,
                MAX(CASE WHEN status = '已執行' THEN execution_date ELSE NULL END) as last_execution
            FROM stock_recurring_executions
            WHERE plan_id = ?
        """, (plan_id,))
        row = cursor.fetchone()
        columns = [desc[0] for desc in cursor.description]
        return dict(zip(columns, row)) if row else {}
