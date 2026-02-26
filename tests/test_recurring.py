# -*- coding: utf-8 -*-
"""Tests for recurring plan execution optimization."""
import os
import sys
import pytest
from unittest.mock import patch

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


class TestSilentSkip:
    def test_non_trading_day_returns_silent_skip(self, patch_populated_db, tmp_path, monkeypatch):
        """Non-trading day should return skipped_silently=True, no DB record"""
        import db_operations
        config_path = str(tmp_path / "test_config.json")
        monkeypatch.setattr(db_operations, "CONFIG_FILE", config_path)

        from db_operations import save_recurring_plan, execute_recurring_plan, get_db_connection

        plan_id = save_recurring_plan({
            'name': 'Alice', 'code': '2330', 'stock_name': '台積電',
            'frequency': '每月', 'purchase_day': 15,
            'amount_per_purchase': 5000, 'currency': '臺幣',
            'start_date': '2026-01-01',
        })

        with patch.object(db_operations, 'is_market_trading_day', return_value=False):
            result = execute_recurring_plan(plan_id, execution_date='2026-02-28')

        assert result['success'] is False
        assert result.get('skipped_silently') is True

        # Verify NO execution record was created
        conn = get_db_connection()
        cursor = conn.execute(
            "SELECT COUNT(*) FROM stock_recurring_executions WHERE plan_id = ?", (plan_id,))
        count = cursor.fetchone()[0]
        conn.close()
        assert count == 0

    def test_trading_day_does_not_silent_skip(self, patch_populated_db, tmp_path, monkeypatch):
        """Trading day should NOT return skipped_silently — it should attempt execution"""
        import db_operations
        config_path = str(tmp_path / "test_config.json")
        monkeypatch.setattr(db_operations, "CONFIG_FILE", config_path)

        from db_operations import save_recurring_plan, execute_recurring_plan

        plan_id = save_recurring_plan({
            'name': 'Alice', 'code': '2330', 'stock_name': '台積電',
            'frequency': '每月', 'purchase_day': 15,
            'amount_per_purchase': 5000, 'currency': '臺幣',
            'start_date': '2026-01-01',
        })

        with patch.object(db_operations, 'is_market_trading_day', return_value=True):
            result = execute_recurring_plan(plan_id, execution_date='2026-02-27', stock_price=600)

        # Key assertion: on a trading day, it should NOT silently skip
        assert result.get('skipped_silently') is not True


class TestExecuteAllDuePlans:
    def test_silent_skip_not_counted(self, patch_populated_db, tmp_path, monkeypatch):
        """Silent skips should not appear in executed/skipped/failed counts"""
        import db_operations
        config_path = str(tmp_path / "test_config.json")
        monkeypatch.setattr(db_operations, "CONFIG_FILE", config_path)

        from db_operations import save_recurring_plan, execute_all_due_plans, update_recurring_plan

        plan_id = save_recurring_plan({
            'name': 'Alice', 'code': '2330', 'stock_name': '台積電',
            'frequency': '每月', 'purchase_day': 27,
            'amount_per_purchase': 5000, 'currency': '臺幣',
            'start_date': '2026-01-01',
        })
        update_recurring_plan(plan_id, {'next_execution_date': '2026-02-27'})

        with patch.object(db_operations, 'is_market_trading_day', return_value=False):
            result = execute_all_due_plans('2026-02-27')

        assert result['executed'] == 0
        assert result['skipped'] == 0  # NOT counted as skipped
        assert result['failed'] == 0
