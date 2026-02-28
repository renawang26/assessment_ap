# -*- coding: utf-8 -*-
"""
Pytest 共用 fixtures
提供測試資料庫、設定檔、範例資料等
"""
import os
import sys
import sqlite3
import pytest
import pandas as pd

# 確保專案根目錄在 sys.path 中
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


@pytest.fixture
def sample_config():
    """提供測試用的設定字典"""
    return {
        "exchange_rate": {
            "美金": 31.0,
            "英鎊": 40.0,
            "人民幣": 4.4,
            "臺幣": 1,
            "日幣": 0.21,
        },
        "exchange_rate_history": {
            "2025-01-01": {"美金": 30.5, "英鎊": 39.0},
            "2025-06-01": {"美金": 31.2, "英鎊": 40.5},
            "2025-12-01": {"美金": 31.8, "人民幣": 4.5},
        },
        "stock_settings": {},
        "chart_settings": {
            "pnl_color_convention": "taiwan",
            "y_axis_start_percent": 90,
        },
        "options": {
            "institution": ["永豐", "元大", "華南"],
            "type": ["活儲", "定存", "基金"],
            "liability_type": ["房貸", "車貸"],
            "repayment_method": ["本息均攤", "本金均攤"],
        },
        "language_settings": {"language": "zh_TW"},
    }


