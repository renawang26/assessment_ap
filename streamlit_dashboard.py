# -*- coding: utf-8 -*-
"""
Streamlit Dashboard for Asset Assessment - 完整功能版 v2
資產評估互動式儀表板 - 優化版（資產基本資料 + 盤點記錄分離）
"""

import streamlit as st
import pandas as pd
import os
import json
from datetime import datetime, timedelta
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import io
import yfinance as yf

# 導入 AI 投資建議模組
from ai_advisor import generate_investment_advice

# 從 db_operations 模組導入所有資料庫操作函數
from db_operations import (
    # 資料庫初始化
    init_database, get_db_connection,
    # 設定檔
    load_config, save_config, get_rate_for_date,
    # 資產基本資料
    load_asset_metadata, save_asset_metadata, update_asset_metadata,
    close_asset_metadata, reopen_asset_metadata, delete_asset_metadata,
    # 資產初始記錄與交易記錄（新版）
    load_asset_initial_holdings, get_asset_initial_holding, save_asset_initial_holding,
    load_asset_transactions, save_asset_transaction, delete_asset_transaction,
    calculate_asset_at_date, calculate_all_assets_at_date, get_asset_latest_transaction,
    # 股票基本資料
    load_stock_metadata, save_stock_metadata_item, update_stock_auto_update,
    update_stock_metadata_fields, close_stock_metadata, reopen_stock_metadata, delete_stock_metadata_item,
    # 股票交易記錄
    load_stock_transactions, save_stock_transaction, delete_stock_transaction, update_stock_transaction,
    # 股票初始持倉（新增）
    load_stock_initial_holdings, get_initial_holding, save_initial_holding,
    delete_initial_holding, update_holding_broker, update_holding_linked_bank,
    # 人員設定
    get_person_default_bank, set_person_default_bank,
    # 股票收盤價（新增）
    load_daily_prices, get_closing_price, get_latest_closing_price,
    save_closing_price, save_batch_closing_prices,
    # 持倉計算引擎（新增）
    calculate_holdings_at_date, calculate_all_holdings_at_date, calculate_portfolio_value,
    # 交易決策分析（新增）
    analyze_transaction_impact, calculate_sell_profit, get_profit_summary_by_stock,
    # 負債基本資料
    load_liability_metadata, save_liability_metadata, update_liability_metadata,
    close_liability_metadata, reopen_liability_metadata, delete_liability_metadata,
    update_liability_linked_bank, get_liability_linked_bank, save_liability_payment,
    get_liability_last_payment, get_all_liability_payments_summary,
    # 負債盤點記錄
    load_liabilities, get_latest_liability_snapshot_date, get_liability_snapshot_by_date,
    save_liability_record, save_batch_liability_records, update_liability_record,
    delete_liability_record, delete_liability_snapshot_by_date, copy_liability_snapshot, get_total_liabilities_by_date,
    # 民間借貸
    load_personal_loans, get_personal_loan, save_personal_loan, update_personal_loan,
    close_personal_loan, reopen_personal_loan, delete_personal_loan,
    load_loan_payments, load_all_loan_payments, save_loan_payment, delete_loan_payment, get_loan_summary, get_loan_summary_at_date,
    # 匯率功能
    fetch_exchange_rates_from_api, CURRENCY_CODES,
    convert_to_twd, clear_rate_cache,
    fetch_and_save_today_rates, should_update_rates_today,
    get_missing_rate_dates, fill_missing_rate_dates,
    # 變更歷史記錄
    load_change_history, get_change_history_stats,
    # 常數
    DB_FILE, CONFIG_FILE
)

# 頁面設定
st.set_page_config(
    page_title="資產評估管理系統",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="expanded"
)

# ==================== Yahoo Finance 股價查詢 ====================

def fetch_yahoo_stock_price(symbol, market, target_date):
    """從 Yahoo Finance 取得股票收盤價

    Args:
        symbol: 股票代號
        market: 股市（TW/US/HK/CN/JP 或 台股/美股）
        target_date: 目標日期

    Returns:
        收盤價或 None（如果無法取得）
    """
    try:
        # 根據股市加上對應後綴
        market_upper = market.upper() if market else 'TW'
        if market_upper in ['TW', 'TPE', '台股']:
            yahoo_symbol = f"{symbol}.TW"
        elif market_upper in ['HK', '港股']:
            yahoo_symbol = f"{symbol}.HK"
        elif market_upper in ['CN', '陸股', 'SS', 'SZ']:
            yahoo_symbol = f"{symbol}.SS"  # 上海
        elif market_upper in ['JP', '日股', 'TSE']:
            yahoo_symbol = f"{symbol}.T"
        else:
            # 美股不需要後綴
            yahoo_symbol = symbol

        ticker = yf.Ticker(yahoo_symbol)

        # 取得目標日期前後幾天的資料（處理假日情況）
        start_date = target_date - timedelta(days=7)
        end_date = target_date + timedelta(days=1)

        hist = ticker.history(start=start_date, end=end_date)

        if hist.empty:
            return None

        # 找到目標日期或之前最近的交易日
        target_str = target_date.strftime('%Y-%m-%d')
        hist.index = hist.index.tz_localize(None)  # 移除時區資訊

        # 篩選目標日期及之前的資料
        hist_before = hist[hist.index.strftime('%Y-%m-%d') <= target_str]

        if hist_before.empty:
            return None

        # 取得最接近目標日期的收盤價
        close_price = hist_before['Close'].iloc[-1]
        return round(close_price, 2)

    except Exception as e:
        st.warning(f"無法取得 {symbol} 的價格: {str(e)}")
        return None

# ==================== 初始化 ====================
init_database()

# ==================== 主頁面 ====================
def main():
    st.title("📊 資產評估管理系統")

    config = load_config()

    # 自動更新今日匯率（每日一次）
    if should_update_rates_today(config):
        result = fetch_and_save_today_rates(config)
        if result['success']:
            st.toast(f"✅ 已自動更新今日匯率", icon="💱")
            config = load_config()  # 重新載入更新後的設定

    # 側邊欄 - 導航
    st.sidebar.header("🔧 功能選單")

    page = st.sidebar.radio(
        "選擇功能",
        ["📈 資產總覽", "🗂️ 資產維護", "💹 股票管理", "💳 負債管理", "🤝 民間借貸", "⚙️ 系統設定"],
        index=0
    )

    st.sidebar.divider()
    if st.sidebar.button("🔄 刷新資料"):
        st.rerun()

    # 根據選擇顯示不同頁面
    if page == "📈 資產總覽":
        show_overview(config)
    elif page == "🗂️ 資產維護":
        show_asset_maintenance(config)
    elif page == "💹 股票管理":
        show_stock_management(config)
    elif page == "💳 負債管理":
        show_liability_management(config)
    elif page == "🤝 民間借貸":
        show_personal_loans(config)
    elif page == "⚙️ 系統設定":
        show_settings(config)

# ==================== 資產總覽 ====================
def show_overview(config):
    st.header("📈 資產總覽")

    # 建立分頁
    tab1, tab2, tab3, tab4, tab5 = st.tabs([
        "📊 資產概覽", "📈 資產分析", "💰 淨資產分析", "🔄 差異分析", "📥 匯出資料"
    ])

    with tab1:
        show_asset_overview_tab(config)

    with tab2:
        show_asset_analysis(config)

    with tab3:
        show_net_worth_analysis(config)

    with tab4:
        show_diff_analysis(config)

    with tab5:
        show_export(config)

def show_asset_overview_tab(config):
    """資產概覽分頁（使用計算引擎）"""
    # 日期與幣種選擇
    col_date, col_display_currency = st.columns([2, 1])

    with col_date:
        selected_date_input = st.date_input("選擇資產日期", value=datetime.now().date(), key='overview_date')
        selected_date = selected_date_input.strftime('%Y-%m-%d')

    with col_display_currency:
        # 顯示幣種選擇
        display_currencies = ['臺幣'] + [c for c in config.get('匯率', {}).keys() if c != '臺幣']
        display_currency = st.selectbox(
            "顯示幣種",
            display_currencies,
            key='overview_display_currency',
            help="選擇顯示金額的幣種，所有金額將換算為該幣種"
        )

    # 取得顯示幣種的匯率（用於從臺幣換算）
    display_rate = get_rate_for_date(config, selected_date, display_currency) if display_currency != '臺幣' else 1.0
    currency_symbol = 'NT$' if display_currency == '臺幣' else display_currency

    # 定義換算函數（臺幣 → 顯示幣種）
    def to_display_currency(twd_amount):
        """將臺幣金額換算為顯示幣種"""
        if display_currency == '臺幣':
            return twd_amount
        return twd_amount / display_rate if display_rate > 0 else twd_amount

    # 使用計算引擎計算資產
    calculated_assets = calculate_all_assets_at_date(selected_date, config)
    if not calculated_assets.empty:
        latest_df = calculated_assets.copy()
        asset_total = latest_df['臺幣金額'].sum()
    else:
        latest_df = pd.DataFrame()
        asset_total = 0

    # 計算股票（使用持倉計算引擎）
    calculated_stocks = calculate_all_holdings_at_date(selected_date)
    stock_cost_total = 0  # 股票總成本
    if not calculated_stocks.empty:
        # 獲取每支股票的市值
        stock_rows = []
        for _, row in calculated_stocks.iterrows():
            code = row['代號']
            shares = row['股數']
            cost = row.get('總成本', 0)
            price = get_closing_price(code, selected_date)
            if price and shares > 0:
                currency = row.get('幣種', '臺幣')
                rate = get_rate_for_date(config, selected_date, currency)
                market_value = shares * price
                twd_value = market_value * rate
                twd_cost = cost * rate
                stock_cost_total += twd_cost
                stock_rows.append({
                    '姓名': row['姓名'],
                    '機構': row.get('機構', ''),
                    '代號': code,
                    '股票名稱': row.get('股票名稱', ''),
                    '幣種': currency,
                    '股數': shares,
                    '總成本': cost,
                    '臺幣成本': twd_cost,
                    '市價': price,
                    '市值': market_value,
                    '臺幣市值': twd_value
                })
        latest_stocks = pd.DataFrame(stock_rows) if stock_rows else pd.DataFrame()
        stock_total = latest_stocks['臺幣市值'].sum() if not latest_stocks.empty else 0
    else:
        latest_stocks = pd.DataFrame()
        stock_total = 0

    # 計算上月底股票成本（用於比較增減購狀況）
    selected_date_obj = datetime.strptime(selected_date, '%Y-%m-%d').date()
    # 上月最後一天
    first_day_of_month = selected_date_obj.replace(day=1)
    prev_month_last_day = first_day_of_month - timedelta(days=1)
    prev_month_date = prev_month_last_day.strftime('%Y-%m-%d')

    prev_calculated_stocks = calculate_all_holdings_at_date(prev_month_date)
    prev_stock_cost_total = 0
    if not prev_calculated_stocks.empty:
        for _, row in prev_calculated_stocks.iterrows():
            cost = row.get('總成本', 0)
            currency = row.get('幣種', '臺幣')
            rate = get_rate_for_date(config, selected_date, currency)  # 統一用當前匯率
            prev_stock_cost_total += cost * rate

    stock_cost_change = stock_cost_total - prev_stock_cost_total  # 成本變化（正=增購，負=減持）

    # 篩選條件
    st.divider()

    # 載入民間借貸資料
    loans_df = load_personal_loans()
    active_loans_all = pd.DataFrame()
    if not loans_df.empty:
        active_loans_all = loans_df[(loans_df['借貸類型'] == '借出') & (loans_df['狀態'] == '進行中')]

    # 建立統一的資料來源用於級聯過濾
    # 收集所有姓名
    all_names = set()
    if not latest_df.empty and '姓名' in latest_df.columns:
        all_names.update(latest_df['姓名'].dropna().unique())
    if not latest_stocks.empty and '姓名' in latest_stocks.columns:
        all_names.update(latest_stocks['姓名'].dropna().unique())
    if not active_loans_all.empty and '己方姓名' in active_loans_all.columns:
        all_names.update(active_loans_all['己方姓名'].dropna().unique())

    col1, col2, col3, col4 = st.columns(4)

    # 第一層：姓名篩選
    with col1:
        name_options = ['全部'] + sorted([n for n in all_names if n])
        filter_name = st.selectbox("姓名", name_options, key='overview_filter_name')

    # 根據姓名篩選後，收集可用的機構
    filtered_assets_for_inst = latest_df.copy() if not latest_df.empty else pd.DataFrame()
    filtered_stocks_for_inst = latest_stocks.copy() if not latest_stocks.empty else pd.DataFrame()
    filtered_loans_for_inst = active_loans_all.copy() if not active_loans_all.empty else pd.DataFrame()

    if filter_name != '全部':
        if not filtered_assets_for_inst.empty and '姓名' in filtered_assets_for_inst.columns:
            filtered_assets_for_inst = filtered_assets_for_inst[filtered_assets_for_inst['姓名'] == filter_name]
        if not filtered_stocks_for_inst.empty and '姓名' in filtered_stocks_for_inst.columns:
            filtered_stocks_for_inst = filtered_stocks_for_inst[filtered_stocks_for_inst['姓名'] == filter_name]
        if not filtered_loans_for_inst.empty and '己方姓名' in filtered_loans_for_inst.columns:
            filtered_loans_for_inst = filtered_loans_for_inst[filtered_loans_for_inst['己方姓名'] == filter_name]

    all_institutions = set()
    if not filtered_assets_for_inst.empty and '機構' in filtered_assets_for_inst.columns:
        all_institutions.update(filtered_assets_for_inst['機構'].dropna().unique())
    if not filtered_stocks_for_inst.empty and '機構' in filtered_stocks_for_inst.columns:
        all_institutions.update(filtered_stocks_for_inst['機構'].dropna().unique())

    # 第二層：機構篩選
    with col2:
        inst_options = ['全部'] + sorted([i for i in all_institutions if i])
        filter_institution = st.selectbox("機構", inst_options, key='overview_filter_inst')

    # 根據機構篩選後，收集可用的類型
    filtered_assets_for_type = filtered_assets_for_inst.copy()
    filtered_stocks_for_type = filtered_stocks_for_inst.copy()
    filtered_loans_for_type = filtered_loans_for_inst.copy()

    if filter_institution != '全部':
        if not filtered_assets_for_type.empty and '機構' in filtered_assets_for_type.columns:
            filtered_assets_for_type = filtered_assets_for_type[filtered_assets_for_type['機構'] == filter_institution]
        if not filtered_stocks_for_type.empty and '機構' in filtered_stocks_for_type.columns:
            filtered_stocks_for_type = filtered_stocks_for_type[filtered_stocks_for_type['機構'] == filter_institution]

    all_types = set()
    if not filtered_assets_for_type.empty and '類型' in filtered_assets_for_type.columns:
        all_types.update(filtered_assets_for_type['類型'].dropna().unique())
    if not filtered_stocks_for_type.empty:
        all_types.add('股票')
    if not filtered_loans_for_type.empty:
        all_types.add('民間借貸')

    # 第三層：類型篩選
    with col3:
        type_options = ['全部'] + sorted([t for t in all_types if t])
        filter_type = st.selectbox("類型", type_options, key='overview_filter_type')

    # 根據類型篩選後，收集可用的幣種
    filtered_assets_for_curr = filtered_assets_for_type.copy()
    filtered_stocks_for_curr = filtered_stocks_for_type.copy()
    filtered_loans_for_curr = filtered_loans_for_type.copy()

    if filter_type != '全部':
        if filter_type == '股票':
            filtered_assets_for_curr = pd.DataFrame()
            filtered_loans_for_curr = pd.DataFrame()
        elif filter_type == '民間借貸':
            filtered_assets_for_curr = pd.DataFrame()
            filtered_stocks_for_curr = pd.DataFrame()
        else:
            if not filtered_assets_for_curr.empty and '類型' in filtered_assets_for_curr.columns:
                filtered_assets_for_curr = filtered_assets_for_curr[filtered_assets_for_curr['類型'] == filter_type]
            filtered_stocks_for_curr = pd.DataFrame()
            filtered_loans_for_curr = pd.DataFrame()

    all_currencies = set()
    if not filtered_assets_for_curr.empty and '幣種' in filtered_assets_for_curr.columns:
        all_currencies.update(filtered_assets_for_curr['幣種'].dropna().unique())
    if not filtered_stocks_for_curr.empty and '幣種' in filtered_stocks_for_curr.columns:
        all_currencies.update(filtered_stocks_for_curr['幣種'].dropna().unique())
    if not filtered_loans_for_curr.empty and '幣種' in filtered_loans_for_curr.columns:
        all_currencies.update(filtered_loans_for_curr['幣種'].dropna().unique())

    # 第四層：幣種篩選
    with col4:
        currency_options = ['全部'] + sorted([c for c in all_currencies if c])
        filter_currency = st.selectbox("幣種", currency_options, key='overview_filter_currency')

    # 應用篩選條件到資產
    filtered_df = latest_df.copy()
    if not filtered_df.empty:
        if filter_name != '全部' and '姓名' in filtered_df.columns:
            filtered_df = filtered_df[filtered_df['姓名'] == filter_name]
        if filter_institution != '全部' and '機構' in filtered_df.columns:
            filtered_df = filtered_df[filtered_df['機構'] == filter_institution]
        if filter_type != '全部' and '類型' in filtered_df.columns:
            # 如果選擇股票或民間借貸，資產部分應該為空
            if filter_type in ['股票', '民間借貸']:
                filtered_df = pd.DataFrame()
            else:
                filtered_df = filtered_df[filtered_df['類型'] == filter_type]
        if filter_currency != '全部' and '幣種' in filtered_df.columns:
            filtered_df = filtered_df[filtered_df['幣種'] == filter_currency]

    # 應用篩選條件到股票
    filtered_stocks = latest_stocks.copy()
    if not filtered_stocks.empty:
        if filter_name != '全部' and '姓名' in filtered_stocks.columns:
            filtered_stocks = filtered_stocks[filtered_stocks['姓名'] == filter_name]
        if filter_institution != '全部' and '機構' in filtered_stocks.columns:
            filtered_stocks = filtered_stocks[filtered_stocks['機構'] == filter_institution]
        if filter_type != '全部':
            # 如果選擇非股票類型，股票部分應該為空
            if filter_type != '股票':
                filtered_stocks = pd.DataFrame()
        if filter_currency != '全部' and '幣種' in filtered_stocks.columns:
            filtered_stocks = filtered_stocks[filtered_stocks['幣種'] == filter_currency]

    # 篩選是否顯示民間借貸
    show_loans = (filter_type == '全部' or filter_type == '民間借貸')

    # 重新計算篩選後的總額
    asset_total = filtered_df['臺幣金額'].sum() if not filtered_df.empty else 0
    stock_total = filtered_stocks['臺幣市值'].sum() if not filtered_stocks.empty and '臺幣市值' in filtered_stocks.columns else 0

    # 取得民間借貸摘要（根據姓名篩選）
    loan_summary = get_loan_summary(filter_name if filter_name != '全部' else None, config)
    loans_out = loan_summary.get('借出進行中', 0)  # 借出 = 應收款項（資產）
    loans_in = loan_summary.get('借入進行中', 0)   # 借入 = 應付款項（負債）

    grand_total = asset_total + stock_total + loans_out

    # 計算負債總額 (包含民間借入)
    bank_liability = get_total_liabilities_by_date(selected_date)
    liability_total = bank_liability + loans_in
    # 計算淨資產
    net_worth = grand_total - liability_total

    # 換算為顯示幣種
    display_grand_total = to_display_currency(grand_total)
    display_liability_total = to_display_currency(liability_total)
    display_net_worth = to_display_currency(net_worth)
    display_asset_total = to_display_currency(asset_total)
    display_stock_total = to_display_currency(stock_total)
    display_stock_cost = to_display_currency(stock_cost_total)
    display_stock_cost_change = to_display_currency(stock_cost_change)
    display_prev_stock_cost = to_display_currency(prev_stock_cost_total)
    display_loans_out = to_display_currency(loans_out)
    display_bank_liability = to_display_currency(bank_liability)
    display_loans_in = to_display_currency(loans_in)

    # 顯示日期資訊
    st.subheader(f"📅 資產日期: {selected_date}")
    if display_currency != '臺幣':
        st.caption(f"💡 基於初始記錄 + 交易記錄計算 | 顯示幣種: {display_currency} (匯率: {display_rate:.4f})")
    else:
        st.caption("💡 基於初始記錄 + 交易記錄計算")

    # 顯示淨資產摘要
    col1, col2, col3 = st.columns(3)
    col1.metric("總資產", f"{currency_symbol} {display_grand_total:,.0f}")
    col2.metric("總負債", f"{currency_symbol} {display_liability_total:,.0f}", delta=None)
    col3.metric("淨資產", f"{currency_symbol} {display_net_worth:,.0f}",
                delta=f"{(net_worth/grand_total*100):.1f}% 資產淨值率" if grand_total > 0 else None)

    st.divider()

    # 詳細資產分類
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("非股票資產", f"{currency_symbol} {display_asset_total:,.0f}")
    col2.metric("股票市值", f"{currency_symbol} {display_stock_total:,.0f}")
    col3.metric("借出應收", f"{currency_symbol} {display_loans_out:,.0f}")
    col4.metric("資產項目數", f"{len(filtered_df) + len(filtered_stocks)} 項")

    # 股票成本變化（增減購狀況）
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("股票持有成本", f"{currency_symbol} {display_stock_cost:,.0f}")
    # 計算損益
    stock_profit = stock_total - stock_cost_total
    stock_profit_rate = (stock_profit / stock_cost_total * 100) if stock_cost_total > 0 else 0
    display_stock_profit = to_display_currency(stock_profit)
    col2.metric("股票損益", f"{currency_symbol} {display_stock_profit:,.0f}",
                delta=f"{stock_profit_rate:+.1f}%" if stock_cost_total > 0 else None)
    # 成本變化（與上月底比較）
    cost_change_label = "增購" if stock_cost_change >= 0 else "減持"
    col3.metric(f"本月{cost_change_label}成本", f"{currency_symbol} {abs(display_stock_cost_change):,.0f}",
                delta_color="normal" if stock_cost_change >= 0 else "inverse")
    col4.metric("上月底成本", f"{currency_symbol} {display_prev_stock_cost:,.0f}",
                help=f"比較基準日: {prev_month_date}")

    # 負債明細
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("銀行負債", f"{currency_symbol} {display_bank_liability:,.0f}")
    col2.metric("借入應付", f"{currency_symbol} {display_loans_in:,.0f}")
    col3.metric("負債項目數", f"{len(get_liability_snapshot_by_date(selected_date))} 項")
    col4.metric("民間借貸筆數", f"{loan_summary.get('借出筆數', 0) + loan_summary.get('借入筆數', 0)} 筆")

    st.divider()

    # 合併資料用於圖表（使用篩選後的資料）
    chart_data = filtered_df.copy()
    if not filtered_stocks.empty and '臺幣市值' in filtered_stocks.columns:
        stock_rows = []
        for _, row in filtered_stocks.iterrows():
            stock_rows.append({
                '姓名': row.get('姓名', ''),
                '機構': row.get('機構', ''),
                '類型': '股票',
                '幣種': row.get('幣種', '臺幣'),
                '臺幣金額': row.get('臺幣市值', 0)
            })
        if stock_rows:
            chart_data = pd.concat([chart_data, pd.DataFrame(stock_rows)], ignore_index=True)

    # 加入民間借貸（借出應收）到圖表資料
    if loans_out > 0 and show_loans:
        # 取得借出明細以分配到各姓名
        loans_df_chart = load_personal_loans()
        if not loans_df_chart.empty:
            # 篩選進行中的借出
            active_loans_out = loans_df_chart[(loans_df_chart['借貸類型'] == '借出') & (loans_df_chart['狀態'] == '進行中')]
            if filter_name != '全部':
                active_loans_out = active_loans_out[active_loans_out['己方姓名'] == filter_name]

            for _, loan in active_loans_out.iterrows():
                loan_currency = loan.get('幣種', '臺幣')
                loan_amount = loan.get('金額', 0)
                # 換算臺幣
                if loan_currency != '臺幣':
                    rate = get_rate_for_date(config, selected_date, loan_currency)
                    twd_amount = loan_amount * rate
                else:
                    twd_amount = loan_amount

                chart_data = pd.concat([chart_data, pd.DataFrame([{
                    '姓名': loan.get('己方姓名', ''),
                    '機構': loan.get('對方姓名', ''),
                    '類型': '民間借貸',
                    '幣種': loan_currency,
                    '臺幣金額': twd_amount
                }])], ignore_index=True)

    if chart_data.empty:
        st.info("沒有符合篩選條件的資料")
        return

    # 新增顯示幣種金額欄位
    chart_data['顯示金額'] = chart_data['臺幣金額'].apply(to_display_currency)
    amount_col = '顯示金額'
    amount_label = f'{currency_symbol} 金額'

    col_left, col_right = st.columns(2)

    with col_left:
        st.subheader("依類型分布")
        type_data = chart_data.groupby('類型')[amount_col].sum().reset_index()
        type_data.columns = ['類型', amount_label]
        fig_type = px.pie(type_data, values=amount_label, names='類型',
                          hole=0.4, color_discrete_sequence=px.colors.qualitative.Set2)
        fig_type.update_traces(textposition='inside', textinfo='percent+label')
        st.plotly_chart(fig_type, use_container_width=True, key='overview_pie_type')

    with col_right:
        st.subheader("依姓名分布")
        name_data = chart_data.groupby('姓名')[amount_col].sum().reset_index()
        name_data.columns = ['姓名', amount_label]
        fig_name = px.pie(name_data, values=amount_label, names='姓名',
                          hole=0.4, color_discrete_sequence=px.colors.qualitative.Pastel)
        fig_name.update_traces(textposition='inside', textinfo='percent+label')
        st.plotly_chart(fig_name, use_container_width=True, key='overview_pie_name')

    st.subheader("依機構分布")
    org_data = chart_data.groupby('機構')[amount_col].sum().sort_values(ascending=True).reset_index()
    org_data.columns = ['機構', amount_label]
    fig_org = px.bar(org_data, x=amount_label, y='機構', orientation='h',
                    color=amount_label, color_continuous_scale='Blues')
    fig_org.update_layout(height=max(300, len(org_data) * 30))
    st.plotly_chart(fig_org, use_container_width=True, key='overview_bar_org')

    # 資產明細（包含股票）- 使用篩選後的資料
    st.subheader("📋 資產明細")

    # 合併資產和股票資料
    detail_rows = []

    # 加入一般資產（使用篩選後的資料）
    if not filtered_df.empty:
        for _, row in filtered_df.iterrows():
            asset_type = row.get('類型', '')
            row_data = {
                '姓名': row.get('姓名', ''),
                '機構': row.get('機構', ''),
                '類型': asset_type,
                '名稱/代號': '',
                '幣種': row.get('幣種', ''),
                '原幣金額': row.get('原幣金額', 0),
                '匯率': row.get('匯率', 1),
                '臺幣金額': row.get('臺幣金額', 0),
                '投資本金': row.get('投資本金', 0) if asset_type == '基金' else None,
                '總損益': row.get('總損益', 0) if asset_type == '基金' else None,
                '報酬率': row.get('報酬率', 0) if asset_type == '基金' else None
            }
            detail_rows.append(row_data)

    # 加入股票（使用篩選後的資料）
    if not filtered_stocks.empty:
        for _, row in filtered_stocks.iterrows():
            stock_currency = row.get('幣種', '臺幣')
            stock_rate = get_rate_for_date(config, selected_date, stock_currency)
            # 股票的損益計算
            stock_cost = row.get('總成本', 0)
            stock_value = row.get('市值', 0)
            stock_profit = stock_value - stock_cost
            stock_return = (stock_profit / stock_cost * 100) if stock_cost > 0 else 0
            detail_rows.append({
                '姓名': row.get('姓名', ''),
                '機構': row.get('機構', ''),
                '類型': '股票',
                '名稱/代號': f"{row.get('股票名稱', '')} ({row.get('代號', '')})",
                '幣種': stock_currency,
                '原幣金額': stock_value,
                '匯率': stock_rate,
                '臺幣金額': row.get('臺幣市值', 0),
                '投資本金': stock_cost,
                '總損益': stock_profit,
                '報酬率': stock_return
            })

    # 加入民間借貸（借出應收）
    if loans_out > 0 and show_loans:
        loans_detail = load_personal_loans()
        if not loans_detail.empty:
            active_loans_detail = loans_detail[(loans_detail['借貸類型'] == '借出') & (loans_detail['狀態'] == '進行中')]
            if filter_name != '全部':
                active_loans_detail = active_loans_detail[active_loans_detail['己方姓名'] == filter_name]

            for _, loan in active_loans_detail.iterrows():
                loan_currency = loan.get('幣種', '臺幣')
                loan_amount = loan.get('金額', 0)
                loan_rate = get_rate_for_date(config, selected_date, loan_currency)
                twd_amount = loan_amount * loan_rate

                detail_rows.append({
                    '姓名': loan.get('己方姓名', ''),
                    '機構': loan.get('對方姓名', ''),
                    '類型': '民間借貸',
                    '名稱/代號': loan.get('備註', ''),
                    '幣種': loan_currency,
                    '原幣金額': loan_amount,
                    '匯率': loan_rate,
                    '臺幣金額': twd_amount,
                    '投資本金': None,
                    '總損益': None,
                    '報酬率': None
                })

    if detail_rows:
        display_df = pd.DataFrame(detail_rows)
        # 新增顯示幣種金額欄位
        display_df[f'{currency_symbol}金額'] = display_df['臺幣金額'].apply(to_display_currency)

        # 格式化數字欄位
        display_df['原幣金額_fmt'] = display_df['原幣金額'].apply(lambda x: f"{x:,.0f}" if pd.notna(x) else "")
        display_df['匯率_fmt'] = display_df['匯率'].apply(lambda x: f"{x:.4f}" if pd.notna(x) else "")
        display_df['臺幣金額_fmt'] = display_df['臺幣金額'].apply(lambda x: f"{x:,.0f}" if pd.notna(x) else "")
        display_df[f'{currency_symbol}金額_fmt'] = display_df[f'{currency_symbol}金額'].apply(lambda x: f"{x:,.0f}" if pd.notna(x) else "")

        # 格式化投資本金、損益、報酬率（僅基金和股票有值）
        display_df['投資本金_fmt'] = display_df['投資本金'].apply(lambda x: f"{x:,.0f}" if pd.notna(x) and x != 0 else "-")
        display_df['總損益_fmt'] = display_df['總損益'].apply(lambda x: f"{x:+,.0f}" if pd.notna(x) else "-")
        display_df['報酬率_fmt'] = display_df['報酬率'].apply(lambda x: f"{x:+.1f}%" if pd.notna(x) else "-")

        # 檢查是否有基金或股票（需要顯示投資本金欄位）
        has_investment_assets = display_df['類型'].isin(['基金', '股票']).any()

        # 重新命名欄位用於顯示
        if has_investment_assets:
            display_df_show = display_df[['姓名', '機構', '類型', '名稱/代號', '幣種', '投資本金_fmt', '原幣金額_fmt', '總損益_fmt', '報酬率_fmt', '臺幣金額_fmt']].copy()
            display_df_show.columns = ['姓名', '機構', '類型', '名稱/代號', '幣種', '投資本金', '現值', '損益', '報酬率', '臺幣金額']
        else:
            display_df_show = display_df[['姓名', '機構', '類型', '名稱/代號', '幣種', '原幣金額_fmt', '匯率_fmt', '臺幣金額_fmt']].copy()
            display_df_show.columns = ['姓名', '機構', '類型', '名稱/代號', '幣種', '原幣金額', '匯率', '臺幣金額']

        # 如果選擇其他幣種顯示，加入該幣種欄位
        if display_currency != '臺幣':
            display_df_show[f'{currency_symbol}金額'] = display_df[f'{currency_symbol}金額_fmt']

        st.dataframe(display_df_show, hide_index=True, use_container_width=True)

        # 檢查匯率是否正確的提示
        foreign_assets = display_df[display_df['幣種'] != '臺幣']
        if not foreign_assets.empty:
            wrong_rates = foreign_assets[foreign_assets['匯率'] < 1]
            if not wrong_rates.empty:
                st.warning("⚠️ **匯率可能有誤**: 發現匯率小於 1 的外幣資產。正確的匯率應該是「1 外幣 = X 臺幣」，例如人民幣匯率約 4.5。請至「系統設定 > 匯率管理」檢查。")
    else:
        st.info("沒有資料")

# ==================== 資產維護 ====================
def show_asset_maintenance(config):
    st.header("🗂️ 資產維護")

    tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs([
        "📊 資產總覽",
        "📝 交易記錄",
        "💰 初始記錄",
        "📋 資產設定",
        "📦 已結清資產",
        "💳 借貸扣款"
    ])

    # ========== Tab 1: 資產總覽（基於計算引擎）==========
    with tab1:
        st.subheader("📊 資產總覽")
        st.write("顯示所有資產的最新餘額")

        # 直接從 asset_metadata 讀取所有資產（用於建立篩選選項）
        all_asset_meta = load_asset_metadata(include_closed=False)

        if all_asset_meta.empty:
            st.info("尚無資產項目。請先在「資產設定」新增資產。")
        else:
            # 篩選條件 - 級聯過濾
            col1, col2, col3, col4 = st.columns(4)

            # 第一層：姓名
            with col1:
                calc_name = st.selectbox("姓名", ['全部', '藍景堂', '藍柏凱'], key='asset_calc_name')

            # 根據姓名篩選可用的機構
            calc_meta_for_inst = all_asset_meta.copy()
            if calc_name != '全部':
                calc_meta_for_inst = calc_meta_for_inst[calc_meta_for_inst['姓名'] == calc_name]

            with col2:
                institution_options = ['全部'] + sorted(calc_meta_for_inst['機構'].unique().tolist()) if not calc_meta_for_inst.empty else ['全部']
                calc_institution = st.selectbox("機構", institution_options, key='asset_calc_institution')

            # 根據機構篩選可用的類型
            if calc_institution != '全部':
                calc_meta_for_inst = calc_meta_for_inst[calc_meta_for_inst['機構'] == calc_institution]

            with col3:
                type_options = ['全部'] + sorted(calc_meta_for_inst['類型'].unique().tolist()) if not calc_meta_for_inst.empty else ['全部']
                calc_type = st.selectbox("類型", type_options, key='asset_calc_type')

            # 根據類型篩選可用的幣種
            if calc_type != '全部':
                calc_meta_for_inst = calc_meta_for_inst[calc_meta_for_inst['類型'] == calc_type]

            with col4:
                currency_options = ['全部'] + sorted(calc_meta_for_inst['幣種'].unique().tolist()) if not calc_meta_for_inst.empty else ['全部']
                calc_currency = st.selectbox("幣種", currency_options, key='asset_calc_currency')

            # 套用最終篩選
            asset_meta = all_asset_meta.copy()
            if calc_name != '全部':
                asset_meta = asset_meta[asset_meta['姓名'] == calc_name]
            if calc_institution != '全部':
                asset_meta = asset_meta[asset_meta['機構'] == calc_institution]
            if calc_type != '全部':
                asset_meta = asset_meta[asset_meta['類型'] == calc_type]
            if calc_currency != '全部':
                asset_meta = asset_meta[asset_meta['幣種'] == calc_currency]

            if asset_meta.empty:
                st.info("沒有符合篩選條件的資產。")
            else:
                # 顯示資產清單
                display_data = []
                total_twd = 0
                today = datetime.now().strftime('%Y-%m-%d')

                for _, asset in asset_meta.iterrows():
                    asset_id = asset['id']
                    幣種 = asset['幣種']

                    # 取得最新異動資訊
                    latest_trans = get_asset_latest_transaction(asset_id)

                    # 取得匯率
                    匯率 = get_rate_for_date(config, today, 幣種)

                    # 決定顯示金額
                    change_diff = None  # 差值
                    if latest_trans and latest_trans['交易類型'] == '更新':
                        # 直接使用最新的「更新」金額
                        display_amount = latest_trans['金額']
                        latest_date = latest_trans['日期']
                        prev_amount = latest_trans['前一金額']
                        if prev_amount is not None:
                            change_content = f"{prev_amount:,.0f} → {display_amount:,.0f}"
                            change_diff = display_amount - prev_amount
                        else:
                            change_content = f"更新為 {display_amount:,.0f}"
                    elif latest_trans:
                        # 有其他類型交易，計算當前金額
                        current_calc = calculate_asset_at_date(asset_id, today, config)
                        display_amount = current_calc['原幣金額']
                        latest_date = latest_trans['日期']
                        change_content = f"{latest_trans['交易類型']} {latest_trans['金額']:,.0f}"
                        # 存入/提出/利息等有明確金額變動
                        if latest_trans['交易類型'] in ['存入', '利息']:
                            change_diff = latest_trans['金額']
                        elif latest_trans['交易類型'] == '提出':
                            change_diff = -latest_trans['金額']
                    else:
                        # 沒有交易記錄，檢查初始記錄
                        initial = get_asset_initial_holding(asset_id)
                        if initial:
                            display_amount = initial['原幣金額']
                            latest_date = initial['基準日期']
                            change_content = f"初始 {display_amount:,.0f}"
                        else:
                            display_amount = 0
                            latest_date = '-'
                            change_content = '-'

                    display_twd = display_amount * 匯率

                    display_data.append({
                        '姓名': asset['姓名'],
                        '機構': asset['機構'],
                        '類型': asset['類型'],
                        '幣種': 幣種,
                        '原幣金額': f"{display_amount:,.0f}",
                        '匯率': f"{匯率:.4f}",
                        '臺幣金額': f"{display_twd:,.0f}",
                        '最新異動': latest_date,
                        '異動內容': change_content,
                        '差值': change_diff  # 保留數值用於樣式
                    })
                    total_twd += display_twd

                # 建立 DataFrame 並套用樣式
                df = pd.DataFrame(display_data)

                # 格式化差值欄位顯示（+紅色，-綠色）
                def format_diff(val):
                    if val is None or (isinstance(val, float) and pd.isna(val)):
                        return '-'
                    return f"{val:+,.0f}"

                df['差值'] = df['差值'].apply(format_diff)

                # 套用顏色樣式
                def color_diff(val):
                    if isinstance(val, str) and val != '-':
                        if val.startswith('+'):
                            return 'color: red'
                        elif val.startswith('-'):
                            return 'color: green'
                    return ''

                styled_df = df.style.map(color_diff, subset=['差值'])

                st.dataframe(styled_df, hide_index=True, use_container_width=True)

                # 顯示總計
                st.metric("總資產（臺幣）", f"${total_twd:,.0f}")

    # ========== Tab 2: 交易記錄 ==========
    with tab2:
        st.subheader("📝 交易記錄")
        st.write("記錄資產的存入、提出、利息等變動")

        asset_meta = load_asset_metadata(include_closed=False)

        if asset_meta.empty:
            st.warning("請先新增資產項目")
        else:
            # 新增交易記錄
            st.write("**新增交易記錄**")

            # 篩選條件 - 級聯過濾
            filter_col1, filter_col2, filter_col3, filter_col4 = st.columns(4)

            # 第一層：姓名
            with filter_col1:
                trans_name_filter = st.selectbox("姓名", ['藍景堂', '藍柏凱'], key='trans_name_filter')

            # 根據姓名篩選可用的機構
            add_trans_meta = asset_meta[asset_meta['姓名'] == trans_name_filter]

            with filter_col2:
                trans_inst_options = ['全部'] + sorted(add_trans_meta['機構'].unique().tolist()) if not add_trans_meta.empty else ['全部']
                trans_inst_filter = st.selectbox("機構", trans_inst_options, key='trans_inst_filter')

            # 根據機構篩選可用的類型
            if trans_inst_filter != '全部':
                add_trans_meta = add_trans_meta[add_trans_meta['機構'] == trans_inst_filter]

            with filter_col3:
                trans_type_options = ['全部'] + sorted(add_trans_meta['類型'].unique().tolist()) if not add_trans_meta.empty else ['全部']
                trans_type_filter = st.selectbox("類型", trans_type_options, key='trans_type_filter')

            # 根據類型篩選可用的幣種
            if trans_type_filter != '全部':
                add_trans_meta = add_trans_meta[add_trans_meta['類型'] == trans_type_filter]

            with filter_col4:
                trans_curr_options = ['全部'] + sorted(add_trans_meta['幣種'].unique().tolist()) if not add_trans_meta.empty else ['全部']
                trans_curr_filter = st.selectbox("幣種", trans_curr_options, key='trans_curr_filter')

            # 套用最終篩選
            filtered_asset_meta = asset_meta[asset_meta['姓名'] == trans_name_filter]
            if trans_inst_filter != '全部':
                filtered_asset_meta = filtered_asset_meta[filtered_asset_meta['機構'] == trans_inst_filter]
            if trans_type_filter != '全部':
                filtered_asset_meta = filtered_asset_meta[filtered_asset_meta['類型'] == trans_type_filter]
            if trans_curr_filter != '全部':
                filtered_asset_meta = filtered_asset_meta[filtered_asset_meta['幣種'] == trans_curr_filter]

            if filtered_asset_meta.empty:
                st.info("沒有符合篩選條件的資產項目")
            else:
                # 建立資產選項（已篩選）
                asset_options = []
                for _, row in filtered_asset_meta.iterrows():
                    asset_options.append(f"{row['機構']} - {row['類型']} ({row['幣種']})")

                col1, col2, col3 = st.columns(3)

                with col1:
                    trans_asset = st.selectbox("資產", asset_options, key='trans_asset')
                    trans_date = st.date_input("日期", value=datetime.now(), key='trans_date')

                # 取得選中資產的當前金額
                selected_idx = asset_options.index(trans_asset)
                selected_asset = filtered_asset_meta.iloc[selected_idx]
                trans_date_str = trans_date.strftime('%Y-%m-%d')
                current_asset = calculate_asset_at_date(int(selected_asset['id']), trans_date_str, config)
                current_amount = current_asset['原幣金額']
                current_principal = current_asset.get('投資本金', 0)
                current_profit = current_asset.get('總損益', 0)
                current_return = current_asset.get('報酬率', 0)
                is_fund = selected_asset['類型'] == '基金'

                # 顯示當前資產資訊（移到前面，讓使用者先看到當前餘額）
                if is_fund:
                    profit_color = "green" if current_profit >= 0 else "red"
                    st.info(f"📊 現值：{current_amount:,.0f} {selected_asset['幣種']}　｜　投資本金：{current_principal:,.0f}　｜　損益：:{profit_color}[{current_profit:+,.0f}]（{current_return:+.1f}%）")
                else:
                    st.info(f"📊 當前餘額：{current_amount:,.0f} {selected_asset['幣種']}")

                with col2:
                    trans_type = st.selectbox("交易類型", ['更新餘額', '存入', '提出', '利息', '轉入', '轉出'], key='trans_type')

                    if trans_type == '更新餘額':
                        # 更新模式：將當前金額帶入新餘額欄位
                        default_val = float(current_amount) if current_amount else 0.0
                        default_principal = float(current_principal) if current_principal else 0.0
                        widget_key = f'update_bal_{selected_asset["id"]}'
                        principal_key = f'update_principal_{selected_asset["id"]}'

                        # 檢測資產是否改變，如果改變則刪除舊值讓 widget 使用新的 default
                        if 'update_bal_asset_id' not in st.session_state:
                            st.session_state['update_bal_asset_id'] = selected_asset['id']
                        elif st.session_state['update_bal_asset_id'] != selected_asset['id']:
                            # 資產改變，刪除舊的 widget key
                            old_key = f'update_bal_{st.session_state["update_bal_asset_id"]}'
                            old_principal_key = f'update_principal_{st.session_state["update_bal_asset_id"]}'
                            if old_key in st.session_state:
                                del st.session_state[old_key]
                            if old_principal_key in st.session_state:
                                del st.session_state[old_principal_key]
                            st.session_state['update_bal_asset_id'] = selected_asset['id']

                        # 如果這是新的 widget key，預設為當前餘額
                        if widget_key not in st.session_state:
                            st.session_state[widget_key] = default_val
                        if principal_key not in st.session_state:
                            st.session_state[principal_key] = default_principal

                        if is_fund:
                            # 基金：顯示現值和投資本金兩個輸入欄
                            new_amount = st.number_input("新現值", min_value=0.0, step=1000.0, key=widget_key)
                            new_principal = st.number_input("投資本金", min_value=0.0, step=1000.0, key=principal_key)
                        else:
                            col_input, col_btn = st.columns([3, 1])
                            with col_input:
                                new_amount = st.number_input("新餘額", min_value=0.0, step=1000.0, key=widget_key)
                            with col_btn:
                                st.write("")  # 空行對齊
                                if st.button("↻", key='reload_bal', help="重新載入當前餘額"):
                                    st.session_state[widget_key] = default_val
                                    st.rerun()
                            new_principal = None
                    else:
                        trans_amount = st.number_input("原幣金額", min_value=0.0, step=1000.0, key='trans_amount')
                        new_principal = None

                with col3:
                    trans_remark = st.text_input("備註", key='trans_remark')

                # 更新模式：顯示將儲存的餘額和變動金額
                if trans_type == '更新餘額':
                    preview_change = new_amount - current_amount
                    change_color = "green" if preview_change >= 0 else "red"
                    change_sign = "+" if preview_change >= 0 else ""
                    if is_fund and new_principal is not None:
                        # 基金：計算並顯示損益
                        new_profit = new_amount - new_principal
                        new_return = (new_profit / new_principal * 100) if new_principal > 0 else 0
                        profit_color = "green" if new_profit >= 0 else "red"
                        st.caption(f"📝 將儲存：現值 {new_amount:,.0f}，投資本金 {new_principal:,.0f}，損益 :{profit_color}[{new_profit:+,.0f}]（{new_return:+.1f}%）")
                    else:
                        st.caption(f"📝 將儲存餘額：{new_amount:,.0f} {selected_asset['幣種']}（變動：:{change_color}[{change_sign}{preview_change:,.0f}]）")

                if st.button("💾 新增交易", key='add_asset_trans_btn'):
                    if trans_type == '更新餘額':
                        if new_amount < 0:
                            st.error("餘額不能為負數")
                        elif is_fund and new_principal is not None and new_principal < 0:
                            st.error("投資本金不能為負數")
                        else:
                            # 計算變動金額
                            change_amount = new_amount - current_amount

                            # 基金：同時更新投資本金（調整初始持倉）
                            if is_fund and new_principal is not None:
                                principal_change = new_principal - current_principal
                                # 自動生成備註：包含現值和本金變動
                                new_profit = new_amount - new_principal
                                new_return = (new_profit / new_principal * 100) if new_principal > 0 else 0
                                auto_remark = f"現值：{current_amount:,.0f}→{new_amount:,.0f}({change_amount:+,.0f})，本金：{current_principal:,.0f}→{new_principal:,.0f}({principal_change:+,.0f})，損益：{new_profit:+,.0f}({new_return:+.1f}%)"

                                # 更新初始持倉以調整投資本金
                                if principal_change != 0:
                                    initial_holding = get_asset_initial_holding(int(selected_asset['id']))
                                    old_initial = initial_holding['原幣金額'] if initial_holding else 0
                                    new_initial = old_initial + principal_change

                                    save_asset_initial_holding({
                                        'asset_id': int(selected_asset['id']),
                                        '姓名': selected_asset['姓名'],
                                        '機構': selected_asset['機構'],
                                        '類型': selected_asset['類型'],
                                        '幣種': selected_asset['幣種'],
                                        '原幣金額': new_initial,
                                        '基準日期': initial_holding['基準日期'] if initial_holding else trans_date_str
                                    })
                            else:
                                # 一般資產：只記錄餘額變動
                                auto_remark = f"更新前：{current_amount:,.0f}，變動：{change_amount:+,.0f}"

                            if trans_remark:
                                full_remark = f"{auto_remark}｜{trans_remark}"
                            else:
                                full_remark = auto_remark

                            # 儲存實際餘額，交易類型為「更新」
                            save_asset_transaction({
                                'asset_id': int(selected_asset['id']),  # 轉為 Python int
                                '日期': trans_date_str,
                                '姓名': selected_asset['姓名'],
                                '機構': selected_asset['機構'],
                                '類型': selected_asset['類型'],
                                '幣種': selected_asset['幣種'],
                                '交易類型': '更新',
                                '原幣金額': new_amount,
                                '備註': full_remark
                            })

                            if is_fund and new_principal is not None:
                                new_profit = new_amount - new_principal
                                st.success(f"已儲存：現值 {new_amount:,.0f}，投資本金 {new_principal:,.0f}，損益 {new_profit:+,.0f}")
                            else:
                                st.success(f"已儲存餘額：{new_amount:,.0f} {selected_asset['幣種']}（變動：{change_amount:+,.0f}）")
                            st.rerun()
                    else:
                        if trans_amount > 0:
                            # 提出時檢查餘額是否足夠
                            if trans_type in ['提出', '轉出'] and trans_amount > current_amount:
                                st.error(f"❌ 餘額不足！目前餘額 {current_amount:,.0f}，無法提出 {trans_amount:,.0f}")
                            else:
                                save_asset_transaction({
                                    'asset_id': int(selected_asset['id']),  # 轉為 Python int
                                    '日期': trans_date_str,
                                    '姓名': selected_asset['姓名'],
                                    '機構': selected_asset['機構'],
                                    '類型': selected_asset['類型'],
                                    '幣種': selected_asset['幣種'],
                                    '交易類型': trans_type,
                                    '原幣金額': trans_amount,
                                    '備註': trans_remark
                                })
                                st.success("交易記錄已新增")
                                st.rerun()
                        else:
                            st.error("請輸入金額")

            # 顯示交易記錄
            st.divider()
            st.write("**交易記錄列表**")

            # 篩選選項 - 基於其他選擇進行級聯過濾
            col1, col2, col3, col4 = st.columns(4)

            with col1:
                list_name_filter = st.selectbox("姓名", ['全部', '藍景堂', '藍柏凱'], key='filter_trans_name')

            # 根據姓名篩選可選的機構
            trans_list_meta = asset_meta.copy()
            if list_name_filter != '全部':
                trans_list_meta = trans_list_meta[trans_list_meta['姓名'] == list_name_filter]

            with col2:
                list_inst_options = ['全部'] + sorted(trans_list_meta['機構'].unique().tolist()) if not trans_list_meta.empty else ['全部']
                list_inst_filter = st.selectbox("機構", list_inst_options, key='filter_trans_inst')

            # 根據機構進一步篩選類型
            if list_inst_filter != '全部':
                trans_list_meta = trans_list_meta[trans_list_meta['機構'] == list_inst_filter]

            with col3:
                list_type_options = ['全部'] + sorted(trans_list_meta['類型'].unique().tolist()) if not trans_list_meta.empty else ['全部']
                list_type_filter = st.selectbox("類型", list_type_options, key='filter_trans_type')

            # 根據類型進一步篩選幣種
            if list_type_filter != '全部':
                trans_list_meta = trans_list_meta[trans_list_meta['類型'] == list_type_filter]

            with col4:
                list_curr_options = ['全部'] + sorted(trans_list_meta['幣種'].unique().tolist()) if not trans_list_meta.empty else ['全部']
                list_curr_filter = st.selectbox("幣種", list_curr_options, key='filter_trans_curr')

            if list_curr_filter != '全部':
                trans_list_meta = trans_list_meta[trans_list_meta['幣種'] == list_curr_filter]

            # 載入交易記錄
            transactions = load_asset_transactions()

            # 從資產設定中取得正確的機構、類型資訊（避免交易記錄中的舊資料不一致）
            if not transactions.empty and not asset_meta.empty:
                asset_info = asset_meta[['id', '機構', '類型']].rename(columns={'id': 'asset_id', '機構': '資產機構', '類型': '資產類型'})
                transactions = transactions.merge(asset_info, on='asset_id', how='left')
                # 使用資產設定的機構和類型（如果有的話）
                transactions['機構'] = transactions['資產機構'].fillna(transactions['機構'])
                transactions['類型'] = transactions['資產類型'].fillna(transactions['類型'])
                transactions = transactions.drop(columns=['資產機構', '資產類型'], errors='ignore')

            # 根據篩選條件過濾交易記錄
            if list_name_filter != '全部':
                transactions = transactions[transactions['姓名'] == list_name_filter]
            if list_inst_filter != '全部':
                transactions = transactions[transactions['機構'] == list_inst_filter]
            if list_type_filter != '全部':
                transactions = transactions[transactions['類型'] == list_type_filter]
            if list_curr_filter != '全部':
                transactions = transactions[transactions['幣種'] == list_curr_filter]

            if transactions.empty:
                st.info("尚無交易記錄")
            else:
                display_trans = transactions[['id', '日期', '姓名', '機構', '類型', '交易類型', '原幣金額', '幣種', '備註']].copy()
                display_trans['原幣金額'] = display_trans['原幣金額'].apply(lambda x: f"{x:,.0f}")
                st.dataframe(display_trans, hide_index=True, use_container_width=True)

                # 刪除交易記錄
                col1, col2 = st.columns(2)
                with col1:
                    del_trans_id = st.selectbox("選擇要刪除的記錄", transactions['id'].tolist(),
                                                format_func=lambda x: f"ID {x}: {transactions[transactions['id']==x]['日期'].iloc[0]} - {transactions[transactions['id']==x]['交易類型'].iloc[0]}",
                                                key='del_trans_id')
                with col2:
                    if st.button("🗑️ 刪除記錄", key='del_trans_btn'):
                        delete_asset_transaction(del_trans_id)
                        st.success("交易記錄已刪除")
                        st.rerun()

    # ========== Tab 3: 初始記錄 ==========
    with tab3:
        st.subheader("💰 初始記錄設定")
        st.write("設定資產的初始金額，作為交易記錄計算的基準")

        asset_meta = load_asset_metadata(include_closed=False)

        if asset_meta.empty:
            st.warning("請先新增資產項目")
        else:
            # 篩選條件 - 級聯過濾
            init_col1, init_col2, init_col3, init_col4 = st.columns(4)

            # 第一層：姓名
            with init_col1:
                init_name_filter = st.selectbox("姓名", ['藍景堂', '藍柏凱'], key='init_name_filter')

            # 根據姓名篩選可用的機構
            init_meta_for_inst = asset_meta[asset_meta['姓名'] == init_name_filter]

            with init_col2:
                init_inst_options = ['全部'] + sorted(init_meta_for_inst['機構'].unique().tolist()) if not init_meta_for_inst.empty else ['全部']
                init_inst_filter = st.selectbox("機構", init_inst_options, key='init_inst_filter')

            # 根據機構篩選可用的類型
            if init_inst_filter != '全部':
                init_meta_for_inst = init_meta_for_inst[init_meta_for_inst['機構'] == init_inst_filter]

            with init_col3:
                init_type_options = ['全部'] + sorted(init_meta_for_inst['類型'].unique().tolist()) if not init_meta_for_inst.empty else ['全部']
                init_type_filter = st.selectbox("類型", init_type_options, key='init_type_filter')

            # 根據類型篩選可用的幣種
            if init_type_filter != '全部':
                init_meta_for_inst = init_meta_for_inst[init_meta_for_inst['類型'] == init_type_filter]

            with init_col4:
                init_curr_options = ['全部'] + sorted(init_meta_for_inst['幣種'].unique().tolist()) if not init_meta_for_inst.empty else ['全部']
                init_curr_filter = st.selectbox("幣種", init_curr_options, key='init_curr_filter')

            # 套用最終篩選
            filtered_init_meta = asset_meta[asset_meta['姓名'] == init_name_filter]
            if init_inst_filter != '全部':
                filtered_init_meta = filtered_init_meta[filtered_init_meta['機構'] == init_inst_filter]
            if init_type_filter != '全部':
                filtered_init_meta = filtered_init_meta[filtered_init_meta['類型'] == init_type_filter]
            if init_curr_filter != '全部':
                filtered_init_meta = filtered_init_meta[filtered_init_meta['幣種'] == init_curr_filter]

            if filtered_init_meta.empty:
                st.info(f"沒有符合篩選條件的資產項目")
            else:
                # 新增/編輯初始記錄
                with st.form("add_asset_initial"):
                    st.write("**設定初始記錄**")
                    col1, col2, col3 = st.columns(3)

                    with col1:
                        # 建立資產選項（已篩選）
                        asset_options = []
                        for _, row in filtered_init_meta.iterrows():
                            asset_options.append(f"{row['機構']} - {row['類型']} ({row['幣種']})")

                        init_asset = st.selectbox("資產", asset_options, key='init_asset')

                    with col2:
                        init_amount = st.number_input("原幣金額", min_value=0.0, step=1000.0, key='init_amount')

                    with col3:
                        init_base_date = st.date_input("基準日期", value=datetime.now(), key='init_base_date')

                    if st.form_submit_button("💾 儲存初始記錄"):
                        if init_amount >= 0:
                            # 解析選擇的資產
                            selected_idx = asset_options.index(init_asset)
                            selected_asset = filtered_init_meta.iloc[selected_idx]

                            save_asset_initial_holding({
                                'asset_id': int(selected_asset['id']),  # 轉為 Python int
                                '姓名': selected_asset['姓名'],
                                '機構': selected_asset['機構'],
                                '類型': selected_asset['類型'],
                                '幣種': selected_asset['幣種'],
                                '原幣金額': init_amount,
                                '基準日期': init_base_date.strftime('%Y-%m-%d')
                            })
                            st.success("初始記錄已儲存")
                            st.rerun()

            # 顯示現有初始記錄
            st.divider()
            st.write("**現有初始記錄**")
            initial_holdings = load_asset_initial_holdings()

            if initial_holdings.empty:
                st.info("尚未設定初始記錄")
            else:
                display_init = initial_holdings[['asset_id', '姓名', '機構', '類型', '幣種', '原幣金額', '基準日期']].copy()
                display_init['原幣金額'] = display_init['原幣金額'].apply(lambda x: f"{x:,.0f}")
                st.dataframe(display_init, hide_index=True, use_container_width=True)

    # ========== Tab 4: 資產設定 ==========
    with tab4:
        st.subheader("📋 資產項目管理")

        asset_meta = load_asset_metadata(include_closed=False)

        # 新增資產
        with st.form("add_asset_meta"):
            st.write("**新增資產項目**")
            col1, col2 = st.columns(2)

            with col1:
                name = st.selectbox("姓名", ['藍景堂', '藍柏凱'], key='meta_name')
                org_options = config.get('選項設定', {}).get('機構', ['永豐', '元大', '華南'])
                org = st.selectbox("機構", org_options, key='meta_org')

            with col2:
                type_options = config.get('選項設定', {}).get('類型', ['活儲', '定存', '保險'])
                asset_type = st.selectbox("類型", type_options, key='meta_type')
                currency = st.selectbox("幣種", ['臺幣', '美金', '英鎊', '人民幣'], key='meta_currency')

            remark = st.text_input("備註（選填）", key='meta_remark')

            if st.form_submit_button("新增資產"):
                try:
                    save_asset_metadata({
                        '姓名': name,
                        '機構': org,
                        '類型': asset_type,
                        '幣種': currency,
                        '備註': remark
                    })
                    st.success(f"已新增資產: {name} - {org} - {asset_type}")
                    st.rerun()
                except Exception as e:
                    if 'UNIQUE' in str(e):
                        st.error("此資產項目已存在！")
                    else:
                        st.error(f"新增失敗: {e}")

        # 顯示現有資產
        if not asset_meta.empty:
            st.divider()
            st.write("**現有資產項目**")

            for name in asset_meta['姓名'].unique():
                with st.expander(f"👤 {name}", expanded=True):
                    name_assets = asset_meta[asset_meta['姓名'] == name]
                    display_df = name_assets[['id', '機構', '類型', '幣種', '備註']].copy()
                    st.dataframe(display_df, hide_index=True, use_container_width=True)

                    # 結清/刪除操作
                    col1, col2, col3 = st.columns([2, 1, 1])
                    with col1:
                        # 選擇資產時顯示：機構 - 類型 (幣種)
                        close_id = st.selectbox(
                            f"選擇資產",
                            name_assets['id'].tolist(),
                            format_func=lambda x: f"{name_assets[name_assets['id']==x]['機構'].iloc[0]} - {name_assets[name_assets['id']==x]['類型'].iloc[0]} ({name_assets[name_assets['id']==x]['幣種'].iloc[0]})",
                            key=f'close_{name}'
                        )
                    with col2:
                        if st.button(f"📤 結清", key=f'close_btn_{name}'):
                            close_asset_metadata(close_id)
                            st.success("資產已結清（歷史記錄保留）")
                            st.rerun()
                    with col3:
                        # 刪除按鈕（需要確認）
                        delete_key = f'delete_confirm_{name}'
                        if delete_key not in st.session_state:
                            st.session_state[delete_key] = False

                        if not st.session_state[delete_key]:
                            if st.button(f"🗑️ 刪除", key=f'delete_btn_{name}', type="secondary"):
                                st.session_state[delete_key] = True
                                st.rerun()
                        else:
                            selected_asset_info = name_assets[name_assets['id'] == close_id].iloc[0]
                            st.warning(f"確定刪除？{selected_asset_info['機構']}-{selected_asset_info['類型']}({selected_asset_info['幣種']})")
                            col_yes, col_no = st.columns(2)
                            with col_yes:
                                if st.button("✅ 確認", key=f'confirm_del_{name}', type="primary"):
                                    delete_asset_metadata(close_id)
                                    st.session_state[delete_key] = False
                                    st.success("資產已刪除")
                                    st.rerun()
                            with col_no:
                                if st.button("❌ 取消", key=f'cancel_del_{name}'):
                                    st.session_state[delete_key] = False
                                    st.rerun()

    # ========== Tab 5: 已結清資產 ==========
    with tab5:
        st.subheader("📦 已結清資產")

        closed_assets = load_asset_metadata(include_closed=True)
        closed_assets = closed_assets[closed_assets['狀態'] == '結清']

        if closed_assets.empty:
            st.info("目前沒有已結清的資產")
        else:
            display_df = closed_assets[['id', '姓名', '機構', '類型', '幣種', '結清日期']].copy()
            st.dataframe(display_df, hide_index=True, use_container_width=True)

            # 重新啟用/刪除
            col1, col2, col3 = st.columns([2, 1, 1])
            with col1:
                reopen_id = st.selectbox(
                    "選擇資產",
                    closed_assets['id'].tolist(),
                    format_func=lambda x: f"{closed_assets[closed_assets['id']==x]['姓名'].iloc[0]} - {closed_assets[closed_assets['id']==x]['機構'].iloc[0]} - {closed_assets[closed_assets['id']==x]['類型'].iloc[0]} ({closed_assets[closed_assets['id']==x]['幣種'].iloc[0]})",
                    key='reopen_id'
                )
            with col2:
                if st.button("📥 重新啟用", key='reopen_btn'):
                    reopen_asset_metadata(reopen_id)
                    st.success("資產已重新啟用")
                    st.rerun()
            with col3:
                # 刪除已結清資產
                if 'delete_closed_confirm' not in st.session_state:
                    st.session_state['delete_closed_confirm'] = False

                if not st.session_state['delete_closed_confirm']:
                    if st.button("🗑️ 刪除", key='delete_closed_btn', type="secondary"):
                        st.session_state['delete_closed_confirm'] = True
                        st.rerun()
                else:
                    closed_info = closed_assets[closed_assets['id'] == reopen_id].iloc[0]
                    st.warning(f"確定永久刪除？{closed_info['姓名']}-{closed_info['機構']}-{closed_info['類型']}({closed_info['幣種']})")
                    col_yes, col_no = st.columns(2)
                    with col_yes:
                        if st.button("✅ 確認", key='confirm_del_closed', type="primary"):
                            delete_asset_metadata(reopen_id)
                            st.session_state['delete_closed_confirm'] = False
                            st.success("資產已永久刪除")
                            st.rerun()
                    with col_no:
                        if st.button("❌ 取消", key='cancel_del_closed'):
                            st.session_state['delete_closed_confirm'] = False
                            st.rerun()

    # ========== Tab 6: 借貸扣款 ==========
    with tab6:
        st.subheader("💳 借貸扣款")
        st.write("從連接銀行賬戶扣除負債還款金額")

        # 載入銀行賬戶列表
        all_assets = load_asset_metadata(include_closed=False)
        bank_assets = all_assets[all_assets['類型'].isin(['活儲', '股票現金'])] if not all_assets.empty else pd.DataFrame()
        bank_id_to_name = {}
        if not bank_assets.empty:
            for _, row in bank_assets.iterrows():
                bank_id_to_name[row['id']] = f"{row['機構']}-{row['類型']}({row['幣種']})"

        # 取得所有負債還款摘要
        payment_summary = get_all_liability_payments_summary()

        if not payment_summary:
            st.info("目前沒有進行中的負債項目")
        else:
            # 根據欠繳月數分類
            today = datetime.now()
            current_year = today.year
            current_month = today.month

            pending_payments = []  # 有欠繳的項目
            paid_up_to_date = []   # 已繳清至今的項目

            for item in payment_summary:
                if not item['連接銀行賬戶']:
                    continue  # 跳過沒有連接銀行的

                unpaid_months = item.get('欠繳月數', 0)
                每期還款金額 = item['每期還款金額'] or 0

                if unpaid_months > 0 and 每期還款金額 > 0:
                    # 計算累計欠繳金額
                    item['累計欠繳金額'] = unpaid_months * 每期還款金額
                    pending_payments.append(item)
                else:
                    paid_up_to_date.append(item)

            # ===== 待繳款項 =====
            st.write("### 📅 待繳款項")
            if pending_payments:
                # 統計欠繳情況
                total_unpaid_months = sum(item.get('欠繳月數', 0) for item in pending_payments)
                total_unpaid_amount = sum(item.get('累計欠繳金額', 0) for item in pending_payments)

                if total_unpaid_months > len(pending_payments):
                    st.error(f"⚠️ 有 **{len(pending_payments)}** 筆負債欠繳，共 **{total_unpaid_months}** 個月份")
                else:
                    st.warning(f"有 **{len(pending_payments)}** 筆負債本月尚未繳款")

                # 顯示待繳列表
                pending_df = pd.DataFrame(pending_payments)
                pending_df['連接銀行'] = pending_df['連接銀行賬戶'].apply(lambda x: bank_id_to_name.get(x, '未知'))
                pending_df['最近繳款'] = pending_df['最近還款'].apply(
                    lambda x: x['日期'] if x else '從未繳款'
                )
                pending_df['欠繳'] = pending_df.apply(
                    lambda row: f"{row.get('欠繳月數', 0)}個月 (${row.get('累計欠繳金額', 0):,.0f})", axis=1
                )
                display_pending = pending_df[['姓名', '機構', '負債類型', '每期還款金額', '還款日', '欠繳', '連接銀行', '最近繳款']]
                st.dataframe(display_pending, hide_index=True, use_container_width=True)

                # 繳款選項
                st.write(f"**累計欠繳總金額: ${total_unpaid_amount:,.0f}**")

                col1, col2, col3 = st.columns(3)
                with col1:
                    batch_date = st.date_input("繳款日期", value=datetime.now(), key='batch_payment_date')
                with col2:
                    pay_mode = st.radio("繳款模式", ["僅繳本月", "繳清所有欠款"], key='pay_mode', horizontal=True)
                with col3:
                    if pay_mode == "僅繳本月":
                        # 僅繳本月（每筆負債繳1個月）
                        one_month_total = sum(item['每期還款金額'] for item in pending_payments)
                        if st.button(f"💸 繳納本月 (${one_month_total:,.0f})", key='batch_pay_one', use_container_width=True):
                            success_count = 0
                            for item in pending_payments:
                                save_liability_payment({
                                    'liability_id': item['id'],
                                    '日期': batch_date.strftime('%Y-%m-%d'),
                                    '還款金額': item['每期還款金額'],
                                    '備註': f"{current_month}月份還款"
                                })
                                success_count += 1
                            st.success(f"已完成 {success_count} 筆扣款，總計 ${one_month_total:,.0f}")
                            st.rerun()
                    else:
                        # 繳清所有欠款
                        if st.button(f"💸 繳清全部欠款 (${total_unpaid_amount:,.0f})", key='batch_pay_all', use_container_width=True):
                            success_count = 0
                            total_paid = 0
                            for item in pending_payments:
                                欠繳月數 = item.get('欠繳月數', 0)
                                每期金額 = item['每期還款金額']
                                # 每個欠繳月份都要繳一筆
                                for month_offset in range(欠繳月數):
                                    save_liability_payment({
                                        'liability_id': item['id'],
                                        '日期': batch_date.strftime('%Y-%m-%d'),
                                        '還款金額': 每期金額,
                                        '備註': f"補繳款項 ({month_offset + 1}/{欠繳月數})"
                                    })
                                    success_count += 1
                                    total_paid += 每期金額
                            st.success(f"已完成 {success_count} 筆扣款，總計 ${total_paid:,.0f}")
                            st.rerun()
            else:
                st.success("✅ 所有負債已繳清至今！")

            # ===== 已繳清項目 =====
            if paid_up_to_date:
                st.write("### ✅ 已繳清項目")
                paid_df = pd.DataFrame(paid_up_to_date)
                paid_df['連接銀行'] = paid_df['連接銀行賬戶'].apply(lambda x: bank_id_to_name.get(x, '未知'))
                paid_df['繳款日期'] = paid_df['最近還款'].apply(lambda x: x['日期'] if x else '')
                paid_df['已繳次數'] = paid_df['實際繳款次數']
                display_paid = paid_df[['姓名', '機構', '負債類型', '每期還款金額', '已繳次數', '繳款日期', '連接銀行']]
                st.dataframe(display_paid, hide_index=True, use_container_width=True)

            st.divider()

            # ===== 手動還款表單 =====
            st.write("### 💰 手動新增還款")

            liability_meta = load_liability_metadata(include_closed=False)
            liabilities_with_bank = liability_meta[
                liability_meta['連接銀行賬戶'].notna() & (liability_meta['連接銀行賬戶'] != '')
            ] if '連接銀行賬戶' in liability_meta.columns and not liability_meta.empty else pd.DataFrame()

            if liabilities_with_bank.empty:
                st.warning("沒有已連接銀行賬戶的負債。請先在「負債管理」設定連接銀行。")
            else:
                with st.form("liability_payment_form"):
                    col1, col2 = st.columns(2)

                    with col1:
                        liability_options = {
                            f"{row['姓名']} - {row['機構']} - {row['負債類型']}": row['id']
                            for _, row in liabilities_with_bank.iterrows()
                        }
                        selected_liability_label = st.selectbox("選擇負債", list(liability_options.keys()))
                        selected_liability_id = liability_options[selected_liability_label]

                        selected_liability = liabilities_with_bank[liabilities_with_bank['id'] == selected_liability_id].iloc[0]
                        default_amount = float(selected_liability['每期還款金額'] or 0)

                        payment_date = st.date_input("還款日期", value=datetime.now(), key='payment_date')

                    with col2:
                        payment_amount = st.number_input("還款金額", min_value=0.0, value=default_amount, step=100.0, key='payment_amount')
                        payment_memo = st.text_input("備註", key='payment_memo', placeholder="例：12月份房貸")

                        linked_bank_id = selected_liability['連接銀行賬戶']
                        linked_bank_name = bank_id_to_name.get(linked_bank_id, '未知')
                        st.info(f"💳 將從 **{linked_bank_name}** 扣款")

                    if st.form_submit_button("💸 確認扣款", use_container_width=True):
                        if payment_amount > 0:
                            save_liability_payment({
                                'liability_id': selected_liability_id,
                                '日期': payment_date.strftime('%Y-%m-%d'),
                                '還款金額': payment_amount,
                                '備註': payment_memo
                            })
                            st.success(f"已從 {linked_bank_name} 扣款 ${payment_amount:,.0f}")
                            st.rerun()
                        else:
                            st.error("還款金額必須大於 0")

# ==================== 股票管理 ====================
def show_stock_management(config):
    st.header("💹 股票管理")

    # 新架構：以交易記錄為核心
    tab1, tab2, tab3, tab4, tab5, tab6, tab7, tab8, tab9 = st.tabs([
        "📊 持倉總覽",
        "📝 交易記錄",
        "💰 收盤價維護",
        "🔍 決策分析",
        "📈 績效報告",
        "💵 已實現盈虧",
        "📉 持倉分析",
        "⚙️ 股票設定",
        "🤖 AI 投資建議"
    ])

    # ========== Tab 1: 持倉總覽（基於計算引擎）==========
    with tab1:
        st.subheader("📊 持倉總覽")
        st.write("基於初始持倉 + 交易記錄計算得出的持倉狀態")

        # 選擇日期和姓名
        col1, col2 = st.columns(2)
        with col1:
            target_date = st.date_input("計算日期", value=datetime.now(), key='holdings_calc_date')
        with col2:
            holdings_name = st.selectbox("姓名", ['全部', '藍景堂', '藍柏凱'], key='holdings_calc_name')

        target_date_str = target_date.strftime('%Y-%m-%d')
        selected_name = holdings_name if holdings_name != '全部' else None

        # 計算持倉
        holdings_df = calculate_all_holdings_at_date(target_date_str, selected_name)

        if holdings_df.empty:
            st.info("該日期無持倉資料。請先設定初始持倉或新增交易記錄。")
        else:
            # 為每個持倉添加市值資訊
            display_data = []
            total_cost = 0
            total_value = 0

            for _, row in holdings_df.iterrows():
                code = row['代號']
                name = row['姓名']
                shares = row['股數']
                cost = row['總成本']
                avg_cost = row['平均成本']
                currency = row.get('幣種', '臺幣')

                # 獲取初始持倉的基準日期和機構
                initial = get_initial_holding(name, code)
                base_date = initial['基準日期'] if initial else '-'
                broker = initial.get('機構', '') if initial else ''

                # 獲取收盤價
                price = get_closing_price(code, target_date_str)
                market_value = shares * price if price else 0

                # 匯率換算
                rate = get_rate_for_date(config, target_date_str, currency) if currency != '臺幣' else 1

                twd_cost = cost * rate
                twd_value = market_value * rate
                pnl = twd_value - twd_cost
                pnl_rate = (pnl / twd_cost * 100) if twd_cost > 0 else 0

                total_cost += twd_cost
                total_value += twd_value

                display_data.append({
                    '姓名': name,
                    '機構': broker or '',
                    '代號': code,
                    '股票名稱': row.get('股票名稱', ''),
                    '建立日期': base_date,
                    '幣種': currency,
                    '股數': shares,
                    '平均成本': avg_cost,
                    '市價': price or 0,
                    '成本': cost,
                    '市值': market_value,
                    '臺幣成本': twd_cost,
                    '臺幣市值': twd_value,
                    '損益': pnl,
                    '損益率': pnl_rate
                })

            if display_data:
                result_df = pd.DataFrame(display_data)

                # 匯總指標
                total_pnl = total_value - total_cost
                total_pnl_rate = (total_pnl / total_cost * 100) if total_cost > 0 else 0

                col1, col2, col3, col4 = st.columns(4)
                col1.metric("總成本", f"NT$ {total_cost:,.0f}")
                col2.metric("總市值", f"NT$ {total_value:,.0f}")
                col3.metric("損益", f"NT$ {total_pnl:+,.0f}")
                col4.metric("損益率", f"{total_pnl_rate:+.2f}%")

                st.divider()

                # 顯示持倉明細
                st.write("**持倉明細**")

                # 格式化顯示
                format_dict = {
                    '股數': '{:,.0f}',
                    '平均成本': '{:,.2f}',
                    '市價': '{:,.2f}',
                    '成本': '{:,.0f}',
                    '市值': '{:,.0f}',
                    '臺幣成本': '{:,.0f}',
                    '臺幣市值': '{:,.0f}',
                    '損益': '{:+,.0f}',
                    '損益率': '{:+.2f}%'
                }

                def style_pnl(val, col_name):
                    if col_name in ['損益', '損益率']:
                        if isinstance(val, (int, float)):
                            if val > 0:
                                return 'color: red'
                            elif val < 0:
                                return 'color: green'
                    return ''

                styled_df = result_df.style.apply(
                    lambda x: [style_pnl(v, x.name) for v in x], axis=0
                ).format(format_dict, na_rep='-')

                st.dataframe(styled_df, hide_index=True, use_container_width=True)

                # 機構維護
                st.divider()
                with st.expander("🏦 持倉機構維護", expanded=False):
                    st.write("設定每個持倉的交易機構（券商）")

                    # 載入所有初始持倉資料（包含機構）
                    all_initial_holdings = load_stock_initial_holdings()

                    if all_initial_holdings.empty:
                        st.info("尚無初始持倉資料")
                    else:
                        # 姓名篩選
                        all_names = sorted(all_initial_holdings['姓名'].unique().tolist())
                        broker_name_filter = st.selectbox("選擇姓名", all_names, key='broker_name_filter')

                        # 根據姓名篩選持倉
                        filtered_holdings = all_initial_holdings[all_initial_holdings['姓名'] == broker_name_filter]

                        if filtered_holdings.empty:
                            st.info(f"{broker_name_filter} 尚無初始持倉資料")
                        else:
                            # 顯示現有機構設定
                            broker_data = []
                            for _, row in filtered_holdings.iterrows():
                                broker_data.append({
                                    '姓名': row['姓名'],
                                    '代號': row['代號'],
                                    '股票名稱': row.get('股票名稱', ''),
                                    '機構': row.get('機構', '') or ''
                                })

                            broker_df = pd.DataFrame(broker_data)

                            # 建立選項：股票名稱 (代號)
                            holding_options = [f"{r['股票名稱']} ({r['代號']})" for r in broker_data]

                            col1, col2, col3, col4 = st.columns([2, 1.5, 1.5, 1])
                            with col1:
                                selected_holding = st.selectbox("選擇持倉", holding_options, key='broker_holding_select')

                            # 取得當前機構
                            if selected_holding:
                                idx = holding_options.index(selected_holding)
                                current_broker = broker_data[idx]['機構']
                            else:
                                current_broker = ''

                            # 從設定取得機構選項
                            broker_options_list = config.get('選項設定', {}).get('機構', [])
                            # 建立下拉選項：包含「其他」選項
                            broker_select_options = [''] + broker_options_list + ['其他（自訂）']

                            # 找出當前機構的索引
                            if current_broker in broker_options_list:
                                default_idx = broker_options_list.index(current_broker) + 1
                            elif current_broker:
                                default_idx = len(broker_select_options) - 1  # 選擇「其他」
                            else:
                                default_idx = 0

                            with col2:
                                selected_broker = st.selectbox("機構", broker_select_options, index=default_idx, key='broker_select')

                            with col3:
                                # 如果選擇「其他」，顯示自訂輸入框
                                if selected_broker == '其他（自訂）':
                                    custom_broker = st.text_input("自訂機構", value=current_broker if current_broker not in broker_options_list else '', key='broker_custom')
                                    new_broker = custom_broker
                                else:
                                    new_broker = selected_broker
                                    st.text_input("自訂機構", value='', key='broker_custom', disabled=True)

                            with col4:
                                st.write("")
                                if st.button("💾 儲存", key='save_broker_btn'):
                                    if selected_holding and new_broker:
                                        idx = holding_options.index(selected_holding)
                                        name = broker_data[idx]['姓名']
                                        code = broker_data[idx]['代號']
                                        update_holding_broker(name, code, new_broker)
                                        st.success(f"已更新 {broker_data[idx]['股票名稱']} 的機構為：{new_broker}")
                                        st.rerun()
                                    elif not new_broker:
                                        st.warning("請選擇或輸入機構")

                            # 顯示所有機構設定
                            st.write("**目前機構設定**")
                            st.dataframe(broker_df, hide_index=True, use_container_width=True)

    # ========== Tab 2: 交易記錄 ==========
    with tab2:
        show_stock_transactions_tab(config)

    # ========== Tab 3: 收盤價維護 ==========
    with tab3:
        show_closing_price_management(config)

    # ========== Tab 4: 決策分析 ==========
    with tab4:
        show_decision_analysis_tab(config)

    # ========== Tab 5: 績效報告 ==========
    with tab5:
        show_performance_report_tab(config)

    # ========== Tab 6: 已實現盈虧 ==========
    with tab6:
        show_realized_profit_loss_tab(config)

    # ========== Tab 7: 持倉分析 ==========
    with tab7:
        show_stock_analysis(config)

    # ========== Tab 8: 股票設定 ==========
    with tab8:
        show_stock_settings_tab(config)

    # ========== Tab 9: AI 投資建議 ==========
    with tab9:
        show_ai_investment_advice_tab(config)


# ==================== 股票管理子函數 ====================

def show_stock_transactions_tab(config):
    """交易記錄 Tab"""
    st.subheader("📝 股票交易記錄")
    st.write("記錄股票買入/賣出交易，用於計算持倉和損益")

    # 載入股票基本資料
    stock_meta = load_stock_metadata(include_closed=False)

    # 新增交易記錄
    with st.expander("➕ 新增交易記錄", expanded=True):
        if stock_meta.empty:
            st.warning("請先在「股票設定」新增股票基本資料")
        else:
            col1, col2, col3 = st.columns(3)
            with col1:
                trans_name = st.selectbox("姓名", ['藍景堂', '藍柏凱'], key='trans_name')

                # 機構下拉選單
                trans_broker_options = [''] + config.get('選項設定', {}).get('機構', []) + ['其他（自訂）']
                trans_broker_select = st.selectbox("機構", trans_broker_options, key='trans_broker_select')
                if trans_broker_select == '其他（自訂）':
                    trans_broker = st.text_input("自訂機構", key='trans_broker_custom', placeholder='輸入機構名稱')
                else:
                    trans_broker = trans_broker_select

                trans_date = st.date_input("交易日期", value=datetime.now(), key='trans_date')
                stock_options = [f"{row['股票名稱']} ({row['代號']})" for _, row in stock_meta.iterrows()]
                selected_trans_stock = st.selectbox("選擇股票", stock_options, key='trans_stock_select')

            # 取得選中股票的當前持倉
            code = selected_trans_stock.split('(')[-1].replace(')', '')
            trans_date_str = trans_date.strftime('%Y-%m-%d')
            current_holding = calculate_holdings_at_date(trans_name, code, trans_date_str)
            current_shares = current_holding['股數']
            current_cost = current_holding['總成本']
            avg_cost_per_share = current_holding['平均成本']

            # 顯示當前持倉資訊
            st.info(f"📊 當前持倉：{current_shares:,.0f} 股，總成本：{current_cost:,.0f}，平均成本：{avg_cost_per_share:,.2f}")

            with col2:
                trans_type = st.selectbox("交易類型", ['更新持倉', '買入', '賣出'], key='trans_type')

                if trans_type == '更新持倉':
                    # 更新模式：直接輸入當前股數和總成本
                    update_shares = st.number_input("當前股數", min_value=0.0, step=1.0,
                                                     value=float(current_shares) if current_shares > 0 else 0.0,
                                                     key=f'update_shares_{code}')
                    update_cost = st.number_input("當前總成本", min_value=0.0, step=100.0,
                                                   value=float(current_cost) if current_cost > 0 else 0.0,
                                                   key=f'update_cost_{code}')
                else:
                    trans_shares = st.number_input("股數", min_value=0.0, step=1.0, key='trans_shares')
                    trans_price = st.number_input("價格（單價）", min_value=0.0, step=0.1, key='trans_price', format="%.4f")
                    # 計算價金預設值
                    calculated_amount = trans_shares * trans_price
                    trans_amount_input = st.number_input("價金（總金額）", min_value=0.0, step=100.0, key='trans_amount',
                                                          help="留空或輸入0則自動計算：股數 × 價格")
                    # 若未輸入價金，使用計算值
                    trans_amount = trans_amount_input if trans_amount_input > 0 else calculated_amount
                    if trans_amount_input == 0 and calculated_amount > 0:
                        st.caption(f"💵 自動計算價金：{calculated_amount:,.2f}")

            with col3:
                if trans_type == '更新持倉':
                    trans_note = st.text_input("備註", key='trans_note')
                    st.caption(f"📝 將儲存持倉記錄：{update_shares:,.0f} 股，成本 {update_cost:,.0f}")
                else:
                    trans_fee = st.number_input("手續費", min_value=0.0, step=1.0, key='trans_fee')
                    trans_tax = st.number_input("交易稅", min_value=0.0, step=1.0, key='trans_tax')
                    trans_note = st.text_input("備註", key='trans_note_normal')
                    is_regular_investment = st.checkbox("定期定額", key='is_regular_investment')

            # 賣出時顯示詳細成本和損益計算
            if trans_type == '賣出' and trans_shares > 0 and current_shares > 0:
                sell_cost = trans_shares * avg_cost_per_share  # 賣出股數的成本
                if trans_amount > 0:
                    gross_profit = trans_amount - sell_cost  # 毛損益
                    net_profit = trans_amount - sell_cost - trans_fee - trans_tax  # 淨損益
                    profit_rate = (net_profit / sell_cost * 100) if sell_cost > 0 else 0

                    st.divider()
                    st.write("**💰 賣出成本與損益計算**")
                    calc_col1, calc_col2, calc_col3, calc_col4 = st.columns(4)
                    calc_col1.metric("賣出股數成本", f"${sell_cost:,.0f}", help=f"{trans_shares:,.0f} 股 × ${avg_cost_per_share:,.2f}")
                    calc_col2.metric("賣出價金", f"${trans_amount:,.0f}")
                    calc_col3.metric("交易費用", f"${trans_fee + trans_tax:,.0f}", help=f"手續費 ${trans_fee:,.0f} + 交易稅 ${trans_tax:,.0f}")
                    if net_profit >= 0:
                        calc_col4.metric("預估淨損益", f"${net_profit:,.0f}", delta=f"+{profit_rate:.1f}%")
                    else:
                        calc_col4.metric("預估淨損益", f"${net_profit:,.0f}", delta=f"{profit_rate:.1f}%")
                else:
                    st.warning(f"⚠️ 賣出 {trans_shares:,.0f} 股的持有成本約 ${sell_cost:,.0f}（平均成本 ${avg_cost_per_share:,.2f}）")

            if st.button("新增交易記錄", key='add_trans_btn'):
                stock_info = stock_meta[stock_meta['代號'] == code].iloc[0]
                currency = stock_info['幣種']
                rate = get_rate_for_date(config, trans_date_str, currency)

                if trans_type == '更新持倉':
                    # 更新持倉：儲存當前股數和總成本
                    if update_shares < 0 or update_cost < 0:
                        st.error("股數和成本不能為負數")
                    else:
                        save_stock_transaction({
                            '日期': trans_date_str,
                            '姓名': trans_name,
                            '機構': trans_broker,
                            '代號': code,
                            '股票名稱': stock_info['股票名稱'],
                            '交易類型': '更新',
                            '股數': update_shares,
                            '價金': 0,
                            '幣種': currency,
                            '匯率': rate,
                            '手續費': 0,
                            '交易稅': 0,
                            '持有成本': update_cost,
                            '備註': trans_note if trans_note else '持倉更新'
                        })
                        st.success(f"已儲存持倉：{stock_info['股票名稱']} {update_shares:,.0f} 股，成本 {update_cost:,.0f}")
                        st.rerun()
                elif trans_type in ['買入', '賣出'] and trans_shares > 0 and trans_amount > 0:
                    # 賣出時檢查是否有足夠持股
                    if trans_type == '賣出' and trans_shares > current_shares:
                        st.error(f"❌ 持股不足！目前持有 {current_shares:,.0f} 股，無法賣出 {trans_shares:,.0f} 股")
                    elif trans_type == '賣出' and current_shares <= 0:
                        st.error(f"❌ 沒有持股！無法賣出")
                    else:
                        # 買入時：持有成本 = 價金 * 匯率 + 手續費
                        # 賣出時：持有成本 = 賣出前的總成本（用於計算損益）
                        if trans_type == '買入':
                            buy_cost = trans_amount * rate + trans_fee
                        else:
                            buy_cost = current_cost

                        save_stock_transaction({
                            '日期': trans_date_str,
                            '姓名': trans_name,
                            '機構': trans_broker,
                            '代號': code,
                            '股票名稱': stock_info['股票名稱'],
                            '交易類型': trans_type,
                            '股數': trans_shares,
                            '價格': trans_price,
                            '價金': trans_amount,
                            '幣種': currency,
                            '匯率': rate,
                            '手續費': trans_fee,
                            '交易稅': trans_tax,
                            '持有成本': buy_cost,
                            '賣出前股數': current_shares if trans_type == '賣出' else 0,
                            '定期定額': is_regular_investment,
                            '備註': trans_note if trans_note else ''
                        })
                        st.success(f"已新增 {trans_type} 記錄: {stock_info['股票名稱']} {trans_shares:.0f} 股，價格 {trans_price:,.4f}，價金 {trans_amount:,.2f}")
                        st.rerun()
                else:
                    st.error("請輸入有效的股數和價金")

    # 交易記錄列表
    st.divider()
    st.write("**交易記錄列表**")

    # 篩選條件 - 級聯過濾
    filter_col1, filter_col2, filter_col3 = st.columns(3)

    # 第一層：姓名
    with filter_col1:
        trans_filter_name = st.selectbox("篩選姓名", ['全部', '藍景堂', '藍柏凱'], key='trans_filter_name')

    # 根據姓名篩選可用的股票
    stock_filter_meta = stock_meta.copy() if not stock_meta.empty else pd.DataFrame()
    if trans_filter_name != '全部' and not stock_filter_meta.empty and '姓名' in stock_filter_meta.columns:
        stock_filter_meta = stock_filter_meta[stock_filter_meta['姓名'] == trans_filter_name]

    # 第二層：股票
    with filter_col3:
        if not stock_filter_meta.empty:
            # 顯示股票名稱和代號
            stock_options = ['全部'] + [f"{row['股票名稱']} ({row['代號']})" for _, row in stock_filter_meta.iterrows()]
            trans_filter_stock = st.selectbox("篩選股票", stock_options, key='trans_filter_code')
            if trans_filter_stock != '全部':
                trans_filter_code = trans_filter_stock.split('(')[-1].replace(')', '')
            else:
                trans_filter_code = '全部'
        else:
            trans_filter_code = '全部'
            st.selectbox("篩選股票", ['全部'], key='trans_filter_code', disabled=True)

    # 第三層：交易類型
    with filter_col2:
        trans_filter_type = st.selectbox("篩選類型", ['全部', '買入', '賣出', '更新'], key='trans_filter_type')

    # 載入交易記錄
    trans_df = load_stock_transactions(
        name=trans_filter_name if trans_filter_name != '全部' else None,
        code=trans_filter_code if trans_filter_code != '全部' else None
    )

    if trans_filter_type != '全部' and not trans_df.empty:
        trans_df = trans_df[trans_df['交易類型'] == trans_filter_type]

    if trans_df.empty:
        st.info("目前沒有交易記錄")
    else:
        # 格式化顯示
        display_trans = trans_df.copy()
        if '日期' in display_trans.columns:
            display_trans['日期'] = display_trans['日期'].dt.strftime('%Y-%m-%d')

        # 計算單價
        display_trans['單價'] = display_trans['價金'] / display_trans['股數']

        # 計算盈虧：盈虧 = 價金 - (賣出股數 × 平均成本) - 手續費 - 交易稅
        # 平均成本 = 持有成本(總成本) / 賣出前股數
        problem_records = []
        def calc_profit(row):
            if row['交易類型'] != '賣出':
                return None
            if pd.isna(row['持有成本']) or row['持有成本'] <= 0:
                return None

            # 檢查是否有賣出前股數（新格式）
            shares_before = row.get('賣出前股數', 0) if '賣出前股數' in row else 0

            if pd.notna(shares_before) and shares_before > 0:
                # 新格式：使用 持有成本/賣出前股數 計算平均成本
                avg_cost = row['持有成本'] / shares_before
                sell_cost = row['股數'] * avg_cost
                return row['價金'] - sell_cost - row['手續費'] - row['交易稅']
            else:
                # 舊格式：沒有賣出前股數，無法計算
                problem_records.append({
                    'id': row['id'],
                    '日期': row['日期'],
                    '股票': row['股票名稱'],
                    '代號': row['代號'],
                    '賣出股數': row['股數'],
                    '價金': row['價金'],
                    '持有成本': row['持有成本'],
                    '問題': '缺少「賣出前股數」，無法計算盈虧'
                })
                return None

        display_trans['盈虧'] = display_trans.apply(calc_profit, axis=1)

        # 顯示有問題的記錄警告
        if problem_records:
            with st.expander(f"⚠️ 發現 {len(problem_records)} 筆舊記錄缺少「賣出前股數」（需修正）", expanded=True):
                st.warning("以下賣出記錄缺少「賣出前股數」欄位，無法計算盈虧。請在下方「編輯記錄」中選擇並補填「賣出前股數」：")
                problem_df = pd.DataFrame(problem_records)
                st.dataframe(problem_df, hide_index=True, use_container_width=True)

        display_cols = ['id', '日期', '姓名', '機構', '代號', '股票名稱', '交易類型', '股數', '單價', '價金', '手續費', '交易稅', '持有成本', '盈虧', '備註']
        available_cols = [c for c in display_cols if c in display_trans.columns]

        format_dict = {}
        for col in ['股數', '價金', '手續費', '交易稅', '持有成本', '盈虧']:
            if col in display_trans.columns:
                format_dict[col] = '{:,.0f}'
        for col in ['單價']:
            if col in display_trans.columns:
                format_dict[col] = '{:,.2f}'

        # 盈虧顏色樣式（紅賺綠賠）
        def style_profit(val):
            if pd.isna(val):
                return ''
            if val > 0:
                return 'color: red; font-weight: bold'
            elif val < 0:
                return 'color: green'
            return ''

        styled_trans = display_trans[available_cols].style.format(format_dict, na_rep='-').map(
            style_profit, subset=['盈虧'] if '盈虧' in available_cols else []
        )
        st.dataframe(styled_trans, hide_index=True, use_container_width=True)

        # 編輯/刪除功能
        st.divider()
        st.write("**編輯/刪除記錄**")

        edit_col1, edit_col2 = st.columns([3, 1])
        with edit_col1:
            selected_trans_id = st.selectbox(
                "選擇記錄",
                trans_df['id'].tolist(),
                key='edit_trans_id',
                format_func=lambda x: f"ID:{x} - {trans_df[trans_df['id']==x]['日期'].iloc[0].strftime('%Y-%m-%d')} {trans_df[trans_df['id']==x]['交易類型'].iloc[0]} {trans_df[trans_df['id']==x]['股票名稱'].iloc[0]}"
            )

        # 取得選中的記錄
        selected_trans = trans_df[trans_df['id'] == selected_trans_id].iloc[0]

        # 判斷是否為需要修正的記錄
        is_sell = selected_trans['交易類型'] == '賣出'
        has_cost = pd.notna(selected_trans['持有成本']) and selected_trans['持有成本'] > 0
        shares_before_val = selected_trans.get('賣出前股數', 0) if '賣出前股數' in selected_trans else 0
        needs_fix = is_sell and has_cost and (pd.isna(shares_before_val) or shares_before_val <= 0)

        if needs_fix:
            st.warning("⚠️ 此記錄缺少「賣出前股數」，請補填後儲存")

        with st.expander("📝 編輯記錄", expanded=needs_fix):
            with st.form(key='edit_trans_form'):
                edit_cols = st.columns(2)

                with edit_cols[0]:
                    edit_date = st.date_input("日期", value=pd.to_datetime(selected_trans['日期']).date(), key='edit_date')
                    edit_name = st.selectbox("姓名", ['藍景堂', '藍柏凱'],
                                            index=['藍景堂', '藍柏凱'].index(selected_trans['姓名']) if selected_trans['姓名'] in ['藍景堂', '藍柏凱'] else 0,
                                            key='edit_name')

                    # 機構下拉選單
                    current_broker = selected_trans.get('機構', '') or ''
                    broker_options = [''] + config.get('選項設定', {}).get('機構', [])
                    # 如果當前機構不在選項中，加入選項
                    if current_broker and current_broker not in broker_options:
                        broker_options.append(current_broker)
                    broker_options.append('其他（自訂）')
                    broker_index = broker_options.index(current_broker) if current_broker in broker_options else 0
                    edit_broker_select = st.selectbox("機構", broker_options, index=broker_index, key='edit_broker_select')
                    if edit_broker_select == '其他（自訂）':
                        edit_broker = st.text_input("自訂機構", value='', key='edit_broker_custom', placeholder='輸入機構名稱')
                    else:
                        edit_broker = edit_broker_select

                    edit_code = st.text_input("代號", value=selected_trans['代號'], key='edit_code')
                    edit_stock_name = st.text_input("股票名稱", value=selected_trans.get('股票名稱', '') or '', key='edit_stock_name')

                with edit_cols[1]:
                    edit_type = st.selectbox("交易類型", ['買入', '賣出'],
                                            index=['買入', '賣出'].index(selected_trans['交易類型']) if selected_trans['交易類型'] in ['買入', '賣出'] else 0,
                                            key='edit_type')
                    edit_shares = st.number_input("股數", value=float(selected_trans['股數']), min_value=0.0, step=100.0, key='edit_shares')
                    edit_price = st.number_input("價格（單價）", value=float(selected_trans.get('價格', 0) or 0), min_value=0.0, step=0.1, key='edit_price', format="%.4f")
                    # 計算價金預設值
                    calculated_edit_amount = edit_shares * edit_price
                    edit_amount_input = st.number_input("價金（總金額）", value=float(selected_trans['價金']), min_value=0.0, step=1000.0, key='edit_amount',
                                                        help="留空或輸入0則自動計算：股數 × 價格")
                    edit_amount = edit_amount_input if edit_amount_input > 0 else calculated_edit_amount
                    if edit_amount_input == 0 and calculated_edit_amount > 0:
                        st.caption(f"💵 自動計算價金：{calculated_edit_amount:,.2f}")
                    edit_fee = st.number_input("手續費", value=float(selected_trans.get('手續費', 0) or 0), min_value=0.0, step=1.0, key='edit_fee')
                    edit_tax = st.number_input("交易稅", value=float(selected_trans.get('交易稅', 0) or 0), min_value=0.0, step=1.0, key='edit_tax')

                # 賣出專用欄位
                if edit_type == '賣出':
                    st.write("**賣出盈虧計算欄位**")
                    cost_cols = st.columns(2)
                    with cost_cols[0]:
                        edit_holding_cost = st.number_input(
                            "持有成本（賣出前總成本）",
                            value=float(selected_trans.get('持有成本', 0) or 0),
                            min_value=0.0,
                            step=1000.0,
                            key='edit_holding_cost',
                            help="賣出前的總持有成本"
                        )
                    with cost_cols[1]:
                        edit_shares_before = st.number_input(
                            "賣出前股數",
                            value=float(shares_before_val if pd.notna(shares_before_val) else 0),
                            min_value=0.0,
                            step=100.0,
                            key='edit_shares_before',
                            help="賣出前的總股數（用於計算平均成本）"
                        )

                    # 顯示計算結果預覽
                    if edit_shares_before > 0 and edit_holding_cost > 0:
                        avg_cost = edit_holding_cost / edit_shares_before
                        sell_cost = edit_shares * avg_cost
                        profit = edit_amount - sell_cost - edit_fee - edit_tax
                        st.info(f"預估盈虧: 平均成本 {avg_cost:,.2f} × {edit_shares:,.0f}股 = {sell_cost:,.0f}，盈虧 = {profit:,.0f}")
                else:
                    # 買入時：持有成本 = 價金 * 匯率 + 手續費
                    edit_rate = selected_trans.get('匯率', 1) or 1
                    edit_holding_cost = edit_amount * edit_rate + edit_fee
                    edit_shares_before = 0
                    st.caption(f"💰 持有成本：{edit_holding_cost:,.2f}（價金 {edit_amount:,.2f} × 匯率 {edit_rate} + 手續費 {edit_fee:,.2f}）")

                edit_note = st.text_input("備註", value=selected_trans.get('備註', '') or '', key='edit_note')
                edit_regular_investment = st.checkbox("定期定額", value=bool(selected_trans.get('定期定額', 0)), key='edit_regular_investment')

                btn_cols = st.columns(2)
                with btn_cols[0]:
                    save_btn = st.form_submit_button("💾 儲存修改", use_container_width=True, type="primary")
                with btn_cols[1]:
                    delete_btn = st.form_submit_button("🗑️ 刪除記錄", use_container_width=True)

                if save_btn:
                    update_stock_transaction(selected_trans_id, {
                        '日期': edit_date.strftime('%Y-%m-%d'),
                        '姓名': edit_name,
                        '機構': edit_broker,
                        '代號': edit_code,
                        '股票名稱': edit_stock_name,
                        '交易類型': edit_type,
                        '股數': edit_shares,
                        '價格': edit_price,
                        '價金': edit_amount,
                        '幣種': selected_trans.get('幣種', '臺幣'),
                        '匯率': selected_trans.get('匯率', 1),
                        '手續費': edit_fee,
                        '交易稅': edit_tax,
                        '持有成本': edit_holding_cost,
                        '賣出前股數': edit_shares_before,
                        '定期定額': edit_regular_investment,
                        '備註': edit_note
                    })
                    st.success("記錄已更新")
                    st.rerun()

                if delete_btn:
                    delete_stock_transaction(selected_trans_id)
                    st.success("記錄已刪除")
                    st.rerun()


def show_realized_profit_loss_tab(config):
    """已實現盈虧 Tab - 顯示賣出交易的盈虧分析圖表"""
    st.subheader("💵 已實現盈虧分析")
    st.write("分析賣出股票的已實現損益")

    # 載入所有交易記錄
    all_trans = load_stock_transactions()

    if all_trans.empty:
        st.info("目前沒有交易記錄")
        return

    # 篩選賣出交易
    sell_trans = all_trans[all_trans['交易類型'] == '賣出'].copy()

    if sell_trans.empty:
        st.info("目前沒有賣出交易記錄")
        return

    # 計算盈虧：盈虧 = 價金 - (賣出股數 × 平均成本) - 手續費 - 交易稅
    pnl_problem_count = 0
    def calc_sell_profit(row):
        nonlocal pnl_problem_count
        if pd.isna(row['持有成本']) or row['持有成本'] <= 0:
            return 0

        shares_before = row.get('賣出前股數', 0) if '賣出前股數' in row else 0
        if pd.notna(shares_before) and shares_before > 0:
            avg_cost = row['持有成本'] / shares_before
            sell_cost = row['股數'] * avg_cost
            return row['價金'] - sell_cost - row['手續費'] - row['交易稅']
        else:
            pnl_problem_count += 1
            return 0

    def calc_return_rate(row):
        if pd.isna(row['持有成本']) or row['持有成本'] <= 0:
            return 0
        shares_before = row.get('賣出前股數', 0) if '賣出前股數' in row else 0
        if pd.notna(shares_before) and shares_before > 0:
            avg_cost = row['持有成本'] / shares_before
            sell_cost = row['股數'] * avg_cost
            return (row['盈虧'] / sell_cost * 100) if sell_cost > 0 else 0
        return 0

    sell_trans['盈虧'] = sell_trans.apply(calc_sell_profit, axis=1)
    sell_trans['報酬率'] = sell_trans.apply(calc_return_rate, axis=1)

    # 顯示有問題的記錄
    if pnl_problem_count > 0:
        st.warning(f"⚠️ 發現 {pnl_problem_count} 筆舊記錄缺少「賣出前股數」，盈虧計算已排除。請至「交易記錄」頁籤修正。")

    # 篩選條件
    filter_col1, filter_col2, filter_col3 = st.columns(3)
    with filter_col1:
        pnl_filter_name = st.selectbox("姓名", ['全部', '藍景堂', '藍柏凱'], key='pnl_filter_name')
    with filter_col2:
        years = sorted(sell_trans['日期'].dt.year.unique(), reverse=True)
        year_options = ['全部'] + [str(y) for y in years]
        pnl_filter_year = st.selectbox("年度", year_options, key='pnl_filter_year')
    with filter_col3:
        stock_options = ['全部'] + sorted(sell_trans['股票名稱'].unique().tolist())
        pnl_filter_stock = st.selectbox("股票", stock_options, key='pnl_filter_stock')

    # 套用篩選
    filtered_trans = sell_trans.copy()
    if pnl_filter_name != '全部':
        filtered_trans = filtered_trans[filtered_trans['姓名'] == pnl_filter_name]
    if pnl_filter_year != '全部':
        filtered_trans = filtered_trans[filtered_trans['日期'].dt.year == int(pnl_filter_year)]
    if pnl_filter_stock != '全部':
        filtered_trans = filtered_trans[filtered_trans['股票名稱'] == pnl_filter_stock]

    if filtered_trans.empty:
        st.warning("篩選條件下沒有賣出記錄")
        return

    # ===== 總覽指標 =====
    total_profit = filtered_trans['盈虧'].sum()
    total_sell_amount = filtered_trans['價金'].sum()
    total_cost = filtered_trans['持有成本'].sum()
    avg_return_rate = (total_profit / total_cost * 100) if total_cost > 0 else 0
    win_count = len(filtered_trans[filtered_trans['盈虧'] > 0])
    loss_count = len(filtered_trans[filtered_trans['盈虧'] < 0])
    win_rate = (win_count / len(filtered_trans) * 100) if len(filtered_trans) > 0 else 0

    st.write("**📊 總覽指標**")
    metric_col1, metric_col2, metric_col3, metric_col4 = st.columns(4)
    with metric_col1:
        delta_color = "normal" if total_profit >= 0 else "inverse"
        st.metric("已實現損益", f"${total_profit:+,.0f}",
                 delta=f"{'獲利' if total_profit >= 0 else '虧損'}",
                 delta_color=delta_color)
    with metric_col2:
        st.metric("平均報酬率", f"{avg_return_rate:+.1f}%",
                 delta=f"{len(filtered_trans)} 筆交易",
                 delta_color="off")
    with metric_col3:
        st.metric("勝率", f"{win_rate:.1f}%",
                 delta=f"🔴{win_count} 勝 🟢{loss_count} 敗",
                 delta_color="off")
    with metric_col4:
        st.metric("賣出總額", f"${total_sell_amount:,.0f}",
                 delta=f"成本 ${total_cost:,.0f}",
                 delta_color="off")

    st.divider()

    # ===== 圖表區 =====
    chart_col1, chart_col2 = st.columns(2)

    with chart_col1:
        # 各股票盈虧長條圖
        st.write("**📊 各股票盈虧**")
        stock_pnl = filtered_trans.groupby('股票名稱').agg({
            '盈虧': 'sum',
            '價金': 'sum',
            '持有成本': 'sum'
        }).reset_index()
        stock_pnl = stock_pnl.sort_values('盈虧', ascending=True)

        colors = ['#FF4136' if x >= 0 else '#2ECC40' for x in stock_pnl['盈虧']]
        fig_stock = go.Figure(go.Bar(
            y=stock_pnl['股票名稱'],
            x=stock_pnl['盈虧'],
            orientation='h',
            marker_color=colors,
            text=[f"{'+' if x >= 0 else ''}{x:,.0f}" for x in stock_pnl['盈虧']],
            textposition='outside'
        ))
        fig_stock.update_layout(
            height=max(300, len(stock_pnl) * 35),
            xaxis_title="盈虧 (NT$)",
            showlegend=False
        )
        fig_stock.update_xaxes(tickformat=',')
        st.plotly_chart(fig_stock, use_container_width=True)

    with chart_col2:
        # 盈虧圓餅圖
        st.write("**🥧 盈虧分布**")
        profit_sum = filtered_trans[filtered_trans['盈虧'] > 0]['盈虧'].sum()
        loss_sum = abs(filtered_trans[filtered_trans['盈虧'] < 0]['盈虧'].sum())

        if profit_sum > 0 or loss_sum > 0:
            fig_pie = go.Figure(go.Pie(
                labels=['獲利', '虧損'],
                values=[profit_sum, loss_sum],
                marker_colors=['#FF4136', '#2ECC40'],
                textinfo='label+percent+value',
                texttemplate='%{label}<br>%{percent:.1%}<br>$%{value:,.0f}',
                hole=0.4
            ))
            fig_pie.update_layout(height=300, showlegend=False)
            st.plotly_chart(fig_pie, use_container_width=True)
        else:
            st.info("無盈虧數據")

    # ===== 月度盈虧趨勢 =====
    st.write("**📈 月度盈虧趨勢**")
    filtered_trans['年月'] = filtered_trans['日期'].dt.to_period('M').astype(str)
    monthly_pnl = filtered_trans.groupby('年月')['盈虧'].sum().reset_index()
    monthly_pnl['累積盈虧'] = monthly_pnl['盈虧'].cumsum()

    fig_trend = go.Figure()

    # 月度盈虧長條圖
    colors = ['#FF4136' if x >= 0 else '#2ECC40' for x in monthly_pnl['盈虧']]
    fig_trend.add_trace(go.Bar(
        name='月度盈虧',
        x=monthly_pnl['年月'],
        y=monthly_pnl['盈虧'],
        marker_color=colors,
        text=[f"{x:+,.0f}" for x in monthly_pnl['盈虧']],
        textposition='outside'
    ))

    # 累積盈虧折線圖
    fig_trend.add_trace(go.Scatter(
        name='累積盈虧',
        x=monthly_pnl['年月'],
        y=monthly_pnl['累積盈虧'],
        mode='lines+markers',
        line=dict(color='#0074D9', width=2),
        marker=dict(size=8),
        yaxis='y2'
    ))

    fig_trend.update_layout(
        height=350,
        xaxis_title="月份",
        yaxis=dict(title="月度盈虧 (NT$)", tickformat=','),
        yaxis2=dict(title="累積盈虧 (NT$)", overlaying='y', side='right', tickformat=','),
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="center", x=0.5),
        barmode='group'
    )
    st.plotly_chart(fig_trend, use_container_width=True)

    # ===== 詳細交易列表 =====
    st.divider()
    st.write("**📋 賣出交易明細**")

    display_df = filtered_trans[['日期', '姓名', '股票名稱', '代號', '股數', '價金', '持有成本', '手續費', '交易稅', '盈虧', '報酬率']].copy()
    display_df['日期'] = display_df['日期'].dt.strftime('%Y-%m-%d')
    display_df = display_df.sort_values('日期', ascending=False)

    format_dict = {
        '股數': '{:,.0f}',
        '價金': '${:,.0f}',
        '持有成本': '${:,.0f}',
        '手續費': '{:,.0f}',
        '交易稅': '{:,.0f}',
        '盈虧': '{:+,.0f}',
        '報酬率': '{:+.1f}%'
    }

    def style_pnl(val):
        if isinstance(val, (int, float)):
            if val > 0:
                return 'color: red; font-weight: bold'
            elif val < 0:
                return 'color: green'
        return ''

    styled_df = display_df.style.format(format_dict, na_rep='-').map(
        style_pnl, subset=['盈虧', '報酬率']
    )
    st.dataframe(styled_df, hide_index=True, use_container_width=True)

    st.caption("💡 紅色=獲利，綠色=虧損（臺股習慣）")


def show_closing_price_management(config):
    """收盤價維護 Tab"""
    st.subheader("💰 收盤價維護")
    st.write("管理每日股票收盤價，支持手動輸入和 Yahoo Finance 自動獲取")

    stock_meta = load_stock_metadata(include_closed=False)

    if stock_meta.empty:
        st.warning("請先在「股票設定」新增股票基本資料")
        return

    # 自動從 Yahoo Finance 獲取
    with st.expander("📡 從 Yahoo Finance 獲取收盤價", expanded=True):
        col1, col2 = st.columns(2)
        with col1:
            yahoo_date = st.date_input("價格日期", value=datetime.now(), key='yahoo_fetch_date')
        with col2:
            fetch_codes = st.multiselect("選擇股票", stock_meta['代號'].tolist(),
                                          default=stock_meta[stock_meta['自動更新'].fillna(1) != 0]['代號'].tolist() if '自動更新' in stock_meta.columns else stock_meta['代號'].tolist(),
                                          key='yahoo_fetch_codes')

        if st.button("🔍 獲取價格", key='fetch_yahoo_btn'):
            if fetch_codes:
                target_date = datetime.combine(yahoo_date, datetime.min.time())
                with st.spinner("正在從 Yahoo Finance 獲取價格..."):
                    results = []
                    for code in fetch_codes:
                        stock_info = stock_meta[stock_meta['代號'] == code].iloc[0]
                        market = stock_info.get('股市', 'TW')
                        price = fetch_yahoo_stock_price(code, market, target_date)
                        results.append({
                            '代號': code,
                            '股票名稱': stock_info['股票名稱'],
                            '股市': market,
                            '收盤價': price,
                            '狀態': '✅ 成功' if price else '❌ 失敗'
                        })

                    st.session_state['yahoo_fetch_results'] = results
                    st.session_state['yahoo_fetch_result_date'] = yahoo_date.strftime('%Y-%m-%d')

        if 'yahoo_fetch_results' in st.session_state and st.session_state['yahoo_fetch_results']:
            results_df = pd.DataFrame(st.session_state['yahoo_fetch_results'])
            st.dataframe(results_df, hide_index=True, use_container_width=True)

            successful = [r for r in st.session_state['yahoo_fetch_results'] if r['收盤價']]
            if successful and st.button(f"💾 儲存 {len(successful)} 筆收盤價", key='save_yahoo_prices', type='primary'):
                fetch_date = st.session_state['yahoo_fetch_result_date']
                for r in successful:
                    save_closing_price(r['代號'], fetch_date, r['收盤價'], 'yahoo')
                st.success(f"已儲存 {len(successful)} 筆收盤價")
                del st.session_state['yahoo_fetch_results']
                del st.session_state['yahoo_fetch_result_date']
                st.rerun()

    st.divider()

    # 收盤價補全功能
    with st.expander("🔄 收盤價補全", expanded=False):
        st.write("檢查每支股票從建立日期到今天的收盤價缺漏，自動從 Yahoo Finance 補全")

        if stock_meta.empty:
            st.info("尚無股票資料")
        else:
            # 獲取所有初始持倉的基準日期
            initial_holdings = load_stock_initial_holdings()

            # 獲取所有交易記錄
            all_transactions = load_stock_transactions()

            # 獲取現有收盤價資料
            all_prices = load_daily_prices()

            today = datetime.now().strftime('%Y-%m-%d')
            missing_info = []

            # 以 stock_meta 為主，遍歷所有股票
            for _, meta_row in stock_meta.iterrows():
                code = meta_row['代號']
                stock_name = meta_row['股票名稱']
                market = meta_row.get('股市', 'TW')

                # 獲取自動更新狀態
                if '自動更新' in stock_meta.columns:
                    auto_update_val = meta_row['自動更新']
                    # 自動更新：NULL/NaN/1 = 啟用，0 = 停用
                    if pd.isna(auto_update_val):
                        is_auto_update = True
                    else:
                        # 轉換為數值比較，確保正確判斷
                        try:
                            is_auto_update = float(auto_update_val) != 0
                        except (ValueError, TypeError):
                            is_auto_update = True
                else:
                    is_auto_update = True

                # 從多個來源查找最早日期
                start_date = None

                # 1. 從初始持倉查找
                if not initial_holdings.empty:
                    init_rows = initial_holdings[initial_holdings['代號'] == code]
                    if not init_rows.empty:
                        start_date = init_rows['基準日期'].min()

                # 2. 從交易記錄查找
                if not all_transactions.empty:
                    trans_rows = all_transactions[all_transactions['代號'] == code]
                    if not trans_rows.empty:
                        trans_min = trans_rows['日期'].min()
                        if isinstance(trans_min, pd.Timestamp):
                            trans_min = trans_min.strftime('%Y-%m-%d')
                        if start_date is None or trans_min < start_date:
                            start_date = trans_min

                # 3. 從現有收盤價查找
                if not all_prices.empty:
                    price_rows = all_prices[all_prices['代號'] == code]
                    if not price_rows.empty:
                        price_min = price_rows['日期'].min()
                        if start_date is None or price_min < start_date:
                            start_date = price_min

                # 4. 使用 stock_metadata 的 created_at 作為後備
                if start_date is None:
                    created_at = meta_row.get('created_at')
                    if created_at:
                        if isinstance(created_at, str):
                            # 處理 "YYYY-MM-DD HH:MM:SS" 格式
                            start_date = created_at.split(' ')[0] if ' ' in created_at else created_at
                        elif hasattr(created_at, 'strftime'):
                            start_date = created_at.strftime('%Y-%m-%d')

                # 5. 最後後備：使用今天作為開始日期
                if start_date is None:
                    start_date = today

                # 生成應有的交易日列表（簡化：排除週末）
                start_dt = datetime.strptime(start_date, '%Y-%m-%d')
                end_dt = datetime.now()

                # 檢查該股票的收盤價記錄（只計算 start_date 到今天的範圍）
                stock_prices = all_prices[all_prices['代號'] == code] if not all_prices.empty else pd.DataFrame()
                if not stock_prices.empty:
                    # 過濾只在 start_date 到今天範圍內的價格
                    stock_prices = stock_prices[
                        (stock_prices['日期'] >= start_date) &
                        (stock_prices['日期'] <= end_dt.strftime('%Y-%m-%d'))
                    ]
                existing_dates = set(stock_prices['日期'].tolist()) if not stock_prices.empty else set()

                # 計算缺漏的交易日
                total_days = 0
                missing_count = 0
                current = start_dt
                while current <= end_dt:
                    if current.weekday() < 5:  # 週一到週五
                        total_days += 1
                        date_str = current.strftime('%Y-%m-%d')
                        if date_str not in existing_dates:
                            missing_count += 1
                    current += timedelta(days=1)

                existing_count = len(existing_dates)

                # 取得 created_at 作為建立日期
                created_at = meta_row.get('created_at')
                if created_at:
                    if isinstance(created_at, str):
                        created_date = created_at.split(' ')[0] if ' ' in created_at else created_at
                    elif hasattr(created_at, 'strftime'):
                        created_date = created_at.strftime('%Y-%m-%d')
                    else:
                        created_date = str(created_at)
                else:
                    created_date = '-'

                missing_info.append({
                    '代號': code,
                    '股票名稱': stock_name,
                    '股市': market,
                    '自動更新': '✅' if is_auto_update else '❌',
                    '建立日期': created_date,
                    '起始日期': start_date,
                    '預估交易日': total_days,
                    '已有記錄': existing_count,
                    '缺漏估計': missing_count,
                    '_auto_update': is_auto_update  # 內部使用
                })

            missing_df = pd.DataFrame(missing_info)

            if missing_df.empty:
                st.info("沒有找到任何股票的建立日期記錄（請先設定初始持倉或新增交易記錄）")
            else:
                # 顯示缺漏摘要（不顯示內部欄位）
                st.write("**收盤價缺漏摘要**")
                display_cols = ['代號', '股票名稱', '股市', '自動更新', '建立日期', '起始日期', '預估交易日', '已有記錄', '缺漏估計']
                st.dataframe(missing_df[display_cols], hide_index=True, use_container_width=True)

                # 一鍵補全所有股票（只處理自動更新的股票）
                stocks_with_missing = missing_df[missing_df['缺漏估計'] > 0].copy()
                # 過濾自動更新的股票（排除 False, 0, '0'）
                auto_update_stocks = stocks_with_missing[~stocks_with_missing['_auto_update'].isin([False, 0, '0'])]

                # 顯示統計
                st.caption(f"總股票: {len(missing_df)} | 有缺漏: {len(stocks_with_missing)} | 自動更新且有缺漏: {len(auto_update_stocks)}")

                if not auto_update_stocks.empty:
                    total_missing = int(auto_update_stocks['缺漏估計'].sum())
                    st.write(f"**可補全股票: {len(auto_update_stocks)} 支，預估缺漏: {total_missing:,} 筆**")

                    if st.button(f"🔄 一鍵補全所有收盤價", key='fill_all_missing', type='primary'):
                        selected_fill_codes = auto_update_stocks['代號'].tolist()
                    else:
                        selected_fill_codes = []
                else:
                    st.success("✅ 所有自動更新股票的收盤價都已完整，無需補全")
                    selected_fill_codes = []

                if selected_fill_codes:
                    progress_bar = st.progress(0)
                    status_text = st.empty()

                    total_filled = 0
                    total_failed = 0
                    fill_results = []

                    for idx, code in enumerate(selected_fill_codes):
                        status_text.text(f"正在處理 {code}...")
                        progress_bar.progress((idx + 1) / len(selected_fill_codes))

                        # 獲取該股票資訊
                        code_info = missing_df[missing_df['代號'] == code].iloc[0]
                        start_date = code_info['起始日期']
                        market = code_info['股市']

                        # 獲取已有的收盤價日期
                        stock_prices = all_prices[all_prices['代號'] == code] if not all_prices.empty else pd.DataFrame()
                        existing_dates = set(stock_prices['日期'].tolist()) if not stock_prices.empty else set()

                        # 生成需要補全的日期列表
                        start_dt = datetime.strptime(start_date, '%Y-%m-%d')
                        end_dt = datetime.now()
                        dates_to_fetch = []

                        current = start_dt
                        while current <= end_dt:
                            if current.weekday() < 5:  # 週一到週五
                                date_str = current.strftime('%Y-%m-%d')
                                if date_str not in existing_dates:
                                    dates_to_fetch.append(current)
                            current += timedelta(days=1)

                        # 批次從 Yahoo Finance 獲取（使用日期範圍）
                        if dates_to_fetch:
                            try:
                                # 構建 Yahoo 股票代號
                                market_upper = market.upper() if market else 'TW'
                                if market_upper in ['TW', 'TPE', '台股']:
                                    yahoo_symbol = f"{code}.TW"
                                elif market_upper in ['HK', '港股']:
                                    yahoo_symbol = f"{code}.HK"
                                elif market_upper in ['CN', '陸股', 'SS', 'SZ']:
                                    yahoo_symbol = f"{code}.SS"
                                elif market_upper in ['JP', '日股', 'TSE']:
                                    yahoo_symbol = f"{code}.T"
                                else:
                                    yahoo_symbol = code

                                ticker = yf.Ticker(yahoo_symbol)
                                hist = ticker.history(start=start_dt, end=end_dt + timedelta(days=1))

                                if not hist.empty:
                                    filled_count = 0
                                    for fetch_date in dates_to_fetch:
                                        date_str = fetch_date.strftime('%Y-%m-%d')
                                        # 尋找對應日期的收盤價
                                        matching = hist[hist.index.strftime('%Y-%m-%d') == date_str]
                                        if not matching.empty:
                                            close_price = matching['Close'].iloc[0]
                                            if close_price and close_price > 0:
                                                save_closing_price(code, date_str, float(close_price), 'yahoo_fill')
                                                filled_count += 1

                                    total_filled += filled_count
                                    fill_results.append({
                                        '代號': code,
                                        '股票名稱': code_info['股票名稱'],
                                        '補全筆數': filled_count,
                                        '狀態': '✅ 成功'
                                    })
                                else:
                                    total_failed += 1
                                    fill_results.append({
                                        '代號': code,
                                        '股票名稱': code_info['股票名稱'],
                                        '補全筆數': 0,
                                        '狀態': '❌ 無資料'
                                    })

                            except Exception as e:
                                total_failed += 1
                                fill_results.append({
                                    '代號': code,
                                    '股票名稱': code_info['股票名稱'],
                                    '補全筆數': 0,
                                    '狀態': f'❌ 錯誤: {str(e)[:30]}'
                                })

                    progress_bar.progress(1.0)
                    status_text.text("補全完成！")

                    # 顯示結果
                    st.success(f"補全完成！共補全 {total_filled} 筆收盤價")

                    if fill_results:
                        st.write("**補全結果**")
                        st.dataframe(pd.DataFrame(fill_results), hide_index=True, use_container_width=True)

                    st.rerun()

    st.divider()

    # 手動輸入
    with st.expander("✏️ 手動輸入收盤價", expanded=False):
        col1, col2, col3, col4 = st.columns([2, 2, 2, 1])
        with col1:
            manual_code = st.selectbox("股票", stock_meta['代號'].tolist(), key='manual_price_code')
        with col2:
            manual_date = st.date_input("日期", value=datetime.now(), key='manual_price_date')
        with col3:
            manual_price = st.number_input("收盤價", min_value=0.0, step=0.01, key='manual_price_value')
        with col4:
            st.write("")
            if st.button("💾 儲存", key='save_manual_price'):
                if manual_price > 0:
                    save_closing_price(manual_code, manual_date.strftime('%Y-%m-%d'), manual_price, 'manual')
                    st.success("收盤價已儲存")
                    st.rerun()

    # 收盤價歷史
    st.divider()
    st.write("**收盤價歷史記錄**")

    col1, col2 = st.columns(2)
    with col1:
        # 建立股票選項：股票名稱 (代號)
        history_stock_options = ['全部'] + [f"{row['股票名稱']} ({row['代號']})" for _, row in stock_meta.iterrows()]
        selected_history_stock = st.selectbox("選擇股票", history_stock_options, key='history_price_code')
        # 從選擇中取得代號
        if selected_history_stock == '全部':
            history_code = None
        else:
            history_code = selected_history_stock.split('(')[-1].replace(')', '')
    with col2:
        history_days = st.selectbox("顯示天數", [30, 60, 90, 180, 365], key='history_price_days')

    start_date = (datetime.now() - timedelta(days=history_days)).strftime('%Y-%m-%d')
    prices_df = load_daily_prices(
        code=history_code,
        start_date=start_date
    )

    if prices_df.empty:
        st.info("尚無收盤價記錄")
    else:
        # 建立代號到股票名稱的對照表
        code_to_name = dict(zip(stock_meta['代號'], stock_meta['股票名稱']))

        display_prices = prices_df[['代號', '日期', '收盤價', '來源']].copy()
        display_prices.insert(1, '股票名稱', display_prices['代號'].map(code_to_name))
        display_prices['收盤價'] = display_prices['收盤價'].apply(lambda x: f"{x:,.2f}")
        st.dataframe(display_prices, hide_index=True, use_container_width=True)


def show_decision_analysis_tab(config):
    """決策分析 Tab - 以股票分組顯示全部分析"""
    st.subheader("🔍 交易決策分析")
    st.write("復盤過去的買賣決策，分析交易對投資組合的影響")

    trans_df = load_stock_transactions()

    if trans_df.empty:
        st.info("尚無交易記錄，請先新增交易")
        return

    # 篩選條件 - 級聯過濾
    col1, col2 = st.columns(2)

    # 第一層：姓名
    with col1:
        analysis_name = st.selectbox("篩選姓名", ['全部'] + trans_df['姓名'].unique().tolist(), key='analysis_name')

    # 根據姓名篩選可用的股票
    analysis_for_stock = trans_df.copy()
    if analysis_name != '全部':
        analysis_for_stock = analysis_for_stock[analysis_for_stock['姓名'] == analysis_name]

    # 第二層：股票（顯示股票名稱）
    with col2:
        if not analysis_for_stock.empty:
            stock_options = ['全部'] + [f"{row['股票名稱']} ({row['代號']})" for _, row in analysis_for_stock.drop_duplicates(subset=['代號']).iterrows()]
            analysis_stock = st.selectbox("篩選股票", stock_options, key='analysis_code')
            if analysis_stock != '全部':
                analysis_code = analysis_stock.split('(')[-1].replace(')', '')
            else:
                analysis_code = '全部'
        else:
            analysis_code = '全部'
            st.selectbox("篩選股票", ['全部'], key='analysis_code', disabled=True)

    # 套用最終篩選
    filtered_trans = trans_df.copy()
    if analysis_name != '全部':
        filtered_trans = filtered_trans[filtered_trans['姓名'] == analysis_name]
    if analysis_code != '全部':
        filtered_trans = filtered_trans[filtered_trans['代號'] == analysis_code]

    # 排除「更新」類型，只分析買入和賣出
    filtered_trans = filtered_trans[filtered_trans['交易類型'].isin(['買入', '賣出'])]

    if filtered_trans.empty:
        st.info("該條件下無買入/賣出交易記錄")
        return

    # 分析所有交易並快取結果
    if 'all_analysis_results' not in st.session_state:
        st.session_state.all_analysis_results = {}

    # 按股票分組
    grouped = filtered_trans.groupby(['代號', '股票名稱'])

    # 統計摘要
    total_correct = 0
    total_review = 0
    total_profit = 0
    total_loss = 0

    all_results_by_stock = {}

    for (code, name), group in grouped:
        stock_results = []
        for _, row in group.iterrows():
            trans_id = int(row['id'])
            # 使用快取或重新分析
            if trans_id not in st.session_state.all_analysis_results:
                try:
                    result = analyze_transaction_impact(trans_id)
                    if result:
                        st.session_state.all_analysis_results[trans_id] = result
                except Exception as e:
                    print(f"分析交易 {trans_id} 時發生錯誤: {e}")
                    continue

            if trans_id in st.session_state.all_analysis_results:
                stock_results.append(st.session_state.all_analysis_results[trans_id])

        if stock_results:
            all_results_by_stock[(code, name)] = stock_results
            # 計算統計
            for r in stock_results:
                if r['決策評價'] == '正確':
                    total_correct += 1
                else:
                    total_review += 1
                if r['交易損益'] >= 0:
                    total_profit += r['交易損益']
                else:
                    total_loss += abs(r['交易損益'])

    # 顯示總覽統計
    st.divider()
    st.write("**決策總覽**")
    col1, col2, col3, col4 = st.columns(4)
    total_trans = total_correct + total_review
    correct_rate = (total_correct / total_trans * 100) if total_trans > 0 else 0
    col1.metric("交易筆數", f"{total_trans}")
    col2.metric("正確決策", f"{total_correct}", delta=f"{correct_rate:.0f}%")
    col3.metric("帳面獲利", f"NT$ {total_profit:,.0f}")
    col4.metric("帳面虧損", f"NT$ {total_loss:,.0f}")

    st.divider()

    # 按股票分組顯示
    for (code, name), results in all_results_by_stock.items():
        # 計算該股票的統計
        stock_correct = sum(1 for r in results if r['決策評價'] == '正確')
        stock_total = len(results)
        stock_profit = sum(r['交易損益'] for r in results if r['交易損益'] >= 0)
        stock_loss = sum(abs(r['交易損益']) for r in results if r['交易損益'] < 0)
        net_profit = stock_profit - stock_loss
        current_price = results[0]['當前股價'] if results else 0

        # 股票標題 - 使用 expander (紅賺綠賠)
        profit_indicator = "🔴" if net_profit >= 0 else "🟢"
        with st.expander(f"{profit_indicator} **{name}** ({code}) - 現價 {current_price:,.2f} | {stock_correct}/{stock_total} 正確 | 淨損益 NT$ {net_profit:,.0f}", expanded=True):

            # 該股票的交易列表
            for result in sorted(results, key=lambda x: x['交易日期'], reverse=True):
                交易損益 = result['交易損益']
                trans_type = result['交易類型']
                evaluation = result['決策評價']

                # 計算漲跌幅
                if result['交易單價'] > 0:
                    漲跌幅 = ((result['當前股價'] - result['交易單價']) / result['交易單價']) * 100
                else:
                    漲跌幅 = 0

                # 決策圖示
                if evaluation == '正確':
                    eval_icon = "✅"
                else:
                    eval_icon = "⚠️"

                # 交易摘要行
                trans_date = result['交易日期']
                col1, col2, col3, col4, col5 = st.columns([1.5, 1, 1.5, 1.5, 2])

                col1.write(f"**{trans_date}**")
                col2.write(f"{trans_type} {result['交易股數']:,.0f}股")
                col3.write(f"單價 {result['交易單價']:,.2f}")

                # 損益顯示 (紅賺綠賠)
                if 交易損益 >= 0:
                    col4.write(f"🔴 +{交易損益:,.0f}")
                else:
                    col4.write(f"🟢 {交易損益:,.0f}")

                # 決策評價與說明
                if trans_type == '買入':
                    if 交易損益 >= 0:
                        col5.write(f"{eval_icon} 股價漲 {漲跌幅:+.1f}%")
                    else:
                        col5.write(f"{eval_icon} 股價跌 {漲跌幅:.1f}%")
                else:
                    if 交易損益 <= 0:
                        col5.write(f"{eval_icon} 避免損失 {漲跌幅:.1f}%")
                    else:
                        col5.write(f"{eval_icon} 錯過漲幅 {漲跌幅:+.1f}%")

    # 提供重新分析按鈕
    st.divider()
    if st.button("🔄 重新分析全部", key='refresh_all_analysis'):
        st.session_state.all_analysis_results = {}
        st.rerun()


def show_performance_report_tab(config):
    """績效報告 Tab"""
    st.subheader("📈 績效報告")
    st.write("綜合績效分析與獲利摘要")

    # 獲利摘要
    st.write("**各股票獲利匯總**")

    col1, col2 = st.columns(2)
    with col1:
        report_name = st.selectbox("姓名", ['全部', '藍景堂', '藍柏凱'], key='report_name')

    summary_df = get_profit_summary_by_stock(
        name=report_name if report_name != '全部' else None
    )

    if summary_df.empty:
        st.info("尚無交易記錄")
    else:
        # 加入幣別資訊
        stock_meta = load_stock_metadata(include_closed=True)
        code_to_currency = dict(zip(stock_meta['代號'], stock_meta['幣種']))
        summary_df['幣別'] = summary_df['代號'].map(code_to_currency).fillna('臺幣')

        # 計算已實現獲利
        summary_df['已實現獲利'] = summary_df['總賣出收入'] - (summary_df['總買入成本'] * (summary_df['總賣出股數'] / summary_df['總買入股數'].replace(0, 1)))

        # 調整欄位順序，把幣別放在股票名稱後面
        cols = summary_df.columns.tolist()
        if '幣別' in cols and '股票名稱' in cols:
            cols.remove('幣別')
            name_idx = cols.index('股票名稱') + 1
            cols.insert(name_idx, '幣別')
            summary_df = summary_df[cols]

        # 格式化顯示
        display_summary = summary_df.copy()
        for col in ['總買入股數', '總賣出股數', '總買入成本', '總賣出收入']:
            if col in display_summary.columns:
                display_summary[col] = display_summary[col].apply(lambda x: f"{x:,.0f}")
        display_summary['已實現獲利'] = display_summary['已實現獲利'].apply(lambda x: f"{x:+,.0f}")

        st.dataframe(display_summary, hide_index=True, use_container_width=True)

        # 總計
        total_realized = summary_df['已實現獲利'].sum()
        st.metric("總已實現獲利", f"NT$ {total_realized:+,.0f}")


def show_ai_investment_advice_tab(config):
    """AI 投資建議 Tab"""
    st.subheader("🤖 AI 投資建議")
    st.write("使用 AI 模型分析您的持倉，提供投資建議")

    # 檢查 AI 設定
    ai_config = config.get('AI設定', {})
    provider = ai_config.get('provider', '')

    if not provider:
        st.warning("⚠️ 請先在「系統設定 > AI 設定」中設定 AI 模型")
        st.info("支援的 AI 模型：Claude、OpenAI GPT、Google Gemini、Ollama（本地）")
        return

    st.success(f"✅ 已設定 AI 模型：{provider}")

    # 選擇姓名
    col1, col2 = st.columns(2)
    with col1:
        selected_name = st.selectbox(
            "選擇要分析的持倉",
            ['全部', '藍景堂', '藍柏凱'],
            key='ai_advice_name'
        )
    with col2:
        search_news = st.checkbox("搜尋相關新聞", value=True, key='ai_search_news',
                                  help="從網路搜尋相關新聞，提供更完整的分析依據")

    # 計算今日持倉
    today = datetime.now().strftime('%Y-%m-%d')
    name_filter = selected_name if selected_name != '全部' else None
    holdings_df = calculate_all_holdings_at_date(today, name_filter)

    if holdings_df.empty:
        st.info("目前沒有持倉資料。請先設定初始持倉或新增交易記錄。")
        return

    # 顯示持倉摘要
    st.write("### 📊 持倉摘要")

    holdings_data = []
    total_cost = 0
    total_value = 0

    for _, row in holdings_df.iterrows():
        code = row['代號']
        name = row['姓名']
        stock_name = row.get('股票名稱', code)
        shares = row['股數']
        cost = row['總成本']
        currency = row.get('幣種', '臺幣')

        # 獲取收盤價
        price = get_closing_price(code, today)
        if not price:
            price = get_latest_closing_price(code)
        market_value = shares * price if price else 0

        # 匯率換算
        rate = get_rate_for_date(config, today, currency) if currency != '臺幣' else 1

        twd_cost = cost * rate
        twd_value = market_value * rate
        pnl = twd_value - twd_cost
        pnl_rate = (pnl / twd_cost * 100) if twd_cost > 0 else 0

        total_cost += twd_cost
        total_value += twd_value

        holdings_data.append({
            '代號': code,
            '股票名稱': stock_name,
            '姓名': name,
            '股數': shares,
            '總成本': twd_cost,
            '現價': price or 0,
            '市值': twd_value,
            '損益': pnl,
            '損益率': pnl_rate
        })

    # 顯示摘要表格
    summary_df = pd.DataFrame(holdings_data)
    display_df = summary_df.copy()
    display_df['股數'] = display_df['股數'].apply(lambda x: f"{x:,.0f}")
    display_df['總成本'] = display_df['總成本'].apply(lambda x: f"{x:,.0f}")
    display_df['現價'] = display_df['現價'].apply(lambda x: f"{x:,.2f}")
    display_df['市值'] = display_df['市值'].apply(lambda x: f"{x:,.0f}")
    display_df['損益'] = display_df['損益'].apply(lambda x: f"{x:+,.0f}")
    display_df['損益率'] = display_df['損益率'].apply(lambda x: f"{x:+.1f}%")

    st.dataframe(display_df, hide_index=True, use_container_width=True)

    # 顯示總計
    total_pnl = total_value - total_cost
    total_pnl_rate = (total_pnl / total_cost * 100) if total_cost > 0 else 0

    col1, col2, col3, col4 = st.columns(4)
    with col1:
        st.metric("總成本", f"NT$ {total_cost:,.0f}")
    with col2:
        st.metric("總市值", f"NT$ {total_value:,.0f}")
    with col3:
        st.metric("總損益", f"NT$ {total_pnl:+,.0f}")
    with col4:
        pnl_color = "🔴" if total_pnl >= 0 else "🟢"
        st.metric("損益率", f"{pnl_color} {total_pnl_rate:+.1f}%")

    st.divider()

    # 生成 AI 建議
    if st.button("🤖 生成 AI 投資建議", type="primary", use_container_width=True):
        with st.spinner("正在分析持倉資料並生成投資建議...這可能需要 30-60 秒..."):
            advice = generate_investment_advice(config, holdings_data, search_news)

        st.write("### 📝 AI 投資建議")
        st.markdown(advice)

        # 提供下載選項
        st.download_button(
            label="📥 下載建議報告",
            data=advice,
            file_name=f"investment_advice_{today}.md",
            mime="text/markdown"
        )

    # 顯示 AI 設定資訊
    with st.expander("ℹ️ AI 設定資訊"):
        st.write(f"**AI 提供者:** {provider}")
        if provider == 'Claude (Anthropic)':
            st.write(f"**模型:** {ai_config.get('claude_model', 'claude-sonnet-4-20250514')}")
        elif provider == 'OpenAI (GPT)':
            st.write(f"**模型:** {ai_config.get('openai_model', 'gpt-4o')}")
        elif provider == 'Google (Gemini)':
            st.write(f"**模型:** {ai_config.get('gemini_model', 'gemini-1.5-pro')}")
        elif provider == 'Ollama (本地)':
            st.write(f"**URL:** {ai_config.get('ollama_url', 'http://localhost:11434')}")
            st.write(f"**模型:** {ai_config.get('ollama_model', 'llama3.1')}")


def show_stock_settings_tab(config):
    """股票設定 Tab"""
    st.subheader("⚙️ 股票設定")

    tab_active, tab_closed, tab_initial = st.tabs(["啟用中股票", "已結清股票", "初始持倉"])

    with tab_active:
        stock_metadata = load_stock_metadata(include_closed=False)

        # 新增
        with st.form("add_stock_meta"):
            st.write("**新增股票**")
            col1, col2, col3, col4, col5 = st.columns([1, 1, 1, 1, 1])
            with col1:
                new_code = st.text_input("代號", key='new_meta_code')
            with col2:
                new_name = st.text_input("股票名稱", key='new_meta_name')
            with col3:
                new_market = st.selectbox("股市", ['TW', 'US', 'HK', 'CN', 'JP'], key='new_meta_market')
            with col4:
                new_currency = st.selectbox("幣種", ['臺幣', '美金', '人民幣', '港幣'], key='new_meta_currency')
            with col5:
                new_auto_update = st.checkbox("自動更新", value=True, key='new_meta_auto_update')

            if st.form_submit_button("新增"):
                if new_code and new_name:
                    save_stock_metadata_item({
                        '代號': new_code,
                        '股票名稱': new_name,
                        '股市': new_market,
                        '幣種': new_currency,
                        '自動更新': 1 if new_auto_update else 0
                    })
                    st.success("新增成功！")
                    st.rerun()

        if not stock_metadata.empty:
            st.write("**現有股票**")

            display_meta = stock_metadata[['代號', '股票名稱', '股市', '幣種']].copy()
            if '自動更新' in stock_metadata.columns:
                display_meta['自動更新'] = stock_metadata['自動更新'].fillna(1).apply(lambda x: '❌' if x == 0 else '✅')
            else:
                display_meta['自動更新'] = '✅'

            st.dataframe(display_meta, hide_index=True, use_container_width=True)

            st.write("**管理股票**")
            col1, col2, col3 = st.columns(3)
            with col1:
                selected_code = st.selectbox("選擇股票", stock_metadata['代號'].tolist(), key='manage_stock_code')
            with col2:
                if '自動更新' in stock_metadata.columns:
                    current_auto_val = stock_metadata[stock_metadata['代號'] == selected_code]['自動更新'].iloc[0]
                    current_auto = True if pd.isna(current_auto_val) or current_auto_val != 0 else False
                else:
                    current_auto = True
                toggle_label = "🔄 關閉自動更新" if current_auto else "🔄 開啟自動更新"
                if st.button(toggle_label, key='toggle_auto_update'):
                    update_stock_auto_update(selected_code, not current_auto)
                    st.success(f"已{'關閉' if current_auto else '開啟'} {selected_code} 的自動更新")
                    st.rerun()
            with col3:
                if st.button("📤 結清股票", key='close_stock'):
                    close_stock_metadata(selected_code)
                    st.success("股票已結清")
                    st.rerun()

        # 連接銀行賬戶設定（以姓名為主）
        st.divider()
        st.write("**🏦 預設連接銀行賬戶**")
        st.caption("設定每人的預設銀行賬戶，買入/賣出股票時會自動更新銀行餘額")

        # 載入銀行賬戶列表
        all_assets = load_asset_metadata(include_closed=False)
        bank_assets = all_assets[all_assets['類型'].isin(['活儲', '股票現金'])] if not all_assets.empty else pd.DataFrame()
        bank_id_to_name = {}
        if not bank_assets.empty:
            for _, row in bank_assets.iterrows():
                bank_id_to_name[row['id']] = f"{row['機構']}-{row['類型']}({row['幣種']})"

        persons = ['藍景堂', '藍柏凱']
        for person in persons:
            col1, col2, col3 = st.columns([1, 2, 1])
            with col1:
                st.write(f"**{person}**")
            with col2:
                current_bank_id = get_person_default_bank(person)

                # 建立銀行選項列表
                bank_options = {'(不連接)': None}
                if not bank_assets.empty:
                    for _, row in bank_assets.iterrows():
                        option_label = f"{row['機構']}-{row['類型']}({row['幣種']})"
                        bank_options[option_label] = row['id']

                # 找出當前選項
                current_option = '(不連接)'
                for label, asset_id in bank_options.items():
                    if asset_id == current_bank_id:
                        current_option = label
                        break

                new_bank_label = st.selectbox(
                    f"預設銀行",
                    list(bank_options.keys()),
                    index=list(bank_options.keys()).index(current_option),
                    key=f'person_bank_{person}',
                    label_visibility='collapsed'
                )
            with col3:
                if st.button("💾 儲存", key=f'save_person_bank_{person}'):
                    new_bank_id = bank_options[new_bank_label]
                    set_person_default_bank(person, new_bank_id)
                    st.success(f"已更新 {person} 的預設銀行")
                    st.rerun()

    with tab_closed:
        all_stocks = load_stock_metadata(include_closed=True)
        closed_stocks = all_stocks[all_stocks['狀態'] == '結清']

        if closed_stocks.empty:
            st.info("目前沒有已結清的股票")
        else:
            st.dataframe(closed_stocks[['代號', '股票名稱', '股市', '幣種', '結清日期']], hide_index=True, use_container_width=True)

            col1, col2 = st.columns(2)
            with col1:
                reopen_code = st.selectbox("選擇要重新啟用的股票", closed_stocks['代號'].tolist(), key='reopen_stock_code')
            with col2:
                if st.button("📥 重新啟用", key='reopen_stock'):
                    reopen_stock_metadata(reopen_code)
                    st.success("股票已重新啟用")
                    st.rerun()

    with tab_initial:
        st.write("**初始持倉設定**")
        st.write("設定股票的初始持倉，作為交易記錄計算的基準")

        stock_meta = load_stock_metadata(include_closed=False)

        if stock_meta.empty:
            st.warning("請先新增股票基本資料")
        else:
            # ===== 新增初始持倉 =====
            with st.expander("➕ 新增初始持倉", expanded=False):
                with st.form("add_initial_holding"):
                    col1, col2, col3 = st.columns(3)
                    with col1:
                        init_name = st.selectbox("姓名", ['藍景堂', '藍柏凱'], key='init_name')
                        stock_options = [f"{row['股票名稱']} ({row['代號']})" for _, row in stock_meta.iterrows()]
                        init_stock = st.selectbox("股票", stock_options, key='init_stock')
                        # 機構下拉選單
                        init_broker_options = [''] + config.get('選項設定', {}).get('機構', []) + ['其他（自訂）']
                        init_broker_select = st.selectbox("機構", init_broker_options, key='init_broker_select')
                        init_broker_custom = st.text_input("自訂機構（選擇「其他」時填寫）", key='init_broker_custom', placeholder='輸入機構名稱')
                    with col2:
                        init_shares = st.number_input("股數", min_value=0.0, step=1.0, key='init_shares')
                        init_total_cost = st.number_input("總成本", min_value=0.0, step=100.0, key='init_total_cost')
                    with col3:
                        init_base_date = st.date_input("基準日期", value=datetime.now(), key='init_base_date')
                        # 顯示計算的成本單價
                        if init_shares > 0 and init_total_cost > 0:
                            calc_cost_per = init_total_cost / init_shares
                            st.metric("成本單價（自動計算）", f"${calc_cost_per:,.2f}")
                        else:
                            st.caption("成本單價 = 總成本 ÷ 股數")

                    if st.form_submit_button("💾 儲存初始持倉"):
                        if init_shares > 0 and init_total_cost > 0:
                            code = init_stock.split('(')[-1].replace(')', '')
                            stock_info = stock_meta[stock_meta['代號'] == code].iloc[0]

                            # 決定機構值
                            if init_broker_select == '其他（自訂）':
                                init_broker = init_broker_custom
                            else:
                                init_broker = init_broker_select

                            # 自動計算成本單價
                            calc_cost_per = init_total_cost / init_shares

                            save_initial_holding({
                                '姓名': init_name,
                                '代號': code,
                                '股票名稱': stock_info['股票名稱'],
                                '機構': init_broker,
                                '幣種': stock_info['幣種'],
                                '股數': init_shares,
                                '成本單價': calc_cost_per,
                                '總成本': init_total_cost,
                                '基準日期': init_base_date.strftime('%Y-%m-%d')
                            })
                            st.success("初始持倉已儲存")
                            st.rerun()
                        else:
                            st.error("請輸入有效的股數和總成本")

            # ===== 顯示並管理現有初始持倉 =====
            st.write("**現有初始持倉**")
            initial_holdings = load_stock_initial_holdings()

            if initial_holdings.empty:
                st.info("尚未設定初始持倉")
            else:
                # 確保機構欄位存在
                if '機構' not in initial_holdings.columns:
                    initial_holdings['機構'] = ''

                # 篩選
                filter_col1, filter_col2 = st.columns(2)
                with filter_col1:
                    init_filter_name = st.selectbox("篩選姓名", ['全部'] + initial_holdings['姓名'].unique().tolist(), key='init_filter_name')
                with filter_col2:
                    init_filter_stock = st.selectbox("篩選股票", ['全部'] + initial_holdings['股票名稱'].unique().tolist(), key='init_filter_stock')

                filtered_init = initial_holdings.copy()
                if init_filter_name != '全部':
                    filtered_init = filtered_init[filtered_init['姓名'] == init_filter_name]
                if init_filter_stock != '全部':
                    filtered_init = filtered_init[filtered_init['股票名稱'] == init_filter_stock]

                if filtered_init.empty:
                    st.info("篩選條件下沒有資料")
                else:
                    # 計算成本單價（總成本/股數）
                    display_init = filtered_init[['姓名', '機構', '代號', '股票名稱', '股數', '總成本', '基準日期']].copy()
                    display_init['機構'] = display_init['機構'].fillna('')
                    display_init['成本單價'] = display_init.apply(
                        lambda r: r['總成本'] / r['股數'] if r['股數'] > 0 else 0, axis=1
                    )
                    # 重新排列欄位順序
                    display_init = display_init[['姓名', '機構', '代號', '股票名稱', '股數', '成本單價', '總成本', '基準日期']]

                    # 使用 data_editor 可編輯（成本單價不可編輯，自動計算）
                    edited_init = st.data_editor(
                        display_init,
                        hide_index=True,
                        use_container_width=True,
                        disabled=['姓名', '代號', '股票名稱', '成本單價'],  # 成本單價自動計算，不可編輯
                        column_config={
                            '股數': st.column_config.NumberColumn('股數', format="%.0f"),
                            '成本單價': st.column_config.NumberColumn('成本單價（自動）', format="%.2f", help="= 總成本 ÷ 股數"),
                            '總成本': st.column_config.NumberColumn('總成本', format="%.0f"),
                            '基準日期': st.column_config.TextColumn('基準日期'),
                        },
                        key='init_holdings_editor'
                    )

                    # 儲存編輯和刪除
                    action_col1, action_col2 = st.columns(2)
                    with action_col1:
                        if st.button("💾 儲存所有變更", key='save_init_edits'):
                            update_count = 0
                            for idx, row in edited_init.iterrows():
                                original_row = filtered_init.iloc[idx] if idx < len(filtered_init) else None
                                if original_row is not None:
                                    # 檢查是否有變更
                                    changed = False
                                    for col in ['機構', '股數', '總成本', '基準日期']:
                                        if col in row and col in original_row:
                                            if str(row[col]) != str(original_row[col]):
                                                changed = True
                                                break

                                    if changed:
                                        try:
                                            # 自動計算成本單價
                                            calc_cost_per = row['總成本'] / row['股數'] if row['股數'] > 0 else 0
                                            # 使用 save_initial_holding 更新（INSERT OR REPLACE）
                                            save_initial_holding({
                                                '姓名': row['姓名'],
                                                '代號': row['代號'],
                                                '股票名稱': row['股票名稱'],
                                                '機構': row.get('機構', ''),
                                                '幣種': original_row.get('幣種', '臺幣'),
                                                '股數': row['股數'],
                                                '成本單價': calc_cost_per,
                                                '總成本': row['總成本'],
                                                '基準日期': row['基準日期']
                                            })
                                            update_count += 1
                                        except Exception as e:
                                            st.error(f"更新 {row['代號']} 失敗: {e}")

                            if update_count > 0:
                                st.success(f"✅ 已更新 {update_count} 筆記錄")
                                st.rerun()
                            else:
                                st.info("沒有偵測到變更")

                    with action_col2:
                        # 刪除功能
                        del_options = [f"{row['姓名']} - {row['股票名稱']} ({row['代號']})" for _, row in filtered_init.iterrows()]
                        if del_options:
                            del_select = st.selectbox("選擇要刪除的記錄", del_options, key='del_init_select')
                            if st.button("🗑️ 刪除選中記錄", key='del_init_btn'):
                                # 解析選擇
                                del_name = del_select.split(' - ')[0]
                                del_code = del_select.split('(')[-1].replace(')', '')
                                delete_initial_holding(del_name, del_code)
                                st.success("已刪除")
                                st.rerun()


# ==================== 負債管理 ====================
def show_liability_management(config):
    """負債管理頁面"""
    st.header("💳 負債管理")

    tab1, tab2, tab3 = st.tabs(["📋 負債項目維護", "📝 負債盤點", "📊 負債總覽"])

    with tab1:
        show_liability_metadata_management(config)

    with tab2:
        show_liability_snapshot(config)

    with tab3:
        show_liability_overview(config)

def show_liability_metadata_management(config):
    """負債項目維護"""
    st.subheader("負債項目管理")

    # 新增負債項目
    with st.expander("➕ 新增負債項目", expanded=False):
        col1, col2, col3 = st.columns(3)

        liability_types = config.get('選項設定', {}).get('負債類型', ['房貸', '車貸', '信用卡債', '信用貸款', '學貸', '其他貸款'])
        repayment_methods = config.get('選項設定', {}).get('還款方式', ['本息均攤', '本金均攤', '循環利息', '到期一次還本'])
        orgs = config.get('選項設定', {}).get('機構', [])
        currencies = list(config.get('匯率', {}).keys())

        with col1:
            new_name = st.text_input("姓名", key='new_liability_name')
            new_org = st.selectbox("機構", orgs, key='new_liability_org')
            new_type = st.selectbox("負債類型", liability_types, key='new_liability_type')

        with col2:
            new_currency = st.selectbox("幣種", currencies, key='new_liability_currency')
            new_amount = st.number_input("原始金額", min_value=0.0, step=10000.0, key='new_liability_amount')
            new_rate = st.number_input("年利率 (%)", min_value=0.0, max_value=100.0, step=0.1, key='new_liability_rate')

        with col3:
            new_method = st.selectbox("還款方式", repayment_methods, key='new_liability_method')
            new_start = st.date_input("開始日期", key='new_liability_start')
            new_end = st.date_input("到期日期", key='new_liability_end')

        col4, col5 = st.columns(2)
        with col4:
            new_pay_day = st.number_input("每月還款日", min_value=1, max_value=31, value=1, key='new_liability_payday')
            new_monthly = st.number_input("每期還款金額", min_value=0.0, step=1000.0, key='new_liability_monthly')
        with col5:
            new_note = st.text_area("備註", key='new_liability_note')

        # 新增負債確認流程
        if 'confirm_add_liability' not in st.session_state:
            st.session_state.confirm_add_liability = False

        if not st.session_state.confirm_add_liability:
            if st.button("新增負債", type="primary", key='add_liability'):
                if new_name and new_org and new_type:
                    st.session_state.confirm_add_liability = True
                    st.session_state.new_liability_data = {
                        '姓名': new_name,
                        '機構': new_org,
                        '負債類型': new_type,
                        '幣種': new_currency,
                        '原始金額': new_amount,
                        '利率': new_rate,
                        '還款方式': new_method,
                        '開始日期': new_start.strftime('%Y-%m-%d'),
                        '到期日期': new_end.strftime('%Y-%m-%d'),
                        '還款日': new_pay_day,
                        '每期還款金額': new_monthly,
                        '備註': new_note
                    }
                    st.rerun()
                else:
                    st.warning("請填寫姓名、機構和負債類型")
        else:
            data = st.session_state.new_liability_data
            st.warning(f"⚠️ 確定要新增負債？")
            st.write(f"**{data['姓名']} - {data['機構']} - {data['負債類型']}**")
            st.write(f"原始金額: {data['原始金額']:,.0f} {data['幣種']} | 利率: {data['利率']}%")

            col_yes, col_no = st.columns(2)
            with col_yes:
                if st.button("✅ 確認新增", key='confirm_add_yes', type="primary"):
                    try:
                        save_liability_metadata(data)
                        st.success(f"已新增負債: {data['姓名']} - {data['機構']} - {data['負債類型']}")
                        st.session_state.confirm_add_liability = False
                        if 'new_liability_data' in st.session_state:
                            del st.session_state.new_liability_data
                        st.rerun()
                    except Exception as e:
                        st.error(f"新增失敗: {str(e)}")
            with col_no:
                if st.button("❌ 取消", key='confirm_add_no'):
                    st.session_state.confirm_add_liability = False
                    if 'new_liability_data' in st.session_state:
                        del st.session_state.new_liability_data
                    st.rerun()

    # 顯示現有負債項目
    st.subheader("現有負債項目")

    show_closed = st.checkbox("顯示已結清負債", key='show_closed_liability')
    liability_meta = load_liability_metadata(include_closed=show_closed)

    if liability_meta.empty:
        st.info("目前沒有負債項目")
    else:
        # 顯示負債列表
        display_cols = ['id', '姓名', '機構', '負債類型', '幣種', '原始金額', '利率', '還款方式', '每期還款金額', '狀態']
        available_cols = [c for c in display_cols if c in liability_meta.columns]
        st.dataframe(liability_meta[available_cols], use_container_width=True, hide_index=True)

        # 編輯/結清負債
        st.subheader("編輯負債")
        liability_options = {f"{row['姓名']} - {row['機構']} - {row['負債類型']} (ID:{row['id']})": row['id']
                          for _, row in liability_meta.iterrows()}

        if liability_options:
            selected_liability = st.selectbox("選擇要編輯的負債", list(liability_options.keys()), key='edit_liability_select')
            selected_id = liability_options[selected_liability]
            selected_row = liability_meta[liability_meta['id'] == selected_id].iloc[0]

            liability_types = config.get('選項設定', {}).get('負債類型', ['房貸', '車貸', '信用卡債', '信用貸款', '學貸', '其他貸款'])
            repayment_methods = config.get('選項設定', {}).get('還款方式', ['本息均攤', '本金均攤', '循環利息', '到期一次還本'])
            orgs = config.get('選項設定', {}).get('機構', [])
            currencies = list(config.get('匯率', {}).keys())

            col1, col2 = st.columns(2)
            with col1:
                edit_name = st.text_input("姓名", value=selected_row['姓名'], key='edit_liability_name')
                edit_org_idx = orgs.index(selected_row['機構']) if selected_row['機構'] in orgs else 0
                edit_org = st.selectbox("機構", orgs, index=edit_org_idx, key='edit_liability_org')
                edit_type_idx = liability_types.index(selected_row['負債類型']) if selected_row['負債類型'] in liability_types else 0
                edit_type = st.selectbox("負債類型", liability_types, index=edit_type_idx, key='edit_liability_type')
                edit_currency_idx = currencies.index(selected_row['幣種']) if selected_row['幣種'] in currencies else 0
                edit_currency = st.selectbox("幣種", currencies, index=edit_currency_idx, key='edit_liability_currency')

            with col2:
                edit_amount = st.number_input("原始金額", value=float(selected_row['原始金額'] or 0), key='edit_liability_amount')
                edit_rate = st.number_input("年利率 (%)", value=float(selected_row['利率'] or 0), key='edit_liability_rate')
                edit_method_idx = repayment_methods.index(selected_row['還款方式']) if selected_row['還款方式'] in repayment_methods else 0
                edit_method = st.selectbox("還款方式", repayment_methods, index=edit_method_idx, key='edit_liability_method')
                edit_monthly = st.number_input("每期還款金額", value=float(selected_row['每期還款金額'] or 0), key='edit_liability_monthly')

            edit_note = st.text_area("備註", value=selected_row['備註'] or '', key='edit_liability_note')

            # 連接銀行賬戶設定
            st.write("**🏦 連接銀行賬戶**")
            st.caption("設定後，還款時會自動從此銀行扣款")
            all_assets = load_asset_metadata(include_closed=False)
            bank_assets = all_assets[all_assets['類型'].isin(['活儲', '股票現金'])] if not all_assets.empty else pd.DataFrame()

            # 取得當前連接銀行
            current_linked = selected_row.get('連接銀行賬戶') if '連接銀行賬戶' in selected_row else None

            # 建立銀行選項列表
            bank_options = {'(不連接)': None}
            if not bank_assets.empty:
                for _, row in bank_assets.iterrows():
                    option_label = f"{row['機構']}-{row['類型']}({row['幣種']})"
                    bank_options[option_label] = row['id']

            # 找出當前選項
            current_option = '(不連接)'
            for label, asset_id in bank_options.items():
                if asset_id == current_linked:
                    current_option = label
                    break

            edit_linked_bank_label = st.selectbox(
                "連接銀行",
                list(bank_options.keys()),
                index=list(bank_options.keys()).index(current_option),
                key='edit_liability_linked_bank'
            )
            edit_linked_bank = bank_options[edit_linked_bank_label]

            col3, col4, col5 = st.columns(3)
            with col3:
                if st.button("💾 儲存變更", key='save_liability'):
                    update_liability_metadata(selected_id, {
                        '姓名': edit_name,
                        '機構': edit_org,
                        '負債類型': edit_type,
                        '幣種': edit_currency,
                        '原始金額': edit_amount,
                        '利率': edit_rate,
                        '還款方式': edit_method,
                        '開始日期': selected_row.get('開始日期', ''),
                        '到期日期': selected_row.get('到期日期', ''),
                        '還款日': selected_row.get('還款日', 1),
                        '每期還款金額': edit_monthly,
                        '備註': edit_note,
                        '連接銀行賬戶': edit_linked_bank
                    })
                    st.success("負債資料已更新")
                    st.rerun()

            with col4:
                if selected_row['狀態'] == '還款中':
                    # 結清確認
                    if 'confirm_close_liability' not in st.session_state:
                        st.session_state.confirm_close_liability = False

                    if not st.session_state.confirm_close_liability:
                        if st.button("✅ 結清此負債", key='close_liability'):
                            st.session_state.confirm_close_liability = True
                            st.session_state.close_liability_id = selected_id
                            st.session_state.close_liability_info = f"{selected_row['姓名']} - {selected_row['機構']} - {selected_row['負債類型']}"
                            st.rerun()
                    else:
                        if st.session_state.get('close_liability_id') == selected_id:
                            st.warning(f"⚠️ 確定要結清此負債？\n{st.session_state.close_liability_info}")
                            col_y, col_n = st.columns(2)
                            with col_y:
                                if st.button("✅ 確認結清", key='confirm_close_yes', type="primary"):
                                    close_liability_metadata(selected_id)
                                    st.success("負債已標記為結清")
                                    st.session_state.confirm_close_liability = False
                                    st.rerun()
                            with col_n:
                                if st.button("❌ 取消", key='confirm_close_no'):
                                    st.session_state.confirm_close_liability = False
                                    st.rerun()
                else:
                    # 重新啟用確認
                    if 'confirm_reopen_liability' not in st.session_state:
                        st.session_state.confirm_reopen_liability = False

                    if not st.session_state.confirm_reopen_liability:
                        if st.button("📥 重新啟用", key='reopen_liability'):
                            st.session_state.confirm_reopen_liability = True
                            st.session_state.reopen_liability_id = selected_id
                            st.session_state.reopen_liability_info = f"{selected_row['姓名']} - {selected_row['機構']} - {selected_row['負債類型']}"
                            st.rerun()
                    else:
                        if st.session_state.get('reopen_liability_id') == selected_id:
                            st.warning(f"⚠️ 確定要重新啟用此負債？\n{st.session_state.reopen_liability_info}")
                            col_y, col_n = st.columns(2)
                            with col_y:
                                if st.button("✅ 確認啟用", key='confirm_reopen_yes', type="primary"):
                                    reopen_liability_metadata(selected_id)
                                    st.success("負債已重新啟用")
                                    st.session_state.confirm_reopen_liability = False
                                    st.rerun()
                            with col_n:
                                if st.button("❌ 取消", key='confirm_reopen_no'):
                                    st.session_state.confirm_reopen_liability = False
                                    st.rerun()

            with col5:
                # 永久刪除確認
                if 'confirm_delete_liability' not in st.session_state:
                    st.session_state.confirm_delete_liability = False

                if not st.session_state.confirm_delete_liability:
                    if st.button("🗑️ 永久刪除", type="secondary", key='delete_liability'):
                        st.session_state.confirm_delete_liability = True
                        st.session_state.delete_liability_id = selected_id
                        st.session_state.delete_liability_info = f"{selected_row['姓名']} - {selected_row['機構']} - {selected_row['負債類型']}"
                        st.rerun()
                else:
                    if st.session_state.get('delete_liability_id') == selected_id:
                        st.error(f"⚠️ 確定要永久刪除此負債？此操作無法復原！\n{st.session_state.delete_liability_info}")
                        col_y, col_n = st.columns(2)
                        with col_y:
                            if st.button("✅ 確認刪除", key='confirm_delete_yes', type="primary"):
                                delete_liability_metadata(selected_id)
                                st.success("負債已刪除")
                                st.session_state.confirm_delete_liability = False
                                st.rerun()
                        with col_n:
                            if st.button("❌ 取消", key='confirm_delete_no'):
                                st.session_state.confirm_delete_liability = False
                                st.rerun()

def show_liability_snapshot(config):
    """負債盤點頁面"""
    st.subheader("負債盤點")

    # 選擇盤點日期
    snapshot_date = st.date_input("盤點日期", value=datetime.now(), key='liability_snapshot_date')
    date_str = snapshot_date.strftime('%Y-%m-%d')

    # 載入負債基本資料（僅還款中）
    liability_meta = load_liability_metadata(include_closed=False)

    if liability_meta.empty:
        st.info("目前沒有進行中的負債項目，請先在「負債項目維護」新增負債")
        return

    # 檢查該日期是否已有盤點資料
    existing_snapshot = get_liability_snapshot_by_date(date_str)

    col1, col2 = st.columns([3, 1])
    with col1:
        st.write(f"**盤點日期: {date_str}**")
    with col2:
        if not existing_snapshot.empty:
            # 刪除盤點確認
            if 'confirm_delete_liability_snapshot' not in st.session_state:
                st.session_state.confirm_delete_liability_snapshot = False

            if not st.session_state.confirm_delete_liability_snapshot:
                if st.button("🗑️ 刪除此日盤點", key='delete_liability_snapshot'):
                    st.session_state.confirm_delete_liability_snapshot = True
                    st.session_state.delete_liability_snapshot_date = date_str
                    st.session_state.delete_liability_snapshot_count = len(existing_snapshot)
                    st.rerun()

    # 刪除盤點確認對話框
    if st.session_state.get('confirm_delete_liability_snapshot') and st.session_state.get('delete_liability_snapshot_date') == date_str:
        total_amount = existing_snapshot['臺幣金額'].sum() if '臺幣金額' in existing_snapshot.columns else 0
        st.error(f"⚠️ 確定要刪除 {date_str} 的負債盤點資料？共 {st.session_state.delete_liability_snapshot_count} 筆，合計 NT$ {total_amount:,.0f}")
        col_y, col_n = st.columns(2)
        with col_y:
            if st.button("✅ 確認刪除", key='confirm_del_snapshot_yes', type="primary"):
                delete_liability_snapshot_by_date(date_str)
                st.success("已刪除盤點資料")
                st.session_state.confirm_delete_liability_snapshot = False
                st.rerun()
        with col_n:
            if st.button("❌ 取消", key='confirm_del_snapshot_no'):
                st.session_state.confirm_delete_liability_snapshot = False
                st.rerun()

    # 建立盤點表單
    st.write("---")

    records_to_save = []

    for _, meta_row in liability_meta.iterrows():
        liability_id = meta_row['id']
        key_prefix = f"liability_{liability_id}_{date_str}"

        # 查找此負債在該日期的現有記錄
        existing_record = existing_snapshot[existing_snapshot['liability_id'] == liability_id] if not existing_snapshot.empty else pd.DataFrame()

        col1, col2, col3, col4 = st.columns([2, 1, 1, 1])

        with col1:
            st.write(f"**{meta_row['姓名']} - {meta_row['機構']} - {meta_row['負債類型']}**")
            st.caption(f"原始金額: {meta_row['原始金額']:,.0f} {meta_row['幣種']} | 利率: {meta_row['利率']}%")

        with col2:
            default_balance = float(existing_record['剩餘本金'].iloc[0]) if not existing_record.empty else float(meta_row['原始金額'] or 0)
            balance = st.number_input(
                "剩餘本金",
                value=default_balance,
                min_value=0.0,
                step=1000.0,
                key=f"{key_prefix}_balance"
            )

        with col3:
            default_paid_principal = float(existing_record['已還本金'].iloc[0]) if not existing_record.empty else 0.0
            paid_principal = st.number_input(
                "已還本金",
                value=default_paid_principal,
                min_value=0.0,
                step=1000.0,
                key=f"{key_prefix}_paid_principal"
            )

        with col4:
            default_paid_interest = float(existing_record['已付利息'].iloc[0]) if not existing_record.empty else 0.0
            paid_interest = st.number_input(
                "已付利息",
                value=default_paid_interest,
                min_value=0.0,
                step=100.0,
                key=f"{key_prefix}_paid_interest"
            )

        # 計算臺幣金額
        currency = meta_row['幣種']
        rate = get_rate_for_date(config, date_str, currency)
        twd_amount = balance * rate

        records_to_save.append({
            'liability_id': liability_id,
            '姓名': meta_row['姓名'],
            '機構': meta_row['機構'],
            '負債類型': meta_row['負債類型'],
            '幣種': currency,
            '日期': date_str,
            '匯率': rate,
            '剩餘本金': balance,
            '臺幣金額': twd_amount,
            '已還本金': paid_principal,
            '已付利息': paid_interest
        })

        st.write("---")

    # 顯示總計
    total_twd = sum(r['臺幣金額'] for r in records_to_save)
    st.metric("總負債 (臺幣)", f"${total_twd:,.0f}")

    # 儲存按鈕
    col1, col2 = st.columns(2)
    with col1:
        # 儲存盤點確認
        if 'confirm_save_liability_snapshot' not in st.session_state:
            st.session_state.confirm_save_liability_snapshot = False

        if not st.session_state.confirm_save_liability_snapshot:
            if st.button("💾 儲存盤點", type="primary", key='save_liability_snapshot'):
                st.session_state.confirm_save_liability_snapshot = True
                st.session_state.save_liability_records = records_to_save
                st.session_state.save_liability_date = date_str
                st.session_state.save_liability_total = total_twd
                st.rerun()
        else:
            if st.session_state.get('save_liability_date') == date_str:
                is_update = not existing_snapshot.empty
                action_text = "更新" if is_update else "新增"
                st.warning(f"⚠️ 確定要{action_text} {date_str} 的負債盤點？共 {len(records_to_save)} 筆，合計 NT$ {st.session_state.save_liability_total:,.0f}")
                col_y, col_n = st.columns(2)
                with col_y:
                    if st.button("✅ 確認儲存", key='confirm_save_snapshot_yes', type="primary"):
                        # 先刪除舊資料
                        delete_liability_snapshot_by_date(date_str)
                        # 儲存新資料
                        save_batch_liability_records(st.session_state.save_liability_records)
                        st.success(f"已儲存 {len(st.session_state.save_liability_records)} 筆負債盤點資料")
                        st.session_state.confirm_save_liability_snapshot = False
                        st.rerun()
                with col_n:
                    if st.button("❌ 取消", key='confirm_save_snapshot_no'):
                        st.session_state.confirm_save_liability_snapshot = False
                        st.rerun()

    with col2:
        # 複製功能
        all_dates = load_liabilities()
        if not all_dates.empty and '日期' in all_dates.columns:
            available_dates = sorted(all_dates['日期'].dropna().dt.strftime('%Y-%m-%d').unique(), reverse=True)
            if available_dates:
                copy_from = st.selectbox("從其他日期複製", ['選擇日期'] + available_dates, key='copy_liability_from')
                if copy_from != '選擇日期' and st.button("📋 複製", key='copy_liability_btn'):
                    count = copy_liability_snapshot(copy_from, date_str, config)
                    st.success(f"已從 {copy_from} 複製 {count} 筆記錄")
                    st.rerun()

def show_liability_overview(config):
    """負債總覽"""
    st.subheader("負債總覽")

    liabilities_df = load_liabilities()

    if liabilities_df.empty:
        st.info("目前沒有負債盤點資料")
        return

    # 取得最新盤點日期
    latest_date = get_latest_liability_snapshot_date()
    if latest_date:
        st.write(f"**最新盤點日期: {latest_date}**")

        latest_data = get_liability_snapshot_by_date(latest_date)

        if not latest_data.empty:
            # 總負債金額
            total_liability = latest_data['臺幣金額'].sum()
            st.metric("總負債", f"${total_liability:,.0f}")

            # 按負債類型分組
            st.write("---")
            st.write("**按負債類型分布**")

            type_summary = latest_data.groupby('負債類型').agg({
                '臺幣金額': 'sum',
                '剩餘本金': 'sum'
            }).reset_index()

            col1, col2 = st.columns(2)
            with col1:
                if not type_summary.empty:
                    fig = px.pie(type_summary, values='臺幣金額', names='負債類型', title='負債類型分布')
                    st.plotly_chart(fig, use_container_width=True)

            with col2:
                st.dataframe(type_summary, use_container_width=True, hide_index=True)

            # 按人分組
            st.write("---")
            st.write("**按持有人分布**")

            person_summary = latest_data.groupby('姓名').agg({
                '臺幣金額': 'sum'
            }).reset_index()

            col1, col2 = st.columns(2)
            with col1:
                if not person_summary.empty:
                    fig = px.pie(person_summary, values='臺幣金額', names='姓名', title='持有人負債分布')
                    st.plotly_chart(fig, use_container_width=True)

            with col2:
                st.dataframe(person_summary, use_container_width=True, hide_index=True)

            # 詳細列表
            st.write("---")
            st.write("**負債明細**")
            display_cols = ['姓名', '機構', '負債類型', '幣種', '剩餘本金', '臺幣金額', '利率', '已還本金', '已付利息']
            available_cols = [c for c in display_cols if c in latest_data.columns]
            st.dataframe(latest_data[available_cols], use_container_width=True, hide_index=True)

    # 歷史趨勢
    st.write("---")
    st.write("**負債趨勢**")

    if '日期' in liabilities_df.columns:
        trend_data = liabilities_df.groupby('日期').agg({
            '臺幣金額': 'sum'
        }).reset_index()
        trend_data = trend_data.sort_values('日期')

        if not trend_data.empty:
            fig = px.line(trend_data, x='日期', y='臺幣金額', title='負債趨勢圖')
            fig.update_layout(yaxis_title='總負債 (臺幣)')
            st.plotly_chart(fig, use_container_width=True)

# ==================== 民間借貸管理 ====================

def show_personal_loans(config):
    """民間借貸管理頁面"""
    st.header("🤝 民間借貸管理")

    tab1, tab2, tab3, tab4 = st.tabs(["📊 借貸總覽", "📝 借貸管理", "💰 還款記錄", "📈 統計分析"])

    with tab1:
        show_loan_overview(config)

    with tab2:
        show_loan_management(config)

    with tab3:
        show_loan_payments_tab(config)

    with tab4:
        show_loan_statistics(config)

def show_loan_overview(config):
    """借貸總覽"""
    st.subheader("借貸總覽")

    # 載入借貸資料
    loans_df = load_personal_loans()
    summary = get_loan_summary(config=config)

    # 顯示摘要卡片
    col1, col2, col3, col4 = st.columns(4)

    with col1:
        st.metric(
            "借出總額",
            f"${summary['借出總額']:,.0f}",
            f"進行中: ${summary['借出進行中']:,.0f}"
        )

    with col2:
        st.metric(
            "借入總額",
            f"${summary['借入總額']:,.0f}",
            f"進行中: ${summary['借入進行中']:,.0f}"
        )

    with col3:
        net_amount = summary['借出進行中'] - summary['借入進行中']
        st.metric(
            "淨借出額",
            f"${net_amount:,.0f}",
            "借出 > 借入" if net_amount > 0 else ("借入 > 借出" if net_amount < 0 else "平衡")
        )

    with col4:
        active_count = len(loans_df[loans_df['狀態'] == '進行中']) if not loans_df.empty else 0
        st.metric("進行中筆數", f"{active_count} 筆")

    st.divider()

    # 進行中的借貸
    if not loans_df.empty:
        active_loans = loans_df[loans_df['狀態'] == '進行中'].copy()

        if not active_loans.empty:
            st.subheader("📋 進行中的借貸")

            # 篩選 - 級聯過濾
            col1, col2 = st.columns(2)

            # 第一層：借貸類型
            with col1:
                loan_type_filter = st.selectbox("借貸類型", ['全部', '借出', '借入'], key='overview_type')

            # 根據借貸類型篩選可用的己方姓名
            loan_for_owner = active_loans.copy()
            if loan_type_filter != '全部':
                loan_for_owner = loan_for_owner[loan_for_owner['借貸類型'] == loan_type_filter]

            with col2:
                owner_options = ['全部'] + sorted(loan_for_owner['己方姓名'].unique().tolist()) if not loan_for_owner.empty else ['全部']
                owner_filter = st.selectbox("己方姓名", owner_options, key='overview_owner')

            # 套用最終篩選
            filtered = active_loans.copy()
            if loan_type_filter != '全部':
                filtered = filtered[filtered['借貸類型'] == loan_type_filter]
            if owner_filter != '全部':
                filtered = filtered[filtered['己方姓名'] == owner_filter]

            # 計算剩餘金額和預估利息
            display_data = []
            for _, row in filtered.iterrows():
                remaining = row['金額'] - row['已還金額']
                # 處理日期類型轉換
                loan_date = row['借款日期']
                if loan_date:
                    if isinstance(loan_date, str):
                        loan_date = datetime.strptime(loan_date, '%Y-%m-%d').date()
                    days = (datetime.now().date() - loan_date).days
                else:
                    days = 0
                interest = row['金額'] * (row['年利率'] / 100) * (days / 365) if row['年利率'] else 0

                display_data.append({
                    '類型': '🔴 借出' if row['借貸類型'] == '借出' else '🔵 借入',
                    '對方': row['對方姓名'],
                    '己方': row['己方姓名'],
                    '金額': f"${row['金額']:,.0f}",
                    '幣種': row['幣種'],
                    '已還': f"${row['已還金額']:,.0f}",
                    '剩餘': f"${remaining:,.0f}",
                    '年利率': f"{row['年利率']:.1f}%" if row['年利率'] else '-',
                    '預估利息': f"${interest:,.0f}" if interest > 0 else '-',
                    '借款日': str(row['借款日期']) if row['借款日期'] else '-',
                    '預計還款': str(row['預計還款日期']) if row['預計還款日期'] else '-'
                })

            if display_data:
                st.dataframe(pd.DataFrame(display_data), use_container_width=True, hide_index=True)
        else:
            st.info("目前沒有進行中的借貸")
    else:
        st.info("尚無借貸記錄，請至「借貸管理」新增")

def show_loan_management(config):
    """借貸管理（新增/編輯/刪除）"""
    st.subheader("借貸管理")

    # 新增借貸
    with st.expander("➕ 新增借貸", expanded=False):
        col1, col2, col3 = st.columns(3)

        with col1:
            new_type = st.selectbox("借貸類型", ['借出', '借入'], key='new_loan_type',
                                    help="借出=你借錢給別人，借入=別人借錢給你")
            new_counterparty = st.text_input("對方姓名", key='new_counterparty')
            new_owner = st.selectbox("己方姓名", ['藍景堂', '藍柏凱'], key='new_owner')

        with col2:
            new_amount = st.number_input("金額", min_value=0.0, value=0.0, step=1000.0, key='new_amount')
            new_currency = st.selectbox("幣種", ['臺幣', '美金', '人民幣', '港幣', '日幣'], key='new_currency')
            new_rate = st.number_input("年利率 (%)", min_value=0.0, max_value=100.0, value=0.0, step=0.5, key='new_rate')

        with col3:
            new_date = st.date_input("借款日期", value=datetime.now().date(), key='new_date')
            new_due_date = st.date_input("預計還款日期", value=None, key='new_due_date')
            new_note = st.text_input("備註", key='new_note')

        if st.button("新增借貸", type="primary", key='add_loan_btn'):
            if not new_counterparty:
                st.error("請輸入對方姓名")
            elif new_amount <= 0:
                st.error("金額必須大於 0")
            else:
                loan_data = {
                    '借貸類型': new_type,
                    '對方姓名': new_counterparty,
                    '己方姓名': new_owner,
                    '金額': new_amount,
                    '幣種': new_currency,
                    '借款日期': new_date,
                    '預計還款日期': new_due_date if new_due_date else None,
                    '年利率': new_rate,
                    '備註': new_note
                }
                if save_personal_loan(loan_data):
                    st.success("借貸新增成功！")
                    st.rerun()
                else:
                    st.error("新增失敗")

    st.divider()

    # 現有借貸列表
    loans_df = load_personal_loans()

    if loans_df.empty:
        st.info("尚無借貸記錄")
        return

    # 篩選 - 級聯過濾
    col1, col2, col3 = st.columns(3)

    # 第一層：狀態
    with col1:
        status_filter = st.selectbox("狀態", ['全部', '進行中', '已結清'], key='mgmt_status')

    # 根據狀態篩選可用的類型
    mgmt_for_type = loans_df.copy()
    if status_filter != '全部':
        mgmt_for_type = mgmt_for_type[mgmt_for_type['狀態'] == status_filter]

    # 第二層：類型
    with col2:
        type_options = ['全部'] + sorted(mgmt_for_type['借貸類型'].unique().tolist()) if not mgmt_for_type.empty else ['全部']
        type_filter = st.selectbox("類型", type_options, key='mgmt_type')

    # 根據類型篩選可用的己方姓名
    if type_filter != '全部':
        mgmt_for_type = mgmt_for_type[mgmt_for_type['借貸類型'] == type_filter]

    # 第三層：己方姓名
    with col3:
        owner_options = ['全部'] + sorted(mgmt_for_type['己方姓名'].unique().tolist()) if not mgmt_for_type.empty else ['全部']
        owner_mgmt = st.selectbox("己方", owner_options, key='mgmt_owner')

    # 套用最終篩選
    filtered = loans_df.copy()
    if status_filter != '全部':
        filtered = filtered[filtered['狀態'] == status_filter]
    if type_filter != '全部':
        filtered = filtered[filtered['借貸類型'] == type_filter]
    if owner_mgmt != '全部':
        filtered = filtered[filtered['己方姓名'] == owner_mgmt]

    st.write(f"共 {len(filtered)} 筆記錄")

    # 顯示列表
    for idx, row in filtered.iterrows():
        remaining = row['金額'] - row['已還金額']
        status_icon = "✅" if row['狀態'] == '已結清' else "🔄"
        type_icon = "🔴" if row['借貸類型'] == '借出' else "🔵"

        with st.expander(f"{status_icon} {type_icon} {row['對方姓名']} - ${row['金額']:,.0f} ({row['己方姓名']})"):
            col1, col2 = st.columns([2, 1])

            with col1:
                st.write(f"**借貸類型:** {row['借貸類型']}")
                st.write(f"**對方姓名:** {row['對方姓名']}")
                st.write(f"**己方姓名:** {row['己方姓名']}")
                st.write(f"**金額:** ${row['金額']:,.0f} {row['幣種']}")
                st.write(f"**已還金額:** ${row['已還金額']:,.0f}")
                st.write(f"**剩餘金額:** ${remaining:,.0f}")
                st.write(f"**年利率:** {row['年利率']:.1f}%" if row['年利率'] else "**年利率:** 無息")
                st.write(f"**借款日期:** {row['借款日期']}")
                st.write(f"**預計還款日期:** {row['預計還款日期'] if row['預計還款日期'] else '未設定'}")
                st.write(f"**狀態:** {row['狀態']}")
                if row['備註']:
                    st.write(f"**備註:** {row['備註']}")

            with col2:
                loan_id = row['id']

                if row['狀態'] == '進行中':
                    # 結清按鈕
                    if st.button("✅ 結清", key=f"close_{loan_id}"):
                        if close_personal_loan(loan_id):
                            st.success("已結清！")
                            st.rerun()
                else:
                    # 重新開啟
                    if st.button("🔄 重新開啟", key=f"reopen_{loan_id}"):
                        if reopen_personal_loan(loan_id):
                            st.success("已重新開啟！")
                            st.rerun()

                # 刪除
                if st.button("🗑️ 刪除", key=f"delete_{loan_id}", type="secondary"):
                    if delete_personal_loan(loan_id):
                        st.success("已刪除！")
                        st.rerun()

def show_loan_payments_tab(config):
    """還款記錄管理"""
    st.subheader("還款記錄")

    loans_df = load_personal_loans()
    active_loans = loans_df[loans_df['狀態'] == '進行中'] if not loans_df.empty else pd.DataFrame()

    if active_loans.empty:
        st.info("目前沒有進行中的借貸")
        return

    # 選擇借貸
    loan_options = {f"{row['借貸類型']} - {row['對方姓名']} ${row['金額']:,.0f} ({row['己方姓名']})": row['id']
                    for _, row in active_loans.iterrows()}

    selected_loan_label = st.selectbox("選擇借貸", list(loan_options.keys()), key='payment_loan_select')
    selected_loan_id = loan_options[selected_loan_label]
    selected_loan = get_personal_loan(selected_loan_id)

    if selected_loan:
        remaining = selected_loan['金額'] - selected_loan['已還金額']

        col1, col2, col3 = st.columns(3)
        with col1:
            st.metric("原始金額", f"${selected_loan['金額']:,.0f}")
        with col2:
            st.metric("已還金額", f"${selected_loan['已還金額']:,.0f}")
        with col3:
            st.metric("剩餘金額", f"${remaining:,.0f}")

        st.divider()

        # 新增還款
        with st.expander("➕ 新增還款記錄", expanded=True):
            col1, col2, col3 = st.columns(3)

            with col1:
                pay_date = st.date_input("還款日期", value=datetime.now().date(), key='pay_date')
            with col2:
                pay_amount = st.number_input("還款金額", min_value=0.0, max_value=float(remaining),
                                             value=min(remaining, 10000.0), step=1000.0, key='pay_amount')
            with col3:
                pay_note = st.text_input("備註", key='pay_note')

            if st.button("新增還款", type="primary", key='add_payment_btn'):
                if pay_amount <= 0:
                    st.error("還款金額必須大於 0")
                else:
                    payment_data = {
                        'loan_id': selected_loan_id,
                        '還款日期': pay_date,
                        '還款金額': pay_amount,
                        '備註': pay_note
                    }
                    if save_loan_payment(payment_data):
                        st.success("還款記錄新增成功！")
                        # 檢查是否已還清
                        new_remaining = remaining - pay_amount
                        if new_remaining <= 0:
                            close_personal_loan(selected_loan_id)
                            st.info("借貸已全額還清，自動結清！")
                        st.rerun()
                    else:
                        st.error("新增失敗")

        # 還款記錄列表
        payments_df = load_loan_payments(selected_loan_id)

        if not payments_df.empty:
            st.subheader("還款歷史")

            display_payments = payments_df[['還款日期', '還款金額', '備註']].copy()
            display_payments['還款金額'] = display_payments['還款金額'].apply(lambda x: f"${x:,.0f}")

            st.dataframe(display_payments, use_container_width=True, hide_index=True)

            # 刪除還款記錄
            if st.checkbox("顯示刪除選項", key='show_delete_payments'):
                for _, payment in payments_df.iterrows():
                    col1, col2 = st.columns([3, 1])
                    with col1:
                        st.write(f"{payment['還款日期']} - ${payment['還款金額']:,.0f}")
                    with col2:
                        if st.button("刪除", key=f"del_pay_{payment['id']}"):
                            if delete_loan_payment(payment['id']):
                                st.success("已刪除！")
                                st.rerun()
        else:
            st.info("尚無還款記錄")

def show_loan_statistics(config):
    """借貸統計分析"""
    st.subheader("借貸統計分析")

    loans_df = load_personal_loans()

    if loans_df.empty:
        st.info("尚無借貸資料")
        return

    summary = get_loan_summary(config=config)

    # 依己方姓名分組統計
    st.subheader("📊 依己方姓名統計")

    owner_stats = loans_df.groupby(['己方姓名', '借貸類型', '狀態']).agg({
        '金額': 'sum',
        '已還金額': 'sum',
        'id': 'count'
    }).reset_index()
    owner_stats.columns = ['己方姓名', '借貸類型', '狀態', '總金額', '已還金額', '筆數']
    owner_stats['剩餘金額'] = owner_stats['總金額'] - owner_stats['已還金額']

    st.dataframe(owner_stats, use_container_width=True, hide_index=True)

    # 圓餅圖 - 借出vs借入
    col1, col2 = st.columns(2)

    with col1:
        type_summary = loans_df[loans_df['狀態'] == '進行中'].groupby('借貸類型')['金額'].sum().reset_index()
        if not type_summary.empty:
            fig = px.pie(type_summary, values='金額', names='借貸類型',
                        title='進行中借貸類型分佈',
                        color='借貸類型',
                        color_discrete_map={'借出': '#ff6b6b', '借入': '#4dabf7'})
            st.plotly_chart(fig, use_container_width=True)

    with col2:
        owner_summary = loans_df[loans_df['狀態'] == '進行中'].groupby('己方姓名')['金額'].sum().reset_index()
        if not owner_summary.empty:
            fig = px.pie(owner_summary, values='金額', names='己方姓名',
                        title='進行中借貸持有人分佈')
            st.plotly_chart(fig, use_container_width=True)

    # 依對方姓名統計
    st.subheader("📋 依對方姓名統計")

    counterparty_stats = loans_df[loans_df['狀態'] == '進行中'].groupby(['對方姓名', '借貸類型']).agg({
        '金額': 'sum',
        '已還金額': 'sum',
        'id': 'count'
    }).reset_index()
    counterparty_stats.columns = ['對方姓名', '借貸類型', '總金額', '已還金額', '筆數']
    counterparty_stats['剩餘金額'] = counterparty_stats['總金額'] - counterparty_stats['已還金額']

    if not counterparty_stats.empty:
        st.dataframe(counterparty_stats.sort_values('剩餘金額', ascending=False),
                    use_container_width=True, hide_index=True)

    # 到期提醒
    st.subheader("⏰ 到期提醒")

    active_with_due = loans_df[(loans_df['狀態'] == '進行中') & (loans_df['預計還款日期'].notna())].copy()

    if not active_with_due.empty:
        today = datetime.now().date()

        def calc_days_until_due(x):
            if not x:
                return None
            if isinstance(x, str):
                x = datetime.strptime(x, '%Y-%m-%d').date()
            return (x - today).days

        active_with_due['距離到期天數'] = active_with_due['預計還款日期'].apply(calc_days_until_due)

        # 已逾期
        overdue = active_with_due[active_with_due['距離到期天數'] < 0]
        if not overdue.empty:
            st.error(f"⚠️ 已逾期: {len(overdue)} 筆")
            for _, row in overdue.iterrows():
                st.write(f"- {row['借貸類型']} {row['對方姓名']}: ${row['金額']:,.0f} (逾期 {abs(row['距離到期天數'])} 天)")

        # 即將到期 (30天內)
        upcoming = active_with_due[(active_with_due['距離到期天數'] >= 0) & (active_with_due['距離到期天數'] <= 30)]
        if not upcoming.empty:
            st.warning(f"📅 30天內到期: {len(upcoming)} 筆")
            for _, row in upcoming.iterrows():
                st.write(f"- {row['借貸類型']} {row['對方姓名']}: ${row['金額']:,.0f} (還有 {row['距離到期天數']} 天)")
    else:
        st.info("沒有設定預計還款日期的進行中借貸")

def show_stock_analysis(config):
    """顯示股票持倉分析（使用交易記錄計算）"""
    from db_operations import (calculate_all_holdings_at_date, calculate_holdings_at_date,
                               load_stock_metadata, get_closing_price, load_daily_prices,
                               load_stock_transactions, get_db_connection)

    st.subheader("📉 持倉分析")
    st.write("基於交易記錄計算的持倉分析")

    # 選擇分析日期和姓名
    col1, col2, col3 = st.columns(3)
    with col1:
        analysis_date = st.date_input("分析日期", value=datetime.now(), key='stock_analysis_date')
    with col2:
        analysis_name = st.selectbox("姓名", ['全部', '藍景堂', '藍柏凱'], key='stock_analysis_name')
    with col3:
        merge_holdings = st.checkbox("合併持倉分析", value=True, key='merge_holdings',
                                      help="勾選時將不同姓名的同一股票合併計算")

    analysis_date_str = analysis_date.strftime('%Y-%m-%d')
    selected_name = analysis_name if analysis_name != '全部' else None

    # 計算當前持倉
    holdings_df = calculate_all_holdings_at_date(analysis_date_str, selected_name)

    if holdings_df.empty:
        st.info("目前沒有持倉資料")
        return

    # 獲取股票基本資料
    stock_meta = load_stock_metadata(include_closed=False)

    # 為每支股票加入市價和計算市值
    holdings_data = []
    for _, holding in holdings_df.iterrows():
        code = holding['代號']
        shares = holding['股數']
        total_cost = holding['總成本']
        avg_cost = holding['平均成本']
        currency = holding['幣種']

        # 獲取市價
        market_price = get_closing_price(code, analysis_date_str)
        if market_price is None:
            # 嘗試從 stock_meta 獲取
            meta_row = stock_meta[stock_meta['代號'] == code]
            market_price = avg_cost  # 預設使用平均成本

        # 獲取匯率（使用分析日期）
        rate = get_rate_for_date(config, analysis_date_str, currency)

        # 計算市值
        market_value_orig = shares * market_price
        market_value_twd = market_value_orig * rate
        cost_twd = total_cost * rate

        # 計算盈虧
        profit = market_value_twd - cost_twd
        profit_rate = (profit / cost_twd * 100) if cost_twd > 0 else 0

        # 獲取股票名稱和股市
        meta_row = stock_meta[stock_meta['代號'] == code]
        stock_name = meta_row['股票名稱'].iloc[0] if not meta_row.empty else code
        stock_market = meta_row['股市'].iloc[0] if not meta_row.empty else 'TW'

        holdings_data.append({
            '姓名': holding['姓名'],
            '代號': code,
            '股票名稱': stock_name,
            '股市': stock_market,
            '幣種': currency,
            '股數': shares,
            '平均成本': avg_cost,
            '市價': market_price,
            '臺幣成本': cost_twd,
            '臺幣市值': market_value_twd,
            '盈虧': profit,
            '盈虧率': profit_rate
        })

    stock_grouped = pd.DataFrame(holdings_data)

    if stock_grouped.empty:
        st.info("沒有持倉資料")
        return

    # 如果選擇合併分析，按股票代號合併不同姓名的持倉
    if merge_holdings and '姓名' in stock_grouped.columns:
        # 合併同一股票的持倉
        merged_data = []
        for code in stock_grouped['代號'].unique():
            code_data = stock_grouped[stock_grouped['代號'] == code]
            total_shares = code_data['股數'].sum()
            total_cost_twd = code_data['臺幣成本'].sum()
            total_value_twd = code_data['臺幣市值'].sum()

            # 加權平均成本
            weighted_avg_cost = (code_data['平均成本'] * code_data['股數']).sum() / total_shares if total_shares > 0 else 0

            merged_data.append({
                '姓名': '合併',
                '代號': code,
                '股票名稱': code_data['股票名稱'].iloc[0],
                '股市': code_data['股市'].iloc[0],
                '幣種': code_data['幣種'].iloc[0],
                '股數': total_shares,
                '平均成本': weighted_avg_cost,
                '市價': code_data['市價'].iloc[0],
                '臺幣成本': total_cost_twd,
                '臺幣市值': total_value_twd,
                '盈虧': total_value_twd - total_cost_twd,
                '盈虧率': ((total_value_twd - total_cost_twd) / total_cost_twd * 100) if total_cost_twd > 0 else 0
            })
        stock_grouped = pd.DataFrame(merged_data)

    st.write(f"📅 分析日期: {analysis_date_str}")

    # 總覽指標
    total_cost = stock_grouped['臺幣成本'].sum()
    total_value = stock_grouped['臺幣市值'].sum()
    total_profit = total_value - total_cost
    total_profit_rate = (total_profit / total_cost * 100) if total_cost > 0 else 0

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("持股數量", f"{len(stock_grouped)} 檔")
    col2.metric("總成本", f"NT$ {total_cost:,.0f}")
    col3.metric("總市值", f"NT$ {total_value:,.0f}")
    col4.metric("總盈虧", f"NT$ {total_profit:+,.0f}", f"{total_profit_rate:+.2f}%")

    st.divider()

    col_left, col_right = st.columns(2)

    with col_left:
        st.subheader("持股市值分布")
        if not stock_grouped.empty and stock_grouped['臺幣市值'].sum() > 0:
            fig_pie = px.pie(stock_grouped, values='臺幣市值', names='股票名稱', hole=0.4)
            st.plotly_chart(fig_pie, use_container_width=True)

    with col_right:
        st.subheader("盈虧分布")
        if not stock_grouped.empty:
            fig_dual = make_subplots(specs=[[{"secondary_y": True}]])

            colors = ['red' if x >= 0 else 'green' for x in stock_grouped['盈虧']]
            fig_dual.add_trace(
                go.Bar(
                    x=stock_grouped['股票名稱'],
                    y=stock_grouped['盈虧'],
                    name='盈虧金額',
                    marker_color=colors,
                    opacity=0.7,
                    text=[f"{x:,.0f}" for x in stock_grouped['盈虧']],
                    textposition='outside',
                    hovertemplate='%{x}<br>盈虧金額: %{y:,.0f}<extra></extra>'
                ),
                secondary_y=False
            )

            fig_dual.add_trace(
                go.Scatter(
                    x=stock_grouped['股票名稱'],
                    y=stock_grouped['盈虧率'],
                    name='盈虧率',
                    mode='lines+markers+text',
                    line=dict(color='blue', width=2),
                    marker=dict(size=8),
                    text=[f"{x:+.1f}%" for x in stock_grouped['盈虧率']],
                    textposition='top center',
                    hovertemplate='%{x}<br>盈虧率: %{y:.2f}%<extra></extra>'
                ),
                secondary_y=True
            )

            fig_dual.update_yaxes(title_text="盈虧金額 (NT$)", tickformat=",", secondary_y=False)
            fig_dual.update_yaxes(title_text="盈虧率 (%)", ticksuffix="%", secondary_y=True)
            fig_dual.update_layout(
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                hovermode="x unified"
            )

            st.plotly_chart(fig_dual, use_container_width=True)

    # 個股明細
    st.subheader("個股明細")
    display_df = stock_grouped[['代號', '股票名稱', '股數', '平均成本', '市價', '幣種', '臺幣成本', '臺幣市值', '盈虧', '盈虧率']].copy()

    def style_pnl(val, col_name):
        if col_name in ['盈虧', '盈虧率']:
            if isinstance(val, (int, float)):
                if val > 0:
                    return 'color: red'
                elif val < 0:
                    return 'color: green'
        return ''

    format_dict = {
        '股數': '{:,.0f}',
        '平均成本': '{:,.2f}',
        '市價': '{:,.2f}',
        '臺幣成本': '{:,.0f}',
        '臺幣市值': '{:,.0f}',
        '盈虧': '{:+,.0f}',
        '盈虧率': '{:+.2f}%'
    }

    styled_df = display_df.style.apply(
        lambda x: [style_pnl(v, x.name) for v in x], axis=0
    ).format(format_dict, na_rep='-')

    st.dataframe(styled_df, hide_index=True, use_container_width=True)

    # 整體持倉時間序列分析
    st.divider()
    st.subheader("📊 整體持倉時間序列分析")

    # 獲取所有日期
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT DISTINCT 日期 FROM (
            SELECT 日期 FROM stock_transactions
            UNION
            SELECT 日期 FROM stock_daily_prices
            UNION
            SELECT 基準日期 as 日期 FROM stock_initial_holdings
        ) ORDER BY 日期
    """)
    portfolio_dates = [row[0] for row in cursor.fetchall()]
    conn.close()

    if portfolio_dates:
        # 計算每個日期的總體投資組合價值
        portfolio_time_series = []

        # 決定要計算哪些人的持倉
        if merge_holdings:
            holder_names = ['藍景堂', '藍柏凱']
        else:
            holder_names = [selected_name] if selected_name else ['藍景堂', '藍柏凱']

        with st.spinner("正在計算投資組合歷史數據..."):
            for date_str in portfolio_dates:
                if date_str <= analysis_date_str:
                    # 計算該日期的所有持倉
                    day_total_cost = 0
                    day_total_value = 0

                    # 獲取所有股票代碼
                    all_codes = stock_grouped['代號'].unique()

                    for code in all_codes:
                        total_shares = 0
                        total_cost = 0
                        currency = '臺幣'

                        # 獲取股票幣別
                        meta_row = stock_meta[stock_meta['代號'] == code]
                        if not meta_row.empty:
                            currency = meta_row['幣種'].iloc[0]

                        for name in holder_names:
                            holding = calculate_holdings_at_date(name, code, date_str)
                            if holding['股數'] > 0:
                                total_shares += holding['股數']
                                total_cost += holding['總成本']

                        if total_shares > 0:
                            # 獲取市價
                            price = get_closing_price(code, date_str)
                            if price is None:
                                avg_cost = total_cost / total_shares if total_shares > 0 else 0
                                price = avg_cost

                            # 匯率換算（使用當日匯率）
                            rate = get_rate_for_date(config, date_str, currency)
                            day_total_cost += total_cost * rate
                            day_total_value += total_shares * price * rate

                    if day_total_cost > 0:
                        day_pnl = day_total_value - day_total_cost
                        day_pnl_rate = (day_pnl / day_total_cost * 100) if day_total_cost > 0 else 0

                        portfolio_time_series.append({
                            '日期': date_str,
                            '總成本': day_total_cost,
                            '總市值': day_total_value,
                            '盈虧金額': day_pnl,
                            '盈虧率': day_pnl_rate
                        })

        if len(portfolio_time_series) >= 2:
            portfolio_df = pd.DataFrame(portfolio_time_series)
            portfolio_df['日期'] = pd.to_datetime(portfolio_df['日期'])

            # 顯示統計摘要
            latest = portfolio_df.iloc[-1]
            earliest = portfolio_df.iloc[0]

            col1, col2, col3 = st.columns(3)
            with col1:
                value_change = latest['總市值'] - earliest['總市值']
                st.metric(
                    "市值變化",
                    f"NT$ {latest['總市值']:,.0f}",
                    f"{value_change:+,.0f}"
                )
            with col2:
                pnl_change = latest['盈虧金額'] - earliest['盈虧金額']
                st.metric(
                    "盈虧變化",
                    f"NT$ {latest['盈虧金額']:+,.0f}",
                    f"{pnl_change:+,.0f}"
                )
            with col3:
                rate_change = latest['盈虧率'] - earliest['盈虧率']
                st.metric(
                    "盈虧率變化",
                    f"{latest['盈虧率']:+.2f}%",
                    f"{rate_change:+.2f}%"
                )

            # 建立整體投資組合圖表
            fig_portfolio = make_subplots(
                rows=2, cols=2,
                subplot_titles=('總成本 vs 總市值', '市值走勢', '盈虧金額走勢', '盈虧率走勢'),
                specs=[[{}, {}], [{}, {}]]
            )

            # 總成本 vs 總市值
            fig_portfolio.add_trace(
                go.Scatter(x=portfolio_df['日期'], y=portfolio_df['總成本'],
                          name='總成本', mode='lines+markers',
                          line=dict(color='orange', width=2)),
                row=1, col=1
            )
            fig_portfolio.add_trace(
                go.Scatter(x=portfolio_df['日期'], y=portfolio_df['總市值'],
                          name='總市值', mode='lines+markers',
                          line=dict(color='blue', width=2)),
                row=1, col=1
            )

            # 市值走勢（填充區域）
            fig_portfolio.add_trace(
                go.Scatter(x=portfolio_df['日期'], y=portfolio_df['總市值'],
                          name='市值', mode='lines', fill='tozeroy',
                          line=dict(color='steelblue'), showlegend=False),
                row=1, col=2
            )

            # 盈虧金額走勢
            pnl_colors = ['red' if x >= 0 else 'green' for x in portfolio_df['盈虧金額']]
            fig_portfolio.add_trace(
                go.Bar(x=portfolio_df['日期'], y=portfolio_df['盈虧金額'],
                      name='盈虧金額', marker_color=pnl_colors, opacity=0.7,
                      showlegend=False),
                row=2, col=1
            )

            # 盈虧率走勢
            fig_portfolio.add_trace(
                go.Scatter(x=portfolio_df['日期'], y=portfolio_df['盈虧率'],
                          name='盈虧率', mode='lines+markers',
                          line=dict(color='purple', width=2),
                          showlegend=False),
                row=2, col=2
            )
            # 添加零線
            fig_portfolio.add_hline(y=0, line_dash="dash", line_color="gray", row=2, col=2)

            fig_portfolio.update_layout(
                height=600,
                showlegend=True,
                legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                hovermode="x unified"
            )

            # 格式化 Y 軸
            fig_portfolio.update_yaxes(tickformat=",", row=1, col=1)
            fig_portfolio.update_yaxes(tickformat=",", row=1, col=2)
            fig_portfolio.update_yaxes(tickformat=",", row=2, col=1)
            fig_portfolio.update_yaxes(ticksuffix="%", row=2, col=2)

            st.plotly_chart(fig_portfolio, use_container_width=True)

            # 顯示歷史數據表格
            with st.expander("📋 查看歷史數據"):
                display_portfolio = portfolio_df.copy()
                display_portfolio['日期'] = display_portfolio['日期'].dt.strftime('%Y-%m-%d')
                display_portfolio['總成本'] = display_portfolio['總成本'].apply(lambda x: f"{x:,.0f}")
                display_portfolio['總市值'] = display_portfolio['總市值'].apply(lambda x: f"{x:,.0f}")
                display_portfolio['盈虧金額'] = display_portfolio['盈虧金額'].apply(lambda x: f"{x:+,.0f}")
                display_portfolio['盈虧率'] = display_portfolio['盈虧率'].apply(lambda x: f"{x:+.2f}%")
                st.dataframe(display_portfolio, hide_index=True, use_container_width=True)
        else:
            st.info("需要至少 2 個日期的數據才能進行時間序列分析")
    else:
        st.info("沒有歷史資料可供分析")

    # 個股時間序列分析
    st.divider()
    st.subheader("📈 個股時間序列分析")

    # 獲取所有交易日期和收盤價日期
    conn = get_db_connection()
    cursor = conn.cursor()

    # 從交易記錄和收盤價表獲取所有日期
    cursor.execute("""
        SELECT DISTINCT 日期 FROM (
            SELECT 日期 FROM stock_transactions
            UNION
            SELECT 日期 FROM stock_daily_prices
            UNION
            SELECT 基準日期 as 日期 FROM stock_initial_holdings
        ) ORDER BY 日期
    """)
    all_dates = [row[0] for row in cursor.fetchall()]
    conn.close()

    if not all_dates:
        st.info("沒有歷史資料可供分析")
        return

    # 按市值排序股票
    sorted_stocks = stock_grouped.sort_values('臺幣市值', ascending=False)

    for _, stock_row in sorted_stocks.iterrows():
        code = stock_row['代號']
        stock_name = stock_row['股票名稱']
        stock_market = stock_row['股市']

        # 建立 Yahoo Finance 連結
        if stock_market in ['US', '美股']:
            yahoo_url = f"https://finance.yahoo.com/quote/{code}/"
        else:
            yahoo_url = f"https://finance.yahoo.com/quote/{code}.TW/"

        # 標題顯示：合併模式不顯示姓名，分開模式顯示姓名
        if merge_holdings:
            expander_title = f"📊 {code} - {stock_name}"
        else:
            holder_display = stock_row['姓名'] if '姓名' in stock_row else ''
            expander_title = f"📊 {code} - {stock_name}【{holder_display}】"

        with st.expander(expander_title, expanded=True):
            col_link1, col_link2 = st.columns([3, 1])
            with col_link1:
                st.write(f"**股市:** {stock_market}")
            with col_link2:
                st.link_button("🔗 Yahoo Finance", yahoo_url)

            # 計算每個日期的持倉狀態
            time_series_data = []

            # 決定要計算哪些人的持倉
            if merge_holdings:
                # 合併模式：計算所有人的持倉總和
                holder_names = ['藍景堂', '藍柏凱']
            else:
                # 分開模式：只計算該筆記錄的人
                holder_name = stock_row['姓名'] if '姓名' in stock_row else (selected_name if selected_name else '藍景堂')
                holder_names = [holder_name]

            for date_str in all_dates:
                if date_str <= analysis_date_str:
                    # 計算該日期的持倉（合併或單獨）
                    total_shares = 0
                    total_cost = 0
                    currency = '臺幣'

                    for name in holder_names:
                        holding = calculate_holdings_at_date(name, code, date_str)
                        if holding['股數'] > 0:
                            total_shares += holding['股數']
                            total_cost += holding['總成本']
                            currency = holding['幣種']

                    if total_shares > 0:
                        # 獲取市價
                        price = get_closing_price(code, date_str)
                        avg_cost = total_cost / total_shares if total_shares > 0 else 0
                        if price is None:
                            price = avg_cost

                        # 計算市值和盈虧（使用當日匯率）
                        rate = get_rate_for_date(config, date_str, currency)
                        market_value = total_shares * price * rate
                        cost_twd = total_cost * rate
                        profit = market_value - cost_twd
                        profit_rate = (profit / cost_twd * 100) if cost_twd > 0 else 0

                        time_series_data.append({
                            '日期': date_str,
                            '股數': total_shares,
                            '平均成本': avg_cost,
                            '市價': price,
                            '臺幣成本': cost_twd,
                            '臺幣市值': market_value,
                            '盈虧金額': profit,
                            '盈虧率': profit_rate
                        })

            if len(time_series_data) >= 2:
                ts_df = pd.DataFrame(time_series_data)
                ts_df['日期'] = pd.to_datetime(ts_df['日期'])

                # 建立子圖
                fig = make_subplots(
                    rows=2, cols=2,
                    subplot_titles=('市價 vs 平均成本', '持股數量', '市值變化', '盈虧金額 & 盈虧率'),
                    specs=[[{}, {}], [{}, {"secondary_y": True}]]
                )

                # 市價 vs 平均成本
                fig.add_trace(go.Scatter(x=ts_df['日期'], y=ts_df['市價'],
                                        name='市價', mode='lines+markers',
                                        line=dict(color='blue')), row=1, col=1)
                fig.add_trace(go.Scatter(x=ts_df['日期'], y=ts_df['平均成本'],
                                        name='平均成本', mode='lines+markers',
                                        line=dict(color='orange')), row=1, col=1)

                # 持股數量
                fig.add_trace(go.Bar(x=ts_df['日期'], y=ts_df['股數'],
                                    name='股數', marker_color='#3498db', showlegend=False), row=1, col=2)

                # 市值變化
                fig.add_trace(go.Scatter(x=ts_df['日期'], y=ts_df['臺幣市值'],
                                        name='市值', mode='lines+markers', fill='tozeroy',
                                        showlegend=False), row=2, col=1)

                # 盈虧金額 + 盈虧率
                pnl_colors = ['red' if x >= 0 else 'green' for x in ts_df['盈虧金額']]
                fig.add_trace(go.Bar(x=ts_df['日期'], y=ts_df['盈虧金額'],
                                    name='盈虧金額', marker_color=pnl_colors, opacity=0.7),
                             row=2, col=2, secondary_y=False)

                fig.add_trace(go.Scatter(x=ts_df['日期'], y=ts_df['盈虧率'],
                                        name='盈虧率', mode='lines+markers',
                                        line=dict(color='purple', width=2),
                                        marker=dict(size=8)),
                             row=2, col=2, secondary_y=True)

                fig.update_yaxes(title_text="盈虧金額", row=2, col=2, secondary_y=False)
                fig.update_yaxes(title_text="盈虧率(%)", ticksuffix="%", row=2, col=2, secondary_y=True)

                # 圖表標題：分開模式顯示姓名
                if merge_holdings:
                    chart_title = f"{stock_name} ({code}) 時間序列分析"
                else:
                    holder_display = stock_row['姓名'] if '姓名' in stock_row else ''
                    chart_title = f"{stock_name} ({code}) 時間序列分析【{holder_display}】"

                fig.update_layout(
                    title=dict(text=chart_title, x=0.5, xanchor='center'),
                    height=550,
                    showlegend=True,
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
                )
                st.plotly_chart(fig, use_container_width=True)

            elif len(time_series_data) == 1:
                # 只有一筆資料
                data = time_series_data[0]
                col1, col2, col3, col4 = st.columns(4)
                col1.metric("股數", f"{data['股數']:,.0f}")
                col2.metric("市價", f"{data['市價']:,.2f}")
                col3.metric("市值", f"NT$ {data['臺幣市值']:,.0f}")
                col4.metric("盈虧率", f"{data['盈虧率']:+.2f}%")
            else:
                st.info("此股票沒有足夠的歷史資料")

# ==================== 分析圖表 ====================
def show_asset_analysis(config):
    """資產分析圖表（使用計算引擎）"""
    st.subheader("資產分析")
    st.caption("💡 基於交易記錄計算，顯示當前資產分布")

    # 使用今天日期計算資產
    today_str = datetime.now().strftime('%Y-%m-%d')

    # 計算資產
    assets_df = calculate_all_assets_at_date(today_str, config)
    latest_asset_total = assets_df['臺幣金額'].sum() if not assets_df.empty else 0
    latest_asset_count = len(assets_df) if not assets_df.empty else 0

    # 計算股票
    holdings_df = calculate_all_holdings_at_date(today_str)
    latest_stock_total = 0
    latest_stock_count = 0
    stock_rows = []

    if not holdings_df.empty:
        latest_stock_count = len(holdings_df)
        for _, row in holdings_df.iterrows():
            price = get_closing_price(row['代號'], today_str)
            if price and row['股數'] > 0:
                currency = row.get('幣種', '臺幣')
                rate = get_rate_for_date(config, today_str, currency)
                twd_value = row['股數'] * price * rate
                latest_stock_total += twd_value
                stock_rows.append({
                    '姓名': row.get('姓名', ''),
                    '機構': '',
                    '類型': '股票',
                    '幣種': currency,
                    '日期': datetime.now().date(),
                    '臺幣金額': twd_value
                })

    # 計算民間借出（應收款項）
    loan_summary = get_loan_summary(None, config)
    loans_out = loan_summary.get('借出進行中', 0)
    loans_out_count = loan_summary.get('借出筆數', 0)

    # 加入民間借出到資料中
    loan_rows = []
    if loans_out > 0:
        loans_df = load_personal_loans()
        if not loans_df.empty:
            active_loans_out = loans_df[(loans_df['借貸類型'] == '借出') & (loans_df['狀態'] == '進行中')]
            for _, loan in active_loans_out.iterrows():
                loan_currency = loan.get('幣種', '臺幣')
                loan_amount = loan.get('金額', 0)
                if loan_currency != '臺幣':
                    rate = get_rate_for_date(config, today_str, loan_currency)
                    twd_amount = loan_amount * rate
                else:
                    twd_amount = loan_amount
                loan_rows.append({
                    '姓名': loan.get('己方姓名', ''),
                    '機構': loan.get('對方姓名', ''),
                    '類型': '民間借貸',
                    '幣種': loan_currency,
                    '日期': datetime.now().date(),
                    '臺幣金額': twd_amount
                })

    # 建立合併資料（使用計算後的資料）
    all_rows = []
    if not assets_df.empty:
        all_rows.append(assets_df.copy())
    if stock_rows:
        all_rows.append(pd.DataFrame(stock_rows))
    if loan_rows:
        all_rows.append(pd.DataFrame(loan_rows))

    if all_rows:
        combined_df = pd.concat(all_rows, ignore_index=True)
    else:
        combined_df = pd.DataFrame()

    if combined_df.empty:
        st.warning("沒有資料可供分析")
        return

    # 顯示統計摘要
    total_amount = latest_asset_total + latest_stock_total + loans_out
    col1, col2, col3 = st.columns(3)
    col1.metric("非股票資產", f"NT$ {latest_asset_total:,.0f}", f"{latest_asset_count} 筆")
    col2.metric("股票市值", f"NT$ {latest_stock_total:,.0f}", f"{latest_stock_count} 檔")
    col3.metric("借出應收", f"NT$ {loans_out:,.0f}", f"{loans_out_count} 筆")

    col1, col2, col3 = st.columns(3)
    col1.metric("合計總資產", f"NT$ {total_amount:,.0f}")
    if total_amount > 0:
        stock_ratio = (latest_stock_total / total_amount) * 100
        col2.metric("股票占比", f"{stock_ratio:.1f}%")
        loan_ratio = (loans_out / total_amount) * 100
        col3.metric("借出占比", f"{loan_ratio:.1f}%")
    else:
        col2.metric("股票占比", "N/A")
        col3.metric("借出占比", "N/A")

    st.divider()
    st.subheader("分析選項")
    col1, col2, col3 = st.columns(3)
    with col1:
        show_pie_person = st.checkbox("依姓名分布", value=True)
        show_pie_type = st.checkbox("依類型分布", value=True)
    with col2:
        show_bar_org = st.checkbox("依機構分布", value=True)
        show_liquidity = st.checkbox("依流動性分布", value=True)
    with col3:
        show_pie_currency = st.checkbox("依幣種分布", value=True)

    # 注意：趨勢圖已移至「淨資產分析」分頁
    st.caption("💡 趨勢分析請使用「淨資產分析」分頁")

    # 流動性分類定義
    liquidity_map = {
        '活儲': '高流動性',
        '定存': '中流動性',
        '基金': '中流動性',
        'ibrain': '中流動性',
        '股票': '中流動性',
        '理財': '中流動性',
        '民間借貸': '低流動性',
        '儲蓄險': '低流動性',
        '保險': '低流動性',
        '退休金': '低流動性',
        '房子': '不動產',
        '車子': '消耗品',
    }

    # 為資料加入流動性分類
    combined_df['流動性'] = combined_df['類型'].map(liquidity_map).fillna('其他')

    st.divider()

    # 使用計算後的資料顯示分布圖
    if show_pie_person:
        st.subheader(f"依姓名資產分布 ({today_str})")
        name_data = combined_df.groupby('姓名')['臺幣金額'].sum().reset_index()
        fig = px.pie(name_data, values='臺幣金額', names='姓名', hole=0.4)
        fig.update_traces(textposition='inside', textinfo='percent+label')
        st.plotly_chart(fig, use_container_width=True, key='asset_analysis_pie_person')

    if show_pie_type:
        st.subheader(f"依類型資產分布 ({today_str})")
        type_data = combined_df.groupby('類型')['臺幣金額'].sum().reset_index()
        fig = px.pie(type_data, values='臺幣金額', names='類型', hole=0.4)
        fig.update_traces(textposition='inside', textinfo='percent+label')
        st.plotly_chart(fig, use_container_width=True, key='asset_analysis_pie_type')

    if show_bar_org:
        st.subheader(f"依機構資產分布 ({today_str})")
        org_data = combined_df.groupby('機構')['臺幣金額'].sum().sort_values(ascending=True).reset_index()
        fig = px.bar(org_data, x='臺幣金額', y='機構', orientation='h',
                    color='臺幣金額', color_continuous_scale='Blues')
        fig.update_layout(height=max(300, len(org_data) * 30))
        st.plotly_chart(fig, use_container_width=True, key='asset_analysis_bar_org')

    if show_liquidity:
        st.subheader(f"依流動性資產分布 ({today_str})")

        # 流動性順序
        liquidity_order = ['高流動性', '中流動性', '低流動性', '不動產', '消耗品', '其他']

        liquidity_data = combined_df.groupby('流動性')['臺幣金額'].sum().reset_index()
        liquidity_data['流動性'] = pd.Categorical(liquidity_data['流動性'], categories=liquidity_order, ordered=True)
        liquidity_data = liquidity_data.sort_values('流動性')

        # 計算百分比
        total = liquidity_data['臺幣金額'].sum()
        liquidity_data['百分比'] = (liquidity_data['臺幣金額'] / total * 100).round(1)

        col_left, col_right = st.columns(2)

        with col_left:
            # 圓餅圖
            colors = {'高流動性': '#2ecc71', '中流動性': '#3498db', '低流動性': '#f39c12', '不動產': '#9b59b6', '消耗品': '#e74c3c', '其他': '#95a5a6'}
            fig_pie = px.pie(liquidity_data, values='臺幣金額', names='流動性', hole=0.4,
                            color='流動性', color_discrete_map=colors)
            fig_pie.update_traces(textposition='inside', textinfo='percent+label')
            st.plotly_chart(fig_pie, use_container_width=True, key='asset_analysis_pie_liquidity')

        with col_right:
            # 長條圖顯示金額
            fig_bar = go.Figure()
            bar_colors = [colors.get(x, '#95a5a6') for x in liquidity_data['流動性']]
            fig_bar.add_trace(go.Bar(
                x=liquidity_data['流動性'],
                y=liquidity_data['臺幣金額'],
                marker_color=bar_colors,
                text=[f"NT$ {x:,.0f}<br>({p:.1f}%)" for x, p in zip(liquidity_data['臺幣金額'], liquidity_data['百分比'])],
                textposition='outside'
            ))
            fig_bar.update_layout(
                yaxis_title="金額 (NT$)",
                yaxis_tickformat=",",
                showlegend=False
            )
            st.plotly_chart(fig_bar, use_container_width=True, key='asset_analysis_bar_liquidity')

        # 流動性明細表
        detail_data = combined_df.groupby(['流動性', '類型'])['臺幣金額'].sum().reset_index()
        detail_data['流動性'] = pd.Categorical(detail_data['流動性'], categories=liquidity_order, ordered=True)
        detail_data = detail_data.sort_values(['流動性', '臺幣金額'], ascending=[True, False])
        detail_data['金額'] = detail_data['臺幣金額'].apply(lambda x: f"NT$ {x:,.0f}")
        detail_data['佔比'] = (detail_data['臺幣金額'] / total * 100).apply(lambda x: f"{x:.1f}%")
        st.dataframe(detail_data[['流動性', '類型', '金額', '佔比']], hide_index=True, use_container_width=True)

    if show_pie_currency:
        st.subheader(f"依幣種資產分布 ({today_str})")
        currency_data = combined_df.groupby('幣種')['臺幣金額'].sum().reset_index()
        fig = px.pie(currency_data, values='臺幣金額', names='幣種', hole=0.4)
        fig.update_traces(textposition='inside', textinfo='percent+label')
        st.plotly_chart(fig, use_container_width=True, key='asset_analysis_pie_currency')

def show_net_worth_analysis(config):
    """淨資產分析圖表（使用計算引擎）"""
    st.subheader("淨資產趨勢分析")
    st.caption("💡 基於交易記錄計算，選擇日期範圍和間隔進行分析")

    # 日期範圍和間隔選擇
    col1, col2, col3 = st.columns(3)
    with col1:
        # 預設起始日期為6個月前
        default_start = datetime.now().date() - timedelta(days=180)
        start_date = st.date_input("起始日期", value=default_start, key='networth_start')
    with col2:
        end_date = st.date_input("結束日期", value=datetime.now().date(), key='networth_end')
    with col3:
        interval = st.selectbox("分析間隔", ['每月', '每週', '每日'], index=0, key='networth_interval')

    if start_date >= end_date:
        st.warning("起始日期必須早於結束日期")
        return

    # 根據間隔生成日期列表
    analysis_dates = []
    current = start_date
    while current <= end_date:
        analysis_dates.append(current)
        if interval == '每月':
            # 移到下個月同一天
            if current.month == 12:
                current = current.replace(year=current.year + 1, month=1)
            else:
                try:
                    current = current.replace(month=current.month + 1)
                except ValueError:
                    # 處理月底日期（如1/31跳到2/28）
                    current = (current.replace(day=1) + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        elif interval == '每週':
            current = current + timedelta(days=7)
        else:  # 每日
            current = current + timedelta(days=1)

    if len(analysis_dates) < 2:
        st.warning("日期範圍太短，請擴大範圍")
        return

    if len(analysis_dates) > 100:
        st.warning(f"資料點太多（{len(analysis_dates)}個），請縮小範圍或增大間隔")
        return

    # 取得民間借貸摘要（目前只有當前狀態）
    loan_summary = get_loan_summary(config=config)
    loans_out = loan_summary.get('借出進行中', 0)
    loans_in = loan_summary.get('借入進行中', 0)

    # 計算每個日期的資產、負債、淨資產
    net_worth_data = []

    progress_bar = st.progress(0, text="計算中...")
    for i, date in enumerate(analysis_dates):
        date_str = date.strftime('%Y-%m-%d')
        progress_bar.progress((i + 1) / len(analysis_dates), text=f"計算 {date_str}...")

        # 使用計算引擎計算資產
        assets_on_date = calculate_all_assets_at_date(date_str, config)
        asset_on_date = assets_on_date['臺幣金額'].sum() if not assets_on_date.empty else 0

        # 使用計算引擎計算股票市值
        holdings_on_date = calculate_all_holdings_at_date(date_str)
        stock_on_date = 0
        if not holdings_on_date.empty:
            for _, row in holdings_on_date.iterrows():
                price = get_closing_price(row['代號'], date_str)
                if price and row['股數'] > 0:
                    currency = row.get('幣種', '臺幣')
                    rate = get_rate_for_date(config, date_str, currency)
                    stock_on_date += row['股數'] * price * rate

        # 計算負債總額
        liability_on_date = get_total_liabilities_by_date(date_str)

        # 計算淨資產 (包含民間借貸)
        total_asset = asset_on_date + stock_on_date + loans_out
        total_liability = liability_on_date + loans_in
        net_worth = total_asset - total_liability

        net_worth_data.append({
            '日期': date,
            '非股票資產': asset_on_date,
            '股票市值': stock_on_date,
            '借出應收': loans_out,
            '總資產': total_asset,
            '銀行負債': liability_on_date,
            '借入應付': loans_in,
            '總負債': total_liability,
            '淨資產': net_worth
        })

    progress_bar.empty()  # 清除進度條
    net_worth_df = pd.DataFrame(net_worth_data)

    if net_worth_df.empty:
        st.warning("沒有足夠的資料進行分析")
        return

    # 顯示最新數據摘要
    latest = net_worth_df.iloc[-1]

    # 第一行：資產明細
    st.write("**資產明細**")
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("非股票資產", f"NT$ {latest['非股票資產']:,.0f}")
    col2.metric("股票市值", f"NT$ {latest['股票市值']:,.0f}")
    col3.metric("借出應收", f"NT$ {latest['借出應收']:,.0f}")
    col4.metric("總資產", f"NT$ {latest['總資產']:,.0f}")

    # 第二行：負債與淨資產
    st.write("**負債與淨資產**")
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("銀行負債", f"NT$ {latest['銀行負債']:,.0f}")
    col2.metric("借入應付", f"NT$ {latest['借入應付']:,.0f}")
    col3.metric("總負債", f"NT$ {latest['總負債']:,.0f}")
    col4.metric("淨資產", f"NT$ {latest['淨資產']:,.0f}")

    # 計算資產淨值率
    if latest['總資產'] > 0:
        equity_ratio = (latest['淨資產'] / latest['總資產']) * 100
        col4.metric("資產淨值率", f"{equity_ratio:.1f}%")
    else:
        col4.metric("資產淨值率", "N/A")

    st.divider()

    # 分析選項
    col1, col2 = st.columns(2)
    with col1:
        show_net_worth_trend = st.checkbox("淨資產趨勢", value=True, key='show_net_worth_trend')
        show_asset_liability_trend = st.checkbox("資產負債趨勢", value=True, key='show_asset_liability_trend')
    with col2:
        show_composition = st.checkbox("資產負債組成", value=True, key='show_composition')
        show_ratio_trend = st.checkbox("淨值率趨勢", value=True, key='show_ratio_trend')

    # 淨資產趨勢圖
    if show_net_worth_trend and len(net_worth_df) >= 2:
        st.subheader("淨資產變化趨勢")

        # 計算變動
        net_worth_df['淨資產變動'] = net_worth_df['淨資產'].diff().fillna(0)
        first_val = net_worth_df['淨資產'].iloc[0]
        net_worth_df['成長率'] = ((net_worth_df['淨資產'] - first_val) / abs(first_val) * 100).fillna(0) if first_val != 0 else 0

        fig = make_subplots(specs=[[{"secondary_y": True}]])

        # 淨資產金額
        fig.add_trace(
            go.Bar(
                x=net_worth_df['日期'],
                y=net_worth_df['淨資產'],
                name='淨資產',
                marker_color=['green' if x >= 0 else 'red' for x in net_worth_df['淨資產']],
                opacity=0.7
            ),
            secondary_y=False
        )

        # 成長率折線
        fig.add_trace(
            go.Scatter(
                x=net_worth_df['日期'],
                y=net_worth_df['成長率'],
                name='成長率',
                mode='lines+markers',
                line=dict(color='purple', width=2)
            ),
            secondary_y=True
        )

        # 計算 Y 軸範圍（可配置起始百分比）
        y_axis_pct = config.get('圖表設定', {}).get('Y軸起始百分比', 90) / 100
        nw_min = net_worth_df['淨資產'].min()
        nw_max = net_worth_df['淨資產'].max()
        nw_y_base = nw_min * y_axis_pct if nw_min > 0 else nw_min * (2 - y_axis_pct)
        nw_y_top = nw_max * 1.05 if nw_max > 0 else nw_max * 0.95

        fig.update_layout(
            title=f"淨資產趨勢與成長率（Y軸從{int(y_axis_pct*100)}%起始值開始）",
            hovermode='x unified',
            legend=dict(orientation="h", yanchor="bottom", y=1.02)
        )
        fig.update_yaxes(title_text="淨資產 (NT$)", range=[nw_y_base, nw_y_top], secondary_y=False)
        fig.update_yaxes(title_text="成長率 (%)", ticksuffix="%", secondary_y=True)

        st.plotly_chart(fig, use_container_width=True)

    elif show_net_worth_trend:
        st.info("需要至少兩個不同日期的資料才能顯示趨勢圖")

    # 資產負債趨勢圖
    if show_asset_liability_trend and len(net_worth_df) >= 2:
        st.subheader("資產與負債變化趨勢")

        fig = go.Figure()

        # 總資產
        fig.add_trace(go.Scatter(
            x=net_worth_df['日期'],
            y=net_worth_df['總資產'],
            name='總資產',
            mode='lines+markers',
            fill='tozeroy',
            line=dict(color='#2ecc71'),
            fillcolor='rgba(46, 204, 113, 0.3)'
        ))

        # 總負債
        fig.add_trace(go.Scatter(
            x=net_worth_df['日期'],
            y=net_worth_df['總負債'],
            name='總負債',
            mode='lines+markers',
            fill='tozeroy',
            line=dict(color='#e74c3c'),
            fillcolor='rgba(231, 76, 60, 0.3)'
        ))

        # 淨資產
        fig.add_trace(go.Scatter(
            x=net_worth_df['日期'],
            y=net_worth_df['淨資產'],
            name='淨資產',
            mode='lines+markers',
            line=dict(color='#3498db', width=3)
        ))

        # 計算 Y 軸範圍（可配置起始百分比）
        y_axis_pct = config.get('圖表設定', {}).get('Y軸起始百分比', 90) / 100
        all_min = min(net_worth_df['總資產'].min(), net_worth_df['淨資產'].min())
        all_max = net_worth_df['總資產'].max()
        al_y_base = all_min * y_axis_pct if all_min > 0 else 0
        al_y_top = all_max * 1.05

        fig.update_layout(
            title=f"資產、負債與淨資產趨勢（Y軸從{int(y_axis_pct*100)}%起始值開始）",
            yaxis_title="金額 (NT$)",
            yaxis=dict(range=[al_y_base, al_y_top]),
            hovermode='x unified',
            legend=dict(orientation="h", yanchor="bottom", y=1.02)
        )

        st.plotly_chart(fig, use_container_width=True)

    elif show_asset_liability_trend:
        st.info("需要至少兩個不同日期的資料才能顯示趨勢圖")

    # 資產負債組成圓餅圖
    if show_composition:
        st.subheader("最新資產負債組成")

        col1, col2 = st.columns(2)

        with col1:
            # 資產組成
            asset_composition = pd.DataFrame({
                '類別': ['非股票資產', '股票市值'],
                '金額': [latest['非股票資產'], latest['股票市值']]
            })
            asset_composition = asset_composition[asset_composition['金額'] > 0]

            if not asset_composition.empty:
                fig_asset = px.pie(
                    asset_composition,
                    values='金額',
                    names='類別',
                    title='資產組成',
                    color_discrete_sequence=['#3498db', '#9b59b6']
                )
                fig_asset.update_traces(textposition='inside', textinfo='percent+label')
                st.plotly_chart(fig_asset, use_container_width=True)
            else:
                st.info("沒有資產資料")

        with col2:
            # 資產 vs 負債
            if latest['總資產'] > 0 or latest['總負債'] > 0:
                balance_data = pd.DataFrame({
                    '類別': ['總資產', '總負債'],
                    '金額': [latest['總資產'], latest['總負債']]
                })

                fig_balance = px.bar(
                    balance_data,
                    x='類別',
                    y='金額',
                    title='資產 vs 負債',
                    color='類別',
                    color_discrete_map={'總資產': '#2ecc71', '總負債': '#e74c3c'}
                )
                fig_balance.update_layout(showlegend=False)
                st.plotly_chart(fig_balance, use_container_width=True)
            else:
                st.info("沒有資料")

    # 淨值率趨勢
    if show_ratio_trend and len(net_worth_df) >= 2:
        st.subheader("資產淨值率趨勢")

        # 計算淨值率
        net_worth_df['淨值率'] = (net_worth_df['淨資產'] / net_worth_df['總資產'] * 100).fillna(0)
        net_worth_df['負債比率'] = (net_worth_df['總負債'] / net_worth_df['總資產'] * 100).fillna(0)

        fig = go.Figure()

        # 淨值率
        fig.add_trace(go.Scatter(
            x=net_worth_df['日期'],
            y=net_worth_df['淨值率'],
            name='淨值率',
            mode='lines+markers',
            fill='tozeroy',
            line=dict(color='#2ecc71')
        ))

        # 負債比率
        fig.add_trace(go.Scatter(
            x=net_worth_df['日期'],
            y=net_worth_df['負債比率'],
            name='負債比率',
            mode='lines+markers',
            line=dict(color='#e74c3c')
        ))

        fig.update_layout(
            title="淨值率與負債比率趨勢",
            yaxis_title="百分比 (%)",
            yaxis_ticksuffix="%",
            hovermode='x unified',
            legend=dict(orientation="h", yanchor="bottom", y=1.02)
        )

        st.plotly_chart(fig, use_container_width=True)

        # 顯示數據表格
        st.write("**歷史數據**")
        display_df = net_worth_df[['日期', '總資產', '總負債', '淨資產', '淨值率', '負債比率']].copy()
        display_df['日期'] = display_df['日期'].apply(lambda x: x.strftime('%Y-%m-%d') if hasattr(x, 'strftime') else str(x))
        display_df['總資產'] = display_df['總資產'].apply(lambda x: f"${x:,.0f}")
        display_df['總負債'] = display_df['總負債'].apply(lambda x: f"${x:,.0f}")
        display_df['淨資產'] = display_df['淨資產'].apply(lambda x: f"${x:,.0f}")
        display_df['淨值率'] = display_df['淨值率'].apply(lambda x: f"{x:.1f}%")
        display_df['負債比率'] = display_df['負債比率'].apply(lambda x: f"{x:.1f}%")
        st.dataframe(display_df, use_container_width=True, hide_index=True)

    elif show_ratio_trend:
        st.info("需要至少兩個不同日期的資料才能顯示趨勢圖")

    # 負債明細
    st.divider()
    st.subheader("負債明細")

    latest_date_str = latest['日期'].strftime('%Y-%m-%d') if pd.notna(latest['日期']) and hasattr(latest['日期'], 'strftime') else str(latest['日期']) if pd.notna(latest['日期']) else None
    if latest_date_str:
        liability_detail = get_liability_snapshot_by_date(latest_date_str)
        if not liability_detail.empty:
            # 按負債類型分組
            liability_by_type = liability_detail.groupby('負債類型').agg({
                '臺幣金額': 'sum'
            }).reset_index()

            col1, col2 = st.columns(2)

            with col1:
                if not liability_by_type.empty:
                    fig = px.pie(
                        liability_by_type,
                        values='臺幣金額',
                        names='負債類型',
                        title='負債類型分布',
                        color_discrete_sequence=px.colors.sequential.Reds
                    )
                    fig.update_traces(textposition='inside', textinfo='percent+label')
                    st.plotly_chart(fig, use_container_width=True)

            with col2:
                st.write("**負債明細表**")
                display_cols = ['姓名', '機構', '負債類型', '剩餘本金', '臺幣金額']
                available_cols = [c for c in display_cols if c in liability_detail.columns]
                st.dataframe(liability_detail[available_cols], use_container_width=True, hide_index=True)
        else:
            st.info("該日期沒有負債盤點資料")
    else:
        st.info("無法取得日期資訊")

def show_diff_analysis(config):
    """差異分析 - 比較兩個時間點的資產變化（使用計算引擎）"""
    st.subheader("資產差異分析")
    st.caption("💡 基於交易記錄計算，可比較任意兩個日期。匯率影響已分離顯示。")

    # 日期選擇 - 使用 date_input 允許選擇任意日期
    col1, col2, col3 = st.columns([2, 2, 3])
    with col1:
        # 預設起始日期為30天前
        default_start = datetime.now().date() - timedelta(days=30)
        start_date_input = st.date_input("起始日期", value=default_start, key='diff_start_date')
        start_date = start_date_input.strftime('%Y-%m-%d')

    with col2:
        end_date_input = st.date_input("結束日期", value=datetime.now().date(), key='diff_end_date')
        end_date = end_date_input.strftime('%Y-%m-%d')

    with col3:
        # 匯率計算方式選擇
        rate_mode = st.radio(
            "匯率計算方式",
            ["統一使用結束日匯率", "各用當日匯率（含匯率影響）"],
            key='diff_rate_mode',
            horizontal=True,
            help="統一使用結束日匯率可消除匯率波動影響，更準確反映實際資產變化"
        )
        use_unified_rate = rate_mode == "統一使用結束日匯率"

    if start_date == end_date:
        st.warning("請選擇兩個不同的日期")
        return

    if start_date > end_date:
        start_date, end_date = end_date, start_date
        st.info(f"已自動調整日期順序: {start_date} → {end_date}")

    # ========== 篩選選項 ==========
    # 先載入所有資料以獲取可用選項
    all_start_assets = calculate_all_assets_at_date(start_date, config)
    all_end_assets = calculate_all_assets_at_date(end_date, config)

    # 也載入股票持倉以獲取姓名選項
    all_start_holdings = calculate_all_holdings_at_date(start_date)
    all_end_holdings = calculate_all_holdings_at_date(end_date)

    # 合併所有可用的選項
    all_types = set()
    all_names = set()
    all_institutions = set()

    for df in [all_start_assets, all_end_assets]:
        if not df.empty:
            if '類型' in df.columns:
                all_types.update(df['類型'].dropna().unique())
            if '姓名' in df.columns:
                all_names.update(df['姓名'].dropna().unique())
            if '機構' in df.columns:
                all_institutions.update(df['機構'].dropna().unique())

    # 從股票持倉中添加姓名選項
    for df in [all_start_holdings, all_end_holdings]:
        if not df.empty and '姓名' in df.columns:
            all_names.update(df['姓名'].dropna().unique())

    # 篩選選項UI
    with st.expander("🔍 篩選條件", expanded=False):
        filter_col1, filter_col2, filter_col3 = st.columns(3)

        with filter_col1:
            type_options = ['全部'] + sorted(list(all_types))
            selected_type = st.selectbox("類型", type_options, key='diff_filter_type')

        with filter_col2:
            name_options = ['全部'] + sorted(list(all_names))
            selected_name = st.selectbox("姓名", name_options, key='diff_filter_name')

        with filter_col3:
            inst_options = ['全部'] + sorted(list(all_institutions))
            selected_inst = st.selectbox("機構", inst_options, key='diff_filter_inst')

    # 套用篩選
    def apply_filters(df):
        if df.empty:
            return df
        filtered = df.copy()
        if selected_type != '全部' and '類型' in filtered.columns:
            filtered = filtered[filtered['類型'] == selected_type]
        if selected_name != '全部' and '姓名' in filtered.columns:
            filtered = filtered[filtered['姓名'] == selected_name]
        if selected_inst != '全部' and '機構' in filtered.columns:
            filtered = filtered[filtered['機構'] == selected_inst]
        return filtered

    st.divider()

    # ========== 計算資產（支援統一匯率模式）==========

    # 套用篩選條件
    start_assets_raw = apply_filters(all_start_assets)
    end_assets = apply_filters(all_end_assets)

    # 計算非股票資產臺幣金額
    fx_impact_assets = 0  # 匯率影響金額

    if use_unified_rate and not start_assets_raw.empty:
        # 使用結束日匯率重新計算起始資產
        start_assets = start_assets_raw.copy()
        for idx, row in start_assets.iterrows():
            currency = row['幣種']
            orig_amount = row['原幣金額']
            end_rate = get_rate_for_date(config, end_date, currency)
            start_rate = row['匯率']  # 原本使用的匯率

            # 使用結束日匯率計算
            new_twd = orig_amount * end_rate
            start_assets.at[idx, '臺幣金額'] = new_twd
            start_assets.at[idx, '匯率'] = end_rate

            # 計算匯率影響（原本金額 - 新金額）
            if currency != '臺幣':
                fx_impact_assets += (orig_amount * start_rate) - new_twd
    else:
        start_assets = start_assets_raw

    start_asset_total = start_assets['臺幣金額'].sum() if not start_assets.empty else 0
    end_asset_total = end_assets['臺幣金額'].sum() if not end_assets.empty else 0

    # ========== 計算股票市值 ==========
    # 使用之前載入的資料，並套用姓名篩選
    start_holdings = all_start_holdings.copy() if not all_start_holdings.empty else pd.DataFrame()
    end_holdings = all_end_holdings.copy() if not all_end_holdings.empty else pd.DataFrame()

    if selected_name != '全部':
        if not start_holdings.empty and '姓名' in start_holdings.columns:
            start_holdings = start_holdings[start_holdings['姓名'] == selected_name]
        if not end_holdings.empty and '姓名' in end_holdings.columns:
            end_holdings = end_holdings[end_holdings['姓名'] == selected_name]

    start_stock_total = 0
    end_stock_total = 0
    start_stock_cost_total = 0  # 起始日股票成本
    end_stock_cost_total = 0    # 結束日股票成本
    fx_impact_stocks = 0  # 股票匯率影響

    start_stocks_rows = []
    start_missing_price = []  # 記錄缺少價格的股票
    if not start_holdings.empty:
        for _, row in start_holdings.iterrows():
            if row['股數'] <= 0:
                continue
            price = get_closing_price(row['代號'], start_date)
            currency = row.get('幣種', '臺幣')
            cost = row.get('總成本', 0)

            # 如果沒有收盤價，使用平均成本作為估價
            if not price:
                avg_cost = row.get('平均成本', 0)
                if avg_cost and avg_cost > 0:
                    price = avg_cost
                    start_missing_price.append(f"{row['代號']} (使用平均成本)")
                else:
                    # 完全沒有價格資料，使用 0
                    price = 0
                    start_missing_price.append(f"{row['代號']} (無價格)")

            if use_unified_rate:
                rate = get_rate_for_date(config, end_date, currency)
                orig_rate = get_rate_for_date(config, start_date, currency)
                if currency != '臺幣' and price > 0:
                    fx_impact_stocks += row['股數'] * price * (orig_rate - rate)
            else:
                rate = get_rate_for_date(config, start_date, currency)
            twd_value = row['股數'] * price * rate
            twd_cost = cost * rate
            start_stock_total += twd_value
            start_stock_cost_total += twd_cost
            start_stocks_rows.append({
                '代號': row['代號'],
                '股票名稱': row.get('股票名稱', ''),
                '姓名': row.get('姓名', ''),
                '股數': row['股數'],
                '市價': price,
                '幣種': currency,
                '臺幣市值': twd_value,
                '臺幣成本': twd_cost
            })
    start_stocks_detail = pd.DataFrame(start_stocks_rows) if start_stocks_rows else pd.DataFrame()

    end_stocks_rows = []
    end_missing_price = []  # 記錄缺少價格的股票
    if not end_holdings.empty:
        for _, row in end_holdings.iterrows():
            if row['股數'] <= 0:
                continue
            price = get_closing_price(row['代號'], end_date)
            currency = row.get('幣種', '臺幣')
            cost = row.get('總成本', 0)

            # 如果沒有收盤價，使用平均成本作為估價
            if not price:
                avg_cost = row.get('平均成本', 0)
                if avg_cost and avg_cost > 0:
                    price = avg_cost
                    end_missing_price.append(f"{row['代號']} (使用平均成本)")
                else:
                    price = 0
                    end_missing_price.append(f"{row['代號']} (無價格)")

            rate = get_rate_for_date(config, end_date, currency)
            twd_value = row['股數'] * price * rate
            twd_cost = cost * rate
            end_stock_total += twd_value
            end_stock_cost_total += twd_cost
            end_stocks_rows.append({
                '代號': row['代號'],
                '股票名稱': row.get('股票名稱', ''),
                '姓名': row.get('姓名', ''),
                '股數': row['股數'],
                '市價': price,
                '幣種': currency,
                '臺幣市值': twd_value,
                '臺幣成本': twd_cost
            })
    end_stocks_detail = pd.DataFrame(end_stocks_rows) if end_stocks_rows else pd.DataFrame()

    # 顯示缺少價格的警告
    if start_missing_price or end_missing_price:
        missing_msg = []
        if start_missing_price:
            missing_msg.append(f"起始日: {', '.join(start_missing_price)}")
        if end_missing_price:
            missing_msg.append(f"結束日: {', '.join(end_missing_price)}")
        st.warning(f"⚠️ 部分股票缺少收盤價資料，已使用平均成本估算市值：{' | '.join(missing_msg)}")

    # 計算股票成本變化
    stock_cost_change = end_stock_cost_total - start_stock_cost_total

    # 計算負債
    start_liability = get_total_liabilities_by_date(start_date)
    end_liability = get_total_liabilities_by_date(end_date)

    # 取得民間借貸（根據日期計算歷史金額）
    filter_person = selected_name if selected_name != '全部' else None
    start_loan_summary = get_loan_summary_at_date(start_date, person=filter_person, config=config)
    end_loan_summary = get_loan_summary_at_date(end_date, person=filter_person, config=config)

    start_loans_out = start_loan_summary.get('借出進行中', 0)  # 起始日借出應收
    start_loans_in = start_loan_summary.get('借入進行中', 0)   # 起始日借入應付
    end_loans_out = end_loan_summary.get('借出進行中', 0)      # 結束日借出應收
    end_loans_in = end_loan_summary.get('借入進行中', 0)       # 結束日借入應付

    # 計算總額（借出應收計入資產）
    start_total = start_asset_total + start_stock_total + start_loans_out
    end_total = end_asset_total + end_stock_total + end_loans_out

    # 淨資產 = 總資產 - 負債 - 借入應付
    start_net_worth = start_total - start_liability - start_loans_in
    end_net_worth = end_total - end_liability - end_loans_in

    # 計算變化
    asset_change = end_asset_total - start_asset_total
    stock_change = end_stock_total - start_stock_total
    loans_out_change = end_loans_out - start_loans_out  # 借出應收變化
    loans_in_change = end_loans_in - start_loans_in      # 借入應付變化
    total_change = end_total - start_total
    liability_change = end_liability - start_liability
    net_worth_change = end_net_worth - start_net_worth

    # 總匯率影響
    total_fx_impact = fx_impact_assets + fx_impact_stocks

    # ========== 顯示匯率影響提示 ==========
    if not use_unified_rate and abs(total_fx_impact) > 0:
        # 計算使用當日匯率時的匯率影響（需要重新計算）
        temp_fx_impact = 0
        if not start_assets_raw.empty:
            for idx, row in start_assets_raw.iterrows():
                currency = row['幣種']
                if currency != '臺幣':
                    orig_amount = row['原幣金額']
                    start_rate = get_rate_for_date(config, start_date, currency)
                    end_rate = get_rate_for_date(config, end_date, currency)
                    temp_fx_impact += orig_amount * (start_rate - end_rate)

        if not start_holdings.empty:
            for _, row in start_holdings.iterrows():
                price = get_closing_price(row['代號'], start_date)
                if price and row['股數'] > 0:
                    currency = row.get('幣種', '臺幣')
                    if currency != '臺幣':
                        start_rate = get_rate_for_date(config, start_date, currency)
                        end_rate = get_rate_for_date(config, end_date, currency)
                        temp_fx_impact += row['股數'] * price * (start_rate - end_rate)

        if abs(temp_fx_impact) > 1000:
            st.info(f"💱 **匯率影響提示**: 若使用統一匯率計算，起始資產將{'增加' if temp_fx_impact < 0 else '減少'} ${abs(temp_fx_impact):,.0f}")

    # 顯示總覽摘要
    st.subheader(f"📅 {start_date} → {end_date} 總覽")
    if use_unified_rate:
        st.caption("📌 使用結束日匯率計算，已消除匯率波動影響")

    col1, col2, col3, col4 = st.columns(4)

    def format_change(value):
        if value >= 0:
            return f"+${value:,.0f}"
        else:
            return f"-${abs(value):,.0f}"

    def format_pct(start_val, end_val):
        if start_val == 0:
            return "N/A"
        pct = ((end_val - start_val) / abs(start_val)) * 100
        return f"{pct:+.1f}%"

    with col1:
        st.metric("總資產變化", format_change(total_change), format_pct(start_total, end_total))
        st.caption(f"{start_total:,.0f} → {end_total:,.0f}")

    with col2:
        st.metric("非股票資產變化", format_change(asset_change), format_pct(start_asset_total, end_asset_total))
        st.caption(f"{start_asset_total:,.0f} → {end_asset_total:,.0f}")

    with col3:
        st.metric("股票市值變化", format_change(stock_change), format_pct(start_stock_total, end_stock_total))
        st.caption(f"{start_stock_total:,.0f} → {end_stock_total:,.0f}")

    with col4:
        st.metric("淨資產變化", format_change(net_worth_change), format_pct(start_net_worth, end_net_worth))
        st.caption(f"{start_net_worth:,.0f} → {end_net_worth:,.0f}")

    # 股票成本變化與負債變化
    col5, col6, col7, col8 = st.columns(4)

    with col5:
        cost_change_label = "增購" if stock_cost_change >= 0 else "減持"
        st.metric(f"股票成本變化（{cost_change_label}）", format_change(stock_cost_change), format_pct(start_stock_cost_total, end_stock_cost_total))
        st.caption(f"{start_stock_cost_total:,.0f} → {end_stock_cost_total:,.0f}")

    with col6:
        # 計算股票損益變化
        start_stock_profit = start_stock_total - start_stock_cost_total
        end_stock_profit = end_stock_total - end_stock_cost_total
        stock_profit_change = end_stock_profit - start_stock_profit
        st.metric("股票損益變化", format_change(stock_profit_change), format_pct(start_stock_profit, end_stock_profit) if start_stock_profit != 0 else "N/A")
        st.caption(f"{start_stock_profit:,.0f} → {end_stock_profit:,.0f}")

    with col7:
        if start_loans_out > 0 or end_loans_out > 0:
            st.metric("借出應收變化", format_change(loans_out_change), format_pct(start_loans_out, end_loans_out) if start_loans_out > 0 else "N/A")
            st.caption(f"{start_loans_out:,.0f} → {end_loans_out:,.0f}")

    with col8:
        if start_liability > 0 or end_liability > 0:
            st.metric("負債變化", format_change(liability_change), format_pct(start_liability, end_liability))
            st.caption(f"{start_liability:,.0f} → {end_liability:,.0f}")

    # ========== 顯示匯率比較表 ==========
    all_currencies = [c for c in config.get('匯率', {}).keys() if c != '臺幣']
    if all_currencies:
        with st.expander("💱 匯率變化比較", expanded=False):
            fx_comparison = []
            for currency in all_currencies:
                start_rate = get_rate_for_date(config, start_date, currency)
                end_rate = get_rate_for_date(config, end_date, currency)
                rate_change = end_rate - start_rate
                rate_pct = (rate_change / start_rate * 100) if start_rate > 0 else 0

                fx_comparison.append({
                    '幣種': currency,
                    f'{start_date} 匯率': start_rate,
                    f'{end_date} 匯率': end_rate,
                    '變化': rate_change,
                    '變化率': f"{rate_pct:+.2f}%"
                })

            if fx_comparison:
                fx_df = pd.DataFrame(fx_comparison)
                st.dataframe(fx_df, hide_index=True, use_container_width=True)

                # 匯率影響說明
                if not use_unified_rate:
                    st.info("⚠️ 目前使用「各用當日匯率」模式，匯率變動會影響資產計算結果。如需消除匯率影響，請切換為「統一使用結束日匯率」模式。")

    st.divider()

    # 變化瀑布圖
    st.subheader("資產變化瀑布圖")

    waterfall_data = []
    waterfall_data.append({'類別': f'起始總資產\n({start_date})', '金額': start_total, '類型': 'absolute'})

    # 按類型計算變化
    if not start_assets.empty or not end_assets.empty:
        all_types = set()
        if not start_assets.empty and '類型' in start_assets.columns:
            all_types.update(start_assets['類型'].dropna().unique())
        if not end_assets.empty and '類型' in end_assets.columns:
            all_types.update(end_assets['類型'].dropna().unique())

        for asset_type in sorted(all_types):
            start_val = start_assets[start_assets['類型'] == asset_type]['臺幣金額'].sum() if not start_assets.empty and '類型' in start_assets.columns else 0
            end_val = end_assets[end_assets['類型'] == asset_type]['臺幣金額'].sum() if not end_assets.empty and '類型' in end_assets.columns else 0
            change = end_val - start_val
            if change != 0:
                waterfall_data.append({'類別': asset_type, '金額': change, '類型': 'relative'})

    # 股票變化
    if stock_change != 0:
        waterfall_data.append({'類別': '股票', '金額': stock_change, '類型': 'relative'})

    # 民間借貸（借出應收）變化
    if loans_out_change != 0:
        waterfall_data.append({'類別': '借出應收', '金額': loans_out_change, '類型': 'relative'})

    waterfall_data.append({'類別': f'結束總資產\n({end_date})', '金額': end_total, '類型': 'total'})

    if len(waterfall_data) > 2:
        fig_waterfall = go.Figure(go.Waterfall(
            name="資產變化",
            orientation="v",
            measure=[d['類型'] for d in waterfall_data],
            x=[d['類別'] for d in waterfall_data],
            y=[d['金額'] for d in waterfall_data],
            textposition="outside",
            text=[f"${d['金額']:,.0f}" if d['類型'] == 'absolute' or d['類型'] == 'total'
                  else f"{'+' if d['金額'] >= 0 else ''}{d['金額']:,.0f}" for d in waterfall_data],
            connector={"line": {"color": "rgb(63, 63, 63)"}},
            increasing={"marker": {"color": "#2ecc71"}},
            decreasing={"marker": {"color": "#e74c3c"}},
            totals={"marker": {"color": "#3498db"}}
        ))

        # 計算 Y 軸範圍（可配置起始百分比）
        y_axis_pct = config.get('圖表設定', {}).get('Y軸起始百分比', 90) / 100
        min_val = min(start_total, end_total)
        max_val = max(start_total, end_total)
        y_base = min_val * y_axis_pct if min_val > 0 else 0
        y_top = max_val * 1.05 if max_val > 0 else max_val

        fig_waterfall.update_layout(
            title=f"資產變化瀑布圖（Y軸從{int(y_axis_pct*100)}%起始值開始以凸顯變化）",
            showlegend=False,
            height=400,
            yaxis=dict(
                range=[y_base, y_top],
                tickformat=",",
            )
        )

        st.plotly_chart(fig_waterfall, use_container_width=True)

    st.divider()

    # 詳細比較表格
    st.subheader("按類型詳細比較")

    # 合併資料建立比較表
    comparison_data = []

    # 非股票資產按類型
    all_types = set()
    if not start_assets.empty and '類型' in start_assets.columns:
        all_types.update(start_assets['類型'].dropna().unique())
    if not end_assets.empty and '類型' in end_assets.columns:
        all_types.update(end_assets['類型'].dropna().unique())

    for asset_type in sorted(all_types):
        start_val = start_assets[start_assets['類型'] == asset_type]['臺幣金額'].sum() if not start_assets.empty and '類型' in start_assets.columns else 0
        end_val = end_assets[end_assets['類型'] == asset_type]['臺幣金額'].sum() if not end_assets.empty and '類型' in end_assets.columns else 0
        change = end_val - start_val
        pct = ((end_val - start_val) / abs(start_val) * 100) if start_val != 0 else (100 if end_val > 0 else 0)

        comparison_data.append({
            '類型': asset_type,
            f'{start_date}': start_val,
            f'{end_date}': end_val,
            '變化金額': change,
            '變化率': pct
        })

    # 加入股票
    if start_stock_total > 0 or end_stock_total > 0:
        pct = ((end_stock_total - start_stock_total) / abs(start_stock_total) * 100) if start_stock_total != 0 else (100 if end_stock_total > 0 else 0)
        comparison_data.append({
            '類型': '股票',
            f'{start_date}': start_stock_total,
            f'{end_date}': end_stock_total,
            '變化金額': stock_change,
            '變化率': pct
        })

    # 加入借出應收（民間借貸）
    if start_loans_out > 0 or end_loans_out > 0:
        pct = ((end_loans_out - start_loans_out) / abs(start_loans_out) * 100) if start_loans_out != 0 else (100 if end_loans_out > 0 else 0)
        comparison_data.append({
            '類型': '借出應收',
            f'{start_date}': start_loans_out,
            f'{end_date}': end_loans_out,
            '變化金額': loans_out_change,
            '變化率': pct
        })

    if comparison_data:
        comparison_df = pd.DataFrame(comparison_data)

        # 加入合計行
        total_row = {
            '類型': '合計',
            f'{start_date}': start_total,
            f'{end_date}': end_total,
            '變化金額': total_change,
            '變化率': ((end_total - start_total) / abs(start_total) * 100) if start_total != 0 else 0
        }
        comparison_df = pd.concat([comparison_df, pd.DataFrame([total_row])], ignore_index=True)

        # 格式化顯示
        display_df = comparison_df.copy()
        display_df[f'{start_date}'] = display_df[f'{start_date}'].apply(lambda x: f"${x:,.0f}")
        display_df[f'{end_date}'] = display_df[f'{end_date}'].apply(lambda x: f"${x:,.0f}")
        display_df['變化金額'] = display_df['變化金額'].apply(lambda x: f"{'+' if x >= 0 else ''}{x:,.0f}")
        display_df['變化率'] = display_df['變化率'].apply(lambda x: f"{x:+.1f}%")

        st.dataframe(display_df, use_container_width=True, hide_index=True)

    # ========== 差異細項展示 ==========
    st.divider()
    st.subheader("📋 差異細項")

    # 建立資產差異細項比較
    if not start_assets.empty or not end_assets.empty:
        # 取得所有資產ID
        start_ids = set(start_assets['asset_id'].tolist()) if not start_assets.empty and 'asset_id' in start_assets.columns else set()
        end_ids = set(end_assets['asset_id'].tolist()) if not end_assets.empty and 'asset_id' in end_assets.columns else set()
        all_asset_ids = start_ids | end_ids

        diff_items = []
        for asset_id in all_asset_ids:
            start_row = start_assets[start_assets['asset_id'] == asset_id].iloc[0] if not start_assets.empty and asset_id in start_ids else None
            end_row = end_assets[end_assets['asset_id'] == asset_id].iloc[0] if not end_assets.empty and asset_id in end_ids else None

            if start_row is not None and end_row is not None:
                # 兩邊都有 - 計算差異
                start_val = start_row['臺幣金額']
                end_val = end_row['臺幣金額']
                change = end_val - start_val

                if abs(change) >= 1:  # 只顯示有變化的
                    diff_items.append({
                        '類型': end_row['類型'],
                        '機構': end_row['機構'],
                        '姓名': end_row['姓名'],
                        '幣種': end_row['幣種'],
                        f'{start_date}': start_val,
                        f'{end_date}': end_val,
                        '變化金額': change,
                        '狀態': '📊 變更'
                    })
            elif start_row is not None:
                # 只有起始 - 已結清或移除
                diff_items.append({
                    '類型': start_row['類型'],
                    '機構': start_row['機構'],
                    '姓名': start_row['姓名'],
                    '幣種': start_row['幣種'],
                    f'{start_date}': start_row['臺幣金額'],
                    f'{end_date}': 0,
                    '變化金額': -start_row['臺幣金額'],
                    '狀態': '🔴 結清'
                })
            else:
                # 只有結束 - 新增
                diff_items.append({
                    '類型': end_row['類型'],
                    '機構': end_row['機構'],
                    '姓名': end_row['姓名'],
                    '幣種': end_row['幣種'],
                    f'{start_date}': 0,
                    f'{end_date}': end_row['臺幣金額'],
                    '變化金額': end_row['臺幣金額'],
                    '狀態': '🟢 新增'
                })

        if diff_items:
            # 按變化金額絕對值排序
            diff_items.sort(key=lambda x: abs(x['變化金額']), reverse=True)
            diff_df = pd.DataFrame(diff_items)

            # 顯示差異項目數量
            changed_count = len([d for d in diff_items if d['狀態'] == '📊 變更'])
            added_count = len([d for d in diff_items if d['狀態'] == '🟢 新增'])
            closed_count = len([d for d in diff_items if d['狀態'] == '🔴 結清'])

            st.caption(f"共 {len(diff_items)} 項有差異：變更 {changed_count} 項 / 新增 {added_count} 項 / 結清 {closed_count} 項")

            # 格式化顯示
            display_diff_df = diff_df.copy()
            display_diff_df[f'{start_date}'] = display_diff_df[f'{start_date}'].apply(lambda x: f"${x:,.0f}")
            display_diff_df[f'{end_date}'] = display_diff_df[f'{end_date}'].apply(lambda x: f"${x:,.0f}")
            display_diff_df['變化金額'] = display_diff_df['變化金額'].apply(lambda x: f"{'+' if x >= 0 else ''}{x:,.0f}")

            st.dataframe(
                display_diff_df,
                use_container_width=True,
                hide_index=True,
                column_config={
                    '狀態': st.column_config.TextColumn('狀態', width='small'),
                    '類型': st.column_config.TextColumn('類型', width='small'),
                    '機構': st.column_config.TextColumn('機構', width='small'),
                    '姓名': st.column_config.TextColumn('姓名', width='small'),
                    '幣種': st.column_config.TextColumn('幣種', width='small'),
                }
            )
        else:
            st.info("沒有非股票資產變化")
    else:
        st.info("沒有資產資料可比較")

    # ========== 民間借貸差異細項 ==========
    loans_df = load_personal_loans(include_closed=True)
    if not loans_df.empty:
        # 篩選在日期範圍內有效的借貸
        start_date_obj = datetime.strptime(start_date, '%Y-%m-%d').date()
        end_date_obj = datetime.strptime(end_date, '%Y-%m-%d').date()

        loan_diff_items = []
        for _, loan in loans_df.iterrows():
            loan_start_str = loan.get('借款日期', '')
            loan_end_str = loan.get('結清日期', '')
            loan_start = datetime.strptime(loan_start_str, '%Y-%m-%d').date() if loan_start_str and pd.notna(loan_start_str) else None
            loan_end = datetime.strptime(loan_end_str, '%Y-%m-%d').date() if loan_end_str and pd.notna(loan_end_str) else None

            # 判斷在起始日和結束日的狀態
            in_start = loan_start and loan_start <= start_date_obj and (not loan_end or loan_end > start_date_obj)
            in_end = loan_start and loan_start <= end_date_obj and (not loan_end or loan_end > end_date_obj)

            # 如果姓名篩選有值，則過濾
            if selected_name != '全部':
                if loan.get('己方姓名') != selected_name:
                    continue

            # 只顯示借出（資產），借入（負債）另外處理
            if loan['借貸類型'] != '借出':
                continue

            # 計算臺幣金額
            currency = loan.get('幣種', '臺幣')
            amount = loan.get('金額', 0)
            rate = get_rate_for_date(config, end_date, currency)
            twd_amount = amount * rate

            if in_start and in_end:
                # 兩邊都有 - 無變化（或金額變化，但民間借貸金額通常不變）
                pass  # 不顯示無變化的項目
            elif in_start and not in_end:
                # 起始有，結束沒有 - 已還清
                loan_diff_items.append({
                    '類型': '民間借貸',
                    '機構': loan.get('對方姓名', ''),
                    '姓名': loan.get('己方姓名', ''),
                    '幣種': currency,
                    f'{start_date}': twd_amount,
                    f'{end_date}': 0,
                    '變化金額': -twd_amount,
                    '狀態': '🔴 已還清'
                })
            elif not in_start and in_end:
                # 起始沒有，結束有 - 新增
                loan_diff_items.append({
                    '類型': '民間借貸',
                    '機構': loan.get('對方姓名', ''),
                    '姓名': loan.get('己方姓名', ''),
                    '幣種': currency,
                    f'{start_date}': 0,
                    f'{end_date}': twd_amount,
                    '變化金額': twd_amount,
                    '狀態': '🟢 新增'
                })

        if loan_diff_items:
            st.divider()
            st.subheader("🤝 民間借貸差異細項（借出應收）")

            loan_diff_items.sort(key=lambda x: abs(x['變化金額']), reverse=True)
            loan_diff_df = pd.DataFrame(loan_diff_items)

            added_count = len([d for d in loan_diff_items if d['狀態'] == '🟢 新增'])
            cleared_count = len([d for d in loan_diff_items if d['狀態'] == '🔴 已還清'])
            st.caption(f"共 {len(loan_diff_items)} 筆有變化：新增 {added_count} 筆 / 已還清 {cleared_count} 筆")

            # 格式化顯示
            display_loan_df = loan_diff_df.copy()
            display_loan_df[f'{start_date}'] = display_loan_df[f'{start_date}'].apply(lambda x: f"${x:,.0f}")
            display_loan_df[f'{end_date}'] = display_loan_df[f'{end_date}'].apply(lambda x: f"${x:,.0f}")
            display_loan_df['變化金額'] = display_loan_df['變化金額'].apply(lambda x: f"{'+' if x >= 0 else ''}{x:,.0f}")

            st.dataframe(
                display_loan_df,
                use_container_width=True,
                hide_index=True,
                column_config={
                    '狀態': st.column_config.TextColumn('狀態', width='small'),
                    '類型': st.column_config.TextColumn('類型', width='small'),
                    '機構': st.column_config.TextColumn('對方', width='small'),
                    '姓名': st.column_config.TextColumn('己方', width='small'),
                    '幣種': st.column_config.TextColumn('幣種', width='small'),
                }
            )

    # 變化率圓環圖
    st.divider()
    st.subheader("變化貢獻分析")

    col1, col2 = st.columns(2)

    with col1:
        # 正向變化
        positive_changes = [d for d in comparison_data if d['變化金額'] > 0 and d['類型'] != '合計']
        if positive_changes:
            pos_df = pd.DataFrame(positive_changes)
            fig_pos = px.pie(pos_df, values='變化金額', names='類型',
                            title='增加項目分布',
                            color_discrete_sequence=px.colors.sequential.Greens)
            fig_pos.update_traces(textposition='inside', textinfo='percent+label')
            st.plotly_chart(fig_pos, use_container_width=True)
        else:
            st.info("沒有增加的項目")

    with col2:
        # 負向變化
        negative_changes = [{'類型': d['類型'], '變化金額': abs(d['變化金額'])} for d in comparison_data if d['變化金額'] < 0 and d['類型'] != '合計']
        if negative_changes:
            neg_df = pd.DataFrame(negative_changes)
            fig_neg = px.pie(neg_df, values='變化金額', names='類型',
                            title='減少項目分布',
                            color_discrete_sequence=px.colors.sequential.Reds)
            fig_neg.update_traces(textposition='inside', textinfo='percent+label')
            st.plotly_chart(fig_neg, use_container_width=True)
        else:
            st.info("沒有減少的項目")

    # 股票個股差異分析
    if not start_stocks_detail.empty or not end_stocks_detail.empty:
        st.divider()
        st.subheader("📈 股票個股差異分析")

        # 收集所有股票代號
        all_stock_codes = set()
        if not start_stocks_detail.empty and '代號' in start_stocks_detail.columns:
            all_stock_codes.update(start_stocks_detail['代號'].dropna().unique())
        if not end_stocks_detail.empty and '代號' in end_stocks_detail.columns:
            all_stock_codes.update(end_stocks_detail['代號'].dropna().unique())

        stock_comparison = []
        for code in sorted(all_stock_codes):
            # 起始資料
            start_stock_data = start_stocks_detail[start_stocks_detail['代號'] == code] if not start_stocks_detail.empty and '代號' in start_stocks_detail.columns else pd.DataFrame()
            # 結束資料
            end_stock_data = end_stocks_detail[end_stocks_detail['代號'] == code] if not end_stocks_detail.empty and '代號' in end_stocks_detail.columns else pd.DataFrame()

            # 取得股票名稱
            stock_name = ''
            if not start_stock_data.empty and '股票名稱' in start_stock_data.columns:
                stock_name = start_stock_data['股票名稱'].iloc[0]
            elif not end_stock_data.empty and '股票名稱' in end_stock_data.columns:
                stock_name = end_stock_data['股票名稱'].iloc[0]

            # 計算各項數值
            start_shares = start_stock_data['股數'].sum() if not start_stock_data.empty and '股數' in start_stock_data.columns else 0
            end_shares = end_stock_data['股數'].sum() if not end_stock_data.empty and '股數' in end_stock_data.columns else 0

            start_price = start_stock_data['市價'].iloc[0] if not start_stock_data.empty and '市價' in start_stock_data.columns and len(start_stock_data) > 0 else 0
            end_price = end_stock_data['市價'].iloc[0] if not end_stock_data.empty and '市價' in end_stock_data.columns and len(end_stock_data) > 0 else 0

            start_value = start_stock_data['臺幣市值'].sum() if not start_stock_data.empty and '臺幣市值' in start_stock_data.columns else 0
            end_value = end_stock_data['臺幣市值'].sum() if not end_stock_data.empty and '臺幣市值' in end_stock_data.columns else 0

            # 持股成本
            start_cost = start_stock_data['臺幣成本'].sum() if not start_stock_data.empty and '臺幣成本' in start_stock_data.columns else 0
            end_cost = end_stock_data['臺幣成本'].sum() if not end_stock_data.empty and '臺幣成本' in end_stock_data.columns else 0

            value_change = end_value - start_value
            cost_change = end_cost - start_cost
            shares_change = end_shares - start_shares
            price_change = end_price - start_price

            value_pct = ((end_value - start_value) / abs(start_value) * 100) if start_value != 0 else (100 if end_value > 0 else 0)
            price_pct = ((end_price - start_price) / abs(start_price) * 100) if start_price != 0 else (100 if end_price > 0 else 0)
            cost_pct = ((end_cost - start_cost) / abs(start_cost) * 100) if start_cost != 0 else (100 if end_cost > 0 else 0)

            # 計算損益
            start_profit = start_value - start_cost
            end_profit = end_value - end_cost
            profit_change = end_profit - start_profit

            stock_comparison.append({
                '代號': code,
                '股票名稱': stock_name,
                '起始股數': start_shares,
                '結束股數': end_shares,
                '股數變化': shares_change,
                '起始股價': start_price,
                '結束股價': end_price,
                '股價變化': price_change,
                '股價變化率': price_pct,
                '起始成本': start_cost,
                '結束成本': end_cost,
                '成本變化': cost_change,
                '成本變化率': cost_pct,
                '起始市值': start_value,
                '結束市值': end_value,
                '市值變化': value_change,
                '市值變化率': value_pct,
                '起始損益': start_profit,
                '結束損益': end_profit,
                '損益變化': profit_change
            })

        if stock_comparison:
            stock_comp_df = pd.DataFrame(stock_comparison)

            # ===== 總結說明 =====
            st.write("**📊 個股差異總結**")

            total_stocks = len(stock_comp_df)
            # 基於股價變化計算漲跌家數（只計算期初期末都有持股的）
            held_stocks = stock_comp_df[(stock_comp_df['起始股數'] > 0) & (stock_comp_df['結束股數'] > 0)]
            gainers = len(held_stocks[held_stocks['股價變化'] > 0]) if not held_stocks.empty else 0
            losers = len(held_stocks[held_stocks['股價變化'] < 0]) if not held_stocks.empty else 0

            total_value_change = stock_comp_df['市值變化'].sum()
            total_cost_change = stock_comp_df['成本變化'].sum()
            total_profit_change = stock_comp_df['損益變化'].sum()

            # 找出表現最好和最差的股票（基於股價變化率，排除新買入/完全賣出的股票）
            if not held_stocks.empty:
                best_stock = held_stocks.loc[held_stocks['股價變化率'].idxmax()]
                worst_stock = held_stocks.loc[held_stocks['股價變化率'].idxmin()]
            else:
                best_stock = stock_comp_df.loc[stock_comp_df['市值變化'].idxmax()]
                worst_stock = stock_comp_df.loc[stock_comp_df['市值變化'].idxmin()]

            sum_col1, sum_col2, sum_col3, sum_col4 = st.columns(4)
            with sum_col1:
                st.metric("持股數量", f"{total_stocks} 檔",
                         delta=f"📈{gainers} 📉{losers}" if gainers + losers > 0 else None,
                         delta_color="off")
            with sum_col2:
                st.metric("市值變化", f"${total_value_change:+,.0f}",
                         delta=f"{'增加' if total_value_change >= 0 else '減少'}",
                         delta_color="normal" if total_value_change >= 0 else "inverse")
            with sum_col3:
                st.metric("成本變化", f"${total_cost_change:+,.0f}",
                         delta=f"{'增購' if total_cost_change > 0 else '減持' if total_cost_change < 0 else '持平'}",
                         delta_color="off")
            with sum_col4:
                st.metric("損益變化", f"${total_profit_change:+,.0f}",
                         delta=f"{'獲利增加' if total_profit_change >= 0 else '獲利減少'}",
                         delta_color="normal" if total_profit_change >= 0 else "inverse")

            # 顯示最佳與最差（基於股價變化率）
            best_worst_col1, best_worst_col2 = st.columns(2)
            with best_worst_col1:
                best_color = "🔴" if best_stock['股價變化率'] > 0 else "🟢"
                best_price_change = best_stock['股價變化率']
                st.success(f"**最佳表現**: {best_color} {best_stock['代號']} {best_stock['股票名稱']} ({best_price_change:+.1f}%)")
            with best_worst_col2:
                worst_color = "🟢" if worst_stock['股價變化率'] < 0 else "🔴"
                worst_price_change = worst_stock['股價變化率']
                st.error(f"**最差表現**: {worst_color} {worst_stock['代號']} {worst_stock['股票名稱']} ({worst_price_change:+.1f}%)")

            # ===== 期間內已實現盈虧 =====
            all_trans = load_stock_transactions()
            if not all_trans.empty:
                # 篩選期間內的賣出交易
                sell_trans = all_trans[all_trans['交易類型'] == '賣出'].copy()
                if not sell_trans.empty:
                    sell_trans = sell_trans[(sell_trans['日期'] >= start_date) & (sell_trans['日期'] <= end_date)]

                    # 若有姓名篩選
                    if selected_name != '全部' and '姓名' in sell_trans.columns:
                        sell_trans = sell_trans[sell_trans['姓名'] == selected_name]

                    if not sell_trans.empty:
                        # 計算盈虧：盈虧 = 價金 - (賣出股數 × 平均成本) - 手續費 - 交易稅
                        diff_problem_count = 0
                        def calc_realized_profit(row):
                            nonlocal diff_problem_count
                            if pd.isna(row['持有成本']) or row['持有成本'] <= 0:
                                return 0
                            shares_before = row.get('賣出前股數', 0) if '賣出前股數' in row else 0
                            if pd.notna(shares_before) and shares_before > 0:
                                avg_cost = row['持有成本'] / shares_before
                                sell_cost = row['股數'] * avg_cost
                                return row['價金'] - sell_cost - row['手續費'] - row['交易稅']
                            else:
                                diff_problem_count += 1
                                return 0

                        sell_trans['盈虧'] = sell_trans.apply(calc_realized_profit, axis=1)

                        if diff_problem_count > 0:
                            st.caption(f"⚠️ {diff_problem_count} 筆記錄缺少賣出前股數已排除")

                        realized_profit = sell_trans['盈虧'].sum()
                        realized_sell_count = len(sell_trans)
                        realized_win = len(sell_trans[sell_trans['盈虧'] > 0])
                        realized_loss = len(sell_trans[sell_trans['盈虧'] < 0])

                        st.write("**💵 期間內已實現盈虧**")
                        realized_col1, realized_col2, realized_col3 = st.columns(3)
                        with realized_col1:
                            profit_color = "🔴" if realized_profit >= 0 else "🟢"
                            st.metric("已實現損益", f"${realized_profit:+,.0f}",
                                     delta=f"{profit_color} {'獲利' if realized_profit >= 0 else '虧損'}",
                                     delta_color="off")
                        with realized_col2:
                            st.metric("賣出筆數", f"{realized_sell_count} 筆",
                                     delta=f"🔴{realized_win}勝 🟢{realized_loss}敗",
                                     delta_color="off")
                        with realized_col3:
                            # 顯示賣出個股明細
                            sell_by_stock = sell_trans.groupby('股票名稱')['盈虧'].sum().sort_values(ascending=False)
                            if len(sell_by_stock) > 0:
                                top_sell = sell_by_stock.iloc[0]
                                top_name = sell_by_stock.index[0]
                                st.metric("最佳賣出", f"{top_name}",
                                         delta=f"${top_sell:+,.0f}",
                                         delta_color="normal" if top_sell >= 0 else "inverse")

            st.divider()

            # ===== 市值變化與成本變化長條圖 =====
            fig_stock = go.Figure()

            # 按市值變化排序
            stock_comp_df_sorted = stock_comp_df.sort_values('市值變化', ascending=True)

            # 使用更清晰的標籤格式（加上股價變化率）
            stock_labels = [f"<b>{row['代號']}</b> {row['股票名稱']} ({row['股價變化率']:+.1f}%)" for _, row in stock_comp_df_sorted.iterrows()]

            # 市值變化（紅賺綠賠）
            value_colors = ['#FF4136' if x >= 0 else '#2ECC40' for x in stock_comp_df_sorted['市值變化']]
            fig_stock.add_trace(go.Bar(
                name='📈 市值變化',
                y=stock_labels,
                x=stock_comp_df_sorted['市值變化'],
                orientation='h',
                marker=dict(
                    color=value_colors,
                    line=dict(color='rgba(0,0,0,0.3)', width=1)
                ),
                text=[f"<b>{'+' if x >= 0 else ''}{x:,.0f}</b>" for x in stock_comp_df_sorted['市值變化']],
                textposition='outside',
                textfont=dict(size=11),
                hovertemplate='<b>%{y}</b><br>市值變化: $%{x:,.0f}<extra></extra>'
            ))

            # 成本變化（藍色=增購，橙色=減持）
            cost_colors = ['#0074D9' if x >= 0 else '#FF851B' for x in stock_comp_df_sorted['成本變化']]
            fig_stock.add_trace(go.Bar(
                name='💰 成本變化',
                y=stock_labels,
                x=stock_comp_df_sorted['成本變化'],
                orientation='h',
                marker=dict(
                    color=cost_colors,
                    line=dict(color='rgba(0,0,0,0.2)', width=1),
                    opacity=0.75
                ),
                text=[f"{'+' if x >= 0 else ''}{x:,.0f}" for x in stock_comp_df_sorted['成本變化']],
                textposition='outside',
                textfont=dict(size=10),
                hovertemplate='<b>%{y}</b><br>成本變化: $%{x:,.0f}<extra></extra>'
            ))

            # 在每個股票之間添加分隔線
            stock_separators = []
            num_stocks = len(stock_comp_df_sorted)
            for i in range(num_stocks - 1):
                # 在每個股票之間添加水平分隔線（y 位置在兩個股票之間）
                stock_separators.append(dict(
                    type='line',
                    xref='paper',
                    yref='y',
                    x0=0,
                    x1=1,
                    y0=i + 0.5,
                    y1=i + 0.5,
                    line=dict(color='rgba(150,150,150,0.5)', width=1, dash='dot')
                ))

            # 增強圖表佈局
            fig_stock.update_layout(
                title="📊 個股變化分析（市值變化 vs 成本變化）",
                xaxis_title="金額變化 (NT$)",
                height=max(400, len(stock_comparison) * 55),
                barmode='group',
                bargap=0.15,
                bargroupgap=0.1,
                legend=dict(
                    orientation="h",
                    yanchor="bottom",
                    y=1.02,
                    xanchor="center",
                    x=0.5
                ),
                plot_bgcolor='rgba(248,248,248,0.5)',
                shapes=stock_separators
            )
            st.caption("💡 市值變化：期末市值-期初市值（紅增綠減）｜成本變化：期末成本-期初成本（藍增橙減）")

            # 設定 X 軸零線
            fig_stock.update_xaxes(
                tickformat=',',
                gridcolor='rgba(128,128,128,0.2)',
                zeroline=True,
                zerolinewidth=2,
                zerolinecolor='rgba(0,0,0,0.5)'
            )

            # 設定 Y 軸（添加水平網格線）
            fig_stock.update_yaxes(
                automargin=True,
                showgrid=True,
                gridcolor='rgba(200,200,200,0.3)'
            )

            # 添加零線標記
            fig_stock.add_vline(x=0, line_width=2, line_color="rgba(0,0,0,0.4)", line_dash="solid")

            st.plotly_chart(fig_stock, use_container_width=True)

            # 圖例說明
            legend_col1, legend_col2 = st.columns(2)
            with legend_col1:
                st.caption("📈 **市值變化**: 🔴 紅色=增加 | 🟢 綠色=減少")
            with legend_col2:
                st.caption("💰 **成本變化**: 🔵 藍色=增購 | ⚪ 灰色=減持")

            # 詳細表格
            st.write("**個股詳細比較**")

            # 建立用於樣式的原始數值 DataFrame
            style_df = stock_comp_df[['代號', '股票名稱',
                                       '起始股數', '結束股數', '股數變化',
                                       '起始股價', '結束股價', '股價變化', '股價變化率',
                                       '起始市值', '結束市值', '市值變化',
                                       '起始成本', '結束成本', '成本變化',
                                       '起始損益', '結束損益', '損益變化']].copy()

            # 定義樣式函數（紅賺綠賠）
            def style_profit_loss(val, col_name):
                profit_cols = ['起始損益', '結束損益', '損益變化', '市值變化', '股價變化率']
                if col_name in profit_cols:
                    if isinstance(val, (int, float)):
                        if val > 0:
                            return 'color: red; font-weight: bold'
                        elif val < 0:
                            return 'color: green'
                return ''

            # 格式化字典
            format_dict = {
                '起始股數': '{:,.0f}',
                '結束股數': '{:,.0f}',
                '股數變化': '{:+,.0f}',
                '起始股價': '{:,.2f}',
                '結束股價': '{:,.2f}',
                '股價變化': '{:+,.2f}',
                '股價變化率': '{:+.1f}%',
                '起始成本': '${:,.0f}',
                '結束成本': '${:,.0f}',
                '成本變化': '{:+,.0f}',
                '起始市值': '${:,.0f}',
                '結束市值': '${:,.0f}',
                '市值變化': '{:+,.0f}',
                '起始損益': '{:+,.0f}',
                '結束損益': '{:+,.0f}',
                '損益變化': '{:+,.0f}'
            }

            # 顯示計算公式說明
            with st.expander("📐 計算公式說明", expanded=False):
                st.markdown("""
                **市值計算**：
                - 起始市值 = 起始股數 × 起始股價
                - 結束市值 = 結束股數 × 結束股價
                - 市值變化 = 結束市值 - 起始市值

                **成本計算**：
                - 成本變化 = 結束成本 - 起始成本
                - 增購時成本增加，減持時成本減少

                **損益計算**：
                - 損益 = 市值 - 成本
                - 損益變化 = 結束損益 - 起始損益
                """)

            # 套用樣式
            styled_stock_df = style_df.style.apply(
                lambda x: [style_profit_loss(v, x.name) for v in x], axis=0
            ).format(format_dict, na_rep='-')

            st.dataframe(styled_stock_df, use_container_width=True, hide_index=True)

            # 股價變化 vs 市值變化散點圖
            if len(stock_comparison) > 1:
                st.write("**📈 股價變化率 vs 市值變化率分析**")

                fig_scatter = px.scatter(
                    stock_comp_df,
                    x='股價變化率',
                    y='市值變化率',
                    size=stock_comp_df['結束市值'].abs() + 1,
                    color='市值變化',
                    color_continuous_scale=['#2ECC40', '#FFDC00', '#FF4136'],  # 綠→黃→紅（紅漲綠跌）
                    hover_name=stock_comp_df.apply(lambda r: f"{r['代號']} {r['股票名稱']}", axis=1),
                    hover_data={
                        '股價變化率': ':.1f',
                        '市值變化率': ':.1f',
                        '市值變化': ':,.0f',
                        '損益變化': ':,.0f'
                    },
                    labels={'股價變化率': '股價變化率 (%)', '市值變化率': '市值變化率 (%)'}
                )

                # 添加象限分隔線
                fig_scatter.add_hline(y=0, line_dash="dash", line_color="rgba(0,0,0,0.5)", line_width=1.5)
                fig_scatter.add_vline(x=0, line_dash="dash", line_color="rgba(0,0,0,0.5)", line_width=1.5)

                # 添加象限標註
                fig_scatter.add_annotation(x=0.95, y=0.95, xref="paper", yref="paper",
                    text="🔴 股價↑ 市值↑", showarrow=False, font=dict(size=10, color="#FF4136"))
                fig_scatter.add_annotation(x=0.05, y=0.95, xref="paper", yref="paper",
                    text="⚠️ 股價↓ 市值↑", showarrow=False, font=dict(size=10, color="#FF851B"))
                fig_scatter.add_annotation(x=0.95, y=0.05, xref="paper", yref="paper",
                    text="⚠️ 股價↑ 市值↓", showarrow=False, font=dict(size=10, color="#FF851B"))
                fig_scatter.add_annotation(x=0.05, y=0.05, xref="paper", yref="paper",
                    text="🟢 股價↓ 市值↓", showarrow=False, font=dict(size=10, color="#2ECC40"))

                fig_scatter.update_layout(
                    title="股價變化率 vs 市值變化率",
                    height=450,
                    plot_bgcolor='rgba(248,248,248,0.5)'
                )

                fig_scatter.update_xaxes(gridcolor='rgba(128,128,128,0.2)')
                fig_scatter.update_yaxes(gridcolor='rgba(128,128,128,0.2)')

                st.plotly_chart(fig_scatter, use_container_width=True)
                st.caption("💡 氣泡大小代表結束市值，顏色代表市值變化（紅漲綠跌）")

    # 按姓名比較
    st.divider()
    st.subheader("按持有人比較")

    person_comparison = []
    all_persons = set()
    if not start_assets.empty and '姓名' in start_assets.columns:
        all_persons.update(start_assets['姓名'].dropna().unique())
    if not end_assets.empty and '姓名' in end_assets.columns:
        all_persons.update(end_assets['姓名'].dropna().unique())

    # 加入股票持有人
    if not start_stocks_detail.empty and '姓名' in start_stocks_detail.columns:
        all_persons.update(start_stocks_detail['姓名'].dropna().unique())
    if not end_stocks_detail.empty and '姓名' in end_stocks_detail.columns:
        all_persons.update(end_stocks_detail['姓名'].dropna().unique())

    for person in sorted(all_persons):
        # 非股票資產
        start_asset = start_assets[start_assets['姓名'] == person]['臺幣金額'].sum() if not start_assets.empty and '姓名' in start_assets.columns else 0
        end_asset = end_assets[end_assets['姓名'] == person]['臺幣金額'].sum() if not end_assets.empty and '姓名' in end_assets.columns else 0

        # 股票
        start_stock = start_stocks_detail[start_stocks_detail['姓名'] == person]['臺幣市值'].sum() if not start_stocks_detail.empty and '姓名' in start_stocks_detail.columns else 0
        end_stock = end_stocks_detail[end_stocks_detail['姓名'] == person]['臺幣市值'].sum() if not end_stocks_detail.empty and '姓名' in end_stocks_detail.columns else 0

        start_val = start_asset + start_stock
        end_val = end_asset + end_stock
        change = end_val - start_val
        pct = ((end_val - start_val) / abs(start_val) * 100) if start_val != 0 else (100 if end_val > 0 else 0)

        person_comparison.append({
            '姓名': person,
            f'{start_date}': start_val,
            f'{end_date}': end_val,
            '變化金額': change,
            '變化率': pct
        })

    if person_comparison:
        person_df = pd.DataFrame(person_comparison)

        # 長條圖比較
        fig_person = go.Figure()
        fig_person.add_trace(go.Bar(
            name=start_date,
            x=[p['姓名'] for p in person_comparison],
            y=[p[f'{start_date}'] for p in person_comparison],
            marker_color='#3498db'
        ))
        fig_person.add_trace(go.Bar(
            name=end_date,
            x=[p['姓名'] for p in person_comparison],
            y=[p[f'{end_date}'] for p in person_comparison],
            marker_color='#2ecc71'
        ))

        # 計算 Y 軸範圍（可配置起始百分比）
        y_axis_pct = config.get('圖表設定', {}).get('Y軸起始百分比', 90) / 100
        all_values = [p[f'{start_date}'] for p in person_comparison] + [p[f'{end_date}'] for p in person_comparison]
        p_min = min(all_values) if all_values else 0
        p_max = max(all_values) if all_values else 0
        p_y_base = p_min * y_axis_pct if p_min > 0 else 0
        p_y_top = p_max * 1.05 if p_max > 0 else p_max

        fig_person.update_layout(
            title=f"各持有人資產比較（Y軸從{int(y_axis_pct*100)}%起始值開始）",
            barmode='group',
            yaxis_title="金額 (NT$)",
            yaxis=dict(range=[p_y_base, p_y_top]),
            legend=dict(orientation="h", yanchor="bottom", y=1.02)
        )

        st.plotly_chart(fig_person, use_container_width=True)

        # 顯示表格
        display_person_df = person_df.copy()
        display_person_df[f'{start_date}'] = display_person_df[f'{start_date}'].apply(lambda x: f"${x:,.0f}")
        display_person_df[f'{end_date}'] = display_person_df[f'{end_date}'].apply(lambda x: f"${x:,.0f}")
        display_person_df['變化金額'] = display_person_df['變化金額'].apply(lambda x: f"{'+' if x >= 0 else ''}{x:,.0f}")
        display_person_df['變化率'] = display_person_df['變化率'].apply(lambda x: f"{x:+.1f}%")

        st.dataframe(display_person_df, use_container_width=True, hide_index=True)

# ==================== 系統設定 ====================
def show_settings(config):
    st.header("⚙️ 系統設定")

    tab1, tab2, tab3, tab4 = st.tabs(["💱 匯率管理", "📋 選項設定", "🤖 AI 設定", "📜 變更歷史"])

    with tab1:
        # 取得所有幣種（排除臺幣）
        all_currencies = [c for c in config.get('匯率', {}).keys() if c != '臺幣']

        # === 幣種管理 ===
        st.subheader("💰 幣種管理")

        col_currency1, col_currency2 = st.columns(2)

        with col_currency1:
            st.write("**目前支援的幣種**")
            if all_currencies:
                currency_df = pd.DataFrame({
                    '幣種': all_currencies,
                    '代碼': [CURRENCY_CODES.get(c, c) for c in all_currencies],
                    '目前匯率': [config.get('匯率', {}).get(c, 0) for c in all_currencies]
                })
                st.dataframe(currency_df, hide_index=True, use_container_width=True)
            else:
                st.info("尚無設定幣種")

        with col_currency2:
            st.write("**新增幣種**")
            # 可選的幣種列表（排除已有的）
            available_currencies = [c for c in CURRENCY_CODES.keys() if c not in all_currencies and c != '臺幣']
            col_add1, col_add2 = st.columns(2)
            with col_add1:
                new_currency = st.selectbox("選擇幣種", [''] + available_currencies, key='new_currency_select')
            with col_add2:
                custom_currency = st.text_input("或輸入自訂名稱", key='custom_currency', placeholder="例如：越南盾")

            # 初始化 session state 存儲獲取的匯率
            if 'fetched_new_rate' not in st.session_state:
                st.session_state.fetched_new_rate = 1.0

            col_rate, col_fetch = st.columns([2, 1])
            with col_rate:
                new_rate = st.number_input("初始匯率", value=st.session_state.fetched_new_rate, format="%.4f", key='new_currency_rate', min_value=0.0001)
            with col_fetch:
                st.write("")  # 空行對齊
                if st.button("🔄 自動獲取", key='fetch_new_rate_btn'):
                    currency_to_fetch = custom_currency.strip() if custom_currency.strip() else new_currency
                    if currency_to_fetch:
                        currency_code = CURRENCY_CODES.get(currency_to_fetch, currency_to_fetch.upper())
                        with st.spinner(f"正在獲取 {currency_to_fetch} 匯率..."):
                            fetched_rates = fetch_exchange_rates_from_api([currency_to_fetch])
                            if currency_to_fetch in fetched_rates and fetched_rates[currency_to_fetch] > 0:
                                st.session_state.fetched_new_rate = fetched_rates[currency_to_fetch]
                                st.success(f"已獲取匯率: {fetched_rates[currency_to_fetch]:.4f}")
                                st.rerun()
                            else:
                                st.error("無法獲取匯率，請手動輸入")
                    else:
                        st.warning("請先選擇幣種")

            if st.button("➕ 新增幣種", key='add_currency_btn'):
                currency_to_add = custom_currency.strip() if custom_currency.strip() else new_currency
                if currency_to_add and currency_to_add not in config.get('匯率', {}):
                    config['匯率'][currency_to_add] = new_rate
                    save_config(config)
                    clear_rate_cache()  # 清除快取以使用新匯率
                    st.session_state.fetched_new_rate = 1.0  # 重置獲取的匯率
                    st.success(f"已新增幣種：{currency_to_add}")
                    st.rerun()
                elif currency_to_add in config.get('匯率', {}):
                    st.warning("此幣種已存在")
                else:
                    st.warning("請選擇或輸入幣種名稱")

            # 刪除幣種
            st.write("**刪除幣種**")
            if all_currencies:
                delete_currency = st.selectbox("選擇要刪除的幣種", all_currencies, key='delete_currency_select')
                if st.button("🗑️ 刪除幣種", key='delete_currency_btn'):
                    del config['匯率'][delete_currency]
                    # 同時從歷史記錄中刪除
                    for date_str in config.get('匯率歷史', {}):
                        if delete_currency in config['匯率歷史'][date_str]:
                            del config['匯率歷史'][date_str][delete_currency]
                    save_config(config)
                    clear_rate_cache()  # 清除快取以使用新匯率
                    st.success(f"已刪除幣種：{delete_currency}")
                    st.rerun()

        st.divider()

        # === 預設匯率 ===
        st.subheader("📊 預設匯率")
        st.caption("設定各幣種的預設匯率（當沒有歷史記錄時使用）")

        # 動態顯示所有幣種的輸入框
        rate_cols = st.columns(min(4, len(all_currencies))) if all_currencies else []
        rate_values = {}
        for idx, currency in enumerate(all_currencies):
            col_idx = idx % len(rate_cols) if rate_cols else 0
            with rate_cols[col_idx] if rate_cols else st.container():
                rate_values[currency] = st.number_input(
                    currency,
                    value=config['匯率'].get(currency, 1.0),
                    format="%.4f",
                    key=f'rate_{currency}'
                )

        col_save, col_fetch = st.columns(2)
        with col_save:
            if st.button("💾 儲存匯率設定", key='save_rates'):
                for currency, rate in rate_values.items():
                    config['匯率'][currency] = rate
                save_config(config)
                clear_rate_cache()  # 清除快取以使用新匯率
                st.success("匯率設定已儲存！")

        with col_fetch:
            if st.button("🔄 自動獲取今日匯率", key='fetch_today_rates'):
                with st.spinner("正在獲取匯率..."):
                    fetched_rates = fetch_exchange_rates_from_api(all_currencies)
                    if fetched_rates:
                        for currency, rate in fetched_rates.items():
                            config['匯率'][currency] = rate
                        save_config(config)
                        clear_rate_cache()  # 清除快取以使用新匯率
                        st.success(f"已更新 {len(fetched_rates)} 個幣種的匯率")
                        st.rerun()
                    else:
                        st.error("無法獲取匯率，請稍後再試或手動輸入")

        st.divider()

        # === 匯率歷史 ===
        st.subheader("📅 匯率歷史記錄")

        # 說明
        st.info("💡 **每日快照設計**：系統每天自動獲取並儲存當日匯率。歷史匯率來自過去累積的記錄。")

        # 初始日期設定
        rate_start_date = config.get('匯率設定', {}).get('起始日期', '2024-01-01')
        col_date1, col_date2 = st.columns(2)
        with col_date1:
            start_date_input = st.date_input(
                "匯率起始日期",
                value=datetime.strptime(rate_start_date, '%Y-%m-%d') if isinstance(rate_start_date, str) else rate_start_date,
                key='rate_start_date',
                help="用於檢查缺少記錄的日期範圍"
            )
            if st.button("💾 儲存起始日期", key='save_start_date'):
                if '匯率設定' not in config:
                    config['匯率設定'] = {}
                config['匯率設定']['起始日期'] = start_date_input.strftime('%Y-%m-%d')
                save_config(config)
                st.success("起始日期已儲存！")

        with col_date2:
            # 顯示缺少記錄的日期
            missing_dates = get_missing_rate_dates(config, start_date_input)
            if missing_dates:
                st.warning(f"⚠️ 有 {len(missing_dates)} 個工作日缺少匯率記錄")
                with st.expander("查看缺少記錄的日期", expanded=True):
                    st.write(", ".join(missing_dates[-20:]))  # 只顯示最近20個
                    if len(missing_dates) > 20:
                        st.caption(f"...還有 {len(missing_dates) - 20} 個日期")

                    st.divider()
                    if st.button("📋 一鍵補全歷史匯率", key='fill_historical', help="優先從臺灣銀行獲取真實歷史匯率，若失敗則使用前一日匯率"):
                        progress_bar = st.progress(0, text="正在獲取歷史匯率...")
                        result = fill_missing_rate_dates(config, start_date_input, method='historical')

                        if result['filled_count'] > 0:
                            progress_bar.progress(100, text="完成！")
                            st.success(f"已補全 {result['filled_count']} 個日期")

                            # 顯示詳細結果
                            if result['from_api']:
                                st.info(f"✅ 從臺灣銀行獲取: {len(result['from_api'])} 個日期")
                            if result['from_nearest']:
                                st.warning(f"⚠️ 使用前一日匯率: {len(result['from_nearest'])} 個日期")

                            st.rerun()
                        else:
                            progress_bar.empty()
                            st.info("沒有需要補全的日期")
            else:
                st.success("✅ 所有工作日都有匯率記錄")

        st.divider()

        # 手動新增匯率記錄
        with st.expander("➕ 手動新增匯率記錄", expanded=False):
            with st.form("add_rate_history"):
                col1 = st.columns(1)[0]
                with col1:
                    rate_date = st.date_input("日期", value=datetime.now(), key='rate_history_date')

                # 動態生成幣種輸入
                hist_values = {}
                hist_cols = st.columns(min(4, len(all_currencies))) if all_currencies else []
                for idx, currency in enumerate(all_currencies):
                    col_idx = idx % len(hist_cols) if hist_cols else 0
                    with hist_cols[col_idx] if hist_cols else st.container():
                        hist_values[currency] = st.number_input(
                            currency,
                            value=config['匯率'].get(currency, 1.0),
                            format="%.4f",
                            key=f'hist_{currency}'
                        )

                col_submit, col_fetch_single = st.columns(2)
                with col_submit:
                    submitted = st.form_submit_button("💾 儲存手動輸入")
                with col_fetch_single:
                    fetch_single = st.form_submit_button("🔄 使用當前匯率儲存")

                if submitted or fetch_single:
                    date_str = rate_date.strftime('%Y-%m-%d')
                    if '匯率歷史' not in config:
                        config['匯率歷史'] = {}

                    if fetch_single:
                        # 使用當前匯率（API 只能獲取當前匯率）
                        fetched = fetch_exchange_rates_from_api(all_currencies)
                        if fetched:
                            config['匯率歷史'][date_str] = fetched
                            save_config(config)
                            clear_rate_cache()
                            st.success(f"已使用當前匯率儲存至 {date_str}")
                            st.rerun()
                        else:
                            st.error("無法獲取匯率")
                    else:
                        # 手動儲存
                        config['匯率歷史'][date_str] = hist_values
                        save_config(config)
                        clear_rate_cache()
                        st.success(f"已新增 {date_str} 的匯率記錄")
                        st.rerun()

        # 顯示歷史記錄
        if config.get('匯率歷史'):
            st.write("**歷史記錄**（勾選後點擊刪除按鈕）")

            # 建立可編輯的表格資料（帶勾選框）
            history_data = []
            for date_str, rates in sorted(config['匯率歷史'].items(), reverse=True):
                row = {'選擇': False, '日期': date_str}
                for currency in all_currencies:
                    row[currency] = rates.get(currency, '-')
                history_data.append(row)

            history_df = pd.DataFrame(history_data)

            # 使用 data_editor 讓使用者可以勾選
            edited_df = st.data_editor(
                history_df,
                column_config={
                    "選擇": st.column_config.CheckboxColumn(
                        "🗑️",
                        help="勾選要刪除的日期",
                        default=False,
                        width="small"
                    ),
                    "日期": st.column_config.TextColumn(
                        "日期",
                        disabled=True,
                        width="medium"
                    )
                },
                disabled=[col for col in history_df.columns if col != '選擇'],
                hide_index=True,
                use_container_width=True,
                key='rate_history_editor'
            )

            # 刪除選中的記錄
            selected_dates = edited_df[edited_df['選擇'] == True]['日期'].tolist()
            if selected_dates:
                if st.button(f"🗑️ 刪除選中的 {len(selected_dates)} 筆記錄", key='delete_selected_rates', type='primary'):
                    for date_str in selected_dates:
                        if date_str in config['匯率歷史']:
                            del config['匯率歷史'][date_str]
                    save_config(config)
                    clear_rate_cache()
                    st.success(f"已刪除 {len(selected_dates)} 筆記錄！")
                    st.rerun()

    with tab2:
        st.subheader("📊 圖表設定")

        # Y 軸起始值設定
        st.write("**Y 軸起始值百分比**")
        st.caption("設定資產相關圖表的 Y 軸起始值，以凸顯變化幅度。例如設定 90% 表示 Y 軸從最小值的 90% 開始。")

        current_y_axis_start = config.get('圖表設定', {}).get('Y軸起始百分比', 90)
        y_axis_start = st.slider(
            "Y 軸起始百分比",
            min_value=0,
            max_value=100,
            value=current_y_axis_start,
            step=1,
            format="%d%%",
            key='y_axis_start_slider',
            help="0% = 從 0 開始，100% = 從最小值開始"
        )

        col_preview1, col_preview2 = st.columns(2)
        with col_preview1:
            st.info(f"目前設定: {y_axis_start}%")
        with col_preview2:
            if y_axis_start == 0:
                st.write("Y 軸將從 0 開始")
            elif y_axis_start == 100:
                st.write("Y 軸將從最小值開始")
            else:
                st.write(f"Y 軸將從最小值的 {y_axis_start}% 開始")

        if st.button("💾 儲存圖表設定", key='save_chart_settings'):
            if '圖表設定' not in config:
                config['圖表設定'] = {}
            config['圖表設定']['Y軸起始百分比'] = y_axis_start
            save_config(config)
            st.success("圖表設定已儲存！")

        st.divider()
        st.subheader("📋 下拉選單選項設定")

        org_options = config.get('選項設定', {}).get('機構', [])
        org_text = st.text_area("機構 (每行一個)", value='\n'.join(org_options), height=150, key='org_options')

        type_options = config.get('選項設定', {}).get('類型', [])
        type_text = st.text_area("類型 (每行一個)", value='\n'.join(type_options), height=150, key='type_options')

        if st.button("💾 儲存選項設定", key='save_options'):
            if '選項設定' not in config:
                config['選項設定'] = {}
            config['選項設定']['機構'] = [x.strip() for x in org_text.split('\n') if x.strip()]
            config['選項設定']['類型'] = [x.strip() for x in type_text.split('\n') if x.strip()]
            save_config(config)
            st.success("選項設定已儲存！")

    with tab3:
        st.subheader("🤖 AI 投資建議設定")
        st.write("設定 AI 模型用於分析持股並提供投資建議")

        # AI 設定
        ai_config = config.get('AI設定', {})

        # AI 提供者選擇
        ai_provider = st.selectbox(
            "AI 模型提供者",
            ['Claude (Anthropic)', 'OpenAI (GPT)', 'Google (Gemini)', 'Ollama (本地)'],
            index=['Claude (Anthropic)', 'OpenAI (GPT)', 'Google (Gemini)', 'Ollama (本地)'].index(
                ai_config.get('provider', 'Claude (Anthropic)')
            ) if ai_config.get('provider') in ['Claude (Anthropic)', 'OpenAI (GPT)', 'Google (Gemini)', 'Ollama (本地)'] else 0,
            key='ai_provider'
        )

        st.divider()

        # 根據選擇的提供者顯示不同的設定
        if ai_provider == 'Claude (Anthropic)':
            st.write("**Claude API 設定**")
            claude_api_key = st.text_input(
                "Anthropic API Key",
                value=ai_config.get('claude_api_key', ''),
                type="password",
                key='claude_api_key',
                help="從 https://console.anthropic.com/ 取得"
            )
            claude_model = st.selectbox(
                "模型",
                ['claude-sonnet-4-20250514', 'claude-3-5-haiku-20241022', 'claude-3-5-sonnet-20241022'],
                index=0,
                key='claude_model'
            )

        elif ai_provider == 'OpenAI (GPT)':
            st.write("**OpenAI API 設定**")
            openai_api_key = st.text_input(
                "OpenAI API Key",
                value=ai_config.get('openai_api_key', ''),
                type="password",
                key='openai_api_key',
                help="從 https://platform.openai.com/ 取得"
            )
            openai_model = st.selectbox(
                "模型",
                ['gpt-4o', 'gpt-4o-mini', 'gpt-4-turbo'],
                index=0,
                key='openai_model'
            )

        elif ai_provider == 'Google (Gemini)':
            st.write("**Google Gemini API 設定**")
            gemini_api_key = st.text_input(
                "Google API Key",
                value=ai_config.get('gemini_api_key', ''),
                type="password",
                key='gemini_api_key',
                help="從 https://aistudio.google.com/ 取得"
            )
            gemini_model = st.selectbox(
                "模型",
                ['gemini-1.5-pro', 'gemini-1.5-flash', 'gemini-2.0-flash-exp'],
                index=0,
                key='gemini_model'
            )

        else:  # Ollama
            st.write("**Ollama 本地模型設定**")
            ollama_url = st.text_input(
                "Ollama API URL",
                value=ai_config.get('ollama_url', 'http://localhost:11434'),
                key='ollama_url'
            )
            ollama_model = st.text_input(
                "模型名稱",
                value=ai_config.get('ollama_model', 'llama3.1'),
                key='ollama_model',
                help="例如: llama3.1, qwen2.5, mistral"
            )

        st.divider()

        # 儲存設定
        if st.button("💾 儲存 AI 設定", key='save_ai_settings'):
            if 'AI設定' not in config:
                config['AI設定'] = {}

            config['AI設定']['provider'] = ai_provider

            if ai_provider == 'Claude (Anthropic)':
                config['AI設定']['claude_api_key'] = claude_api_key
                config['AI設定']['claude_model'] = claude_model
            elif ai_provider == 'OpenAI (GPT)':
                config['AI設定']['openai_api_key'] = openai_api_key
                config['AI設定']['openai_model'] = openai_model
            elif ai_provider == 'Google (Gemini)':
                config['AI設定']['gemini_api_key'] = gemini_api_key
                config['AI設定']['gemini_model'] = gemini_model
            else:
                config['AI設定']['ollama_url'] = ollama_url
                config['AI設定']['ollama_model'] = ollama_model

            save_config(config)
            st.success("AI 設定已儲存！")

        # 顯示目前狀態
        st.divider()
        st.write("**目前設定狀態**")
        current_provider = ai_config.get('provider', '未設定')
        st.info(f"目前使用: {current_provider}")

        if current_provider == 'Claude (Anthropic)' and ai_config.get('claude_api_key'):
            st.success("✅ Claude API Key 已設定")
        elif current_provider == 'OpenAI (GPT)' and ai_config.get('openai_api_key'):
            st.success("✅ OpenAI API Key 已設定")
        elif current_provider == 'Google (Gemini)' and ai_config.get('gemini_api_key'):
            st.success("✅ Gemini API Key 已設定")
        elif current_provider == 'Ollama (本地)':
            st.success("✅ Ollama 本地模式")
        else:
            st.warning("⚠️ 請設定 API Key 後才能使用 AI 投資建議功能")

    with tab4:
        st.subheader("📜 變更歷史記錄")
        st.write("追蹤所有資料的新增、修改、刪除操作")

        # 篩選條件
        col_filter1, col_filter2, col_filter3, col_filter4 = st.columns(4)

        with col_filter1:
            table_options = ['全部', 'asset_metadata', 'asset_transactions', 'asset_initial_holdings',
                           'stock_metadata', 'stock_transactions', 'stock_initial_holdings',
                           'liability_metadata', 'personal_loans', 'personal_loan_payments']
            table_filter = st.selectbox("資料表", table_options, key='history_table_filter')

        with col_filter2:
            operation_options = ['全部', 'INSERT', 'UPDATE', 'DELETE']
            operation_filter = st.selectbox("操作類型", operation_options, key='history_operation_filter')

        with col_filter3:
            # 取得所有姓名
            try:
                names_df = load_asset_metadata(include_closed=True)
                all_names = ['全部'] + sorted(names_df['姓名'].unique().tolist()) if not names_df.empty else ['全部']
            except Exception as e:
                st.warning(f"載入姓名列表失敗: {e}")
                all_names = ['全部']
            name_filter = st.selectbox("姓名", all_names, key='history_name_filter')

        with col_filter4:
            limit_options = [50, 100, 200, 500]
            limit_filter = st.selectbox("顯示筆數", limit_options, key='history_limit_filter')

        col_date1, col_date2 = st.columns(2)
        with col_date1:
            start_date_filter = st.date_input("開始日期", value=datetime.now() - timedelta(days=30), key='history_start_date')
        with col_date2:
            end_date_filter = st.date_input("結束日期", value=datetime.now(), key='history_end_date')

        # 載入變更歷史
        history_df = load_change_history(
            table_name=table_filter if table_filter != '全部' else None,
            related_name=name_filter if name_filter != '全部' else None,
            start_date=start_date_filter.strftime('%Y-%m-%d'),
            end_date=end_date_filter.strftime('%Y-%m-%d'),
            operation=operation_filter if operation_filter != '全部' else None,
            limit=limit_filter
        )

        if not history_df.empty:
            # 統計資訊
            st.divider()
            stat_col1, stat_col2, stat_col3, stat_col4 = st.columns(4)
            with stat_col1:
                st.metric("總記錄數", len(history_df))
            with stat_col2:
                insert_count = len(history_df[history_df['operation'] == 'INSERT'])
                st.metric("新增", insert_count)
            with stat_col3:
                update_count = len(history_df[history_df['operation'] == 'UPDATE'])
                st.metric("修改", update_count)
            with stat_col4:
                delete_count = len(history_df[history_df['operation'] == 'DELETE'])
                st.metric("刪除", delete_count)

            st.divider()

            # 表名對照
            table_name_map = {
                'asset_metadata': '資產主檔',
                'asset_transactions': '資產交易',
                'asset_initial_holdings': '資產初始記錄',
                'stock_metadata': '股票主檔',
                'stock_transactions': '股票交易',
                'stock_initial_holdings': '股票初始持倉',
                'liability_metadata': '負債主檔',
                'liabilities': '負債盤點',
                'personal_loans': '民間借貸',
                'personal_loan_payments': '借貸還款'
            }

            operation_map = {
                'INSERT': '🟢 新增',
                'UPDATE': '🟡 修改',
                'DELETE': '🔴 刪除'
            }

            # 顯示歷史記錄
            display_df = history_df[['created_at', 'operation', 'table_name', 'related_name', 'related_institution', 'changed_fields']].copy()
            display_df['時間'] = pd.to_datetime(display_df['created_at']).dt.strftime('%Y-%m-%d %H:%M')
            display_df['操作'] = display_df['operation'].map(operation_map)
            display_df['資料表'] = display_df['table_name'].map(table_name_map).fillna(display_df['table_name'])
            display_df['姓名'] = display_df['related_name'].fillna('-')
            display_df['機構/對象'] = display_df['related_institution'].fillna('-')
            display_df['變更欄位'] = display_df['changed_fields'].fillna('-')

            st.dataframe(
                display_df[['時間', '操作', '資料表', '姓名', '機構/對象', '變更欄位']],
                use_container_width=True,
                hide_index=True
            )

            # 展開查看詳細內容
            st.divider()
            st.write("**詳細變更內容**")

            for idx, row in history_df.head(10).iterrows():
                with st.expander(f"{row['created_at'][:16]} - {operation_map.get(row['operation'], row['operation'])} {table_name_map.get(row['table_name'], row['table_name'])}"):
                    col_old, col_new = st.columns(2)
                    with col_old:
                        st.write("**舊值:**")
                        if row['old_values']:
                            try:
                                old_data = json.loads(row['old_values'])
                                for k, v in old_data.items():
                                    st.text(f"{k}: {v}")
                            except json.JSONDecodeError:
                                st.text(row['old_values'])
                        else:
                            st.text("(無)")
                    with col_new:
                        st.write("**新值:**")
                        if row['new_values']:
                            try:
                                new_data = json.loads(row['new_values'])
                                for k, v in new_data.items():
                                    st.text(f"{k}: {v}")
                            except json.JSONDecodeError:
                                st.text(row['new_values'])
                        else:
                            st.text("(無)")
        else:
            st.info("📭 目前沒有符合條件的變更歷史記錄")

        # 統計資訊
        st.divider()
        st.write("**變更歷史統計**")
        try:
            stats = get_change_history_stats()
            st.metric("總變更記錄數", stats.get('total', 0))

            if stats.get('by_table'):
                stats_data = []
                for table, op, count in stats['by_table']:
                    stats_data.append({
                        '資料表': table_name_map.get(table, table),
                        '操作類型': operation_map.get(op, op),
                        '次數': count
                    })
                if stats_data:
                    st.dataframe(pd.DataFrame(stats_data), use_container_width=True, hide_index=True)
        except Exception as e:
            st.warning(f"無法載入統計資訊: {e}")

# ==================== 匯出資料 ====================
def show_export(config):
    """匯出資料功能"""
    st.subheader("📥 匯出/匯入資料")

    export_tab1, export_tab2, export_tab3, export_tab4 = st.tabs(["📱 手機同步", "📊 匯出 Excel", "📄 匯出 CSV", "📋 資料庫資訊"])

    with export_tab1:
        st.write("**📱 手機版資料同步**")
        st.caption("💡 與手機 PWA 版本同步資料（使用 JSON 格式）")

        col1, col2 = st.columns(2)

        with col1:
            st.write("**匯出資料到手機**")
            if st.button("📤 產生 JSON", key='export_json_mobile'):
                # 載入所有資料
                asset_meta = load_asset_metadata(include_closed=True)
                asset_initial = load_asset_initial_holdings()
                asset_trans = load_asset_transactions()
                stock_meta = load_stock_metadata(include_closed=True)
                stock_initial = load_stock_initial_holdings()
                stock_trans = load_stock_transactions()
                liability_meta = load_liability_metadata(include_closed=True)
                liabilities = load_liabilities()
                loans = load_personal_loans(include_closed=True)
                loan_payments = load_all_loan_payments()

                # 轉換為手機版格式
                mobile_data = {
                    'assets': [],
                    'transactions': [],
                    'stocks': [],
                    'config': [],
                    'exportDate': datetime.now().isoformat(),
                    'source': 'desktop'
                }

                # 轉換資產資料
                for _, row in asset_meta.iterrows():
                    asset_item = row.to_dict()
                    asset_item['id'] = int(row.get('id', 0))
                    mobile_data['assets'].append(asset_item)

                # 轉換交易記錄
                for _, row in asset_trans.iterrows():
                    trans_item = row.to_dict()
                    trans_item['id'] = int(row.get('id', 0))
                    mobile_data['transactions'].append(trans_item)

                # 轉換股票資料
                for _, row in stock_meta.iterrows():
                    stock_item = row.to_dict()
                    stock_item['id'] = int(row.get('id', 0))
                    mobile_data['stocks'].append(stock_item)

                # 加入設定
                mobile_data['config'].append({
                    'key': 'exchange_rates',
                    'value': config.get('exchange_rates', {})
                })

                json_str = json.dumps(mobile_data, ensure_ascii=False, indent=2, default=str)

                st.download_button(
                    label="⬇️ 下載 JSON 檔案",
                    data=json_str.encode('utf-8'),
                    file_name=f"asset_mobile_{datetime.now().strftime('%Y%m%d')}.json",
                    mime="application/json",
                    key='download_mobile_json'
                )

        with col2:
            st.write("**從手機匯入資料**")
            uploaded_json = st.file_uploader("選擇 JSON 檔案", type=['json'], key='import_mobile_json')

            if uploaded_json:
                try:
                    content = uploaded_json.read().decode('utf-8')
                    mobile_data = json.loads(content)

                    st.write(f"**檔案資訊:**")
                    st.write(f"- 匯出時間: {mobile_data.get('exportDate', '未知')}")
                    st.write(f"- 來源: {mobile_data.get('source', '未知')}")
                    st.write(f"- 資產項目: {len(mobile_data.get('assets', []))} 項")
                    st.write(f"- 交易記錄: {len(mobile_data.get('transactions', []))} 筆")
                    st.write(f"- 股票項目: {len(mobile_data.get('stocks', []))} 項")

                    import_mode = st.radio(
                        "匯入模式",
                        ["合併（保留現有資料，新增手機資料）", "覆蓋（清除現有資料，使用手機資料）"],
                        key='import_mode'
                    )

                    if st.button("📥 確認匯入", key='confirm_import_json', type='primary'):
                        conn = get_db_connection()
                        cursor = conn.cursor()

                        try:
                            if "覆蓋" in import_mode:
                                # 清除現有資料
                                cursor.execute("DELETE FROM asset_metadata")
                                cursor.execute("DELETE FROM asset_transactions")
                                cursor.execute("DELETE FROM stock_metadata")
                                st.warning("已清除現有資料")

                            # 匯入資產
                            imported_assets = 0
                            for asset in mobile_data.get('assets', []):
                                if '姓名' in asset and '機構' in asset:
                                    cursor.execute("""
                                        INSERT INTO asset_metadata (姓名, 機構, 類型, 幣種, 名稱, 狀態, 備註)
                                        VALUES (?, ?, ?, ?, ?, ?, ?)
                                    """, (
                                        asset.get('姓名', ''),
                                        asset.get('機構', ''),
                                        asset.get('類型', '其他'),
                                        asset.get('幣種', '臺幣'),
                                        asset.get('名稱', ''),
                                        asset.get('狀態', '啟用'),
                                        asset.get('備註', '')
                                    ))
                                    imported_assets += 1

                            # 匯入交易記錄
                            imported_trans = 0
                            for trans in mobile_data.get('transactions', []):
                                if '日期' in trans:
                                    cursor.execute("""
                                        INSERT INTO asset_transactions (asset_id, 日期, 類型, 金額, 備註)
                                        VALUES (?, ?, ?, ?, ?)
                                    """, (
                                        trans.get('asset_id', 1),
                                        trans.get('日期', ''),
                                        trans.get('類型', '存入'),
                                        trans.get('金額', 0),
                                        trans.get('備註', '')
                                    ))
                                    imported_trans += 1

                            conn.commit()
                            st.success(f"✅ 匯入完成！資產: {imported_assets} 項，交易: {imported_trans} 筆")
                            st.rerun()

                        except Exception as e:
                            conn.rollback()
                            st.error(f"匯入失敗: {e}")
                        finally:
                            conn.close()

                except json.JSONDecodeError:
                    st.error("JSON 檔案格式錯誤")
                except Exception as e:
                    st.error(f"讀取檔案失敗: {e}")

        st.divider()
        st.caption("💡 提示：手機版網址為 http://<電腦IP>:8080/mobile.html")

    with export_tab2:
        st.write("**匯出完整資料到 Excel**")
        st.caption("💡 匯出所有基本資料、初始記錄、交易記錄")

        if st.button("📥 產生 Excel", key='export_excel'):
            # 載入所有資料
            asset_meta = load_asset_metadata(include_closed=True)
            asset_initial = load_asset_initial_holdings()
            asset_trans = load_asset_transactions()
            stock_meta = load_stock_metadata(include_closed=True)
            stock_initial = load_stock_initial_holdings()
            stock_trans = load_stock_transactions()
            liability_meta = load_liability_metadata(include_closed=True)
            liabilities = load_liabilities()
            loans = load_personal_loans(include_closed=True)
            loan_payments = load_all_loan_payments()

            output = io.BytesIO()
            with pd.ExcelWriter(output, engine='openpyxl') as writer:
                if not asset_meta.empty:
                    asset_meta.to_excel(writer, sheet_name='資產基本資料', index=False)
                if not asset_initial.empty:
                    asset_initial.to_excel(writer, sheet_name='資產初始記錄', index=False)
                if not asset_trans.empty:
                    asset_trans.to_excel(writer, sheet_name='資產交易記錄', index=False)
                if not stock_meta.empty:
                    stock_meta.to_excel(writer, sheet_name='股票基本資料', index=False)
                if not stock_initial.empty:
                    stock_initial.to_excel(writer, sheet_name='股票初始持倉', index=False)
                if not stock_trans.empty:
                    stock_trans.to_excel(writer, sheet_name='股票交易記錄', index=False)
                if not liability_meta.empty:
                    liability_meta.to_excel(writer, sheet_name='負債基本資料', index=False)
                if not liabilities.empty:
                    liabilities.to_excel(writer, sheet_name='負債記錄', index=False)
                if not loans.empty:
                    loans.to_excel(writer, sheet_name='民間借貸', index=False)
                if not loan_payments.empty:
                    loan_payments.to_excel(writer, sheet_name='借貸還款記錄', index=False)

            st.download_button(
                label="⬇️ 下載 Excel",
                data=output.getvalue(),
                file_name=f"assessment_full_{datetime.now().strftime('%Y%m%d')}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )

    with export_tab3:
        st.write("**匯出到 CSV**")

        col1, col2 = st.columns(2)

        with col1:
            st.write("**資產資料**")
            asset_trans = load_asset_transactions()
            if not asset_trans.empty:
                csv_assets = asset_trans.to_csv(index=False).encode('utf-8-sig')
                st.download_button(
                    label="⬇️ 下載資產交易 CSV",
                    data=csv_assets,
                    file_name=f"asset_transactions_{datetime.now().strftime('%Y%m%d')}.csv",
                    mime="text/csv",
                    key='download_assets_csv'
                )
            else:
                st.info("沒有資產交易資料")

        with col2:
            st.write("**股票資料**")
            stock_trans = load_stock_transactions()
            if not stock_trans.empty:
                csv_stocks = stock_trans.to_csv(index=False).encode('utf-8-sig')
                st.download_button(
                    label="⬇️ 下載股票交易 CSV",
                    data=csv_stocks,
                    file_name=f"stock_transactions_{datetime.now().strftime('%Y%m%d')}.csv",
                    mime="text/csv",
                    key='download_stocks_csv'
                )
            else:
                st.info("沒有股票交易資料")

    with export_tab4:
        st.write("**資料庫資訊**")

        st.write(f"**資料庫檔案:** {DB_FILE}")
        st.write(f"**設定檔:** {CONFIG_FILE}")

        asset_meta = load_asset_metadata(include_closed=True)
        st.write(f"**資產項目數:** {len(asset_meta)} 項（啟用: {len(asset_meta[asset_meta['狀態']=='啟用'])}，結清: {len(asset_meta[asset_meta['狀態']=='結清'])}）")

        asset_trans = load_asset_transactions()
        st.write(f"**資產交易記錄數:** {len(asset_trans)} 筆")

        stock_meta = load_stock_metadata(include_closed=True)
        st.write(f"**股票項目數:** {len(stock_meta)} 檔")

        stock_trans = load_stock_transactions()
        st.write(f"**股票交易記錄數:** {len(stock_trans)} 筆")

# ==================== 執行主程式 ====================
if __name__ == "__main__":
    main()
