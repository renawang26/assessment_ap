# -*- coding: utf-8 -*-
"""
測試 db_operations.py 模組
涵蓋: DatabaseConnection、SQL 安全驗證、CRUD 操作、匯率函數
"""
import os
import sys
import sqlite3
import json
import pytest
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


# ===================== DatabaseConnection =====================

class TestDatabaseConnection:
    def test_basic_usage(self, patch_db):
        from db_operations import DatabaseConnection
        with DatabaseConnection() as (conn, cursor):
            cursor.execute("SELECT 1")
            result = cursor.fetchone()
        assert result[0] == 1

    def test_auto_commit(self, patch_db):
        from db_operations import DatabaseConnection
        with DatabaseConnection() as (conn, cursor):
            cursor.execute("INSERT INTO system_users (name, status) VALUES ('TestUser', '啟用')")

        # 驗證已提交
        with DatabaseConnection(auto_commit=False) as (conn, cursor):
            cursor.execute("SELECT name FROM system_users WHERE name='TestUser'")
            row = cursor.fetchone()
        assert row is not None
        assert row[0] == 'TestUser'

    def test_no_auto_commit(self, patch_db):
        from db_operations import DatabaseConnection
        with DatabaseConnection(auto_commit=False) as (conn, cursor):
            cursor.execute("INSERT INTO system_users (name, status) VALUES ('NoCommit', '啟用')")
            # 不手動 commit

        # 沒有 auto_commit，但 __exit__ 不 commit => 資料不應存在
        # 注意: DatabaseConnection auto_commit=False 時不 commit 但也不 rollback (除非有 exception)
        # 實際上 SQLite 在 close 時會自動 rollback 未 commit 的交易
        with DatabaseConnection(auto_commit=False) as (conn, cursor):
            cursor.execute("SELECT name FROM system_users WHERE name='NoCommit'")
            row = cursor.fetchone()
        assert row is None

    def test_rollback_on_exception(self, patch_db):
        from db_operations import DatabaseConnection
        try:
            with DatabaseConnection() as (conn, cursor):
                cursor.execute("INSERT INTO system_users (name, status) VALUES ('RollbackUser', '啟用')")
                raise ValueError("test error")
        except ValueError:
            pass

        with DatabaseConnection(auto_commit=False) as (conn, cursor):
            cursor.execute("SELECT name FROM system_users WHERE name='RollbackUser'")
            row = cursor.fetchone()
        assert row is None

    def test_connection_closed_after_exit(self, patch_db):
        from db_operations import DatabaseConnection
        dc = DatabaseConnection()
        conn, cursor = dc.__enter__()
        dc.__exit__(None, None, None)
        # 連接應該已關閉
        with pytest.raises(Exception):
            cursor.execute("SELECT 1")


# ===================== SQL 安全性驗證 =====================

class TestSQLSecurity:
    def test_validate_table_name_valid(self):
        from db_operations import validate_table_name
        assert validate_table_name('asset_metadata') == 'asset_metadata'
        assert validate_table_name('stock_transactions') == 'stock_transactions'

    def test_validate_table_name_invalid(self):
        from db_operations import validate_table_name
        with pytest.raises(ValueError, match="Invalid table name"):
            validate_table_name('hacked_table')

    def test_validate_column_name_valid(self):
        from db_operations import validate_column_name
        result = validate_column_name('loan_type', 'personal_loans')
        assert result == 'loan_type'

    def test_validate_column_name_invalid(self):
        from db_operations import validate_column_name
        with pytest.raises(ValueError, match="Invalid column name"):
            validate_column_name('hacked_column', 'personal_loans')

    def test_validate_column_no_table_passes(self):
        from db_operations import validate_column_name
        # 沒有指定表格時不做額外檢查
        assert validate_column_name('anything') == 'anything'

    def test_build_update_clause(self):
        from db_operations import build_update_clause
        data = {'loan_type': '借出', 'amount': 1000, 'notes': 'test'}
        allowed = ['loan_type', 'amount', 'notes']
        fields, params = build_update_clause(data, allowed, 'personal_loans')
        assert len(fields) == 3
        assert 'loan_type = ?' in fields
        assert params == ['借出', 1000, 'test']

    def test_build_update_clause_partial(self):
        from db_operations import build_update_clause
        data = {'amount': 500}
        allowed = ['loan_type', 'amount', 'notes']
        fields, params = build_update_clause(data, allowed, 'personal_loans')
        assert len(fields) == 1
        assert fields[0] == 'amount = ?'
        assert params == [500]


# ===================== 設定檔操作 =====================