@pytest.fixture
def test_db(tmp_path):
    """
    建立臨時測試資料庫，包含完整 schema。
    回傳 db 檔案路徑字串。
    """
    db_path = str(tmp_path / "test_assessment.db")
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()

    # asset_metadata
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

    # asset_initial_holdings
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS asset_initial_holdings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            asset_id INTEGER,
            name TEXT,
            institution TEXT,
            type TEXT,
            currency TEXT,
            original_amount REAL,
            base_date DATE,
            notes TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (asset_id) REFERENCES asset_metadata(id)
        )
    ''')

    # asset_transactions
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS asset_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            asset_id INTEGER,
            transaction_type TEXT,
            original_amount REAL,
            investment_principal REAL,
            date DATE,
            notes TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (asset_id) REFERENCES asset_metadata(id)
        )
    ''')

    # assets (legacy)
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS assets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            asset_id INTEGER,
            name TEXT,
            institution TEXT,
            category TEXT,
            type TEXT,
            currency TEXT,
            date DATE,
            exchange_rate REAL,
            original_amount REAL,
            twd_amount REAL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (asset_id) REFERENCES asset_metadata(id)
        )
    ''')

    # stock_metadata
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
            linked_bank_account INTEGER DEFAULT NULL,
            status TEXT DEFAULT '啟用',
            closed_date DATE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    # stock_transactions
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS stock_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            code TEXT,
            stock_name TEXT,
            stock_market TEXT,
            institution TEXT,
            transaction_type TEXT,
            shares REAL,
            price REAL,
            amount REAL,
            fee REAL DEFAULT 0,
            tax REAL DEFAULT 0,
            holding_cost REAL DEFAULT 0,
            currency TEXT,
            date DATE,
            twd_amount REAL,
            exchange_rate REAL,
            shares_before_sell REAL DEFAULT 0,
            is_regular_investment INTEGER DEFAULT 0,
            is_dividend_reinvest INTEGER DEFAULT 0,
            notes TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    # stock_initial_holdings
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS stock_initial_holdings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            code TEXT,
            stock_name TEXT,
            stock_market TEXT,
            institution TEXT,
            shares REAL,
            avg_cost REAL,
            cost_per_share REAL,
            currency TEXT,
            base_date DATE,
            total_cost REAL,
            twd_total_cost REAL,
            twd_avg_cost REAL,
            linked_bank_account INTEGER DEFAULT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    # stock_dividends
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS stock_dividends (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            code TEXT,
            stock_name TEXT,
            dividend_type TEXT,
            amount REAL,
            stock_amount REAL DEFAULT 0,
            shares REAL DEFAULT 0,
            ex_date DATE,
            ex_dividend_date DATE,
            pay_date DATE,
            currency TEXT,
            notes TEXT,
            bank_transaction_id INTEGER,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    # liability_metadata
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS liability_metadata (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            institution TEXT NOT NULL,
            liability_type TEXT NOT NULL,
            currency TEXT NOT NULL DEFAULT '臺幣',
            principal REAL,
            balance REAL DEFAULT 0,
            interest_rate REAL,
            repayment_method TEXT,
            start_date DATE,
            end_date DATE,
            payment_day INTEGER,
            periodic_payment REAL,
            linked_bank_account INTEGER,
            notes TEXT,
            status TEXT DEFAULT '還款中',
            closed_date DATE,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(name, institution, liability_type, start_date)
        )
    ''')

    # change_history
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS change_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            operation TEXT,
            table_name TEXT,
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

    # system_users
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

    # exchange_rates
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS exchange_rates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date DATE,
            currency TEXT,
            rate REAL,
            source TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    # personal_loans
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS personal_loans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            loan_type TEXT,
            other_name TEXT,
            owner_name TEXT,
            amount REAL,
            currency TEXT DEFAULT '臺幣',
            loan_date DATE,
            expected_repayment_date DATE,
            annual_rate REAL DEFAULT 0,
            paid_amount REAL DEFAULT 0,
            status TEXT DEFAULT '進行中',
            closed_date DATE,
            notes TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    # holdings_snapshots
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS holdings_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            date TEXT NOT NULL,
            name TEXT NOT NULL,
            code TEXT NOT NULL,
            stock_name TEXT,
            stock_market TEXT,
            shares REAL NOT NULL,
            avg_cost REAL NOT NULL,
            total_cost REAL NOT NULL,
            currency TEXT NOT NULL,
            institution TEXT,
            twd_total_cost REAL,
            twd_avg_cost REAL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(date, name, code)
        )
    ''')

    # user_relationships
    cursor.execute('''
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
    ''')

    # analysis_groups
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS analysis_groups (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            description TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    # analysis_group_members
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS analysis_group_members (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            group_id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (group_id) REFERENCES analysis_groups(id) ON DELETE CASCADE,
            FOREIGN KEY (user_id) REFERENCES system_users(id),
            UNIQUE(group_id, user_id)
        )
    ''')

    # stock_daily_prices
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

    # stock_recurring_plans
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS stock_recurring_plans (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            code TEXT NOT NULL,
            stock_name TEXT,
            institution TEXT,
            frequency TEXT NOT NULL DEFAULT '每月',
            purchase_day INTEGER DEFAULT 1,
            purchase_days TEXT,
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
    ''')

    # stock_recurring_executions
    cursor.execute('''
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
    ''')

    # credit_cards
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
            currency TEXT DEFAULT '臺幣',
            unpaid_amount REAL DEFAULT 0,
            status TEXT DEFAULT '使用中',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(name, bank, last_four_digits)
        )
    ''')

    # credit_card_bills
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS credit_card_bills (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            card_id INTEGER NOT NULL,
            billing_month TEXT NOT NULL,
            amount REAL NOT NULL,
            paid_amount REAL DEFAULT 0,
            status TEXT DEFAULT '未繳',
            due_date DATE,
            notes TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (card_id) REFERENCES credit_cards(id)
        )
    ''')

    # foreign_currency_transactions
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS foreign_currency_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            transaction_type TEXT NOT NULL,
            from_currency TEXT,
            to_currency TEXT,
            from_amount REAL,
            to_amount REAL,
            exchange_rate REAL,
            date DATE,
            notes TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')

    conn.commit()
    conn.close()
    return db_path


@pytest.fixture
def populated_db(test_db):
    """
    在測試資料庫中填充範例資料，回傳 db_path。
    """
    conn = sqlite3.connect(test_db)
    cursor = conn.cursor()

    # 新增系統使用者
    cursor.execute("INSERT INTO system_users (name, status, sort_order) VALUES ('Alice', '啟用', 1)")
    cursor.execute("INSERT INTO system_users (name, status, sort_order) VALUES ('Bob', '啟用', 2)")

    # 新增資產
    cursor.execute("""
        INSERT INTO asset_metadata (name, institution, type, currency, status)
        VALUES ('Alice', '永豐', '活儲', '臺幣', '啟用')
    """)
    asset_id_1 = cursor.lastrowid

    cursor.execute("""
        INSERT INTO asset_metadata (name, institution, type, currency, status)
        VALUES ('Alice', '元大', '基金', '美金', '啟用')
    """)
    asset_id_2 = cursor.lastrowid

    cursor.execute("""
        INSERT INTO asset_metadata (name, institution, type, currency, status)
        VALUES ('Bob', '華南', '定存', '臺幣', '啟用')
    """)
    asset_id_3 = cursor.lastrowid

    # 新增初始持倉
    cursor.execute("""
        INSERT INTO asset_initial_holdings (asset_id, name, institution, type, currency, original_amount, base_date)
        VALUES (?, 'Alice', '永豐', '活儲', '臺幣', 100000, '2025-01-01')
    """, (asset_id_1,))

    cursor.execute("""
        INSERT INTO asset_initial_holdings (asset_id, name, institution, type, currency, original_amount, base_date)
        VALUES (?, 'Alice', '元大', '基金', '美金', 5000, '2025-01-01')
    """, (asset_id_2,))

    cursor.execute("""
        INSERT INTO asset_initial_holdings (asset_id, name, institution, type, currency, original_amount, base_date)
        VALUES (?, 'Bob', '華南', '定存', '臺幣', 200000, '2025-03-01')
    """, (asset_id_3,))

    # 新增交易記錄
    # Alice 永豐活儲: 存入 50000
    cursor.execute("""
        INSERT INTO asset_transactions (asset_id, transaction_type, original_amount, date)
        VALUES (?, '存入', 50000, '2025-03-15')
    """, (asset_id_1,))

    # Alice 永豐活儲: 利息 500
    cursor.execute("""
        INSERT INTO asset_transactions (asset_id, transaction_type, original_amount, date)
        VALUES (?, '利息', 500, '2025-06-30')
    """, (asset_id_1,))

    # Alice 永豐活儲: 提出 20000
    cursor.execute("""
        INSERT INTO asset_transactions (asset_id, transaction_type, original_amount, date)
        VALUES (?, '提出', 20000, '2025-09-01')
    """, (asset_id_1,))

    # Alice 元大基金: 更新紀錄 (基金現值)
    cursor.execute("""
        INSERT INTO asset_transactions (asset_id, transaction_type, original_amount, investment_principal, date)
        VALUES (?, '更新', 5500, 5000, '2025-06-01')
    """, (asset_id_2,))

    # 新增股票
    cursor.execute("""
        INSERT INTO stock_metadata (code, stock_name, stock_market, currency, status)
        VALUES ('2330', '台積電', 'TW', '臺幣', '啟用')
    """)

    cursor.execute("""
        INSERT INTO stock_metadata (code, stock_name, stock_market, currency, status)
        VALUES ('AAPL', 'Apple', 'US', '美金', '啟用')
    """)

    # 股票交易
    cursor.execute("""
        INSERT INTO stock_transactions (name, code, stock_name, stock_market, transaction_type, shares, price, fee, tax, currency, date)
        VALUES ('Alice', '2330', '台積電', 'TW', '買入', 1000, 500, 1425, 0, '臺幣', '2025-02-01')
    """)

    cursor.execute("""
        INSERT INTO stock_transactions (name, code, stock_name, stock_market, transaction_type, shares, price, fee, tax, currency, date)
        VALUES ('Alice', '2330', '台積電', 'TW', '賣出', 500, 600, 855, 900, '臺幣', '2025-08-01')
    """)

    cursor.execute("""
        INSERT INTO stock_transactions (name, code, stock_name, stock_market, transaction_type, shares, price, fee, tax, currency, date)
        VALUES ('Bob', 'AAPL', 'Apple', 'US', '買入', 50, 180, 10, 0, '美金', '2025-03-01')
    """)

    conn.commit()
    conn.close()
    return test_db


@pytest.fixture
def patch_db(monkeypatch, test_db):
    """
    Monkeypatch db_config.DB_FILE and db_operations.DB_FILE 以使用測試資料庫。
    回傳 db_path。
    """
    import db_config
    import db_operations
    monkeypatch.setattr(db_config, "DB_FILE", test_db)
    monkeypatch.setattr(db_operations, "DB_FILE", test_db)
    return test_db


@pytest.fixture
def patch_populated_db(monkeypatch, populated_db):
    """
    Monkeypatch db_config.DB_FILE and db_operations.DB_FILE 以使用已填充資料的測試資料庫。
    回傳 db_path。
    """
    import db_config
    import db_operations
    monkeypatch.setattr(db_config, "DB_FILE", populated_db)
    monkeypatch.setattr(db_operations, "DB_FILE", populated_db)
    return populated_db


@pytest.fixture
def sample_asset_df():
    """提供包含資產資料的範例 DataFrame"""
    return pd.DataFrame({
        'name': ['Alice', 'Alice', 'Bob', 'Bob'],
        'institution': ['永豐', '元大', '華南', '永豐'],
        'type': ['活儲', '基金', '定存', '活儲'],
        'currency': ['臺幣', '美金', '臺幣', '臺幣'],
        'original_amount': [100000, 5000, 200000, 50000],
        'status': ['啟用', '啟用', '啟用', '啟用'],
    })


@pytest.fixture
def sample_stock_df():
    """提供包含股票資料的範例 DataFrame"""
    return pd.DataFrame({
        'name': ['Alice', 'Alice', 'Bob'],
        'code': ['2330', '0050', '2330'],
        'stock_name': ['台積電', '元大50', '台積電'],
        'stock_market': ['TW', 'TW', 'TW'],
        'shares': [1000, 500, 2000],
        'currency': ['臺幣', '臺幣', '臺幣'],
    })
