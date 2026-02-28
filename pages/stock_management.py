# -*- coding: utf-8 -*-
"""Stock management page - stock transactions, analysis, settings."""

import os
import streamlit as st
import pandas as pd
import json
import time
from datetime import datetime, timedelta
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from i18n import t, get_current_language, translate_columns, get_column_name
from db_operations import (
    load_config, save_config, get_rate_for_date,
    load_asset_metadata,
    load_stock_metadata, save_stock_metadata_item, update_stock_auto_update,
    update_stock_metadata_fields, close_stock_metadata, reopen_stock_metadata, delete_stock_metadata_item,
    load_stock_transactions, save_stock_transaction, delete_stock_transaction, update_stock_transaction,
    load_stock_initial_holdings, get_initial_holding, save_initial_holding,
    delete_initial_holding, update_holding_broker, update_holding_linked_bank, get_holding_linked_bank,
    get_person_default_bank, set_person_default_bank,
    get_person_stock_banks, add_person_stock_bank, remove_person_stock_bank,
    set_person_stock_bank_default, get_person_stock_bank_for_transaction, get_person_brokers,
    load_daily_prices, get_closing_price, get_closing_prices_batch, get_latest_closing_price,
    save_closing_price, save_batch_closing_prices,
    calculate_holdings_at_date, calculate_all_holdings_at_date, calculate_portfolio_value,
    get_or_calculate_holdings, has_holdings_snapshot, delete_holdings_snapshots,
    save_holdings_snapshot, load_holdings_snapshot,
    get_earliest_record_date, invalidate_snapshots_after,
    analyze_transaction_impact, calculate_sell_profit, get_profit_summary_by_stock,
    load_stock_dividends, save_stock_dividend, update_stock_dividend, delete_stock_dividend,
    get_stock_dividends_summary,
    load_stock_tags, load_stock_tags_by_category, save_stock_tag, delete_stock_tag,
    get_stock_tags, set_stock_tags, get_all_stock_tags_mapping,
    get_system_user_names, get_system_user_names_with_all,
    load_recurring_plans, save_recurring_plan, update_recurring_plan,
    pause_recurring_plan, resume_recurring_plan, close_recurring_plan, delete_recurring_plan,
    execute_recurring_plan, get_due_recurring_plans,
    load_recurring_executions, get_recurring_plan_summary,
    CURRENCY_CODES,
)
from cache import (
    cached_load_asset_metadata,
    cached_load_stock_metadata,
    cached_load_stock_transactions,
    cached_load_daily_prices,
    cached_get_closing_price,
    cached_get_closing_prices_batch,
    cached_get_person_stock_banks,
    cached_get_person_brokers,
    cached_get_system_user_names,
    cached_get_system_user_names_with_all,
    cached_load_stock_tags,
    cached_load_stock_tags_by_category,
    cached_get_all_stock_tags_mapping,
    cached_get_stock_tags,
    cached_calculate_all_holdings_at_date,
    cached_load_recurring_plans,
    cached_load_recurring_executions,
    clear_all_cache,
    clear_stock_tags_cache,
    clear_recurring_cache,
)
from components.helpers import (
    format_amount_short, format_amount_for_chart,
    fetch_yahoo_stock_price, STOCK_DATA_AVAILABLE, yf,
    sanitize_html_text, sanitize_color,
)
from utils import apply_filter, apply_filters, to_name_filter, get_holder_names

# Stock history from stock_data module (if available)
try:
    from stock_data import get_stock_history
except ImportError:
    get_stock_history = None

def _get_default_closing_price(code, stock_market):
    """取得預設收盤價。台股僅在下午2點後帶入當日收盤價，其他市場直接帶入。"""
    now = datetime.now()
    is_tw = stock_market and stock_market.upper() in ('TW', 'TPE', '台股')
    if is_tw and now.hour < 14:
        return 0.0
    latest = get_latest_closing_price(code)
    return latest['close_price'] if latest else 0.0


def show_stock_management(config):
    st.header(f"💹 {t('stock.title')}")

    # Lazy imports to avoid circular dependencies
    from pages.analysis import show_stock_analysis

    # 新架構：交易記錄/收盤價/股票設定已移至資產維護
    tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs([
        f"📊 {t('stock.tabs.holdings')}",
        f"🔍 {t('stock.tabs.analysis')}",
        "📈 績效分析",
        "📉 持倉分析",
        f"💸 {t('stock.tabs.dividends')}",
        f"🔄 {t('stock.tabs.recurring')}"
    ])

    # ========== Tab 1: 持倉總覽（基於計算引擎）==========
    with tab1:
        st.subheader(f"📊 {t('stock.tabs.holdings')}")
        st.write("基於初始持倉 + 交易記錄計算得出的持倉狀態")

        # 選擇日期、姓名和標籤
        col1, col2, col3 = st.columns(3)
        with col1:
            target_date = st.date_input("計算日期", value=datetime.now(), key='holdings_calc_date')
        with col2:
            holdings_name = st.selectbox("name", get_system_user_names_with_all(), key='holdings_calc_name')
        with col3:
            # 載入所有標籤供篩選
            all_tags_for_filter = cached_load_stock_tags()
            tag_options = ['全部'] + all_tags_for_filter['tag_name'].tolist() if not all_tags_for_filter.empty else ['全部']
            selected_tag_filter = st.selectbox("標籤篩選", tag_options, key='holdings_tag_filter')

        target_date_str = target_date.strftime('%Y-%m-%d')
        selected_name = holdings_name if holdings_name != '全部' else None

        # 計算持倉（使用快取版本）
        holdings_df = cached_calculate_all_holdings_at_date(target_date_str, selected_name)

        if holdings_df.empty:
            st.info(t('messages.info.no_holdings_for_date'))
        else:
            # 為每個持倉添加市值資訊
            display_data = []
            total_cost = 0
            total_value = 0

            # 載入所有股票標籤對應
            all_tags_mapping = cached_get_all_stock_tags_mapping()

            for _, row in holdings_df.iterrows():
                code = row['code']
                name = row['name']
                shares = row['shares']
                cost = row['total_cost']
                avg_cost = row['avg_cost']
                currency = row.get('currency', '臺幣')

                # 直接使用計算結果中的機構和建立日期
                broker = row.get('institution', '')
                base_date = row.get('建立日期', '-') or '-'

                # 獲取收盤價（使用快取版本）
                price = cached_get_closing_price(code, target_date_str)
                market_value = shares * price if price else 0

                # 匯率換算
                rate = get_rate_for_date(config, target_date_str, currency) if currency != '臺幣' else 1

                _twd = row.get('twd_total_cost')
                twd_cost = _twd if (_twd and pd.notna(_twd)) else (cost * rate)
                twd_value = market_value * rate
                pnl = twd_value - twd_cost
                pnl_rate = (pnl / twd_cost * 100) if twd_cost > 0 else 0

                total_cost += twd_cost
                total_value += twd_value

                # 取得股票標籤
                stock_tags = all_tags_mapping.get(code, [])
                tags_str = ', '.join([t['tag_name'] for t in stock_tags]) if stock_tags else ''

                display_data.append({
                    'name': name,
                    'institution': broker or '',
                    'code': code,
                    'stock_name': row.get('stock_name', ''),
                    'tags': tags_str,
                    'creation_date': base_date,
                    'currency': currency,
                    'shares': shares,
                    'avg_cost': avg_cost,
                    'market_price': price or 0,
                    'cost': cost,
                    'market_value': market_value,
                    'twd_cost': twd_cost,
                    'twd_market_value': twd_value,
                    'pnl': pnl,
                    'pnl_rate': pnl_rate
                })

            if display_data:
                result_df = pd.DataFrame(display_data)

                # 標籤篩選
                if selected_tag_filter != '全部':
                    result_df = result_df[result_df['tags'].str.contains(selected_tag_filter, na=False)]
                    # 重新計算篩選後的總計
                    total_cost = result_df['twd_cost'].sum()
                    total_value = result_df['twd_market_value'].sum()

                # 匯總指標
                total_pnl = total_value - total_cost
                total_pnl_rate = (total_pnl / total_cost * 100) if total_cost > 0 else 0

                col1, col2, col3, col4 = st.columns(4)
                col1.metric(t('columns.total_cost'), f"NT$ {total_cost:,.0f}")
                col2.metric(t('columns.market_value'), f"NT$ {total_value:,.0f}")
                col3.metric(t('columns.profit_loss'), f"NT$ {total_pnl:+,.0f}")
                col4.metric(t('columns.return_rate'), f"{total_pnl_rate:+.2f}%")

                st.divider()

                # 顯示持倉明細
                st.write("**持倉明細**")

                # 使用 i18n 翻譯欄位名稱
                result_col_mapping = {col: get_column_name(col) for col in result_df.columns}
                result_df = result_df.rename(columns=result_col_mapping)

                # 取得翻譯後的欄位名稱
                pnl_col = get_column_name('pnl')
                pnl_rate_col = get_column_name('pnl_rate')

                # 格式化顯示（使用翻譯後的欄位名稱）
                format_dict = {
                    get_column_name('shares'): '{:,.0f}',
                    get_column_name('avg_cost'): '{:,.2f}',
                    get_column_name('market_price'): '{:,.2f}',
                    get_column_name('cost'): '{:,.0f}',
                    get_column_name('market_value'): '{:,.0f}',
                    get_column_name('twd_cost'): '{:,.0f}',
                    get_column_name('twd_market_value'): '{:,.0f}',
                    pnl_col: '{:+,.0f}',
                    pnl_rate_col: '{:+.2f}%'
                }

                # 讀取盈虧顏色設定
                color_convention = config.get('chart_settings', {}).get('pnl_color_convention', 'taiwan')
                if color_convention in ['taiwan', 'china']:
                    profit_color = 'red'
                    loss_color = 'green'
                else:  # us
                    profit_color = 'green'
                    loss_color = 'red'

                def style_pnl(val, col_name):
                    if col_name in [pnl_col, pnl_rate_col]:
                        if isinstance(val, (int, float)):
                            if val > 0:
                                return f'color: {profit_color}; font-weight: bold'
                            elif val < 0:
                                return f'color: {loss_color}'
                    return ''

                styled_df = result_df.style.apply(
                    lambda x: [style_pnl(v, x.name) for v in x], axis=0
                ).format(format_dict, na_rep='-')

                st.dataframe(styled_df, hide_index=True, width='stretch')

                # 機構維護
                st.divider()
                with st.expander("🏦 持倉機構維護", expanded=False):
                    st.write("設定每個持倉的交易機構（券商）")

                    # 載入所有初始持倉資料（包含機構）
                    all_initial_holdings = load_stock_initial_holdings()

                    if all_initial_holdings.empty:
                        st.info(t('messages.info.no_initial_holdings'))
                    else:
                        # 姓名篩選
                        all_names = sorted(all_initial_holdings['name'].unique().tolist())
                        broker_name_filter = st.selectbox(t('overview.filters.filter_name'), all_names, key='broker_name_filter')

                        # 根據姓名篩選持倉
                        filtered_holdings = all_initial_holdings[all_initial_holdings['name'] == broker_name_filter]

                        if filtered_holdings.empty:
                            st.info(f"{broker_name_filter} 尚無初始持倉資料")
                        else:
                            # 顯示現有機構設定
                            broker_data = []
                            for _, row in filtered_holdings.iterrows():
                                broker_data.append({
                                    'name': row['name'],
                                    'code': row['code'],
                                    'stock_name': row.get('stock_name', ''),
                                    'institution': row.get('institution', '') or ''
                                })

                            broker_df = pd.DataFrame(broker_data)

                            # 建立選項：stock_name (代號)
                            holding_options = [f"{r['stock_name']} ({r['code']})" for r in broker_data]

                            col1, col2, col3, col4 = st.columns([2, 1.5, 1.5, 1])
                            with col1:
                                selected_holding = st.selectbox("選擇持倉", holding_options, key='broker_holding_select')

                            # 取得當前機構
                            if selected_holding:
                                idx = holding_options.index(selected_holding)
                                current_broker = broker_data[idx]['institution']
                            else:
                                current_broker = ''

                            # 從設定取得機構選項
                            broker_options_list = config.get('options', {}).get('institution', [])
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
                                selected_broker = st.selectbox(t('columns.institution'), broker_select_options, index=default_idx, key='broker_select')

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
                                        name = broker_data[idx]['name']
                                        code = broker_data[idx]['code']
                                        update_holding_broker(name, code, new_broker)
                                        st.success(f"已更新 {broker_data[idx]['stock_name']} 的機構為：{new_broker}")
                                        st.rerun()
                                    elif not new_broker:
                                        st.warning(t('messages.warning.select_or_enter_institution'))

                            # 顯示所有機構設定
                            st.write("**目前機構設定**")
                            # 使用 i18n 翻譯欄位名稱
                            broker_col_mapping = {col: get_column_name(col) for col in broker_df.columns}
                            broker_display = broker_df.rename(columns=broker_col_mapping)
                            st.dataframe(broker_display, hide_index=True, width='stretch')

    # ========== Tab 2: 決策分析 ==========
    with tab2:
        show_decision_analysis_tab(config)

    # ========== Tab 3: 績效分析（合併績效報告 + 已實現盈虧）==========
    with tab3:
        show_combined_performance_tab(config)

    # ========== Tab 4: 持倉分析 ==========
    with tab4:
        show_stock_analysis(config)

    # ========== Tab 5: 除權息記錄 ==========
    with tab5:
        show_dividend_tab(config)

    # ========== Tab 6: 定期定額 ==========
    with tab6:
        show_recurring_investment_tab(config)


# ==================== 股票管理子函數 ====================