class TestLoadSaveConfig:
    def test_load_config_defaults(self, tmp_path, monkeypatch):
        import db_operations
        # 指向不存在的設定檔
        monkeypatch.setattr(db_operations, "CONFIG_FILE", str(tmp_path / "nonexistent.json"))
        config = db_operations.load_config()
        assert '美金' in config['exchange_rate']
        assert config['exchange_rate']['臺幣'] == 1

    def test_save_and_load_config(self, tmp_path, monkeypatch):
        import db_operations
        config_path = str(tmp_path / "test_config.json")
        monkeypatch.setattr(db_operations, "CONFIG_FILE", config_path)

        config = db_operations.load_config()
        config['exchange_rate']['美金'] = 32.0
        db_operations.save_config(config)

        loaded = db_operations.load_config()
        assert loaded['exchange_rate']['美金'] == 32.0


# ===================== 匯率函數 =====================

class TestGetRateForDate:
    def setup_method(self):
        """每個測試前清除匯率快取"""
        import db_operations
        db_operations.clear_rate_cache()

    def test_twd_always_returns_1(self, sample_config):
        from db_operations import get_rate_for_date
        assert get_rate_for_date(sample_config, '2025-06-01', '臺幣') == 1.0

    def test_exact_date_match(self, sample_config):
        from db_operations import get_rate_for_date
        rate = get_rate_for_date(sample_config, '2025-06-01', '美金')
        assert rate == 31.2

    def test_nearest_earlier_date(self, sample_config):
        from db_operations import get_rate_for_date
        # 2025-07-15 沒有精確紀錄, 應回傳 2025-06-01 的 31.2
        rate = get_rate_for_date(sample_config, '2025-07-15', '美金')
        assert rate == 31.2

    def test_fallback_to_default_rate(self, sample_config):
        from db_operations import get_rate_for_date
        # 2024-01-01 早於所有歷史紀錄，用預設值 31.0
        rate = get_rate_for_date(sample_config, '2024-01-01', '美金')
        assert rate == 31.0

    def test_currency_not_in_history_uses_default(self, sample_config):
        from db_operations import get_rate_for_date
        # 日幣在歷史紀錄中沒有，用預設 0.21
        rate = get_rate_for_date(sample_config, '2025-06-01', '日幣')
        assert rate == 0.21

    def test_unknown_currency_returns_1(self, sample_config):
        from db_operations import get_rate_for_date
        rate = get_rate_for_date(sample_config, '2025-06-01', '瑞士法郎')
        assert rate == 1  # 不在 exchange_rate 中，預設為 1

    def test_caching_works(self, sample_config):
        import db_operations
        db_operations.clear_rate_cache()
        db_operations.get_rate_for_date(sample_config, '2025-06-01', '美金')
        assert '2025-06-01:美金' in db_operations._rate_cache

    def test_datetime_input(self, sample_config):
        from datetime import datetime
        from db_operations import get_rate_for_date
        dt = datetime(2025, 6, 1)
        rate = get_rate_for_date(sample_config, dt, '美金')
        assert rate == 31.2


class TestConvertToTwd:
    def test_basic_conversion(self, sample_config):
        from db_operations import convert_to_twd, clear_rate_cache
        clear_rate_cache()
        twd_amount, rate = convert_to_twd(100, '美金', sample_config, '2025-06-01')
        assert rate == 31.2
        assert twd_amount == pytest.approx(3120.0)

    def test_none_amount(self, sample_config):
        from db_operations import convert_to_twd
        twd_amount, rate = convert_to_twd(None, '美金', sample_config)
        assert twd_amount == 0.0
        assert rate == 1.0

    def test_twd_conversion(self, sample_config):
        from db_operations import convert_to_twd, clear_rate_cache
        clear_rate_cache()
        twd_amount, rate = convert_to_twd(50000, '臺幣', sample_config, '2025-01-01')
        assert rate == 1.0
        assert twd_amount == 50000.0


# ===================== CRUD 操作 =====================

