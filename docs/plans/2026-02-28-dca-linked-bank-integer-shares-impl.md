# DCA 連接銀行扣款 & 整數股數 Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 定期定額執行時股數改為整數（`int(amount/price)`），新增/編輯計畫表單加入連接銀行選擇，執行時自動扣款並在執行記錄中顯示扣款銀行。

**Architecture:** db_operations.py 改整數股數並在 `load_recurring_executions` 加入 `linked_bank_id`；stock_management.py 加銀行 selectbox 至新增/編輯表單，執行記錄顯示欄位更新。不需新 migration（`linked_bank_id` 欄位已存在）。

**Tech Stack:** SQLite (db_operations.py), Streamlit (pages/stock_management.py), pytest

---

### Task 1: 整數股數（TDD）

**Files:**
- Modify: `db_operations.py` — `execute_recurring_plan`（約第 8356 行）
- Test: `tests/test_recurring.py`

**Step 1: 在 `tests/test_recurring.py` 新增失敗測試**

在現有 class 之後加入：

```python
class TestIntegerShares:
    def test_shares_rounded_to_integer(self, patch_populated_db, tmp_path, monkeypatch):
        """3000元 / 560元 = 5股（整數），不是 5.357"""
        import db_operations
        config_path = str(tmp_path / "test_config.json")
        monkeypatch.setattr(db_operations, "CONFIG_FILE", config_path)

        from db_operations import save_recurring_plan, execute_recurring_plan, get_db_connection

        plan_id = save_recurring_plan({
            'name': 'Alice', 'code': '2330', 'stock_name': '台積電',
            'frequency': '每月', 'purchase_day': 15,
            'amount_per_purchase': 3000, 'currency': '臺幣',
            'start_date': '2026-01-01',
        })

        with patch.object(db_operations, 'is_market_trading_day', return_value=True):
            result = execute_recurring_plan(plan_id, execution_date='2026-02-15', stock_price=560)

        assert result['success'] is True
        conn = get_db_connection()
        cursor = conn.execute(
            "SELECT shares FROM stock_recurring_executions WHERE plan_id = ? ORDER BY id DESC LIMIT 1",
            (plan_id,))
        row = cursor.fetchone()
        conn.close()
        assert row is not None
        assert row[0] == 5  # int(3000/560) = 5

    def test_amount_less_than_price_skips(self, patch_populated_db, tmp_path, monkeypatch):
        """金額 < 股價時 shares=0，應跳過（不建立交易）"""
        import db_operations
        config_path = str(tmp_path / "test_config.json")
        monkeypatch.setattr(db_operations, "CONFIG_FILE", config_path)

        from db_operations import save_recurring_plan, execute_recurring_plan, get_db_connection

        plan_id = save_recurring_plan({
            'name': 'Alice', 'code': '2330', 'stock_name': '台積電',
            'frequency': '每月', 'purchase_day': 15,
            'amount_per_purchase': 500, 'currency': '臺幣',
            'start_date': '2026-01-01',
        })

        with patch.object(db_operations, 'is_market_trading_day', return_value=True):
            result = execute_recurring_plan(plan_id, execution_date='2026-02-15', stock_price=600)

        assert result['success'] is False
        assert '金額不足' in result.get('message', '')
```

**Step 2: 執行測試確認失敗**

```bash
cd /home/openclaw/myap/assessment_app
pytest tests/test_recurring.py::TestIntegerShares -v
```

Expected: 兩個 FAIL

**Step 3: 修改 `execute_recurring_plan`（約第 8354-8360 行）**

找到：
```python
    # 計算股數和手續費
    amount = plan['amount_per_purchase']
    shares = round(amount / stock_price, 4)
    fee = amount * plan.get('fee_rate', 0) * plan.get('fee_discount', 1.0)
```

改為：
```python
    # 計算股數和手續費（整數股，未滿一股不買）
    amount = plan['amount_per_purchase']
    shares = int(amount / stock_price)
    if shares == 0:
        with DatabaseConnection() as (conn, cursor):
            cursor.execute("""
                INSERT INTO stock_recurring_executions
                (plan_id, execution_date, status, error_message)
                VALUES (?, ?, '跳過', '金額不足一股')
            """, (plan_id, execution_date))
        return {'success': False, 'transaction_id': None, 'message': f'金額不足一股（{amount} < {stock_price}）'}
    fee = amount * plan.get('fee_rate', 0) * plan.get('fee_discount', 1.0)
```

**Step 4: 執行測試確認通過**

```bash
pytest tests/test_recurring.py::TestIntegerShares -v
```

Expected: 兩個 PASS

**Step 5: 執行全部測試確認無 regression**

```bash
pytest tests/ -v
```

Expected: 全部 PASS