def show_stock_transactions_tab(config):
    """交易記錄 Tab"""
    st.subheader(f"📝 {t('stock.tabs.transactions')}")
    st.caption("記錄股票買入/賣出交易，用於計算持倉和損益")

    # 載入股票基本資料
    stock_meta = cached_load_stock_metadata(include_closed=False)

    # 新增交易記錄
    with st.expander("➕ 新增交易記錄", expanded=True):
        if stock_meta.empty:
            st.warning(t('messages.warning.please_add_stock_first'))
        else:
            col1, col2, col3 = st.columns(3)
            with col1:
                trans_name = st.selectbox("name", cached_get_system_user_names(), key='stock_trans_name')

                # 機構下拉選單 - 優先顯示已設定連接銀行的券商（必選）
                person_brokers = cached_get_person_brokers(trans_name)
                all_brokers = config.get('options', {}).get('institution', [])
                # 已設定的券商排在前面
                sorted_brokers = person_brokers + [b for b in all_brokers if b not in person_brokers]
                trans_broker_options = sorted_brokers + ['其他（自訂）']
                trans_broker_select = st.selectbox("機構（券商）*", trans_broker_options, key='stock_trans_broker_select',
                                                    help="必選，已設定連接銀行的券商會排在前面")
                if trans_broker_select == '其他（自訂）':
                    trans_broker = st.text_input("自訂機構", key='stock_trans_broker_custom', placeholder='輸入機構名稱')
                else:
                    trans_broker = trans_broker_select

                # 連接銀行選擇 - 根據姓名和機構顯示可選銀行
                if trans_broker and trans_broker != '其他（自訂）':
                    available_banks = get_person_stock_banks(trans_name, trans_broker)
                    if available_banks:
                        # 預設銀行已排在第一位（ORDER BY is_default DESC）
                        # 在標籤中標記預設銀行
                        bank_labels = []
                        bank_id_map = {}
                        for b in available_banks:
                            label = f"{'⭐ ' if b['is_default'] else ''}{b['銀行名稱']}"
                            bank_labels.append(label)
                            bank_id_map[label] = b['asset_id']

                        selected_bank_label = st.selectbox(
                            "連接銀行",
                            bank_labels,
                            index=0,  # 預設銀行在第一位
                            key='stock_trans_linked_bank',
                            help="⭐ 標記的是預設賬戶，會自動選中"
                        )
                        trans_linked_bank_id = bank_id_map[selected_bank_label]
                    else:
                        st.caption("💡 尚未設定連接銀行，請在「股票設定」中設定")
                        trans_linked_bank_id = None
                else:
                    trans_linked_bank_id = None

                trans_date = st.date_input("交易日期", value=datetime.now(), key='stock_trans_date')
                stock_options = [f"{row['stock_name']} ({row['code']})" for _, row in stock_meta.iterrows()]
                selected_trans_stock = st.selectbox("選擇股票", stock_options, key='stock_trans_stock_select')

            # 取得選中股票的當前持倉
            code = selected_trans_stock.split('(')[-1].replace(')', '')
            trans_date_str = trans_date.strftime('%Y-%m-%d')
            current_holding = calculate_holdings_at_date(trans_name, code, trans_date_str)
            current_shares = current_holding['shares']
            current_cost = current_holding['total_cost']
            avg_cost_per_share = current_holding['avg_cost']

            # 顯示當前持倉資訊
            st.info(f"📊 當前持倉：{current_shares:,.0f} 股，總成本：{current_cost:,.0f}，平均成本：{avg_cost_per_share:,.2f}")

            with col2:
                trans_type = st.selectbox("transaction_type", ['更新持倉', '買入', '賣出'], key='stock_trans_type')

                if trans_type == '更新持倉':
                    # 更新模式：直接輸入當前股數和總成本
                    update_shares = st.number_input("當前股數", min_value=0.0, step=1.0,
                                                     value=float(current_shares) if current_shares > 0 else 0.0,
                                                     key=f'update_shares_{code}')

                    # 計算模式選擇
                    cost_mode = st.radio("成本輸入方式", ["輸入總成本", "輸入平均成本"], key=f'cost_mode_{code}', horizontal=True)

                    if cost_mode == "輸入總成本":
                        update_cost = st.number_input("當前總成本", min_value=0.0, step=100.0,
                                                       value=float(current_cost) if current_cost > 0 else 0.0,
                                                       key=f'update_cost_{code}')
                        # 自動計算平均成本
                        calc_avg_cost = update_cost / update_shares if update_shares > 0 else 0
                        st.caption(f"📊 平均成本：{calc_avg_cost:,.2f}")
                    else:
                        update_avg_cost = st.number_input("當前平均成本", min_value=0.0, step=0.1,
                                                           value=float(avg_cost_per_share) if avg_cost_per_share > 0 else 0.0,
                                                           key=f'update_avg_cost_{code}', format="%.4f")
                        # 自動計算總成本
                        update_cost = update_avg_cost * update_shares
                        st.caption(f"📊 總成本：{update_cost:,.0f}")

                    # 市價輸入（可選）
                    stock_market_upd = stock_meta[stock_meta['code'] == code].iloc[0].get('stock_market', 'TW')
                    default_price = _get_default_closing_price(code, stock_market_upd)
                    update_market_price = st.number_input("當前市價（選填）", min_value=0.0, step=0.1,
                                                           value=float(default_price),
                                                           key=f'update_price_{code}', format="%.4f",
                                                           help="輸入當前市價可同步更新收盤價記錄")
                else:
                    trans_shares = st.number_input("shares", min_value=0.0, step=1.0, key=f'stock_trans_shares_{code}')
                    # 自動帶入收盤價作為預設價格
                    stock_market = stock_meta[stock_meta['code'] == code].iloc[0].get('stock_market', 'TW')
                    default_trans_price = _get_default_closing_price(code, stock_market)
                    trans_price = st.number_input("價格（單價）", min_value=0.0, step=0.1, key=f'stock_trans_price_{code}', format="%.4f",
                                                  value=float(default_trans_price))
                    # 計算價金預設值
                    calculated_amount = trans_shares * trans_price
                    trans_amount_input = st.number_input("價金（總金額）", min_value=0.0, step=100.0, key=f'stock_trans_amount_{code}',
                                                          help="留空或輸入0則自動計算：股數 × 價格")
                    # 若未輸入價金，使用計算值
                    trans_amount = trans_amount_input if trans_amount_input > 0 else calculated_amount
                    if trans_amount_input == 0 and calculated_amount > 0:
                        st.caption(f"💵 自動計算價金：{calculated_amount:,.2f}")

            with col3:
                if trans_type == '更新持倉':
                    trans_note = st.text_input("notes", key='stock_trans_note')
                    st.caption(f"📝 將儲存持倉記錄：{update_shares:,.0f} 股，成本 {update_cost:,.0f}")

                    # 顯示市值與損益預覽
                    if update_shares > 0 and update_market_price > 0:
                        market_value = update_shares * update_market_price
                        unrealized_pnl = market_value - update_cost
                        pnl_rate = (unrealized_pnl / update_cost * 100) if update_cost > 0 else 0
                        st.divider()
                        st.write("**📈 市值與未實現損益**")
                        pnl_col1, pnl_col2 = st.columns(2)
                        pnl_col1.metric("market_value", f"${market_value:,.0f}")
                        if unrealized_pnl >= 0:
                            pnl_col2.metric("未實現損益", f"${unrealized_pnl:,.0f}", delta=f"+{pnl_rate:.1f}%")
                        else:
                            pnl_col2.metric("未實現損益", f"${unrealized_pnl:,.0f}", delta=f"{pnl_rate:.1f}%")
                else:
                    trans_fee = st.number_input("fee", min_value=0.0, step=1.0, key='stock_trans_fee')
                    trans_tax = st.number_input("tax", min_value=0.0, step=1.0, key='stock_trans_tax')
                    trans_note = st.text_input("notes", key='stock_trans_note_normal')
                    is_regular_investment = st.checkbox("定期定額", key='stock_is_regular_investment')
                    # 只有買入才顯示股息再投入選項
                    is_dividend_reinvest = st.checkbox("股息再投入", key='stock_is_dividend_reinvest') if trans_type == '買入' else False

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

            if st.button(t('common.add_transaction'), key='add_trans_btn'):
                stock_info = stock_meta[stock_meta['code'] == code].iloc[0]
                currency = stock_info['currency']
                rate = get_rate_for_date(config, trans_date_str, currency)

                if trans_type == '更新持倉':
                    # 更新持倉：儲存當前股數和總成本
                    if update_shares < 0 or update_cost < 0:
                        st.error(t('messages.error.negative_value'))
                    else:
                        # 儲存持倉更新記錄
                        save_stock_transaction({
                            'date': trans_date_str,
                            'name': trans_name,
                            'institution': trans_broker,
                            'code': code,
                            'stock_name': stock_info['stock_name'],
                            'transaction_type': '更新',
                            'shares': update_shares,
                            'amount': 0,
                            'currency': currency,
                            'exchange_rate': rate,
                            'fee': 0,
                            'tax': 0,
                            'holding_cost': update_cost,
                            'notes': trans_note if trans_note else '持倉更新'
                        })

                        # 如果有輸入市價，同步更新收盤價記錄
                        if update_market_price > 0:
                            save_closing_price(code, trans_date_str, update_market_price, source='manual')
                            st.success(f"已儲存持倉：{stock_info['stock_name']} {update_shares:,.0f} 股，成本 {update_cost:,.0f}，市價 {update_market_price:,.2f}")
                        else:
                            st.success(f"已儲存持倉：{stock_info['stock_name']} {update_shares:,.0f} 股，成本 {update_cost:,.0f}")
                        cached_load_stock_transactions.clear()
                        cached_load_stock_metadata.clear()
                        st.rerun()
                elif trans_type in ['買入', '賣出'] and trans_shares > 0 and trans_amount > 0:
                    # 檢查機構是否已填寫
                    if not trans_broker or not trans_broker.strip():
                        st.error("❌ 請選擇或輸入機構（券商）")
                    # 賣出時檢查是否有足夠持股
                    elif trans_type == '賣出' and trans_shares > current_shares:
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
                            'date': trans_date_str,
                            'name': trans_name,
                            'institution': trans_broker,
                            'code': code,
                            'stock_name': stock_info['stock_name'],
                            'transaction_type': trans_type,
                            'shares': trans_shares,
                            'price': trans_price,
                            'amount': trans_amount,
                            'currency': currency,
                            'exchange_rate': rate,
                            'fee': trans_fee,
                            'tax': trans_tax,
                            'holding_cost': buy_cost,
                            'shares_before_sell': current_shares if trans_type == '賣出' else 0,
                            'is_regular_investment': is_regular_investment,
                            'is_dividend_reinvest': is_dividend_reinvest if trans_type == '買入' else False,
                            'notes': trans_note if trans_note else ''
                        }, specified_bank_id=trans_linked_bank_id)
                        st.success(f"已新增 {trans_type} 記錄: {stock_info['stock_name']} {trans_shares:.0f} 股，價格 {trans_price:,.4f}，價金 {trans_amount:,.2f}")
                        cached_load_stock_transactions.clear()
                        cached_load_stock_metadata.clear()
                        st.rerun()
                else:
                    st.error(t('messages.error.enter_valid_shares'))

    # 交易記錄列表
    st.divider()
    st.write("**交易記錄列表**")

    # 篩選條件 - 級聯過濾
    filter_col1, filter_col2, filter_col3 = st.columns(3)

    # 第一層：姓名
    with filter_col1:
        trans_filter_name = st.selectbox(t('overview.filters.filter_name'), get_system_user_names_with_all(all_option=t('common.all')), key='stock_trans_filter_name')

    # 根據姓名篩選可用的股票
    stock_filter_meta = stock_meta.copy() if not stock_meta.empty else pd.DataFrame()
    if trans_filter_name != t('common.all') and not stock_filter_meta.empty and 'name' in stock_filter_meta.columns:
        stock_filter_meta = stock_filter_meta[stock_filter_meta['name'] == trans_filter_name]

    # 第二層：股票
    with filter_col3:
        if not stock_filter_meta.empty:
            # 顯示stock_name和代號
            stock_options = ['全部'] + [f"{row['stock_name']} ({row['code']})" for _, row in stock_filter_meta.iterrows()]
            trans_filter_stock = st.selectbox("篩選股票", stock_options, key='stock_trans_filter_code')
            if trans_filter_stock != '全部':
                trans_filter_code = trans_filter_stock.split('(')[-1].replace(')', '')
            else:
                trans_filter_code = '全部'
        else:
            trans_filter_code = '全部'
            st.selectbox("篩選股票", ['全部'], key='stock_trans_filter_code_disabled', disabled=True)

    # 第三層：交易類型
    with filter_col2:
        trans_filter_type = st.selectbox("篩選類型", ['全部', '買入', '賣出', '更新'], key='stock_trans_filter_type')

    # 載入交易記錄
    trans_df = load_stock_transactions(
        name=trans_filter_name if trans_filter_name != '全部' else None,
        code=trans_filter_code if trans_filter_code != '全部' else None
    )

    if trans_filter_type != '全部' and not trans_df.empty:
        trans_df = trans_df[trans_df['transaction_type'] == trans_filter_type]

    if trans_df.empty:
        st.info(t('messages.info.no_transactions'))
    else:
        # 格式化顯示
        display_trans = trans_df.copy()
        if 'date' in display_trans.columns:
            display_trans['date'] = display_trans['date'].dt.strftime('%Y-%m-%d')

        # 單價：優先使用 DB 的 price 欄位，否則從 amount/shares 計算
        calc_price = display_trans['amount'] / display_trans['shares'].replace(0, float('nan'))
        if 'price' in display_trans.columns:
            display_trans['unit_price'] = display_trans['price'].where(display_trans['price'] > 0, calc_price)
        else:
            display_trans['unit_price'] = calc_price

        # 計算盈虧：盈虧 = 價金 - (賣出股數 × 平均成本) - 手續費 - 交易稅
        # 平均成本 = 持有成本(總成本) / 賣出前股數
        problem_records = []
        def calc_profit(row):
            if row['transaction_type'] != '賣出':
                return None
            if pd.isna(row['holding_cost']) or row['holding_cost'] <= 0:
                return None

            # 檢查是否有賣出前股數（新格式）
            shares_before = row.get('shares_before_sell', 0) or 0

            if pd.notna(shares_before) and shares_before > 0:
                # 新格式：使用 持有成本/賣出前股數 計算平均成本
                avg_cost = row['holding_cost'] / shares_before
                sell_cost = row['shares'] * avg_cost
                return row['amount'] - sell_cost - row['fee'] - row['tax']
            else:
                # 舊格式：沒有賣出前股數，無法計算
                problem_records.append({
                    'id': row['id'],
                    'date': row['date'],
                    '股票': row['stock_name'],
                    'code': row['code'],
                    '賣出股數': row['shares'],
                    'amount': row['amount'],
                    'holding_cost': row['holding_cost'],
                    '問題': '缺少「賣出前股數」，無法計算盈虧'
                })
                return None

        display_trans['profit_loss'] = display_trans.apply(calc_profit, axis=1)

        # 計算盈虧率並加入備註
        def add_profit_to_notes(row):
            if row['transaction_type'] != '賣出':
                return row.get('notes', '') or ''

            original_notes = row.get('notes', '') or ''
            profit = row.get('profit_loss')

            if pd.isna(profit):
                return original_notes

            # 計算成本和盈虧率
            shares_before = row.get('shares_before_sell', 0) or 0
            if pd.notna(shares_before) and shares_before > 0 and pd.notna(row['holding_cost']) and row['holding_cost'] > 0:
                avg_cost = row['holding_cost'] / shares_before
                sell_cost = row['shares'] * avg_cost
                profit_rate = (profit / sell_cost * 100) if sell_cost > 0 else 0

                # 格式化盈虧資訊
                profit_sign = '+' if profit >= 0 else ''
                profit_info = f"【盈虧: {profit_sign}{profit:,.0f} ({profit_sign}{profit_rate:.1f}%)】"

                if original_notes:
                    return f"{profit_info} {original_notes}"
                return profit_info

            return original_notes

        display_trans['notes'] = display_trans.apply(add_profit_to_notes, axis=1)

        # 顯示有問題的記錄警告
        if problem_records:
            with st.expander(f"⚠️ 發現 {len(problem_records)} 筆舊記錄缺少「賣出前股數」（需修正）", expanded=True):
                st.warning(t('messages.warning.missing_shares_before_sell'))
                problem_df = pd.DataFrame(problem_records)
                # 使用 i18n 翻譯欄位名稱（除了 '問題' 欄位）
                problem_col_mapping = {col: get_column_name(col) for col in problem_df.columns if col != '問題'}
                problem_df = problem_df.rename(columns=problem_col_mapping)
                st.dataframe(problem_df, hide_index=True, width='stretch')

        # 將定期定額欄位轉換為顯示格式
        if 'is_regular_investment' in display_trans.columns:
            display_trans['is_regular_investment'] = display_trans['is_regular_investment'].apply(lambda x: '✓' if x == 1 else '')

        display_cols = ['id', 'date', 'name', 'institution', 'code', 'stock_name', 'transaction_type', 'is_regular_investment', 'shares', 'unit_price', 'amount', 'fee', 'tax', 'holding_cost', 'profit_loss', 'notes']
        available_cols = [c for c in display_cols if c in display_trans.columns]

        # 使用 i18n 重命名欄位
        display_rename = {col: get_column_name(col) for col in available_cols}
        display_trans = display_trans.rename(columns=display_rename)
        available_cols = [display_rename.get(c, c) for c in available_cols]

        # 使用翻譯後的欄位名稱設定格式
        format_dict = {}
        int_format_cols = ['shares', 'amount', 'fee', 'tax', 'holding_cost', 'profit_loss']
        float_format_cols = ['unit_price']
        for col in int_format_cols:
            translated_col = get_column_name(col)
            if translated_col in display_trans.columns:
                format_dict[translated_col] = '{:,.0f}'
        for col in float_format_cols:
            translated_col = get_column_name(col)
            if translated_col in display_trans.columns:
                format_dict[translated_col] = '{:,.2f}'

        # 讀取盈虧顏色設定
        color_convention = config.get('chart_settings', {}).get('pnl_color_convention', 'taiwan')
        if color_convention in ['taiwan', 'china']:
            profit_color = 'red'
            loss_color = 'green'
        else:  # us
            profit_color = 'green'
            loss_color = 'red'

        profit_loss_col_trans = get_column_name('profit_loss')

        # 盈虧顏色樣式
        def style_profit(val):
            if pd.isna(val):
                return ''
            if val > 0:
                return f'color: {profit_color}; font-weight: bold'
            elif val < 0:
                return f'color: {loss_color}'
            return ''

        styled_trans = display_trans[available_cols].style.format(format_dict, na_rep='-').map(
            style_profit, subset=[profit_loss_col_trans] if profit_loss_col_trans in available_cols else []
        )
        st.dataframe(styled_trans, hide_index=True, width='stretch')

        # 編輯/刪除功能
        st.divider()
        st.write("**編輯/刪除記錄**")

        # 篩選器
        edit_filter_col1, edit_filter_col2, edit_filter_col3 = st.columns(3)
        with edit_filter_col1:
            edit_filter_names = [t('common.all')] + trans_df['name'].unique().tolist()
            edit_filter_name = st.selectbox(t('overview.filters.filter_name'), edit_filter_names, key='stock_edit_filter_name')
        with edit_filter_col2:
            edit_filter_stocks = ['全部'] + trans_df['stock_name'].dropna().unique().tolist()
            edit_filter_stock = st.selectbox("篩選股票", edit_filter_stocks, key='stock_edit_filter_stock')
        with edit_filter_col3:
            edit_filter_types = ['全部', '買入', '賣出', '更新']
            edit_filter_type = st.selectbox("篩選類型", edit_filter_types, key='stock_edit_filter_type')

        # 應用篩選
        filtered_trans_df = trans_df.copy()
        if edit_filter_name != t('common.all'):
            filtered_trans_df = filtered_trans_df[filtered_trans_df['name'] == edit_filter_name]
        if edit_filter_stock != '全部':
            filtered_trans_df = filtered_trans_df[filtered_trans_df['stock_name'] == edit_filter_stock]
        if edit_filter_type != '全部':
            filtered_trans_df = filtered_trans_df[filtered_trans_df['transaction_type'] == edit_filter_type]

        if filtered_trans_df.empty:
            st.info(t('messages.info.no_matching_records'))
        else:
            st.caption(f"共 {len(filtered_trans_df)} 筆記錄")

            edit_col1, edit_col2 = st.columns([3, 1])
            with edit_col1:
                selected_trans_id = st.selectbox(
                    "選擇記錄",
                    filtered_trans_df['id'].tolist(),
                    key='stock_edit_trans_id',
                    format_func=lambda x: f"ID:{x} - {trans_df[trans_df['id']==x]['date'].iloc[0].strftime('%Y-%m-%d')} {trans_df[trans_df['id']==x]['name'].iloc[0]} {trans_df[trans_df['id']==x]['transaction_type'].iloc[0]} {trans_df[trans_df['id']==x]['stock_name'].iloc[0]} {trans_df[trans_df['id']==x]['shares'].iloc[0]:.0f}股"
                )

            # 取得選中的記錄
            selected_trans = trans_df[trans_df['id'] == selected_trans_id].iloc[0]

            # 判斷是否為需要修正的記錄
            is_sell = selected_trans['transaction_type'] == '賣出'
            has_cost = pd.notna(selected_trans['holding_cost']) and selected_trans['holding_cost'] > 0
            shares_before_val = selected_trans.get('shares_before_sell', 0) or 0
            needs_fix = is_sell and has_cost and (pd.isna(shares_before_val) or shares_before_val <= 0)

            if needs_fix:
                st.warning("⚠️ 此記錄缺少「賣出前股數」，請補填後儲存")

            with st.expander("📝 編輯記錄", expanded=needs_fix):
                with st.form(key='stock_edit_trans_form'):
                    edit_cols = st.columns(2)

                    with edit_cols[0]:
                        edit_date = st.date_input("date", value=pd.to_datetime(selected_trans['date']).date(), key='edit_date')
                        user_names = cached_get_system_user_names()
                        current_name = selected_trans['name']
                        name_index = user_names.index(current_name) if current_name in user_names else 0
                        edit_name = st.selectbox("name", user_names, index=name_index, key='edit_name')

                        # 機構下拉選單
                        current_broker = selected_trans.get('institution', '') or ''
                        broker_options = [''] + config.get('options', {}).get('institution', [])
                        # 如果當前機構不在選項中，加入選項
                        if current_broker and current_broker not in broker_options:
                            broker_options.append(current_broker)
                        broker_options.append('其他（自訂）')
                        broker_index = broker_options.index(current_broker) if current_broker in broker_options else 0
                        edit_broker_select = st.selectbox(t('columns.institution'), broker_options, index=broker_index, key='edit_broker_select')
                        if edit_broker_select == '其他（自訂）':
                            edit_broker = st.text_input(t('stock.form.custom_broker'), value='', key='edit_broker_custom', placeholder=t('stock.form.enter_institution_name'))
                        else:
                            edit_broker = edit_broker_select

                        edit_code = st.text_input("code", value=selected_trans['code'], key='edit_code')
                        edit_stock_name = st.text_input("stock_name", value=selected_trans.get('stock_name', '') or '', key='edit_stock_name')

                    with edit_cols[1]:
                        edit_type = st.selectbox("transaction_type", ['買入', '賣出'],
                                                index=['買入', '賣出'].index(selected_trans['transaction_type']) if selected_trans['transaction_type'] in ['買入', '賣出'] else 0,
                                                key='edit_type')
                        edit_shares = st.number_input("shares", value=float(selected_trans['shares']), min_value=0.0, step=100.0, key='edit_shares')
                        edit_price = st.number_input("價格（單價）", value=float(selected_trans.get('價格', 0) or 0), min_value=0.0, step=0.1, key='edit_price', format="%.4f")
                        # 計算價金預設值
                        calculated_edit_amount = edit_shares * edit_price
                        edit_amount_input = st.number_input("價金（總金額）", value=float(selected_trans['amount']), min_value=0.0, step=1000.0, key='edit_amount',
                                                            help="留空或輸入0則自動計算：股數 × 價格")
                        edit_amount = edit_amount_input if edit_amount_input > 0 else calculated_edit_amount
                        if edit_amount_input == 0 and calculated_edit_amount > 0:
                            st.caption(f"💵 自動計算價金：{calculated_edit_amount:,.2f}")
                        edit_fee = st.number_input("fee", value=float(selected_trans.get('fee', 0) or 0), min_value=0.0, step=1.0, key='edit_fee')
                        edit_tax = st.number_input("tax", value=float(selected_trans.get('tax', 0) or 0), min_value=0.0, step=1.0, key='edit_tax')

                    # 賣出專用欄位
                    if edit_type == '賣出':
                        st.write("**賣出盈虧計算欄位**")
                        cost_cols = st.columns(2)
                        with cost_cols[0]:
                            edit_holding_cost = st.number_input(
                                "持有成本（賣出前總成本）",
                                value=float(selected_trans.get('holding_cost', 0) or 0),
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
                        edit_rate = selected_trans.get('exchange_rate', 1) or 1
                        edit_holding_cost = edit_amount * edit_rate + edit_fee
                        edit_shares_before = 0
                        st.caption(f"💰 持有成本：{edit_holding_cost:,.2f}（價金 {edit_amount:,.2f} × 匯率 {edit_rate} + 手續費 {edit_fee:,.2f}）")

                    edit_note = st.text_input("notes", value=selected_trans.get('notes', '') or '', key='edit_note')
                    edit_regular_investment = st.checkbox("定期定額", value=bool(selected_trans.get('定期定額', 0)), key='edit_regular_investment')
                    # 只有買入才顯示股息再投入選項
                    if edit_type == '買入':
                        edit_dividend_reinvest = st.checkbox("股息再投入", value=bool(selected_trans.get('股息再投入', 0)), key='edit_dividend_reinvest')
                    else:
                        edit_dividend_reinvest = False

                    btn_cols = st.columns(2)
                    with btn_cols[0]:
                        save_btn = st.form_submit_button("💾 儲存修改", width='stretch', type="primary")
                    with btn_cols[1]:
                        delete_btn = st.form_submit_button("🗑️ 刪除記錄", width='stretch')

                    if save_btn:
                        update_stock_transaction(selected_trans_id, {
                            'date': edit_date.strftime('%Y-%m-%d'),
                            'name': edit_name,
                            'institution': edit_broker,
                            'code': edit_code,
                            'stock_name': edit_stock_name,
                            'transaction_type': edit_type,
                            'shares': edit_shares,
                            'price': edit_price,
                            'amount': edit_amount,
                            'currency': selected_trans.get('currency', '臺幣'),
                            'exchange_rate': selected_trans.get('exchange_rate', 1),
                            'fee': edit_fee,
                            'tax': edit_tax,
                            'holding_cost': edit_holding_cost,
                            'shares_before_sell': edit_shares_before,
                            'is_regular_investment': edit_regular_investment,
                            'is_dividend_reinvest': edit_dividend_reinvest,
                            'notes': edit_note
                        })
                        st.success(t('messages.success.record_updated'))
                        cached_load_stock_transactions.clear()
                        cached_load_stock_metadata.clear()
                        st.rerun()

                    if delete_btn:
                        delete_stock_transaction(selected_trans_id)
                        st.success(t('messages.success.record_deleted'))
                        cached_load_stock_transactions.clear()
                        cached_load_stock_metadata.clear()
                        st.rerun()


def show_realized_profit_loss_tab(config):
    """已實現盈虧 Tab - 顯示賣出交易的盈虧分析圖表"""
    st.subheader(f"💵 {t('stock.tabs.realized')}")
    st.write("分析賣出股票的已實現損益")

    # 載入所有交易記錄
    all_trans = load_stock_transactions()

    if all_trans.empty:
        st.info(t('messages.info.no_transactions'))
        return

    # 篩選賣出交易
    sell_trans = all_trans[all_trans['transaction_type'] == '賣出'].copy()

    if sell_trans.empty:
        st.info(t('messages.info.no_sell_transactions'))
        return

    # 計算盈虧：盈虧 = 價金 - (賣出股數 × 平均成本) - 手續費 - 交易稅
    pnl_problem_count = 0
    def calc_sell_profit(row):
        nonlocal pnl_problem_count
        if pd.isna(row['holding_cost']) or row['holding_cost'] <= 0:
            return 0

        shares_before = row.get('shares_before_sell', 0) or 0
        if pd.notna(shares_before) and shares_before > 0:
            avg_cost = row['holding_cost'] / shares_before
            sell_cost = row['shares'] * avg_cost
            return row['amount'] - sell_cost - row['fee'] - row['tax']
        else:
            pnl_problem_count += 1
            return 0

    def calc_return_rate(row):
        if pd.isna(row['holding_cost']) or row['holding_cost'] <= 0:
            return 0
        shares_before = row.get('shares_before_sell', 0) or 0
        if pd.notna(shares_before) and shares_before > 0:
            avg_cost = row['holding_cost'] / shares_before
            sell_cost = row['shares'] * avg_cost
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
        pnl_filter_name = st.selectbox("name", get_system_user_names_with_all(), key='pnl_filter_name')
    with filter_col2:
        years = sorted(sell_trans['date'].dt.year.unique(), reverse=True)
        year_options = ['全部'] + [str(y) for y in years]
        pnl_filter_year = st.selectbox("年度", year_options, key='pnl_filter_year')
    with filter_col3:
        stock_options = ['全部'] + sorted(sell_trans['stock_name'].unique().tolist())
        pnl_filter_stock = st.selectbox("股票", stock_options, key='pnl_filter_stock')

    # 套用篩選
    filtered_trans = sell_trans.copy()
    if pnl_filter_name != '全部':
        filtered_trans = filtered_trans[filtered_trans['name'] == pnl_filter_name]
    if pnl_filter_year != '全部':
        filtered_trans = filtered_trans[filtered_trans['date'].dt.year == int(pnl_filter_year)]
    if pnl_filter_stock != '全部':
        filtered_trans = filtered_trans[filtered_trans['stock_name'] == pnl_filter_stock]

    if filtered_trans.empty:
        st.warning(t('messages.warning.no_sell_for_filter'))
        return

    # ===== 總覽指標 =====
    total_profit = filtered_trans['盈虧'].sum()
    total_sell_amount = filtered_trans['amount'].sum()
    total_cost = filtered_trans['holding_cost'].sum()
    avg_return_rate = (total_profit / total_cost * 100) if total_cost > 0 else 0
    win_count = len(filtered_trans[filtered_trans['盈虧'] > 0])
    loss_count = len(filtered_trans[filtered_trans['盈虧'] < 0])
    win_rate = (win_count / len(filtered_trans) * 100) if len(filtered_trans) > 0 else 0

    st.write("**📊 總覽指標**")
    metric_col1, metric_col2, metric_col3, metric_col4 = st.columns(4)
    with metric_col1:
        delta_color = "normal" if total_profit >= 0 else "inverse"
        st.metric(t('overview.metrics.realized_pnl'), f"${total_profit:+,.0f}",
                 delta=f"{'獲利' if total_profit >= 0 else '虧損'}",
                 delta_color=delta_color)
    with metric_col2:
        st.metric(t('overview.metrics.avg_return_rate'), f"{avg_return_rate:+.1f}%",
                 delta=f"{len(filtered_trans)} 筆交易",
                 delta_color="off")
    with metric_col3:
        st.metric(t('overview.metrics.win_rate'), f"{win_rate:.1f}%",
                 delta=f"🔴{win_count} 勝 🟢{loss_count} 敗",
                 delta_color="off")
    with metric_col4:
        st.metric(t('overview.metrics.total_sell_amount'), f"${total_sell_amount:,.0f}",
                 delta=f"成本 ${total_cost:,.0f}",
                 delta_color="off")

    st.divider()

    # ===== 圖表區 =====
    chart_col1, chart_col2 = st.columns(2)

    with chart_col1:
        # 各股票盈虧長條圖
        st.write("**📊 各股票盈虧**")
        stock_pnl = filtered_trans.groupby('stock_name').agg({
            '盈虧': 'sum',
            'amount': 'sum',
            'holding_cost': 'sum'
        }).reset_index()
        stock_pnl = stock_pnl.sort_values('盈虧', ascending=True)

        colors = ['#FF4136' if x >= 0 else '#2ECC40' for x in stock_pnl['盈虧']]
        fig_stock = go.Figure(go.Bar(
            y=stock_pnl['stock_name'],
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
        st.plotly_chart(fig_stock, width='stretch')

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
            st.plotly_chart(fig_pie, width='stretch')
        else:
            st.info(t('messages.info.no_pnl_data'))

    # ===== 月度盈虧趨勢 =====
    st.write("**📈 月度盈虧趨勢**")
    filtered_trans['年月'] = filtered_trans['date'].dt.to_period('M').astype(str)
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
    st.plotly_chart(fig_trend, width='stretch')

    # ===== 詳細交易列表 =====
    st.divider()
    st.write("**📋 賣出交易明細**")

    display_df = filtered_trans[['date', 'name', 'stock_name', 'code', 'shares', 'amount', 'holding_cost', 'fee', 'tax', '盈虧', '報酬率']].copy()
    display_df['date'] = display_df['date'].dt.strftime('%Y-%m-%d')
    display_df = display_df.sort_values('date', ascending=False)

    # 重命名欄位為 i18n 翻譯（'盈虧' 和 '報酬率' 對應 profit_loss 和 return_rate）
    pnl_col_name = get_column_name('profit_loss')
    rate_col_name = get_column_name('return_rate')
    display_col_mapping = {
        'date': get_column_name('date'),
        'name': get_column_name('name'),
        'stock_name': get_column_name('stock_name'),
        'code': get_column_name('code'),
        'shares': get_column_name('shares'),
        'amount': get_column_name('amount'),
        'holding_cost': get_column_name('holding_cost'),
        'fee': get_column_name('fee'),
        'tax': get_column_name('tax'),
        '盈虧': pnl_col_name,
        '報酬率': rate_col_name
    }
    display_df = display_df.rename(columns=display_col_mapping)

    format_dict = {
        get_column_name('shares'): '{:,.0f}',
        get_column_name('amount'): '${:,.0f}',
        get_column_name('holding_cost'): '${:,.0f}',
        get_column_name('fee'): '{:,.0f}',
        get_column_name('tax'): '{:,.0f}',
        pnl_col_name: '{:+,.0f}',
        rate_col_name: '{:+.1f}%'
    }

    # 讀取盈虧顏色設定
    color_convention = config.get('chart_settings', {}).get('pnl_color_convention', 'taiwan')
    if color_convention in ['taiwan', 'china']:
        profit_color = 'red'
        loss_color = 'green'
        color_hint = "紅色=獲利，綠色=虧損"
    else:  # us
        profit_color = 'green'
        loss_color = 'red'
        color_hint = "綠色=獲利，紅色=虧損"

    def style_pnl(val):
        if isinstance(val, (int, float)):
            if val > 0:
                return f'color: {profit_color}; font-weight: bold'
            elif val < 0:
                return f'color: {loss_color}'
        return ''

    styled_df = display_df.style.format(format_dict, na_rep='-').map(
        style_pnl, subset=[pnl_col_name, rate_col_name]
    )
    st.dataframe(styled_df, hide_index=True, width='stretch')

    st.caption(f"💡 {color_hint}")


def show_closing_price_management(config):
    """收盤價維護 Tab"""
    st.subheader(f"💰 {t('stock.tabs.prices')}")
    st.write("管理每日股票收盤價，支持手動輸入和 Yahoo Finance 自動獲取")

    stock_meta = cached_load_stock_metadata(include_closed=False)

    if stock_meta.empty:
        st.warning(t('messages.warning.please_add_stock_first'))
        return

    # 自動從 Yahoo Finance 獲取
    with st.expander("📡 從 Yahoo Finance 獲取收盤價", expanded=True):
        col1, col2 = st.columns(2)
        with col1:
            yahoo_date = st.date_input("價格日期", value=datetime.now(), key='yahoo_fetch_date')
        with col2:
            fetch_codes = st.multiselect("選擇股票", stock_meta['code'].tolist(),
                                          default=stock_meta[stock_meta['auto_update'].fillna(1) != 0]['code'].tolist() if 'auto_update' in stock_meta.columns else stock_meta['code'].tolist(),
                                          key='yahoo_fetch_codes')

        if st.button("🔍 獲取價格", key='fetch_yahoo_btn'):
            if fetch_codes:
                target_date = datetime.combine(yahoo_date, datetime.min.time())
                with st.spinner("正在從 Yahoo Finance 獲取價格..."):
                    results = []
                    for code in fetch_codes:
                        stock_info = stock_meta[stock_meta['code'] == code].iloc[0]
                        market = stock_info.get('stock_market', 'TW')
                        price = fetch_yahoo_stock_price(code, market, target_date)
                        results.append({
                            'code': code,
                            'stock_name': stock_info['stock_name'],
                            'stock_market': market,
                            'close_price': price,
                            'status': '✅ 成功' if price else '❌ 失敗'
                        })

                    st.session_state['yahoo_fetch_results'] = results
                    st.session_state['yahoo_fetch_result_date'] = yahoo_date.strftime('%Y-%m-%d')

        if 'yahoo_fetch_results' in st.session_state and st.session_state['yahoo_fetch_results']:
            results_df = pd.DataFrame(st.session_state['yahoo_fetch_results'])
            st.dataframe(results_df, hide_index=True, width='stretch')

            successful = [r for r in st.session_state['yahoo_fetch_results'] if r['close_price']]
            if successful and st.button(f"💾 儲存 {len(successful)} 筆收盤價", key='save_yahoo_prices', type='primary'):
                fetch_date = st.session_state['yahoo_fetch_result_date']
                for r in successful:
                    save_closing_price(r['code'], fetch_date, r['close_price'], 'yahoo')
                st.success(f"已儲存 {len(successful)} 筆收盤價")
                del st.session_state['yahoo_fetch_results']
                del st.session_state['yahoo_fetch_result_date']
                cached_load_daily_prices.clear()
                cached_get_closing_price.clear()
                st.rerun()

    st.divider()

    # 收盤價補全功能
    with st.expander("🔄 收盤價補全", expanded=False):
        st.write("檢查每支股票從建立日期到今天的收盤價缺漏，自動從 Yahoo Finance 補全")

        if stock_meta.empty:
            st.info(t('messages.info.no_stock_data'))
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
                code = meta_row['code']
                stock_name = meta_row['stock_name']
                market = meta_row.get('stock_market', 'TW')

                # 獲取自動更新狀態
                if 'auto_update' in stock_meta.columns:
                    auto_update_val = meta_row['auto_update']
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
                    init_rows = initial_holdings[initial_holdings['code'] == code]
                    if not init_rows.empty:
                        start_date = init_rows['base_date'].min()

                # 2. 從交易記錄查找
                if not all_transactions.empty:
                    trans_rows = all_transactions[all_transactions['code'] == code]
                    if not trans_rows.empty:
                        trans_min = trans_rows['date'].min()
                        if isinstance(trans_min, pd.Timestamp):
                            trans_min = trans_min.strftime('%Y-%m-%d')
                        if start_date is None or trans_min < start_date:
                            start_date = trans_min

                # 3. 從現有收盤價查找
                if not all_prices.empty:
                    price_rows = all_prices[all_prices['code'] == code]
                    if not price_rows.empty:
                        price_min = price_rows['date'].min()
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
                stock_prices = all_prices[all_prices['code'] == code] if not all_prices.empty else pd.DataFrame()
                if not stock_prices.empty:
                    # 過濾只在 start_date 到今天範圍內的價格
                    stock_prices = stock_prices[
                        (stock_prices['date'] >= start_date) &
                        (stock_prices['date'] <= end_dt.strftime('%Y-%m-%d'))
                    ]
                existing_dates = set(stock_prices['date'].tolist()) if not stock_prices.empty else set()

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
                    'code': code,
                    'stock_name': stock_name,
                    'stock_market': market,
                    'auto_update': '✅' if is_auto_update else '❌',
                    '建立日期': created_date,
                    'start_date': start_date,
                    '預估交易日': total_days,
                    '已有記錄': existing_count,
                    '缺漏估計': missing_count,
                    '_auto_update': is_auto_update  # 內部使用
                })

            missing_df = pd.DataFrame(missing_info)

            if missing_df.empty:
                st.info(t('messages.info.no_stock_dates'))
            else:
                # 顯示缺漏摘要（不顯示內部欄位）
                st.write("**收盤價缺漏摘要**")
                display_cols = ['code', 'stock_name', 'stock_market', 'auto_update', '建立日期', 'start_date', '預估交易日', '已有記錄', '缺漏估計']
                st.dataframe(missing_df[display_cols], hide_index=True, width='stretch')

                # 一鍵補全所有股票（只處理自動更新的股票）
                stocks_with_missing = missing_df[missing_df['缺漏估計'] > 0].copy()
                # 過濾自動更新的股票（排除 False, 0, '0'）
                auto_update_stocks = stocks_with_missing[~stocks_with_missing['_auto_update'].isin([False, 0, '0'])]

                # 顯示統計
                st.caption(f"總股票: {len(missing_df)} | 有缺漏: {len(stocks_with_missing)} | 自動更新且有缺漏: {len(auto_update_stocks)}")

                # 顯示上次補全結果（從 session state）
                if 'fill_price_result' in st.session_state:
                    result = st.session_state.fill_price_result
                    st.success(f"✅ 補全完成！共補全 {result['total_filled']} 筆收盤價")
                    if result['fill_results']:
                        st.caption("補全詳情：")
                        st.dataframe(pd.DataFrame(result['fill_results']), hide_index=True, width='stretch')
                    del st.session_state.fill_price_result

                if not auto_update_stocks.empty:
                    total_missing = int(auto_update_stocks['缺漏估計'].sum())
                    st.write(f"**可補全股票: {len(auto_update_stocks)} 支，預估缺漏: {total_missing:,} 筆**")

                    if st.button(f"🔄 一鍵補全所有收盤價", key='fill_all_missing', type='primary'):
                        selected_fill_codes = auto_update_stocks['code'].tolist()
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
                        code_info = missing_df[missing_df['code'] == code].iloc[0]
                        start_date = code_info['start_date']
                        market = code_info['stock_market']

                        # 獲取已有的收盤價日期
                        stock_prices = all_prices[all_prices['code'] == code] if not all_prices.empty else pd.DataFrame()
                        existing_dates = set(stock_prices['date'].tolist()) if not stock_prices.empty else set()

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

                        # 批次獲取歷史價格（使用日期範圍）
                        if dates_to_fetch:
                            try:
                                filled_count = 0
                                hist = None
                                used_source = ''
                                # 顯示要補的日期（最多顯示前3個）
                                dates_str = ','.join([d.strftime('%m/%d') for d in dates_to_fetch[:3]])
                                if len(dates_to_fetch) > 3:
                                    dates_str += '...'
                                debug_info = f"需補{len(dates_to_fetch)}筆({dates_str})"

                                # 使用新的多資料來源模組
                                if STOCK_DATA_AVAILABLE:
                                    start_str = start_dt.strftime('%Y-%m-%d')
                                    end_str = end_dt.strftime('%Y-%m-%d')
                                    hist, detected_market, source = get_stock_history(code, start_str, end_str)
                                    used_source = source

                                    if hist is not None and not hist.empty:
                                        debug_info += f",API返回{len(hist)}筆"
                                        for fetch_date in dates_to_fetch:
                                            date_str = fetch_date.strftime('%Y-%m-%d')
                                            # 尋找對應日期的收盤價
                                            matching = hist[hist['date'].dt.strftime('%Y-%m-%d') == date_str]
                                            if not matching.empty:
                                                close_price = matching['收盤'].iloc[0]
                                                if close_price and close_price > 0:
                                                    save_closing_price(code, date_str, float(close_price), f'{source}_fill')
                                                    filled_count += 1
                                    else:
                                        debug_info += ",API無資料"

                                # 備用: 使用 yfinance (如果上面沒有取得資料)
                                if filled_count == 0 and yf is not None:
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

                                    try:
                                        ticker = yf.Ticker(yahoo_symbol)
                                        yf_hist = ticker.history(start=start_dt, end=end_dt + timedelta(days=1))
                                        used_source = 'yfinance'

                                        if not yf_hist.empty:
                                            debug_info += f",yf返回{len(yf_hist)}筆"
                                            for fetch_date in dates_to_fetch:
                                                date_str = fetch_date.strftime('%Y-%m-%d')
                                                matching = yf_hist[yf_hist.index.strftime('%Y-%m-%d') == date_str]
                                                if not matching.empty:
                                                    close_price = matching['Close'].iloc[0]
                                                    if close_price and close_price > 0:
                                                        save_closing_price(code, date_str, float(close_price), 'yahoo_fill')
                                                        filled_count += 1
                                        else:
                                            debug_info += ",yf無資料"
                                    except Exception as yf_err:
                                        debug_info += f",yf錯誤:{str(yf_err)[:20]}"

                                if filled_count > 0:
                                    total_filled += filled_count
                                    fill_results.append({
                                        'code': code,
                                        'stock_name': code_info['stock_name'],
                                        '補全筆數': filled_count,
                                        'status': f'✅ {used_source}'
                                    })
                                elif 'API返回' in debug_info or 'yf返回' in debug_info:
                                    # API有資料但找不到日期 = 非交易日，標記為跳過
                                    fill_results.append({
                                        'code': code,
                                        'stock_name': code_info['stock_name'],
                                        '補全筆數': 0,
                                        'status': f'⏭️ 非交易日({dates_str})'
                                    })
                                else:
                                    total_failed += 1
                                    fill_results.append({
                                        'code': code,
                                        'stock_name': code_info['stock_name'],
                                        '補全筆數': 0,
                                        'status': f'❌ {debug_info}'
                                    })

                            except Exception as e:
                                total_failed += 1
                                fill_results.append({
                                    'code': code,
                                    'stock_name': code_info['stock_name'],
                                    '補全筆數': 0,
                                    'status': f'❌ 錯誤: {str(e)[:30]}'
                                })

                    progress_bar.progress(1.0)
                    status_text.text("補全完成！")

                    # 儲存結果到 session state，重新整理後顯示
                    st.session_state.fill_price_result = {
                        'total_filled': total_filled,
                        'total_failed': total_failed,
                        'fill_results': fill_results
                    }

                    # 清除快取
                    cached_load_daily_prices.clear()
                    cached_get_closing_price.clear()

                    st.rerun()

    st.divider()

    # 手動輸入
    with st.expander("✏️ 手動輸入收盤價", expanded=False):
        col1, col2, col3, col4 = st.columns([2, 2, 2, 1])
        with col1:
            # 建立股票選項：stock_name (代號)
            manual_stock_options = [f"{row['stock_name']} ({row['code']})" for _, row in stock_meta.iterrows()]
            selected_manual_stock = st.selectbox("股票", manual_stock_options, key='manual_price_code')
            # 從選擇中取得代號
            manual_code = selected_manual_stock.split('(')[-1].replace(')', '') if selected_manual_stock else None
        with col2:
            manual_date = st.date_input("date", value=datetime.now(), key='manual_price_date')
        with col3:
            manual_price = st.number_input("close_price", min_value=0.0, step=0.01, key='manual_price_value')
        with col4:
            st.write("")
            if st.button("💾 儲存", key='save_manual_price'):
                if manual_price > 0 and manual_code:
                    save_closing_price(manual_code, manual_date.strftime('%Y-%m-%d'), manual_price, 'manual')
                    st.success(t('messages.success.closing_price_saved'))
                    cached_load_daily_prices.clear()
                    cached_get_closing_price.clear()
                    st.rerun()

    # 收盤價歷史
    st.divider()
    st.write("**收盤價歷史記錄**")

    col1, col2 = st.columns(2)
    with col1:
        # 建立股票選項：stock_name (代號)
        history_stock_options = ['全部'] + [f"{row['stock_name']} ({row['code']})" for _, row in stock_meta.iterrows()]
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
        st.info(t('messages.info.no_closing_price_records'))
    else:
        # 建立代號到stock_name的對照表
        code_to_name = dict(zip(stock_meta['code'], stock_meta['stock_name']))

        display_prices = prices_df[['code', 'date', 'close_price', 'source']].copy()
        display_prices.insert(1, 'stock_name', display_prices['code'].map(code_to_name))
        display_prices['close_price'] = display_prices['close_price'].apply(lambda x: f"{x:,.2f}")
        st.dataframe(display_prices, hide_index=True, width='stretch')


def show_decision_analysis_tab(config):
    """決策分析 Tab - 以股票分組顯示全部分析"""
    st.subheader(f"🔍 {t('stock.tabs.analysis')}")
    st.write("復盤過去的買賣決策，分析交易對投資組合的影響")

    trans_df = load_stock_transactions()

    if trans_df.empty:
        st.info(t('messages.info.no_transactions_please_add'))
        return

    # 篩選條件 - 級聯過濾
    col1, col2 = st.columns(2)

    # 第一層：姓名
    with col1:
        analysis_name = st.selectbox(t('overview.filters.filter_name'), [t('common.all')] + trans_df['name'].unique().tolist(), key='analysis_name')

    # 根據姓名篩選可用的股票
    analysis_for_stock = trans_df.copy()
    if analysis_name != t('common.all'):
        analysis_for_stock = analysis_for_stock[analysis_for_stock['name'] == analysis_name]

    # 第二層：股票（顯示stock_name）
    with col2:
        if not analysis_for_stock.empty:
            stock_options = ['全部'] + [f"{row['stock_name']} ({row['code']})" for _, row in analysis_for_stock.drop_duplicates(subset=['code']).iterrows()]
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
        filtered_trans = filtered_trans[filtered_trans['name'] == analysis_name]
    if analysis_code != '全部':
        filtered_trans = filtered_trans[filtered_trans['code'] == analysis_code]

    # 排除「更新」類型，只分析買入和賣出
    filtered_trans = filtered_trans[filtered_trans['transaction_type'].isin(['買入', '賣出'])]

    if filtered_trans.empty:
        st.info(t('messages.info.no_buy_sell_for_filter'))
        return

    # 分析所有交易並快取結果
    if 'all_analysis_results' not in st.session_state:
        st.session_state.all_analysis_results = {}

    # 按股票分組
    grouped = filtered_trans.groupby(['code', 'stock_name'])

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
            # 計算統計（排除無法評價的交易）
            for r in stock_results:
                if r['決策評價'] == '正確':
                    total_correct += 1
                elif r['決策評價'] != '無法評價':
                    total_review += 1
                # 只計算有效的損益值
                if r['交易損益'] is not None:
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
        # 計算該股票的統計（排除 None 值）
        stock_correct = sum(1 for r in results if r['決策評價'] == '正確')
        stock_total = len(results)
        stock_profit = sum(r['交易損益'] for r in results if r['交易損益'] is not None and r['交易損益'] >= 0)
        stock_loss = sum(abs(r['交易損益']) for r in results if r['交易損益'] is not None and r['交易損益'] < 0)
        net_profit = stock_profit - stock_loss
        current_price = results[0]['當前股價'] if results else 0

        # 股票標題 - 使用 expander (紅賺綠賠)
        # 檢查是否有有效價格
        has_valid_price = current_price > 0
        if has_valid_price:
            profit_indicator = "🔴" if net_profit >= 0 else "🟢"
            header_text = f"{profit_indicator} **{name}** ({code}) - 現價 {current_price:,.2f} | {stock_correct}/{stock_total} 正確 | 淨損益 NT$ {net_profit:,.0f}"
        else:
            profit_indicator = "⚠️"
            header_text = f"{profit_indicator} **{name}** ({code}) - ⚠️ 無法取得股價 | {stock_total} 筆交易"

        with st.expander(header_text, expanded=True):
            if not has_valid_price:
                st.warning("⚠️ 無法取得此股票的當前價格，請至「收盤價管理」手動輸入或檢查股票代號設定")

            # 該股票的交易列表
            for result in sorted(results, key=lambda x: x['交易日期'], reverse=True):
                交易損益 = result['交易損益']
                trans_type = result['transaction_type']
                evaluation = result['決策評價']
                價格有效 = result.get('價格有效', True)

                # 計算漲跌幅
                if 價格有效 and result['交易單價'] > 0 and result['當前股價'] > 0:
                    漲跌幅 = ((result['當前股價'] - result['交易單價']) / result['交易單價']) * 100
                else:
                    漲跌幅 = None

                # 決策圖示
                if evaluation == '正確':
                    eval_icon = "✅"
                elif evaluation == '無法評價':
                    eval_icon = "❓"
                else:
                    eval_icon = "⚠️"

                # 交易摘要行
                trans_date = result['交易日期']
                col1, col2, col3, col4, col5 = st.columns([1.5, 1, 1.5, 1.5, 2])

                col1.write(f"**{trans_date}**")
                col2.write(f"{trans_type} {result['交易股數']:,.0f}股")

                # 價格顯示
                if 價格有效:
                    col3.write(f"單價 {result['交易單價']:,.2f} → {result['當前股價']:,.2f}")
                else:
                    col3.write(f"單價 {result['交易單價']:,.2f} → ❓")

                # 損益顯示 (紅賺綠賠)
                if 交易損益 is None:
                    col4.write("❓ 無法計算")
                elif 交易損益 >= 0:
                    col4.write(f"🔴 +{交易損益:,.0f}")
                else:
                    col4.write(f"🟢 {交易損益:,.0f}")

                # 決策評價與說明
                if 交易損益 is None or 漲跌幅 is None:
                    col5.write(f"{eval_icon} 缺少股價資料")
                elif trans_type == '買入':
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


def show_combined_performance_tab(config):
    """績效分析 Tab - 合併績效報告與已實現盈虧分析"""
    st.subheader(f"📈 {t('overview.sections.performance_analysis')}")

    # 使用子 Tab
    sub_tab1, sub_tab2 = st.tabs([
        "💵 已實現盈虧分析",
        "📊 獲利摘要"
    ])

    with sub_tab1:
        show_realized_profit_loss_content(config)

    with sub_tab2:
        show_profit_summary_content(config)


def show_realized_profit_loss_content(config):
    """已實現盈虧分析內容（從 show_realized_profit_loss_tab 提取）"""
    st.write("分析賣出股票的已實現損益")

    # 載入所有交易記錄
    all_trans = load_stock_transactions()

    if all_trans.empty:
        st.info(t('messages.info.no_transactions'))
        return

    # 篩選賣出交易
    sell_trans = all_trans[all_trans['transaction_type'] == '賣出'].copy()

    if sell_trans.empty:
        st.info(t('messages.info.no_sell_transactions'))
        return

    # 計算盈虧：盈虧 = 價金 - (賣出股數 × 平均成本) - 手續費 - 交易稅
    pnl_problem_count = 0
    def calc_sell_profit(row):
        nonlocal pnl_problem_count
        if pd.isna(row['holding_cost']) or row['holding_cost'] <= 0:
            return 0

        shares_before = row.get('shares_before_sell', 0) or 0
        if pd.notna(shares_before) and shares_before > 0:
            avg_cost = row['holding_cost'] / shares_before
            sell_cost = row['shares'] * avg_cost
            return row['amount'] - sell_cost - row['fee'] - row['tax']
        else:
            pnl_problem_count += 1
            return 0

    def calc_return_rate(row):
        if pd.isna(row['holding_cost']) or row['holding_cost'] <= 0:
            return 0
        shares_before = row.get('shares_before_sell', 0) or 0
        if pd.notna(shares_before) and shares_before > 0:
            avg_cost = row['holding_cost'] / shares_before
            sell_cost = row['shares'] * avg_cost
            return (row['盈虧'] / sell_cost * 100) if sell_cost > 0 else 0
        return 0

    sell_trans['盈虧'] = sell_trans.apply(calc_sell_profit, axis=1)
    sell_trans['報酬率'] = sell_trans.apply(calc_return_rate, axis=1)

    # 顯示有問題的記錄
    if pnl_problem_count > 0:
        st.warning(f"⚠️ 發現 {pnl_problem_count} 筆舊記錄缺少「賣出前股數」，盈虧計算已排除。請至「交易記錄」頁籤修正。")

    # 確保日期為字串格式
    sell_trans['date'] = sell_trans['date'].astype(str)

    # 篩選條件
    filter_col1, filter_col2, filter_col3 = st.columns(3)
    with filter_col1:
        pnl_filter_name = st.selectbox("name", get_system_user_names_with_all(), key='pnl_filter_name_combined')
    with filter_col2:
        years = ['全部'] + sorted(sell_trans['date'].str[:4].unique().tolist(), reverse=True)
        pnl_filter_year = st.selectbox("年度", years, key='pnl_filter_year_combined')
    with filter_col3:
        stocks = ['全部'] + sorted(sell_trans['stock_name'].unique().tolist())
        pnl_filter_stock = st.selectbox("股票", stocks, key='pnl_filter_stock_combined')

    # 應用篩選
    filtered_trans = sell_trans.copy()
    if pnl_filter_name != '全部':
        filtered_trans = filtered_trans[filtered_trans['name'] == pnl_filter_name]
    if pnl_filter_year != '全部':
        filtered_trans = filtered_trans[filtered_trans['date'].str.startswith(pnl_filter_year)]
    if pnl_filter_stock != '全部':
        filtered_trans = filtered_trans[filtered_trans['stock_name'] == pnl_filter_stock]

    if filtered_trans.empty:
        st.info(t('messages.info.no_matching_records'))
        return

    # 摘要指標
    total_pnl = filtered_trans['盈虧'].sum()
    win_count = (filtered_trans['盈虧'] > 0).sum()
    loss_count = (filtered_trans['盈虧'] < 0).sum()
    total_count = len(filtered_trans)
    win_rate = (win_count / total_count * 100) if total_count > 0 else 0

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("總已實現盈虧", f"NT$ {total_pnl:+,.0f}")
    col2.metric("獲利筆數", f"{win_count} 筆")
    col3.metric("虧損筆數", f"{loss_count} 筆")
    col4.metric("勝率", f"{win_rate:.1f}%")

    st.divider()

    # 盈虧時間趨勢圖
    st.write("**盈虧時間趨勢**")
    filtered_trans['月份'] = pd.to_datetime(filtered_trans['date']).dt.to_period('M').astype(str)
    monthly_pnl = filtered_trans.groupby('月份')['盈虧'].sum().reset_index()

    fig_trend = go.Figure()
    colors = ['red' if v > 0 else 'green' for v in monthly_pnl['盈虧']]
    fig_trend.add_trace(go.Bar(
        x=monthly_pnl['月份'],
        y=monthly_pnl['盈虧'],
        marker_color=colors,
        name='盈虧'
    ))
    fig_trend.update_layout(
        xaxis_title="月份",
        yaxis_title="盈虧 (NT$)",
        height=350
    )
    st.plotly_chart(fig_trend, width='stretch')

    # 各股票盈虧分布
    st.write("**各股票盈虧分布**")
    stock_pnl = filtered_trans.groupby('stock_name')['盈虧'].sum().sort_values(ascending=True)

    fig_stock = go.Figure()
    colors_stock = ['red' if v > 0 else 'green' for v in stock_pnl.values]
    fig_stock.add_trace(go.Bar(
        y=stock_pnl.index,
        x=stock_pnl.values,
        orientation='h',
        marker_color=colors_stock
    ))
    fig_stock.update_layout(
        xaxis_title="盈虧 (NT$)",
        yaxis_title="股票",
        height=max(300, len(stock_pnl) * 30)
    )
    st.plotly_chart(fig_stock, width='stretch')

    # 詳細交易記錄
    st.write("**詳細交易記錄**")
    display_cols = ['date', 'name', 'stock_name', 'code', 'shares', '單價', 'amount', 'fee', 'tax', '盈虧', '報酬率']
    display_df = filtered_trans[[c for c in display_cols if c in filtered_trans.columns]].copy()

    # 保留原始數值用於顏色樣式
    if '盈虧' in display_df.columns:
        display_df['盈虧_val'] = display_df['盈虧']
    if '報酬率' in display_df.columns:
        display_df['報酬率_val'] = display_df['報酬率']

    # 重命名欄位為 i18n 翻譯
    pnl_col_name = get_column_name('profit_loss')
    rate_col_name = get_column_name('return_rate')
    unit_price_col = get_column_name('unit_price')
    trans_col_mapping = {
        'date': get_column_name('date'),
        'name': get_column_name('name'),
        'stock_name': get_column_name('stock_name'),
        'code': get_column_name('code'),
        'shares': get_column_name('shares'),
        '單價': unit_price_col,
        'amount': get_column_name('amount'),
        'fee': get_column_name('fee'),
        'tax': get_column_name('tax'),
        '盈虧': pnl_col_name,
        '報酬率': rate_col_name
    }
    display_df = display_df.rename(columns=trans_col_mapping)

    # 格式化
    format_dict = {}
    for col in ['shares', 'amount', 'fee', 'tax']:
        translated_col = get_column_name(col)
        if translated_col in display_df.columns:
            format_dict[translated_col] = '{:,.0f}'
    if unit_price_col in display_df.columns:
        format_dict[unit_price_col] = '{:,.2f}'
    if pnl_col_name in display_df.columns:
        format_dict[pnl_col_name] = '{:+,.0f}'
    if rate_col_name in display_df.columns:
        format_dict[rate_col_name] = '{:+.2f}%'

    # 讀取盈虧顏色設定
    color_convention = config.get('chart_settings', {}).get('pnl_color_convention', 'taiwan')
    if color_convention in ['taiwan', 'china']:
        profit_color = 'red'
        loss_color = 'green'
    else:  # us
        profit_color = 'green'
        loss_color = 'red'

    def style_pnl(val):
        if isinstance(val, (int, float)):
            if val > 0:
                return f'color: {profit_color}; font-weight: bold'
            elif val < 0:
                return f'color: {loss_color}'
        return ''

    # 取得要顯示的欄位（排除 _val 欄位）
    show_cols = [c for c in display_df.columns if not c.endswith('_val')]
    pnl_cols = [c for c in [pnl_col_name, rate_col_name] if c in show_cols]

    if pnl_cols:
        styled_df = display_df[show_cols].style.format(format_dict, na_rep='-').map(
            style_pnl, subset=pnl_cols
        )
        st.dataframe(styled_df, hide_index=True, width='stretch')
    else:
        st.dataframe(display_df[show_cols], hide_index=True, width='stretch')


def show_profit_summary_content(config):
    """獲利摘要內容（從 show_performance_report_tab 提取）"""
    st.write("各股票獲利匯總")

    col1, col2 = st.columns(2)
    with col1:
        report_name = st.selectbox("name", get_system_user_names_with_all(), key='report_name_combined')

    summary_df = get_profit_summary_by_stock(
        name=report_name if report_name != '全部' else None
    )

    if summary_df.empty:
        st.info(t('messages.info.no_transactions'))
    else:
        # 加入幣別資訊
        stock_meta = cached_load_stock_metadata(include_closed=True)
        code_to_currency = dict(zip(stock_meta['code'], stock_meta['currency']))
        summary_df['currency_display'] = summary_df['code'].map(code_to_currency).fillna('臺幣')

        # 計算已實現獲利
        summary_df['realized_profit'] = summary_df['sell_income'] - (summary_df['total_buy_cost'] * (summary_df['sell_shares'] / summary_df['total_buy_shares'].replace(0, 1)))

        # 調整欄位順序，把幣別放在stock_name後面
        cols = summary_df.columns.tolist()
        if 'currency_display' in cols and 'stock_name' in cols:
            cols.remove('currency_display')
            name_idx = cols.index('stock_name') + 1
            cols.insert(name_idx, 'currency_display')
            summary_df = summary_df[cols]

        # 格式化顯示
        display_summary = summary_df.copy()
        for col in ['total_buy_shares', 'sell_shares', 'total_buy_cost', 'sell_income']:
            if col in display_summary.columns:
                display_summary[col] = display_summary[col].apply(lambda x: f"{x:,.0f}")
        display_summary['realized_profit'] = display_summary['realized_profit'].apply(lambda x: f"{x:+,.0f}")

        # 使用 i18n 翻譯欄位名稱
        summary_col_mapping = {col: get_column_name(col) for col in display_summary.columns}
        display_summary = display_summary.rename(columns=summary_col_mapping)

        st.dataframe(display_summary, hide_index=True, width='stretch')

        # 總計
        total_realized = summary_df['realized_profit'].sum()
        st.metric(t('overview.metrics.total_realized_profit'), f"NT$ {total_realized:+,.0f}")


def show_performance_report_tab(config):
    """績效報告 Tab（保留向後兼容，但已合併到 show_combined_performance_tab）"""
    st.subheader(f"📈 {t('stock.tabs.report')}")
    st.write("綜合績效分析與獲利摘要")

    # 獲利摘要
    st.write("**各股票獲利匯總**")

    col1, col2 = st.columns(2)
    with col1:
        report_name = st.selectbox("name", get_system_user_names_with_all(), key='report_name')

    summary_df = get_profit_summary_by_stock(
        name=report_name if report_name != '全部' else None
    )

    if summary_df.empty:
        st.info(t('messages.info.no_transactions'))
    else:
        # 加入幣別資訊
        stock_meta = cached_load_stock_metadata(include_closed=True)
        code_to_currency = dict(zip(stock_meta['code'], stock_meta['currency']))
        summary_df['currency_display'] = summary_df['code'].map(code_to_currency).fillna('臺幣')

        # 計算已實現獲利
        summary_df['realized_profit'] = summary_df['sell_income'] - (summary_df['total_buy_cost'] * (summary_df['sell_shares'] / summary_df['total_buy_shares'].replace(0, 1)))

        # 調整欄位順序，把幣別放在stock_name後面
        cols = summary_df.columns.tolist()
        if 'currency_display' in cols and 'stock_name' in cols:
            cols.remove('currency_display')
            name_idx = cols.index('stock_name') + 1
            cols.insert(name_idx, 'currency_display')
            summary_df = summary_df[cols]

        # 格式化顯示
        display_summary = summary_df.copy()
        for col in ['total_buy_shares', 'sell_shares', 'total_buy_cost', 'sell_income']:
            if col in display_summary.columns:
                display_summary[col] = display_summary[col].apply(lambda x: f"{x:,.0f}")
        display_summary['realized_profit'] = display_summary['realized_profit'].apply(lambda x: f"{x:+,.0f}")

        # 使用 i18n 翻譯欄位名稱
        summary_col_mapping2 = {col: get_column_name(col) for col in display_summary.columns}
        display_summary = display_summary.rename(columns=summary_col_mapping2)

        st.dataframe(display_summary, hide_index=True, width='stretch')

        # 總計
        total_realized = summary_df['realized_profit'].sum()
        st.metric(t('overview.metrics.total_realized_profit'), f"NT$ {total_realized:+,.0f}")


def show_dividend_tab(config):
    """除權息記錄 Tab"""
    st.subheader(f"💸 {t('stock.dividend.tab_title')}")

    # 載入股票基本資料
    stock_meta = cached_load_stock_metadata(include_closed=False)
    if stock_meta.empty:
        st.warning(t('stock.messages.no_stocks'))
        return

    # 新增除權息區塊
    with st.expander(f"➕ {t('stock.dividend.add_new')}", expanded=True):
        # 使用 form 防止輸入時頁面重新整理
        with st.form("dividend_form"):
            col1, col2, col3 = st.columns(3)

            with col1:
                div_name = st.selectbox(t('common.name'), cached_get_system_user_names(), key='div_name')
                div_date = st.date_input(t('stock.dividend.ex_date'), value=datetime.now(), key='div_date')

            with col2:
                # 股票選擇 - 顯示所有股票（因為在 form 內無法動態更新）
                all_stocks = cached_load_stock_metadata(include_closed=False)
                if all_stocks.empty:
                    stock_options = []
                else:
                    stock_options = [f"{row['stock_name']} ({row['code']})" for _, row in all_stocks.iterrows()]

                selected_stock = st.selectbox(t('stock.form.stock_name'), stock_options if stock_options else [''], key='div_stock')

                # 除權息類型
                div_type = st.selectbox(
                    t('stock.dividend.type'),
                    [t('stock.dividend.cash_dividend'), t('stock.dividend.stock_dividend')],
                    key='div_type'
                )

            with col3:
                div_payment_date = st.date_input(
                    t('stock.dividend.payment_date'),
                    value=datetime.now() + timedelta(days=30),
                    key='div_payment_date'
                )
                div_remark = st.text_input(t('common.remark_optional'), key='div_remark')

            st.divider()

            # 根據類型顯示不同欄位
            if div_type == t('stock.dividend.cash_dividend'):
                # 輸入方式選擇
                cash_input_mode = st.radio(
                    "輸入方式",
                    ['輸入總配息金額', '輸入每股配息'],
                    key='cash_input_mode',
                    horizontal=True
                )

                col_a, col_b, col_c = st.columns(3)

                if cash_input_mode == '輸入總配息金額':
                    with col_a:
                        total_cash_input = st.number_input("總配息金額", min_value=0.0, step=100.0, key='total_cash_input')
                    with col_b:
                        shares_for_calc = st.number_input("持有股數（用於計算）", min_value=0.0, step=1.0, key='shares_for_calc_cash',
                                                           help="輸入除息日持有股數，系統將計算每股配息")
                    with col_c:
                        withholding_tax = st.number_input(t('stock.dividend.withholding_tax'), min_value=0.0, value=0.0, step=1.0, key='withholding_tax')
                    per_share_cash_input = None
                else:
                    with col_a:
                        per_share_cash_input = st.number_input(t('stock.dividend.per_share_cash'), min_value=0.0, step=0.1, key='per_share_cash')
                    with col_b:
                        shares_for_calc = st.number_input("持有股數", min_value=0.0, step=1.0, key='shares_for_calc_cash2',
                                                           help="輸入除息日持有股數")
                    with col_c:
                        withholding_tax = st.number_input(t('stock.dividend.withholding_tax'), min_value=0.0, value=0.0, step=1.0, key='withholding_tax_2')
                    total_cash_input = None

                # 連接銀行（預設使用股票設定的銀行帳戶）
                all_banks = load_asset_metadata(include_closed=False)
                cash_banks = all_banks[all_banks['type'].isin(['活儲', '股票現金'])] if not all_banks.empty else pd.DataFrame()
                if not cash_banks.empty:
                    # 預設選項為「使用股票設定」，會自動從股票的連接銀行取得
                    bank_options = ['使用股票設定（預設）'] + [f"{row['name']} - {row['institution']} ({row['type']})" for _, row in cash_banks.iterrows()] + ['不連接銀行']
                    selected_bank_option = st.selectbox(t('stock.dividend.linked_bank'), bank_options, key='div_linked_bank',
                                                         help="預設使用股票設定的連接銀行帳戶")
                else:
                    selected_bank_option = '不連接銀行'
                    st.caption(f"💡 {t('stock.dividend.no_bank')}")

                stock_input_mode = None
                total_shares_input = None
                per_share_stock_input = None

            else:  # 股票股利
                # 輸入方式選擇
                stock_input_mode = st.radio(
                    "輸入方式",
                    ['輸入總配股數', '輸入每股配股'],
                    key='stock_input_mode',
                    horizontal=True
                )

                col_a, col_b = st.columns(2)

                if stock_input_mode == '輸入總配股數':
                    with col_a:
                        total_shares_input = st.number_input("總配股數", min_value=0.0, step=1.0, key='total_shares_input')
                    with col_b:
                        shares_for_calc = st.number_input("持有股數（用於計算）", min_value=0.0, step=1.0, key='shares_for_calc_stock',
                                                           help="輸入除權日持有股數，系統將計算每股配股")
                    per_share_stock_input = None
                else:
                    with col_a:
                        per_share_stock_input = st.number_input(t('stock.dividend.per_share_stock'), min_value=0.0, step=0.01, key='per_share_stock',
                                                                 help="例如：每股配 0.5 股")
                    with col_b:
                        shares_for_calc = st.number_input("持有股數", min_value=0.0, step=1.0, key='shares_for_calc_stock2',
                                                           help="輸入除權日持有股數")
                    total_shares_input = None

                withholding_tax = 0
                selected_bank_option = '不連接銀行'
                cash_input_mode = None
                total_cash_input = None
                per_share_cash_input = None

            # 儲存按鈕
            submitted = st.form_submit_button(f"💾 {t('common.save')}", type='primary')

            if submitted:
                if not selected_stock or not stock_options:
                    st.error(t('messages.error.select_stock'))
                elif shares_for_calc <= 0:
                    st.error(t('messages.error.enter_shares'))
                else:
                    code = selected_stock.split('(')[-1].replace(')', '')
                    div_date_str = div_date.strftime('%Y-%m-%d')

                    # 取得股票資訊
                    stock_info = all_stocks[all_stocks['code'] == code].iloc[0] if not all_stocks.empty and code in all_stocks['code'].values else None
                    stock_name = stock_info['stock_name'] if stock_info is not None else ''
                    currency = stock_info['currency'] if stock_info is not None else '臺幣'

                    # 嘗試取得機構（從持倉或交易記錄）
                    holding = calculate_holdings_at_date(div_name, code, div_date_str)
                    broker = holding.get('institution', '') if holding else ''

                    # 計算配息/配股值
                    if div_type == t('stock.dividend.cash_dividend'):
                        if cash_input_mode == '輸入總配息金額':
                            total_cash = total_cash_input
                            per_share_cash = total_cash / shares_for_calc if shares_for_calc > 0 else 0
                        else:
                            per_share_cash = per_share_cash_input
                            total_cash = per_share_cash * shares_for_calc
                        per_share_stock = 0
                        total_shares = 0
                        actual_div_type = '現金股利'
                    else:
                        if stock_input_mode == '輸入總配股數':
                            total_shares = total_shares_input
                            per_share_stock = total_shares / shares_for_calc if shares_for_calc > 0 else 0
                        else:
                            per_share_stock = per_share_stock_input
                            total_shares = per_share_stock * shares_for_calc
                        per_share_cash = 0
                        total_cash = 0
                        actual_div_type = '股票股利'

                    # 處理連接銀行
                    linked_bank_id = None
                    bank_from_stock_setting = False
                    if selected_bank_option == '使用股票設定（預設）':
                        # 從股票設定取得連接銀行
                        linked_bank_id = get_holding_linked_bank(div_name, code)
                        bank_from_stock_setting = True
                        if not linked_bank_id and actual_div_type == '現金股利':
                            st.warning("⚠️ 此股票尚未設定連接銀行帳戶，配息將不會自動存入")
                    elif selected_bank_option != '不連接銀行' and not cash_banks.empty:
                        for _, bank_row in cash_banks.iterrows():
                            bank_label = f"{bank_row['name']} - {bank_row['institution']} ({bank_row['type']})"
                            if bank_label == selected_bank_option:
                                linked_bank_id = bank_row['id']
                                break

                    dividend_data = {
                        'name': div_name,
                        'code': code,
                        'stock_name': stock_name,
                        'institution': broker,
                        'ex_dividend_date': div_date_str,
                        'payment_date': div_payment_date.strftime('%Y-%m-%d'),
                        'dividend_type': actual_div_type,
                        'amount_per_share': per_share_cash,
                        'stock_per_share': per_share_stock,
                        'holding_shares': shares_for_calc,
                        'cash_amount': total_cash,
                        'stock_amount': total_shares,
                        'withholding_tax': withholding_tax,
                        'linked_bank_account': linked_bank_id,
                        'currency': currency,
                        'notes': div_remark
                    }

                    dividend_id = save_stock_dividend(dividend_data, auto_bank_deposit=True)
                    if dividend_id:
                        st.success(f"✅ {t('stock.dividend.messages.saved')}")
                        if actual_div_type == '現金股利':
                            st.info(f"📊 每股配息：${per_share_cash:,.4f}，總配息：${total_cash:,.2f}，稅後：${total_cash - withholding_tax:,.2f}")
                        else:
                            st.info(f"📊 每股配股：{per_share_stock:,.4f}，總配股：{total_shares:,.2f} 股")
                        if linked_bank_id and actual_div_type == '現金股利':
                            # 取得銀行名稱
                            bank_info = all_banks[all_banks['id'] == linked_bank_id]
                            if not bank_info.empty:
                                bank_name = f"{bank_info.iloc[0]['institution']} ({bank_info.iloc[0]['type']})"
                                st.info(f"💰 已自動存入：{bank_name}")
                            else:
                                st.info(f"💰 已自動新增銀行存入記錄")
                        st.rerun()

    st.divider()

    # 除權息歷史記錄
    st.subheader(f"📋 {t('stock.dividend.history')}")

    # 篩選
    col_f1, col_f2, col_f3 = st.columns(3)
    with col_f1:
        filter_name = st.selectbox(t('common.name'), get_system_user_names_with_all(), key='div_filter_name')
    with col_f2:
        filter_stock_options = ['全部'] + [f"{row['stock_name']} ({row['code']})" for _, row in stock_meta.iterrows()]
        filter_stock = st.selectbox(t('stock.form.stock_name'), filter_stock_options, key='div_filter_stock')
    with col_f3:
        current_year = datetime.now().year
        year_options = ['全部'] + [str(y) for y in range(current_year, current_year - 10, -1)]
        filter_year = st.selectbox(t('stock.dividend.filter_year'), year_options, key='div_filter_year')

    # 載入記錄
    filter_name_val = filter_name if filter_name != '全部' else None
    filter_code_val = filter_stock.split('(')[-1].replace(')', '') if filter_stock != '全部' else None

    if filter_year != '全部':
        start_date = f"{filter_year}-01-01"
        end_date = f"{filter_year}-12-31"
    else:
        start_date = None
        end_date = None

    dividends_df = load_stock_dividends(
        name=filter_name_val,
        code=filter_code_val,
        start_date=start_date,
        end_date=end_date
    )

    if dividends_df.empty:
        st.info(t('stock.dividend.messages.no_records'))
    else:
        # 載入銀行帳戶資訊，用於顯示銀行名稱
        all_banks = load_asset_metadata(include_closed=False)
        bank_id_to_name = {}
        if not all_banks.empty:
            for _, bank_row in all_banks.iterrows():
                bank_id_to_name[bank_row['id']] = f"{bank_row['institution']} ({bank_row['type']})"

        # 顯示統計
        total_cash_div = dividends_df[dividends_df['dividend_type'] == '現金股利']['cash_amount'].sum()
        total_stock_div = dividends_df[dividends_df['dividend_type'] == '股票股利']['stock_amount'].sum()
        total_tax = dividends_df['withholding_tax'].sum()

        col_s1, col_s2, col_s3, col_s4 = st.columns(4)
        col_s1.metric(t('stock.dividend.total_cash_dividend'), f"${total_cash_div:,.0f}")
        col_s2.metric(t('stock.dividend.total_stock_dividend'), f"{total_stock_div:,.2f} 股")
        col_s3.metric(t('stock.dividend.total_tax'), f"${total_tax:,.0f}")
        col_s4.metric(t('stock.dividend.dividend_count'), f"{len(dividends_df)} 筆")

        st.divider()

        # 顯示記錄列表
        for _, row in dividends_df.iterrows():
            div_id = row['id']
            div_type_display = '💵 ' + row['dividend_type'] if row['dividend_type'] == '現金股利' else '📈 ' + row['dividend_type']

            with st.expander(f"{div_type_display} | {row['ex_dividend_date']} | {row['stock_name']} ({row['code']}) | {row['name']}"):
                col1, col2, col3 = st.columns(3)

                with col1:
                    st.write(f"**{t('stock.dividend.ex_date')}:** {row['ex_dividend_date']}")
                    st.write(f"**{t('stock.dividend.payment_date')}:** {row['payment_date'] or '-'}")
                    st.write(f"**{t('stock.dividend.shares_held')}:** {row['holding_shares']:,.0f} 股")

                with col2:
                    if row['dividend_type'] == '現金股利':
                        st.write(f"**{t('stock.dividend.per_share_cash')}:** ${row['amount_per_share']:.4f}")
                        st.write(f"**{t('stock.dividend.total_cash')}:** ${row['cash_amount']:,.2f}")
                        st.write(f"**{t('stock.dividend.withholding_tax')}:** ${row['withholding_tax']:,.2f}")
                        st.write(f"**{t('stock.dividend.net_amount')}:** ${row['cash_amount'] - row['withholding_tax']:,.2f}")
                    else:
                        st.write(f"**{t('stock.dividend.per_share_stock')}:** {row['stock_per_share']:.4f}")
                        st.write(f"**{t('stock.dividend.total_shares')}:** {row['stock_amount']:,.2f} 股")

                with col3:
                    # 顯示連接銀行名稱
                    linked_bank_id = row.get('linked_bank_account')
                    if linked_bank_id and linked_bank_id in bank_id_to_name:
                        st.write(f"**連接銀行:** {bank_id_to_name[linked_bank_id]}")
                    if row['bank_transaction_id']:
                        st.success(f"✅ 已存入銀行")
                    if row['notes']:
                        st.write(f"**{t('common.remark')}:** {row['notes']}")

                # 刪除按鈕
                if st.button(f"🗑️ {t('common.delete')}", key=f'del_div_{div_id}'):
                    if delete_stock_dividend(div_id, delete_bank_trans=True):
                        st.success(t('stock.dividend.messages.deleted'))
                        st.rerun()


def show_stock_settings_tab(config):
    """股票設定 Tab"""
    st.subheader(f"⚙️ {t('stock.tabs.settings')}")

    tab_active, tab_closed, tab_initial = st.tabs([f"📈 {t('stock.tabs.active')}", f"📤 {t('stock.tabs.closed')}", f"📊 {t('stock.tabs.initial')}"])

    with tab_active:
        stock_metadata = cached_load_stock_metadata(include_closed=False)

        # 新增
        with st.form("add_stock_meta"):
            st.write("**新增股票**")
            col1, col2, col3, col4, col5 = st.columns([1, 1, 1, 1, 1])
            with col1:
                new_code = st.text_input("code", key='new_meta_code')
            with col2:
                new_name = st.text_input("stock_name", key='new_meta_name')
            with col3:
                new_market = st.selectbox("stock_market", ['TW', 'US', 'HK', 'CN', 'JP'], key='new_meta_market')
            with col4:
                new_currency = st.selectbox("currency", ['臺幣', '美金', '人民幣', '港幣'], key='new_meta_currency')
            with col5:
                new_auto_update = st.checkbox("auto_update", value=True, key='new_meta_auto_update')

            if st.form_submit_button("新增"):
                if new_code and new_name:
                    save_stock_metadata_item({
                        'code': new_code,
                        'stock_name': new_name,
                        'stock_market': new_market,
                        'currency': new_currency,
                        'auto_update': 1 if new_auto_update else 0
                    })
                    cached_load_stock_metadata.clear()
                    st.success(t('messages.success.add_success'))
                    st.rerun()

        if not stock_metadata.empty:
            st.write("**現有股票**")

            # 載入所有股票標籤對應
            all_tags_map = cached_get_all_stock_tags_mapping()

            display_meta = stock_metadata[['code', 'stock_name', 'stock_market', 'currency']].copy()
            # 添加標籤欄位
            display_meta['tags'] = display_meta['code'].apply(
                lambda code: ', '.join([t['tag_name'] for t in all_tags_map.get(code, [])])
            )
            if 'auto_update' in stock_metadata.columns:
                display_meta['auto_update'] = stock_metadata['auto_update'].fillna(1).apply(lambda x: '❌' if x == 0 else '✅')
            else:
                display_meta['auto_update'] = '✅'

            st.dataframe(translate_columns(display_meta), hide_index=True, width='stretch')

            st.write("**管理股票**")

            # 使用 session_state 記住選擇的股票，避免不必要的重新渲染
            if 'manage_stock_code' not in st.session_state:
                st.session_state.manage_stock_code = stock_metadata['code'].tolist()[0] if not stock_metadata.empty else None

            col1, col2, col3 = st.columns(3)
            with col1:
                # 建立代號到名稱的映射，顯示「代號 - stock_name」
                code_to_name = dict(zip(stock_metadata['code'], stock_metadata['stock_name']))
                stock_options = [f"{code} - {code_to_name[code]}" for code in stock_metadata['code'].tolist()]
                # 確保當前選擇仍在選項中
                current_display = f"{st.session_state.manage_stock_code} - {code_to_name.get(st.session_state.manage_stock_code, '')}" if st.session_state.manage_stock_code in code_to_name else None
                current_idx = stock_options.index(current_display) if current_display in stock_options else 0
                selected_option = st.selectbox("選擇股票", stock_options, index=current_idx, key='manage_stock_select')
                # 從選項中提取代號
                selected_code = selected_option.split(' - ')[0] if selected_option else None
                # 只在選擇改變時更新 session_state
                if selected_code != st.session_state.manage_stock_code:
                    st.session_state.manage_stock_code = selected_code

            with col2:
                if 'auto_update' in stock_metadata.columns:
                    current_auto_val = stock_metadata[stock_metadata['code'] == selected_code]['auto_update'].iloc[0]
                    current_auto = True if pd.isna(current_auto_val) or current_auto_val != 0 else False
                else:
                    current_auto = True
                toggle_label = "🔄 關閉自動更新" if current_auto else "🔄 開啟自動更新"
                if st.button(toggle_label, key='toggle_auto_update'):
                    update_stock_auto_update(selected_code, not current_auto)
                    cached_load_stock_metadata.clear()
                    st.success(f"已{'關閉' if current_auto else '開啟'} {selected_code} 的自動更新")
                    st.rerun()
            with col3:
                if st.button("📤 結清股票", key='close_stock'):
                    close_stock_metadata(selected_code)
                    cached_load_stock_metadata.clear()
                    st.success(t('messages.success.stock_closed'))
                    st.rerun()

            # 股票標籤編輯（使用 expander + multiselect 優化效能）
            with st.expander("🏷️ 編輯股票標籤", expanded=False):
                # 載入標籤數據（已快取）
                all_tags_df = cached_load_stock_tags()
                current_tags = cached_get_stock_tags(selected_code)
                current_tag_ids = current_tags['id'].tolist() if not current_tags.empty else []

                if not all_tags_df.empty:
                    # 使用 form + multiselect 取代多個 checkbox（大幅提升效能）
                    with st.form(key='tag_edit_form'):
                        # 按分類分組建立 multiselect
                        tags_by_category = cached_load_stock_tags_by_category()
                        selected_tag_ids = []

                        for category, tags in tags_by_category.items():
                            tag_options = {tag['tag_name']: tag['id'] for tag in tags}
                            # 找出當前已選擇的標籤
                            current_selected = [tag['tag_name'] for tag in tags if tag['id'] in current_tag_ids]

                            selected_names = st.multiselect(
                                f"{category}",
                                options=list(tag_options.keys()),
                                default=current_selected,
                                key=f"tag_cat_{category}"
                            )
                            selected_tag_ids.extend([tag_options[name] for name in selected_names])

                        if st.form_submit_button("💾 儲存標籤", width='stretch'):
                            set_stock_tags(selected_code, selected_tag_ids)
                            clear_stock_tags_cache()
                            st.success(f"已更新 {selected_code} 的標籤")
                            st.rerun()
                else:
                    st.info(t('messages.info.no_tags_please_add'))

        # 標籤管理
        st.divider()
        with st.expander("🏷️ 標籤管理", expanded=False):
            st.write("管理股票分類標籤")

            # 顯示現有標籤（只查詢一次）
            all_tags_df = cached_load_stock_tags()
            if not all_tags_df.empty:
                st.write("**現有標籤**")
                # 按分類分組顯示
                for category in all_tags_df['category'].unique():
                    cat_tags = all_tags_df[all_tags_df['category'] == category]
                    tag_html = " ".join([
                        f'<span style="background-color:{sanitize_color(row["color"])}; color:white; padding:2px 8px; border-radius:10px; margin:2px; display:inline-block;">{sanitize_html_text(row["tag_name"])}</span>'
                        for _, row in cat_tags.iterrows()
                    ])
                    st.markdown(f"**{sanitize_html_text(category)}:** {tag_html}", unsafe_allow_html=True)

            st.divider()

            # 新增標籤（使用 form 避免每次輸入都觸發 rerun）
            st.write("**新增標籤**")
            with st.form(key='add_tag_form', clear_on_submit=True):
                add_tag_col1, add_tag_col2, add_tag_col3 = st.columns([2, 1, 1])
                with add_tag_col1:
                    new_tag_name = st.text_input("tag_name", placeholder='例如：科技股')
                with add_tag_col2:
                    new_tag_color = st.color_picker("color", value='#007bff')
                with add_tag_col3:
                    category_options = ['類型', '產業', '特性', '市場', '自訂']
                    new_tag_category = st.selectbox("category", category_options)

                submitted = st.form_submit_button("➕ 新增標籤", width='stretch')
                if submitted and new_tag_name:
                    save_stock_tag(new_tag_name, new_tag_color, new_tag_category)
                    clear_stock_tags_cache()
                    st.success(f"已新增標籤：{new_tag_name}")
                    st.rerun()

            # 刪除標籤（使用 form 避免每次選擇都觸發 rerun）
            if not all_tags_df.empty:
                st.divider()
                st.write("**刪除標籤**")
                with st.form(key='delete_tag_form'):
                    del_tag_options = {f"{row['tag_name']} ({row['category']})": row['id'] for _, row in all_tags_df.iterrows()}
                    del_tag_select = st.selectbox("選擇要刪除的標籤", list(del_tag_options.keys()))

                    del_submitted = st.form_submit_button("🗑️ 刪除標籤", width='stretch')
                    if del_submitted and del_tag_select:
                        delete_stock_tag(del_tag_options[del_tag_select])
                        clear_stock_tags_cache()
                        st.success(t('messages.success.tag_deleted'))
                        st.rerun()

        # 連接銀行賬戶設定（以姓名為主）- 使用 expander 延遲載入
        st.divider()
        with st.expander("🏦 股票交易連接銀行設定", expanded=False):
            st.caption("設定每人每個券商的連接銀行賬戶，買入/賣出股票時會自動更新對應銀行餘額")

            # 載入銀行賬戶列表（使用快取版本）
            all_assets = cached_load_asset_metadata(include_closed=False)
            bank_assets = all_assets[all_assets['type'].isin(['活儲', '股票現金'])] if not all_assets.empty else pd.DataFrame()

            # 建立每個人可用的銀行賬戶映射（使用快取的用戶列表）
            persons = cached_get_system_user_names()
            person_bank_options = {}
            bank_id_to_info = {}
            for person in persons:
                person_banks = bank_assets[bank_assets['name'] == person] if not bank_assets.empty and 'name' in bank_assets.columns else pd.DataFrame()
                options = {}
                for _, row in person_banks.iterrows() if not person_banks.empty else []:
                    option_label = f"{row['institution']}-{row['type']}"
                    options[option_label] = row['id']
                    bank_id_to_info[row['id']] = option_label
                person_bank_options[person] = options
            broker_options = config.get('options', {}).get('institution', [])

            # 使用 tabs 代替嵌套 expanders
            if persons:
                person_tabs = st.tabs([f"👤 {p}" for p in persons])
                for idx, person in enumerate(persons):
                    with person_tabs[idx]:
                        # 取得該人已設定的所有券商連接
                        existing_banks = cached_get_person_stock_banks(person)
                        existing_by_broker = {}
                        for bank in existing_banks:
                            broker = bank['institution']
                            if broker not in existing_by_broker:
                                existing_by_broker[broker] = []
                            existing_by_broker[broker].append(bank)

                        # 顯示已設定的連接
                        if existing_by_broker:
                            # 檢查該人是否有預設銀行
                            person_has_default = any(b['is_default'] for banks in existing_by_broker.values() for b in banks)

                            if person_has_default:
                                # 找出預設銀行資訊
                                default_bank = next((b for banks in existing_by_broker.values() for b in banks if b['is_default']), None)
                                if default_bank:
                                    st.success(f"⭐ 預設銀行：{default_bank['institution']} → {default_bank['銀行名稱']}")
                            else:
                                st.warning("⚠️ 尚未設定預設銀行，請點擊「設為預設」")

                            st.write("**已設定的連接：**")
                            for broker, banks in existing_by_broker.items():
                                st.write(f"🏢 **{broker}** ({len(banks)} 個賬戶)")
                                for bank in banks:
                                    col1, col2, col3 = st.columns([3, 1, 1])
                                    with col1:
                                        if bank['is_default']:
                                            st.write(f"　⭐ {bank['銀行名稱']}")
                                        else:
                                            st.write(f"　　{bank['銀行名稱']}")
                                    with col2:
                                        if not bank['is_default']:
                                            if st.button(t('common.set_default'), key=f"set_default_{person}_{broker}_{bank['asset_id']}"):
                                                set_person_stock_bank_default(person, bank['asset_id'])
                                                st.rerun()
                                    with col3:
                                        if st.button("🗑️", key=f"remove_{person}_{broker}_{bank['asset_id']}", help="移除"):
                                            remove_person_stock_bank(person, broker, bank['asset_id'])
                                            st.rerun()
                        else:
                            st.info(t('messages.info.no_connection_set'))

                        st.divider()

                        # 新增連接
                        st.write("**新增連接：**")
                        # 檢查該人是否有預設銀行
                        person_has_default = any(b['is_default'] for banks in existing_by_broker.values() for b in banks) if existing_by_broker else False

                        add_col1, add_col2, add_col3, add_col4 = st.columns([2, 2, 1, 1])
                        with add_col1:
                            # 券商選擇
                            add_broker = st.selectbox(
                                "券商機構",
                                [''] + broker_options,
                                key=f'add_broker_{person}'
                            )
                        with add_col2:
                            # 銀行賬戶選擇
                            bank_opts = person_bank_options.get(person, {})
                            add_bank_label = st.selectbox(
                                "銀行賬戶",
                                [''] + list(bank_opts.keys()),
                                key=f'add_bank_{person}'
                            )
                        with add_col3:
                            st.write("")  # 對齊
                            # 如果該人還沒有預設，自動勾選
                            set_as_default = st.checkbox(
                                "設為預設",
                                value=not person_has_default,
                                key=f'add_default_{person}',
                                help="每人只能有一個預設銀行"
                            )
                        with add_col4:
                            st.write("")  # 對齊
                            st.write("")
                            if st.button("➕ 新增", key=f'add_stock_bank_{person}'):
                                if add_broker and add_bank_label:
                                    add_bank_id = bank_opts.get(add_bank_label)
                                    if add_bank_id:
                                        add_person_stock_bank(person, add_broker, add_bank_id, is_default=set_as_default)
                                        st.success(f"已新增 {person} 在 {add_broker} 的連接銀行" + ("（設為預設）" if set_as_default else ""))
                                        st.rerun()
                                else:
                                    st.warning(t('messages.warning.select_broker_and_bank'))

    with tab_closed:
        all_stocks = cached_load_stock_metadata(include_closed=True)
        closed_stocks = all_stocks[all_stocks['status'] == '結清']

        if closed_stocks.empty:
            st.info(t('messages.info.no_closed_stocks'))
        else:
            st.dataframe(translate_columns(closed_stocks[['code', 'stock_name', 'stock_market', 'currency', 'closed_date']]), hide_index=True, width='stretch')

            col1, col2 = st.columns(2)
            with col1:
                reopen_code = st.selectbox("選擇要重新啟用的股票", closed_stocks['code'].tolist(), key='reopen_stock_code')
            with col2:
                if st.button("📥 重新啟用", key='reopen_stock'):
                    reopen_stock_metadata(reopen_code)
                    cached_load_stock_metadata.clear()
                    st.success(t('messages.success.stock_reopened'))
                    st.rerun()

    with tab_initial:
        st.write("**初始持倉設定**")
        st.write("設定股票的初始持倉，作為交易記錄計算的基準")

        stock_meta = cached_load_stock_metadata(include_closed=False)

        if stock_meta.empty:
            st.warning(t('messages.warning.please_add_stock_data'))
        else:
            # ===== 新增初始持倉 =====
            with st.expander("➕ 新增初始持倉", expanded=False):
                with st.form("add_stock_initial_holding"):
                    col1, col2, col3 = st.columns(3)
                    with col1:
                        init_name = st.selectbox("name", cached_get_system_user_names(), key='stock_init_name')
                        stock_options = [f"{row['stock_name']} ({row['code']})" for _, row in stock_meta.iterrows()]
                        init_stock = st.selectbox("股票", stock_options, key='stock_init_stock')
                        # 機構下拉選單
                        init_broker_options = [''] + config.get('options', {}).get('institution', []) + ['其他（自訂）']
                        init_broker_select = st.selectbox(t('columns.institution'), init_broker_options, key='stock_init_broker_select')
                        init_broker_custom = st.text_input(t('stock.form.custom_broker'), key='stock_init_broker_custom', placeholder=t('stock.form.enter_institution_name'))
                    with col2:
                        init_shares = st.number_input(t('columns.shares'), min_value=0.0, step=1.0, key='stock_init_shares')
                        init_total_cost = st.number_input(t('columns.total_cost'), min_value=0.0, step=100.0, key='stock_init_total_cost')
                    with col3:
                        init_base_date = st.date_input(t('columns.base_date'), value=datetime.now(), key='stock_init_base_date')
                        # 顯示計算的成本單價
                        if init_shares > 0 and init_total_cost > 0:
                            calc_cost_per = init_total_cost / init_shares
                            st.metric(t('overview.metrics.cost_per_share_auto'), f"${calc_cost_per:,.2f}")
                        else:
                            st.caption("成本單價 = 總成本 ÷ 股數")

                    if st.form_submit_button("💾 儲存初始持倉"):
                        if init_shares > 0 and init_total_cost > 0:
                            code = init_stock.split('(')[-1].replace(')', '')
                            stock_info = stock_meta[stock_meta['code'] == code].iloc[0]

                            # 決定機構值
                            if init_broker_select == '其他（自訂）':
                                init_broker = init_broker_custom
                            else:
                                init_broker = init_broker_select

                            # 自動計算成本單價
                            calc_cost_per = init_total_cost / init_shares

                            save_initial_holding({
                                'name': init_name,
                                'code': code,
                                'stock_name': stock_info['stock_name'],
                                'institution': init_broker,
                                'currency': stock_info['currency'],
                                'shares': init_shares,
                                'cost_per_share': calc_cost_per,
                                'total_cost': init_total_cost,
                                'base_date': init_base_date.strftime('%Y-%m-%d')
                            })
                            st.success(t('messages.success.initial_holdings_saved'))
                            cached_load_stock_transactions.clear()
                            cached_load_stock_metadata.clear()
                            st.rerun()
                        else:
                            st.error(t('messages.error.enter_valid_cost'))

            # ===== 顯示並管理現有初始持倉 =====
            st.write("**現有初始持倉**")
            initial_holdings = load_stock_initial_holdings()

            if initial_holdings.empty:
                st.info(t('messages.info.no_initial_holdings'))
            else:
                # 確保機構欄位存在
                if 'institution' not in initial_holdings.columns:
                    initial_holdings['institution'] = ''

                # 篩選
                filter_col1, filter_col2 = st.columns(2)
                with filter_col1:
                    init_filter_name = st.selectbox(t('overview.filters.filter_name'), [t('common.all')] + initial_holdings['name'].unique().tolist(), key='stock_init_filter_name')
                with filter_col2:
                    init_filter_stock = st.selectbox("篩選股票", ['全部'] + initial_holdings['stock_name'].unique().tolist(), key='stock_init_filter_stock')

                filtered_init = initial_holdings.copy()
                if init_filter_name != t('common.all'):
                    filtered_init = filtered_init[filtered_init['name'] == init_filter_name]
                if init_filter_stock != '全部':
                    filtered_init = filtered_init[filtered_init['stock_name'] == init_filter_stock]

                if filtered_init.empty:
                    st.info(t('messages.info.no_data_for_filter'))
                else:
                    # 計算成本單價（總成本/股數）
                    display_init = filtered_init[['name', 'institution', 'code', 'stock_name', 'shares', 'total_cost', 'base_date']].copy()
                    display_init['institution'] = display_init['institution'].fillna('')
                    display_init['cost_per_share'] = display_init.apply(
                        lambda r: r['total_cost'] / r['shares'] if r['shares'] > 0 else 0, axis=1
                    )
                    # 重新排列欄位順序
                    display_init = display_init[['name', 'institution', 'code', 'stock_name', 'shares', 'cost_per_share', 'total_cost', 'base_date']]

                    # 使用 data_editor 可編輯（成本單價不可編輯，自動計算）
                    edited_init = st.data_editor(
                        display_init,
                        hide_index=True,
                        width='stretch',
                        disabled=['name', 'code', 'stock_name', 'cost_per_share'],  # 成本單價自動計算，不可編輯
                        column_config={
                            'shares': st.column_config.NumberColumn(t('columns.shares'), format="%.0f"),
                            'cost_per_share': st.column_config.NumberColumn(t('overview.metrics.cost_per_share_auto'), format="%.2f", help=t('stock.form.cost_per_share_formula')),
                            'total_cost': st.column_config.NumberColumn(t('columns.total_cost'), format="%.0f"),
                            'base_date': st.column_config.TextColumn(t('columns.base_date')),
                        },
                        key='stock_init_holdings_editor'
                    )

                    # 儲存編輯和刪除
                    action_col1, action_col2 = st.columns(2)
                    with action_col1:
                        if st.button("💾 儲存所有變更", key='stock_save_init_edits'):
                            update_count = 0
                            for idx, row in edited_init.iterrows():
                                original_row = filtered_init.iloc[idx] if idx < len(filtered_init) else None
                                if original_row is not None:
                                    # 檢查是否有變更
                                    changed = False
                                    for col in ['institution', 'shares', 'total_cost', 'base_date']:
                                        if col in row and col in original_row:
                                            if str(row[col]) != str(original_row[col]):
                                                changed = True
                                                break

                                    if changed:
                                        try:
                                            # 自動計算成本單價
                                            calc_cost_per = row['total_cost'] / row['shares'] if row['shares'] > 0 else 0
                                            # 使用 save_initial_holding 更新（INSERT OR REPLACE）
                                            save_initial_holding({
                                                'name': row['name'],
                                                'code': row['code'],
                                                'stock_name': row['stock_name'],
                                                'institution': row.get('institution', ''),
                                                'currency': original_row.get('currency', '臺幣'),
                                                'shares': row['shares'],
                                                'cost_per_share': calc_cost_per,
                                                'total_cost': row['total_cost'],
                                                'base_date': row['base_date']
                                            })
                                            update_count += 1
                                        except Exception as e:
                                            st.error(f"更新 {row['code']} 失敗: {e}")

                            if update_count > 0:
                                st.success(f"✅ 已更新 {update_count} 筆記錄")
                                cached_load_stock_transactions.clear()
                                cached_load_stock_metadata.clear()
                                st.rerun()
                            else:
                                st.info(t('messages.info.no_changes_detected'))

                    with action_col2:
                        # 刪除功能
                        del_options = [f"{row['name']} - {row['stock_name']} ({row['code']})" for _, row in filtered_init.iterrows()]
                        if del_options:
                            del_select = st.selectbox("選擇要刪除的記錄", del_options, key='stock_del_init_select')
                            if st.button("🗑️ 刪除選中記錄", key='stock_del_init_btn'):
                                # 解析選擇
                                del_name = del_select.split(' - ')[0]
                                del_code = del_select.split('(')[-1].replace(')', '')
                                delete_initial_holding(del_name, del_code)
                                st.success(t('messages.success.deleted'))
                                cached_load_stock_transactions.clear()
                                cached_load_stock_metadata.clear()
                                st.rerun()


# ==================== 定期定額 Tab ====================

def show_recurring_investment_tab(config):
    """定期定額管理 Tab"""
    from constants import RecurringFrequency, RecurringPlanStatus

    st.subheader(f"🔄 {t('stock.recurring.title')}")

    # 載入資料
    all_plans = cached_load_recurring_plans(include_inactive=True)
    all_assets = cached_load_asset_metadata(include_closed=False)
    bank_id_to_name = {}  # used in plan details display and execution records below
    if not all_assets.empty:
        for _, a in all_assets.iterrows():
            bank_id_to_name[int(a['id'])] = f"{a['institution']} {a['type']}（{a['name']}）"
    active_plans = all_plans[all_plans['status'] == '啟用'] if not all_plans.empty else pd.DataFrame()
    today_str = datetime.now().strftime('%Y-%m-%d')
    due_plans = get_due_recurring_plans(today_str) if not active_plans.empty else []

    # ---------- A. 頂部指標列 ----------
    m1, m2, m3, m4 = st.columns(4)
    with m1:
        st.metric(t('stock.recurring.metrics.active_plans'),
                  len(active_plans) if not active_plans.empty else 0)
    with m2:
        monthly_est = 0
        if not active_plans.empty:
            for _, p in active_plans.iterrows():
                amt = p['amount_per_purchase']
                if p['frequency'] == '每週':
                    monthly_est += amt * 4
                elif p['frequency'] == '每季':
                    monthly_est += amt / 3
                else:
                    monthly_est += amt
        st.metric(t('stock.recurring.metrics.monthly_estimate'), f"${monthly_est:,.0f}")
    with m3:
        total_invested = 0
        if not all_plans.empty:
            for _, p in all_plans.iterrows():
                summary = get_recurring_plan_summary(p['id'])
                total_invested += summary.get('total_invested', 0) or 0
        st.metric(t('stock.recurring.metrics.total_invested'), f"${total_invested:,.0f}")
    with m4:
        st.metric(t('stock.recurring.metrics.due_today'), len(due_plans))

    st.divider()

    # ---------- B. 計畫列表 ----------
    st.subheader(f"📋 {t('stock.recurring.plan_list')}")

    if all_plans.empty:
        st.info(t('stock.recurring.no_plans'))
    else:
        # 狀態篩選
        status_filter = st.selectbox(
            t('common.status'), ['全部', '啟用', '暫停', '結清'],
            key='recurring_status_filter')
        filtered_plans = all_plans
        if status_filter != '全部':
            filtered_plans = all_plans[all_plans['status'] == status_filter]

        if filtered_plans.empty:
            st.info(t('stock.recurring.no_plans'))
        else:
            for _, plan in filtered_plans.iterrows():
                plan_id = plan['id']
                status_icon = {'啟用': '🟢', '暫停': '⏸️', '結清': '🔴'}.get(plan['status'], '⚪')
                with st.expander(
                    f"{status_icon} {plan['stock_name']} ({plan['code']}) — {plan['name']} | "
                    f"{plan['frequency']}${plan['amount_per_purchase']:,.0f} | "
                    f"{t('common.status')}: {plan['status']}"
                ):
                    # 計畫詳情
                    c1, c2, c3, c4 = st.columns(4)
                    with c1:
                        st.write(f"**{t('stock.form.broker')}:** {plan['institution'] or '-'}")
                        st.write(f"**{t('stock.recurring.form.frequency')}:** {plan['frequency']}")
                        days_display = plan.get('purchase_days') or str(plan.get('purchase_day', '-'))
                        st.write(f"**{t('stock.recurring.form.purchase_day')}:** {days_display} 日")
                        bank_id = plan.get('linked_bank_id')
                        bank_id = int(bank_id) if bank_id and pd.notna(bank_id) else None
                        bank_display = bank_id_to_name.get(bank_id, f'ID:{bank_id}') if bank_id else '未連接'
                        st.write(f"**連接銀行:** {bank_display}")
                    with c2:
                        st.write(f"**{t('stock.recurring.form.amount')}:** ${plan['amount_per_purchase']:,.0f}")
                        st.write(f"**{t('common.currency')}:** {plan['currency']}")
                        fee_desc = f"{plan['fee_rate']*100:.4f}%"
                        if plan['fee_discount'] < 1:
                            fee_desc += f" × {plan['fee_discount']}"
                        st.write(f"**{t('stock.recurring.form.fee_rate')}:** {fee_desc}")
                    with c3:
                        st.write(f"**{t('stock.recurring.form.start_date')}:** {plan['start_date']}")
                        st.write(f"**{t('stock.recurring.form.end_date')}:** {plan['end_date'] or '-'}")
                        st.write(f"**下次執行:** {plan['next_execution_date'] or '-'}")
                    with c4:
                        st.write(f"**上次執行:** {plan['last_executed_date'] or '-'}")
                        if plan.get('notes'):
                            st.write(f"**{t('common.remark_optional')}:** {plan['notes']}")

                    # 統計摘要
                    summary = get_recurring_plan_summary(plan_id)
                    if summary and summary.get('executed_count', 0) > 0:
                        s1, s2, s3, s4 = st.columns(4)
                        with s1:
                            st.metric("累計執行", f"{summary['executed_count']}次")
                        with s2:
                            st.metric("累計投入", f"${summary['total_invested']:,.0f}")
                        with s3:
                            st.metric("累計股數", f"{summary['total_shares']:,.2f}")
                        with s4:
                            avg_p = summary.get('avg_price', 0)
                            st.metric("平均成本", f"${avg_p:,.2f}" if avg_p else "-")

                    # 操作按鈕
                    st.divider()
                    btn_cols = st.columns(5)
                    with btn_cols[0]:
                        if plan['status'] == '啟用':
                            if st.button(f"⏸️ {t('stock.recurring.actions.pause')}",
                                         key=f'pause_{plan_id}'):
                                pause_recurring_plan(plan_id)
                                clear_recurring_cache()
                                st.success(t('stock.recurring.messages.plan_paused'))
                                st.rerun()
                        elif plan['status'] == '暫停':
                            if st.button(f"▶️ {t('stock.recurring.actions.resume')}",
                                         key=f'resume_{plan_id}'):
                                resume_recurring_plan(plan_id)
                                clear_recurring_cache()
                                st.success(t('stock.recurring.messages.plan_resumed'))
                                st.rerun()
                    with btn_cols[1]:
                        if plan['status'] != '結清':
                            if st.button(f"🔴 {t('stock.recurring.actions.close')}",
                                         key=f'close_{plan_id}'):
                                close_recurring_plan(plan_id)
                                clear_recurring_cache()
                                st.success(t('stock.recurring.messages.plan_closed'))
                                st.rerun()
                    with btn_cols[2]:
                        if plan['status'] == '啟用':
                            if st.button(f"⚡ {t('stock.recurring.actions.execute_now')}",
                                         key=f'exec_{plan_id}'):
                                result = execute_recurring_plan(plan_id, today_str)
                                clear_recurring_cache()
                                cached_load_stock_transactions.clear()
                                if result['success']:
                                    st.success(f"✅ {result['message']}")
                                else:
                                    st.warning(f"⚠️ {result['message']}")
                                st.rerun()
                    with btn_cols[3]:
                        if plan['status'] != '結清':
                            if st.button(f"✏️ {t('stock.recurring.actions.edit')}",
                                         key=f'edit_{plan_id}'):
                                st.session_state[f'editing_plan_{plan_id}'] = True
                    with btn_cols[4]:
                        if st.button(f"🗑️ {t('stock.recurring.actions.delete')}",
                                     key=f'del_{plan_id}'):
                            st.session_state[f'confirm_del_plan_{plan_id}'] = True

                    # 修改表單
                    if st.session_state.get(f'editing_plan_{plan_id}', False):
                        st.divider()
                        st.markdown(f"**✏️ {t('stock.recurring.actions.edit')}**")
                        with st.form(f"edit_recurring_form_{plan_id}"):
                            ec1, ec2, ec3 = st.columns(3)
                            with ec1:
                                brokers = cached_get_person_brokers(plan['name']) if plan['name'] else []
                                broker_list = brokers if brokers else ['']
                                ep_institution = st.selectbox(
                                    t('stock.form.broker'),
                                    broker_list,
                                    index=broker_list.index(plan['institution']) if plan['institution'] in broker_list else 0,
                                    key=f'ep_institution_{plan_id}')
                                ep_freq = st.selectbox(
                                    t('stock.recurring.form.frequency'),
                                    [RecurringFrequency.MONTHLY, RecurringFrequency.WEEKLY, RecurringFrequency.QUARTERLY],
                                    index=[RecurringFrequency.MONTHLY, RecurringFrequency.WEEKLY, RecurringFrequency.QUARTERLY].index(plan['frequency']),
                                    key=f'ep_freq_{plan_id}')
                            with ec2:
                                ep_day = st.number_input(
                                    t('stock.recurring.form.day_of_week') if plan['frequency'] == RecurringFrequency.WEEKLY else t('stock.recurring.form.day_of_month'),
                                    min_value=1, max_value=7 if plan['frequency'] == RecurringFrequency.WEEKLY else 28,
                                    value=int(plan['purchase_day']),
                                    key=f'ep_day_{plan_id}')
                                ep_amount = st.number_input(
                                    t('stock.recurring.form.amount'),
                                    min_value=100.0, value=float(plan['amount_per_purchase']),
                                    step=1000.0, key=f'ep_amount_{plan_id}')
                            with ec3:
                                ep_fee_rate = st.number_input(
                                    t('stock.recurring.form.fee_rate'),
                                    min_value=0.0, max_value=0.01, value=float(plan['fee_rate']),
                                    step=0.0001, format="%.6f", key=f'ep_fee_rate_{plan_id}')
                                ep_fee_discount = st.number_input(
                                    t('stock.recurring.form.fee_discount'),
                                    min_value=0.0, max_value=1.0, value=float(plan['fee_discount']),
                                    step=0.1, format="%.1f", key=f'ep_fee_discount_{plan_id}')
                                ep_fee_min = st.number_input(
                                    t('stock.recurring.form.fee_minimum'),
                                    min_value=0.0, value=float(plan['fee_minimum']),
                                    step=1.0, key=f'ep_fee_min_{plan_id}')

                            ed1, ed2 = st.columns(2)
                            with ed1:
                                from datetime import date as _date
                                ep_start = st.date_input(
                                    t('stock.recurring.form.start_date'),
                                    value=_date.fromisoformat(plan['start_date']),
                                    key=f'ep_start_{plan_id}')
                            with ed2:
                                ep_has_end = st.checkbox(
                                    t('stock.recurring.form.end_date'),
                                    value=bool(plan.get('end_date')),
                                    key=f'ep_has_end_{plan_id}')
                                ep_end = None
                                if ep_has_end:
                                    ep_end = st.date_input(
                                        "",
                                        value=_date.fromisoformat(plan['end_date']) if plan.get('end_date') else _date.today(),
                                        key=f'ep_end_{plan_id}')

                            ep_r5c1, ep_r5c2 = st.columns(2)
                            with ep_r5c1:
                                ep_person_banks = all_assets[all_assets['name'] == plan['name']] if not all_assets.empty else pd.DataFrame()
                                ep_bank_ids = [None] + ep_person_banks['id'].tolist()
                                ep_bank_labels = ['不連接'] + [
                                    f"{row['institution']} {row['type']}（#{int(row['id'])}）"
                                    for _, row in ep_person_banks.iterrows()
                                ]
                                current_bank_id = plan.get('linked_bank_id')
                                current_bank_id = int(current_bank_id) if current_bank_id and pd.notna(current_bank_id) else None
                                ep_bank_default_idx = (ep_bank_ids.index(current_bank_id)
                                                       if current_bank_id in ep_bank_ids else 0)
                                ep_bank_idx = st.selectbox(
                                    '連接銀行', range(len(ep_bank_labels)),
                                    format_func=lambda i: ep_bank_labels[i],
                                    index=ep_bank_default_idx,
                                    key=f'ep_bank_{plan_id}')
                                ep_bank_id = ep_bank_ids[ep_bank_idx]
                            with ep_r5c2:
                                ep_notes = st.text_input(
                                    t('common.remark_optional'),
                                    value=plan.get('notes') or '',
                                    key=f'ep_notes_{plan_id}')

                            save_col, cancel_col = st.columns(2)
                            with save_col:
                                ep_submitted = st.form_submit_button(f"💾 {t('common.save')}")
                            with cancel_col:
                                ep_cancelled = st.form_submit_button(f"❌ {t('common.cancel')}")

                            if ep_submitted:
                                update_data = {
                                    'institution': ep_institution or '',
                                    'frequency': ep_freq,
                                    'purchase_day': ep_day,
                                    'amount_per_purchase': ep_amount,
                                    'fee_rate': ep_fee_rate,
                                    'fee_discount': ep_fee_discount,
                                    'fee_minimum': ep_fee_min,
                                    'start_date': ep_start.strftime('%Y-%m-%d'),
                                    'end_date': ep_end.strftime('%Y-%m-%d') if ep_end else None,
                                    'notes': ep_notes,
                                    'linked_bank_id': ep_bank_id,
                                }
                                update_recurring_plan(plan_id, update_data)
                                clear_recurring_cache()
                                st.session_state.pop(f'editing_plan_{plan_id}', None)
                                st.success(t('stock.recurring.messages.plan_updated'))
                                st.rerun()
                            if ep_cancelled:
                                st.session_state.pop(f'editing_plan_{plan_id}', None)
                                st.rerun()

                    # 刪除確認
                    if st.session_state.get(f'confirm_del_plan_{plan_id}', False):
                        st.warning(t('stock.recurring.actions.confirm_delete'))
                        cc1, cc2 = st.columns(2)
                        with cc1:
                            if st.button("確認刪除", key=f'confirm_del_yes_{plan_id}'):
                                delete_recurring_plan(plan_id)
                                clear_recurring_cache()
                                st.session_state.pop(f'confirm_del_plan_{plan_id}', None)
                                st.success(t('stock.recurring.messages.plan_deleted'))
                                st.rerun()
                        with cc2:
                            if st.button("取消", key=f'confirm_del_no_{plan_id}'):
                                st.session_state.pop(f'confirm_del_plan_{plan_id}', None)
                                st.rerun()

    st.divider()

    # ---------- C. 新增計畫表單 ----------
    with st.expander(f"➕ {t('stock.recurring.add_new')}", expanded=False):
        stock_meta = cached_load_stock_metadata(include_closed=False)
        if stock_meta.empty:
            st.warning(t('stock.messages.no_stocks'))
        else:
            with st.form("recurring_plan_form"):
                # Row 1: 姓名 | 股票 | 券商
                r1c1, r1c2, r1c3 = st.columns(3)
                with r1c1:
                    rp_name = st.selectbox(t('common.name'),
                                           cached_get_system_user_names(),
                                           key='rp_name')
                with r1c2:
                    stock_options = [
                        f"{row['stock_name']} ({row['code']})"
                        for _, row in stock_meta.iterrows()
                    ]
                    rp_stock = st.selectbox(t('stock.form.stock_name'),
                                           stock_options, key='rp_stock')
                with r1c3:
                    brokers = cached_get_person_brokers(rp_name) if rp_name else []
                    broker_list = brokers if brokers else ['']
                    rp_institution = st.selectbox(t('stock.form.broker'),
                                                  broker_list, key='rp_institution')

                # Row 2: 頻率 | 扣款日 | 每次金額
                r2c1, r2c2, r2c3 = st.columns(3)
                with r2c1:
                    freq_options = [RecurringFrequency.MONTHLY,
                                    RecurringFrequency.WEEKLY,
                                    RecurringFrequency.QUARTERLY]
                    rp_freq = st.selectbox(t('stock.recurring.form.frequency'),
                                           freq_options, key='rp_freq')
                with r2c2:
                    if rp_freq == RecurringFrequency.WEEKLY:
                        rp_day = st.number_input(
                            t('stock.recurring.form.day_of_week'),
                            min_value=1, max_value=7, value=1,
                            help="1=週一, 7=週日", key='rp_day')
                        rp_purchase_days = str(rp_day)
                    else:
                        selected_days = st.multiselect(
                            t('stock.recurring.form.day_of_month'),
                            options=list(range(1, 29)),
                            default=[1],
                            help="可多選，每個日期各自執行一次全額",
                            key='rp_days_multi')
                        rp_purchase_days = ','.join(str(d) for d in sorted(selected_days)) if selected_days else '1'
                        rp_day = sorted(selected_days)[0] if selected_days else 1
                with r2c3:
                    rp_amount = st.number_input(t('stock.recurring.form.amount'),
                                                min_value=100.0, value=3000.0,
                                                step=1000.0, key='rp_amount')

                # Row 3: 幣種 | 開始日期 | 結束日期
                r3c1, r3c2, r3c3 = st.columns(3)
                with r3c1:
                    rp_currency = st.selectbox(t('common.currency'),
                                               list(CURRENCY_CODES.keys()),
                                               key='rp_currency')
                with r3c2:
                    rp_start = st.date_input(t('stock.recurring.form.start_date'),
                                             value=datetime.now(), key='rp_start')
                with r3c3:
                    rp_has_end = st.checkbox(t('stock.recurring.form.end_date'),
                                             key='rp_has_end')
                    rp_end = None
                    if rp_has_end:
                        rp_end = st.date_input("", key='rp_end_date')

                # Row 4: 手續費率 | 折扣 | 最低手續費
                r4c1, r4c2, r4c3 = st.columns(3)
                with r4c1:
                    rp_fee_rate = st.number_input(
                        t('stock.recurring.form.fee_rate'),
                        min_value=0.0, max_value=0.01, value=0.001425,
                        step=0.0001, format="%.6f", key='rp_fee_rate')
                with r4c2:
                    rp_fee_discount = st.number_input(
                        t('stock.recurring.form.fee_discount'),
                        min_value=0.0, max_value=1.0, value=1.0,
                        step=0.1, format="%.1f",
                        help="例如 0.6 = 6折", key='rp_fee_discount')
                with r4c3:
                    rp_fee_min = st.number_input(
                        t('stock.recurring.form.fee_minimum'),
                        min_value=0.0, value=20.0, step=1.0, key='rp_fee_min')

                # Row 5: 連接銀行 | 備註
                r5c1, r5c2 = st.columns(2)
                with r5c1:
                    person_banks = all_assets[all_assets['name'] == rp_name] if not all_assets.empty else pd.DataFrame()
                    bank_ids = [None] + person_banks['id'].tolist()
                    bank_labels = ['不連接'] + [
                        f"{row['institution']} {row['type']}（#{int(row['id'])}）"
                        for _, row in person_banks.iterrows()
                    ]
                    rp_bank_idx = st.selectbox('連接銀行', range(len(bank_labels)),
                                               format_func=lambda i: bank_labels[i],
                                               key='rp_bank')
                    rp_bank_id = bank_ids[rp_bank_idx]
                with r5c2:
                    rp_notes = st.text_input(t('common.remark_optional'), key='rp_notes')

                submitted = st.form_submit_button(f"💾 {t('stock.recurring.add_new')}")
                if submitted:
                    # 解析股票代碼和名稱
                    selected_stock_name = rp_stock.split(' (')[0]
                    selected_code = rp_stock.split('(')[-1].replace(')', '')

                    plan_data = {
                        'name': rp_name,
                        'code': selected_code,
                        'stock_name': selected_stock_name,
                        'institution': rp_institution or '',
                        'frequency': rp_freq,
                        'purchase_day': rp_day,
                        'purchase_days': rp_purchase_days,
                        'amount_per_purchase': rp_amount,
                        'currency': rp_currency,
                        'fee_rate': rp_fee_rate,
                        'fee_discount': rp_fee_discount,
                        'fee_minimum': rp_fee_min,
                        'start_date': rp_start.strftime('%Y-%m-%d'),
                        'end_date': rp_end.strftime('%Y-%m-%d') if rp_end else None,
                        'notes': rp_notes,
                        'linked_bank_id': rp_bank_id,
                    }

                    # 檢查同 user+stock 是否已有啟用/暫停計畫
                    existing = all_plans[
                        (all_plans['name'] == rp_name) &
                        (all_plans['code'] == selected_code) &
                        (all_plans['status'].isin(['啟用', '暫停']))
                    ]
                    if not existing.empty:
                        st.error(f"⚠️ {rp_name} 的 {selected_stock_name}（{selected_code}）已有定期定額計畫，請先結清或刪除現有計畫再新增。")
                    else:
                        save_recurring_plan(plan_data)
                        clear_recurring_cache()
                        st.success(f"✅ {t('stock.recurring.messages.plan_saved')}")
                        st.rerun()

    # ---------- D. 執行記錄 ----------
    with st.expander(f"📜 {t('stock.recurring.execution_log')}", expanded=False):
        # 篩選
        exec_plan_filter = None
        if not all_plans.empty:
            plan_options = ['全部'] + [
                f"{row['stock_name']} ({row['code']}) - {row['name']}"
                for _, row in all_plans.iterrows()
            ]
            plan_ids = [None] + all_plans['id'].tolist()
            selected_plan_idx = st.selectbox(
                t('stock.recurring.plan_list'), plan_options,
                key='exec_plan_filter')
            idx = plan_options.index(selected_plan_idx)
            exec_plan_filter = plan_ids[idx]

        executions = cached_load_recurring_executions(plan_id=exec_plan_filter)
        if executions.empty:
            st.info(t('stock.recurring.no_executions'))
        else:
            # 狀態顏色標記
            display_df = executions[['execution_date', 'code', 'stock_name', 'status',
                                      'shares', 'price', 'amount', 'fee', 'error_message', 'linked_bank_id']].copy()
            display_df['扣款銀行'] = display_df['linked_bank_id'].apply(
                lambda bid: bank_id_to_name.get(int(bid), f'ID:{int(bid)}') if pd.notna(bid) and bid else '未連接'
            )
            display_df = display_df.drop(columns=['linked_bank_id'])
            display_df.columns = ['日期', '代號', '股票', '狀態', '股數', '價格',
                                  '金額', '手續費', '備註', '扣款銀行']
            st.dataframe(display_df, width='stretch', hide_index=True)


# ==================== 負債管理 ====================