class TestAssetMetadataCRUD:
    def test_save_and_load(self, patch_db):
        from db_operations import save_asset_metadata, load_asset_metadata
        data = {
            'name': 'Alice',
            'institution': '永豐',
            'type': '活儲',
            'currency': '臺幣',
            'notes': '測試帳戶',
        }
        asset_id = save_asset_metadata(data)
        assert asset_id > 0

        df = load_asset_metadata()
        assert len(df) == 1
        assert df.iloc[0]['name'] == 'Alice'
        assert df.iloc[0]['institution'] == '永豐'

    def test_load_includes_closed(self, patch_db):
        from db_operations import save_asset_metadata, close_asset_metadata, load_asset_metadata
        data = {
            'name': 'Alice',
            'institution': '永豐',
            'type': '活儲',
            'currency': '臺幣',
        }
        asset_id = save_asset_metadata(data)
        close_asset_metadata(asset_id)

        # 不含已結清
        df = load_asset_metadata(include_closed=False)
        assert len(df) == 0

        # 含已結清
        df = load_asset_metadata(include_closed=True)
        assert len(df) == 1

    def test_update_metadata(self, patch_db):
        from db_operations import save_asset_metadata, update_asset_metadata, load_asset_metadata
        data = {
            'name': 'Alice',
            'institution': '永豐',
            'type': '活儲',
            'currency': '臺幣',
        }
        asset_id = save_asset_metadata(data)

        update_data = {
            'name': 'Alice',
            'institution': '元大',
            'type': '活儲',
            'currency': '臺幣',
        }
        update_asset_metadata(asset_id, update_data)

        df = load_asset_metadata()
        assert df.iloc[0]['institution'] == '元大'

    def test_delete_metadata(self, patch_db):
        from db_operations import save_asset_metadata, delete_asset_metadata, load_asset_metadata
        data = {
            'name': 'Alice',
            'institution': '永豐',
            'type': '活儲',
            'currency': '臺幣',
        }
        asset_id = save_asset_metadata(data)
        delete_asset_metadata(asset_id)

        df = load_asset_metadata(include_closed=True)
        assert len(df) == 0


class TestSystemUsers:
    def test_add_and_get_users(self, patch_db):
        from db_operations import add_system_user, get_system_user_names
        add_system_user('Alice')
        add_system_user('Bob')
        names = get_system_user_names()
        assert 'Alice' in names
        assert 'Bob' in names

    def test_duplicate_user(self, patch_db):
        from db_operations import add_system_user
        success1, msg1, uid1 = add_system_user('Alice')
        assert success1 is True
        assert uid1 is not None

        success2, msg2, uid2 = add_system_user('Alice')
        assert success2 is False
        assert uid2 is None


class TestChangeHistory:
    def test_log_and_load(self, patch_db):
        from db_operations import log_change_history, load_change_history
        log_change_history(
            'INSERT', 'asset_metadata', 1,
            None, {'name': 'Alice', 'institution': '永豐'},
            'Alice', '永豐', '活儲'
        )
        df = load_change_history()
        assert len(df) == 1
        assert df.iloc[0]['operation'] == 'INSERT'

    def test_update_records_changed_fields(self, patch_db):
        from db_operations import log_change_history, load_change_history
        log_change_history(
            'UPDATE', 'asset_metadata', 1,
            {'name': 'Alice', 'institution': '永豐'},
            {'name': 'Alice', 'institution': '元大'},
            'Alice', '元大', '活儲'
        )
        df = load_change_history()
        assert df.iloc[0]['changed_fields'] == 'institution'


from db_operations import calculate_next_execution_date


class TestCalculateNextExecutionDateMultiDay:
    """Tests for multi-day purchase_days in monthly frequency"""

    def test_single_day_string_backward_compat(self):
        """舊式 '1' 字串與 int 1 行為相同"""
        result = calculate_next_execution_date('每月', '1', None, '2026-01-15')
        assert result == '2026-02-01'

    def test_multiday_first_execution_picks_first_upcoming_day(self):
        """start_date=Jan 10, days=[1,15] → 首次執行 Jan 15"""
        result = calculate_next_execution_date('每月', '1,15', None, '2026-01-10')
        assert result == '2026-01-15'

    def test_multiday_first_execution_start_after_all_days(self):
        """start_date=Jan 20, days=[1,15] → 首次執行 Feb 1"""
        result = calculate_next_execution_date('每月', '1,15', None, '2026-01-20')
        assert result == '2026-02-01'

    def test_multiday_after_first_day_next_is_second(self):
        """last_date=Jan 1, days=[1,15] → 下次 Jan 15"""
        result = calculate_next_execution_date('每月', '1,15', '2026-01-01', '2026-01-01')
        assert result == '2026-01-15'

    def test_multiday_after_last_day_next_is_first_next_month(self):
        """last_date=Jan 15, days=[1,15] → 下次 Feb 1"""
        result = calculate_next_execution_date('每月', '1,15', '2026-01-15', '2026-01-01')
        assert result == '2026-02-01'

    def test_multiday_three_days(self):
        """last_date=Jan 10, days=[5,10,25] → 下次 Jan 25"""
        result = calculate_next_execution_date('每月', '5,10,25', '2026-01-10', '2026-01-01')
        assert result == '2026-01-25'

    def test_monthly_int_still_works(self):
        """purchase_day 傳 int 仍可運作（向後相容）"""
        result = calculate_next_execution_date('每月', 5, '2026-01-05', '2026-01-01')
        assert result == '2026-02-05'