**Step 6: Commit**

```bash
git add db_operations.py tests/test_recurring.py
git commit -m "feat: integer shares in DCA execution, skip if amount < price"
```

---

### Task 2: 新增計畫表單 — 連接銀行選擇器

**Files:**
- Modify: `pages/stock_management.py` — `show_recurring_investment_tab`（約第 3035 行）

**Step 1: 在 `show_recurring_investment_tab` 頂部載入資料處（約第 3035 行），加入銀行載入**

找到：
```python
    # 載入資料
    all_plans = cached_load_recurring_plans(include_inactive=True)
```

改為：
```python
    # 載入資料
    all_plans = cached_load_recurring_plans(include_inactive=True)
    all_assets = cached_load_asset_metadata(include_closed=False)
    bank_id_to_name = {}
    if not all_assets.empty:
        for _, a in all_assets.iterrows():
            bank_id_to_name[int(a['id'])] = f"{a['institution']} {a['type']}（{a['name']}）"
```

**Step 2: 在新增計畫表單的 Row 5 備註之前（約第 3382 行），加入連接銀行選擇**

找到：
```python
                # Row 5: 備註
                rp_notes = st.text_input(t('common.remark_optional'), key='rp_notes')
```

改為：
```python
                # Row 5: 連接銀行 | 備註
                r5c1, r5c2 = st.columns(2)
                with r5c1:
                    person_banks = all_assets[all_assets['name'] == rp_name] if not all_assets.empty else pd.DataFrame()
                    bank_options = ['不連接'] + [
                        f"{row['institution']} {row['type']}"
                        for _, row in person_banks.iterrows()
                    ]
                    bank_ids = [None] + person_banks['id'].tolist()
                    rp_bank_label = st.selectbox('連接銀行', bank_options, key='rp_bank')
                    rp_bank_id = bank_ids[bank_options.index(rp_bank_label)]
                with r5c2:
                    rp_notes = st.text_input(t('common.remark_optional'), key='rp_notes')
```

**Step 3: 在 `plan_data` 中加入 `linked_bank_id`（約第 3391 行）**

找到：
```python
                    plan_data = {
                        'name': rp_name,
                        ...
                        'notes': rp_notes,
                    }
```

在 `'notes': rp_notes,` 之後加入：
```python
                        'linked_bank_id': rp_bank_id,
```

**Step 4: 手動驗證（確認無 import error）**

```bash
python -c "import pages.stock_management; print('ok')"
```

Expected: `ok`

**Step 5: Commit**

```bash
git add pages/stock_management.py
git commit -m "feat: add linked bank selector to new DCA plan form"
```

---

### Task 3: 編輯計畫表單 — 連接銀行選擇器

**Files:**
- Modify: `pages/stock_management.py` — 編輯表單（約第 3222 行）

**Step 1: 在編輯表單的開始結束日期欄位之後（約第 3242 行 `ep_notes` 之前），加入連接銀行**

找到：
```python
                            ep_notes = st.text_input(
                                t('common.remark_optional'),
                                value=plan.get('notes') or '',
                                key=f'ep_notes_{plan_id}')
```

改為：
```python
                            ep_r5c1, ep_r5c2 = st.columns(2)
                            with ep_r5c1:
                                ep_person_banks = all_assets[all_assets['name'] == plan['name']] if not all_assets.empty else pd.DataFrame()
                                ep_bank_options = ['不連接'] + [
                                    f"{row['institution']} {row['type']}"
                                    for _, row in ep_person_banks.iterrows()
                                ]
                                ep_bank_ids = [None] + ep_person_banks['id'].tolist()
                                # 找到目前連接的銀行 index
                                current_bank_id = plan.get('linked_bank_id')
                                ep_bank_default_idx = (ep_bank_ids.index(current_bank_id)
                                                       if current_bank_id in ep_bank_ids else 0)
                                ep_bank_label = st.selectbox(
                                    '連接銀行', ep_bank_options,
                                    index=ep_bank_default_idx,
                                    key=f'ep_bank_{plan_id}')
                                ep_bank_id = ep_bank_ids[ep_bank_options.index(ep_bank_label)]
                            with ep_r5c2:
                                ep_notes = st.text_input(
                                    t('common.remark_optional'),
                                    value=plan.get('notes') or '',
                                    key=f'ep_notes_{plan_id}')
```

**Step 2: 在 `update_data` 中加入 `linked_bank_id`（約第 3254 行）**

找到：
```python
                            if ep_submitted:
                                update_data = {
                                    'institution': ep_institution or '',
                                    ...
                                    'notes': ep_notes,
                                }
```

在 `'notes': ep_notes,` 之後加入：
```python
                                    'linked_bank_id': ep_bank_id,
```

