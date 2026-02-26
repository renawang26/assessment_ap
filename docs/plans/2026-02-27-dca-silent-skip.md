# DCA Silent Skip on Non-Trading Days Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Stop logging '跳過' records when DCA execution falls on a non-trading day; silently wait for next trading day instead.

**Architecture:** Modify `execute_recurring_plan()` to return a silent skip signal instead of inserting a '跳過' record. Modify `execute_all_due_plans()` to handle the signal by not counting it. Use actual execution date (today) for the transaction, not the original scheduled date.

**Tech Stack:** SQLite, Python, existing db_operations patterns

---

### Task 1: Silent skip in execute_recurring_plan()

**Files:**
- Modify: `db_operations.py:8266-8274`
- Create: `tests/test_recurring.py`

**Step 1: Write the failing test**

```python
# tests/test_recurring.py
# -*- coding: utf-8 -*-
"""Tests for recurring plan execution optimization."""
import os, sys, sqlite3, pytest
from unittest.mock import patch
from datetime import datetime

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


class TestSilentSkip:
    def test_non_trading_day_returns_silent_skip(self, patch_populated_db, tmp_path, monkeypatch):
        """Non-trading day should return skipped_silently=True, no DB record"""
        import db_operations
        config_path = str(tmp_path / "test_config.json")
        monkeypatch.setattr(db_operations, "CONFIG_FILE", config_path)

        # Create a recurring plan
        from db_operations import create_recurring_plan, execute_recurring_plan, get_db_connection
        plan_data = {
            'name': 'Alice', 'code': '2330', 'stock_name': '台積電',
            'frequency': '每月', 'purchase_day': 15,
            'amount_per_purchase': 5000, 'currency': '臺幣',
            'start_date': '2026-01-01',
        }
        success, msg, plan_id = create_recurring_plan(plan_data)
        assert success

        # Mock is_market_trading_day to return False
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

    def test_trading_day_still_executes(self, patch_populated_db, tmp_path, monkeypatch):
        """Trading day should execute normally (not silently skip)"""
        import db_operations
        config_path = str(tmp_path / "test_config.json")
        monkeypatch.setattr(db_operations, "CONFIG_FILE", config_path)

        from db_operations import create_recurring_plan, execute_recurring_plan
        plan_data = {
            'name': 'Alice', 'code': '2330', 'stock_name': '台積電',
            'frequency': '每月', 'purchase_day': 15,
            'amount_per_purchase': 5000, 'currency': '臺幣',
            'start_date': '2026-01-01',
        }
        success, msg, plan_id = create_recurring_plan(plan_data)
        assert success

        # Mock trading day + provide stock price
        with patch.object(db_operations, 'is_market_trading_day', return_value=True):
            result = execute_recurring_plan(plan_id, execution_date='2026-02-27', stock_price=600)

        assert result['success'] is True
        assert 'skipped_silently' not in result
```

**Step 2: Run test to verify it fails**

Run: `pytest tests/test_recurring.py::TestSilentSkip::test_non_trading_day_returns_silent_skip -v`
Expected: FAIL (currently inserts a '跳過' record, no 'skipped_silently' key)

**Step 3: Modify execute_recurring_plan()**

In `db_operations.py`, replace lines 8266-8274:

```python
    # 檢查市場是否交易日
    if not is_market_trading_day(market, execution_date):
        # 記錄為跳過，不更新 next_execution_date
        with DatabaseConnection() as (conn, cursor):
            cursor.execute("""
                INSERT INTO stock_recurring_executions
                (plan_id, execution_date, status, error_message)
                VALUES (?, ?, '跳過', ?)
            """, (plan_id, execution_date, f'市場休市 ({market})'))
        return {'success': False, 'transaction_id': None, 'message': f'市場休市 ({market})，已跳過'}
```

With:

```python
    # 檢查市場是否交易日 — 靜默跳過，不記錄，等待開市日執行
    if not is_market_trading_day(market, execution_date):
        return {'success': False, 'transaction_id': None,
                'skipped_silently': True,
                'message': f'市場休市 ({market})，等待開市日執行'}
```

**Step 4: Run test to verify it passes**

Run: `pytest tests/test_recurring.py::TestSilentSkip -v`
Expected: PASS

**Step 5: Commit**

```bash
git add db_operations.py tests/test_recurring.py
git commit -m "feat: silent skip DCA on non-trading days instead of logging skip records"
```

---

### Task 2: Handle silent skip in execute_all_due_plans()

**Files:**
- Modify: `db_operations.py:8379-8415`
- Modify: `tests/test_recurring.py`

**Step 1: Write the failing test**

```python
class TestExecuteAllDuePlans:
    def test_silent_skip_not_counted(self, patch_populated_db, tmp_path, monkeypatch):
        """Silent skips should not appear in executed/skipped/failed counts"""
        import db_operations
        config_path = str(tmp_path / "test_config.json")
        monkeypatch.setattr(db_operations, "CONFIG_FILE", config_path)

        from db_operations import create_recurring_plan, execute_all_due_plans, update_recurring_plan
        plan_data = {
            'name': 'Alice', 'code': '2330', 'stock_name': '台積電',
            'frequency': '每月', 'purchase_day': 27,
            'amount_per_purchase': 5000, 'currency': '臺幣',
            'start_date': '2026-01-01',
        }
        success, msg, plan_id = create_recurring_plan(plan_data)
        assert success
        # Set next_execution_date to today so it's "due"
        update_recurring_plan(plan_id, {'next_execution_date': '2026-02-27'})

        # Mock non-trading day
        with patch.object(db_operations, 'is_market_trading_day', return_value=False):
            result = execute_all_due_plans('2026-02-27')

        assert result['executed'] == 0
        assert result['skipped'] == 0  # NOT counted as skipped
        assert result['failed'] == 0
```

**Step 2: Run test to verify it fails**

Run: `pytest tests/test_recurring.py::TestExecuteAllDuePlans -v`
Expected: FAIL (skipped count will be 1 with old logic)

**Step 3: Modify execute_all_due_plans()**

In `db_operations.py`, replace lines 8391-8399:

```python
    for plan in plans:
        result = execute_recurring_plan(plan['id'], target_date)
        if result['success']:
            executed += 1
        elif '跳過' in result.get('message', '') or '休市' in result.get('message', ''):
            skipped += 1
        else:
            failed += 1
        messages.append(f"{plan['code']}: {result['message']}")
```

With:

```python
    for plan in plans:
        result = execute_recurring_plan(plan['id'], target_date)
        if result.get('skipped_silently'):
            continue  # 靜默跳過，不計入任何統計
        if result['success']:
            executed += 1
        else:
            failed += 1
        messages.append(f"{plan['code']}: {result['message']}")
```

**Step 4: Run full test suite**

Run: `pytest tests/ -v`
Expected: All PASS

**Step 5: Commit**

```bash
git add db_operations.py tests/test_recurring.py
git commit -m "feat: handle silent skip in execute_all_due_plans"
```
