# DCA 連接銀行扣款 & 整數股數 Design

**Date:** 2026-02-28

## 目標

1. 定期定額計畫支援明確選擇連接銀行，執行買入時自動從該銀行扣款
2. 買入股數改為整數（`int(amount / price)`），未滿1股的金額不買

## 現況

- `stock_recurring_plans.linked_bank_id` 欄位已存在（常為 NULL）
- `save_stock_transaction` 已實作連結銀行扣款邏輯（買入插負數 `asset_transactions`）
- `execute_recurring_plan` 已傳 `specified_bank_id` → 只要欄位有值即可生效
- 新增/編輯計畫 UI 無銀行選擇器 → `linked_bank_id` 永遠 NULL

## 不在範圍內

- 無連接銀行時的 fallback 自動偵測（設計決策：只有明確選擇才扣款）
- 新增 DB migration（欄位已存在）

## 變更清單

### `db_operations.py`

| 位置 | 變更 |
|---|---|
| `execute_recurring_plan` — 計算股數 | `round(amount / stock_price, 4)` → `int(amount / stock_price)` |

### `pages/stock_management.py`

| 位置 | 變更 |
|---|---|
| 新增計畫表單 | 加「連接銀行」selectbox（載入該 user 的 asset_metadata；第一個選項為「不連接」） |
| 編輯計畫表單 | 同上，預設顯示現有 `linked_bank_id` 對應銀行 |
| 計畫詳情顯示 | 若有 linked_bank_id，顯示銀行名稱 |
| 執行記錄列表 | 顯示執行時的扣款銀行（從 asset_transactions notes 反查，或直接從 plan 查） |

## 資料流

```
每日2點後首次登入 → execute_all_due_plans()
  ↓
execute_recurring_plan(plan_id)
  ↓
shares = int(amount / closing_price)   ← 整數股
  ↓
save_stock_transaction(is_regular_investment=True)
  → stock_transactions 買入記錄
  → 若 linked_bank_id: asset_transactions 插入負數（扣款）
```

## 測試重點

- `int(amount / price)` 計算正確（例：3000 / 560 = 5股，餘200不買）
- linked_bank_id 為 NULL 時不扣款、不報錯
- linked_bank_id 有值時 asset_transactions 正確插入負數
- 既有測試全部通過