**Step 3: 確認 `update_recurring_plan` 的 `allowed_fields` 含 `linked_bank_id`**

```bash
grep "allowed_fields" /home/openclaw/myap/assessment_app/db_operations.py | head -5
```

若不含，在 `allowed_fields` 列表中加入 `'linked_bank_id'`。

**Step 4: Commit**

```bash
git add db_operations.py pages/stock_management.py
git commit -m "feat: add linked bank selector to DCA plan edit form"
```

---

### Task 4: 計畫詳情 — 顯示連接銀行

**Files:**
- Modify: `pages/stock_management.py` — 計畫詳情（約第 3098 行）

**Step 1: 找到計畫詳情的 c1 欄位（約第 3097-3101 行）**

找到：
```python
                    with c1:
                        st.write(f"**{t('stock.form.broker')}:** {plan['institution'] or '-'}")
                        st.write(f"**{t('stock.recurring.form.frequency')}:** {plan['frequency']}")
                        days_display = plan.get('purchase_days') or str(plan.get('purchase_day', '-'))
                        st.write(f"**{t('stock.recurring.form.purchase_day')}:** {days_display} 日")
```

改為：
```python
                    with c1:
                        st.write(f"**{t('stock.form.broker')}:** {plan['institution'] or '-'}")
                        st.write(f"**{t('stock.recurring.form.frequency')}:** {plan['frequency']}")
                        days_display = plan.get('purchase_days') or str(plan.get('purchase_day', '-'))
                        st.write(f"**{t('stock.recurring.form.purchase_day')}:** {days_display} 日")
                        bank_id = plan.get('linked_bank_id')
                        bank_display = bank_id_to_name.get(int(bank_id), f'ID:{bank_id}') if bank_id else '未連接'
                        st.write(f"**連接銀行:** {bank_display}")
```

**Step 2: Commit**

```bash
git add pages/stock_management.py
git commit -m "feat: show linked bank in DCA plan details"
```

---

### Task 5: 執行記錄 — 顯示扣款銀行

**Files:**
- Modify: `db_operations.py` — `load_recurring_executions`（約第 8484 行）
- Modify: `pages/stock_management.py` — 執行記錄顯示（約第 3444 行）

**Step 1: 更新 `load_recurring_executions` SQL，加入 `linked_bank_id`**

找到：
```python
        query = """
            SELECT e.*, p.code, p.stock_name, p.name as plan_name
            FROM stock_recurring_executions e
            JOIN stock_recurring_plans p ON e.plan_id = p.id
            WHERE 1=1
        """
```

改為：
```python
        query = """
            SELECT e.*, p.code, p.stock_name, p.name as plan_name, p.linked_bank_id
            FROM stock_recurring_executions e
            JOIN stock_recurring_plans p ON e.plan_id = p.id
            WHERE 1=1
        """
```

**Step 2: 更新執行記錄顯示（約第 3444 行）**

找到：
```python
            display_df = executions[['execution_date', 'code', 'stock_name', 'status',
                                      'shares', 'price', 'amount', 'fee', 'error_message']].copy()
            display_df.columns = ['日期', '代號', '股票', '狀態', '股數', '價格',
                                  '金額', '手續費', '備註']
            st.dataframe(display_df, width='stretch', hide_index=True)
```

改為：
```python
            display_df = executions[['execution_date', 'code', 'stock_name', 'status',
                                      'shares', 'price', 'amount', 'fee', 'error_message', 'linked_bank_id']].copy()
            display_df['扣款銀行'] = display_df['linked_bank_id'].apply(
                lambda bid: bank_id_to_name.get(int(bid), f'ID:{bid}') if pd.notna(bid) and bid else '未連接'
            )
            display_df = display_df.drop(columns=['linked_bank_id'])
            display_df.columns = ['日期', '代號', '股票', '狀態', '股數', '價格',
                                  '金額', '手續費', '備註', '扣款銀行']
            st.dataframe(display_df, width='stretch', hide_index=True)
```

**Step 3: 執行全部測試確認通過**

```bash
pytest tests/ -v
```

Expected: 全部 PASS

**Step 4: Commit**

```bash
git add db_operations.py pages/stock_management.py
git commit -m "feat: show bank deduction in DCA execution records"
```

---

## 注意事項

- `bank_id_to_name` 在 `show_recurring_investment_tab` 頂部建立，所有地方共用
- `int(linked_bank_id)` 轉換必要，因 DataFrame 可能將 INTEGER 讀為 float
- `allowed_fields` 在 `update_recurring_plan` 需包含 `linked_bank_id`（Task 3 Step 3 確認）
- 整數股數：`int(amount/price)` 若為 0 則記錄「跳過」並回傳失敗，不建立股票交易
