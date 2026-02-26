# -*- coding: utf-8 -*-
"""Analysis pages - stock analysis, combined asset analysis, distribution, net worth trend, diff analysis."""

import streamlit as st
import pandas as pd
import json
import gc
from datetime import datetime, timedelta
import plotly.express as px
import plotly.graph_objects as go
from plotly.subplots import make_subplots

from i18n import t, get_current_language, translate_columns, get_column_name
from db_operations import (
    load_config, save_config, get_rate_for_date,
    load_asset_metadata, load_stock_metadata, load_stock_transactions,
    load_daily_prices, get_closing_price, get_closing_prices_batch, get_latest_closing_price,
    calculate_holdings_at_date, calculate_all_holdings_at_date, calculate_all_assets_at_date,
    get_or_calculate_holdings, has_holdings_snapshot, load_holdings_snapshot,
    save_holdings_snapshot, save_asset_snapshot,
    has_asset_snapshot, load_asset_snapshot,
    get_earliest_record_date, get_existing_snapshot_dates,
    get_missing_snapshot_dates, batch_calculate_snapshots,
    load_stock_tags, load_stock_tags_by_category, get_stock_tags, get_all_stock_tags_mapping,
    calculate_holdings_by_tag_at_date, calculate_holdings_time_series_by_tag, get_holdings_detail_by_tag,
    load_personal_loans, get_loan_summary, get_loan_summary_at_date,
    get_total_liabilities_by_date, get_unpaid_credit_card_total,
    get_liability_snapshot_by_date,
    get_holding_linked_bank,
    get_diff_notes_dict, save_diff_note,
    get_system_user_names, get_system_user_names_with_all,
    CURRENCY_CODES,
)
from cache import (
    cached_load_stock_metadata,
    cached_load_stock_transactions,
    cached_load_daily_prices,
    cached_get_closing_price,
    cached_get_closing_prices_batch,
    cached_get_all_stock_tags_mapping,
    cached_get_stock_tags,
    cached_load_stock_tags,
    cached_load_stock_tags_by_category,
    cached_get_system_user_names,
    cached_get_system_user_names_with_all,
    cached_load_personal_loans,
    cached_calculate_all_assets_at_date,
    cached_calculate_all_holdings_at_date,
    cached_get_groups_with_members,
)
from components.helpers import format_amount_short, format_amount_for_chart, sanitize_html_text, sanitize_color
from utils import apply_filter, apply_filters, to_name_filter, get_holder_names

def create_tag_stacked_area_chart(df, date_col='date', value_col='台幣市值',
                                   tag_col='tag_name', color_col='color'):
    """
    建立標籤市值趨勢堆叠面積圖

    Args:
        df: 時間序列 DataFrame
        date_col: 日期欄位名稱
        value_col: 數值欄位名稱
        tag_col: 標籤欄位名稱
        color_col: 顏色欄位名稱

    Returns:
        Plotly Figure
    """
    if df.empty:
        return None

    # 建立顏色映射
    color_map = dict(zip(df[tag_col], df[color_col]))

    # 轉換為寬格式以便堆叠
    pivot_df = df.pivot_table(
        index=date_col,
        columns=tag_col,
        values=value_col,
        aggfunc='sum'
    ).fillna(0)

    # 按最後日期的市值排序標籤（從下到上，較大的在下）
    last_values = pivot_df.iloc[-1].sort_values(ascending=True)
    ordered_tags = last_values.index.tolist()
    pivot_df = pivot_df[ordered_tags]

    fig = go.Figure()

    for tag_name in ordered_tags:
        color = color_map.get(tag_name, '#6c757d')
        fig.add_trace(go.Scatter(
            x=pivot_df.index,
            y=pivot_df[tag_name],
            name=tag_name,
            mode='lines',
            line=dict(width=0.5, color=color),
            fill='tonexty',
            fillcolor=color,
            stackgroup='one',
            hovertemplate=f'{tag_name}<br>日期: %{{x}}<br>市值: NT$ %{{y:,.0f}}<extra></extra>'
        ))

    fig.update_layout(
        title='標籤市值趨勢（堆叠面積圖）',
        xaxis_title='date',
        yaxis_title='市值 (NT$)',
        hovermode='x unified',
        legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='right', x=1),
        yaxis=dict(tickformat=',')
    )

    return fig


def create_tag_pnl_comparison_chart(df, date_col='date', pnl_rate_col='盈虧率',
                                     tag_col='tag_name', color_col='color'):
    """
    建立標籤盈虧率對比多線折線圖

    Args:
        df: 時間序列 DataFrame
        date_col: 日期欄位名稱
        pnl_rate_col: 盈虧率欄位名稱
        tag_col: 標籤欄位名稱
        color_col: 顏色欄位名稱

    Returns:
        Plotly Figure
    """
    if df.empty:
        return None

    # 建立顏色映射
    color_map = dict(zip(df[tag_col], df[color_col]))

    # 轉換為寬格式
    pivot_df = df.pivot_table(
        index=date_col,
        columns=tag_col,
        values=pnl_rate_col,
        aggfunc='mean'
    ).fillna(0)

    fig = go.Figure()

    for tag_name in pivot_df.columns:
        color = color_map.get(tag_name, '#6c757d')
        fig.add_trace(go.Scatter(
            x=pivot_df.index,
            y=pivot_df[tag_name],
            name=tag_name,
            mode='lines+markers',
            line=dict(width=2, color=color),
            marker=dict(size=6, color=color),
            hovertemplate=f'{tag_name}<br>日期: %{{x}}<br>盈虧率: %{{y:+.2f}}%<extra></extra>'
        ))

    # 添加零線
    fig.add_hline(y=0, line_dash='dash', line_color='gray', opacity=0.5)

    fig.update_layout(
        title='標籤盈虧率對比（多線折線圖）',
        xaxis_title='date',
        yaxis_title='盈虧率 (%)',
        hovermode='x unified',
        legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='right', x=1),
        yaxis=dict(ticksuffix='%')
    )

    return fig


def create_tag_percentage_area_chart(df, date_col='date', value_col='台幣市值',
                                      tag_col='tag_name', color_col='color'):
    """
    建立標籤占比變化百分比堆叠圖

    Args:
        df: 時間序列 DataFrame
        date_col: 日期欄位名稱
        value_col: 數值欄位名稱
        tag_col: 標籤欄位名稱
        color_col: 顏色欄位名稱

    Returns:
        Plotly Figure
    """
    if df.empty:
        return None

    # 建立顏色映射
    color_map = dict(zip(df[tag_col], df[color_col]))

    # 轉換為寬格式
    pivot_df = df.pivot_table(
        index=date_col,
        columns=tag_col,
        values=value_col,
        aggfunc='sum'
    ).fillna(0)

    # 計算百分比
    row_sums = pivot_df.sum(axis=1)
    pct_df = pivot_df.div(row_sums, axis=0) * 100

    # 按最後日期的占比排序標籤（從下到上，較大的在下）
    last_values = pct_df.iloc[-1].sort_values(ascending=True)
    ordered_tags = last_values.index.tolist()
    pct_df = pct_df[ordered_tags]

    fig = go.Figure()

    for tag_name in ordered_tags:
        color = color_map.get(tag_name, '#6c757d')
        fig.add_trace(go.Scatter(
            x=pct_df.index,
            y=pct_df[tag_name],
            name=tag_name,
            mode='lines',
            line=dict(width=0.5, color=color),
            fill='tonexty',
            fillcolor=color,
            stackgroup='one',
            groupnorm='percent',
            hovertemplate=f'{tag_name}<br>日期: %{{x}}<br>占比: %{{y:.1f}}%<extra></extra>'
        ))

    fig.update_layout(
        title='標籤占比變化（百分比堆叠圖）',
        xaxis_title='date',
        yaxis_title='占比 (%)',
        hovermode='x unified',
        legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='right', x=1),
        yaxis=dict(ticksuffix='%', range=[0, 100])
    )

    return fig


def create_tag_cost_value_chart(df, date_col='date', cost_col='台幣成本',
                                 value_col='台幣市值', tag_col='tag_name', color_col='color'):
    """
    建立標籤成本 vs 市值對比圖（雙堆叠面積圖）

    Args:
        df: 時間序列 DataFrame
        date_col: 日期欄位名稱
        cost_col: 成本欄位名稱
        value_col: 市值欄位名稱
        tag_col: 標籤欄位名稱
        color_col: 顏色欄位名稱

    Returns:
        Plotly Figure
    """
    if df.empty:
        return None

    # 建立顏色映射
    color_map = dict(zip(df[tag_col], df[color_col]))

    # 計算每個日期的總成本和總市值
    daily_totals = df.groupby(date_col).agg({
        cost_col: 'sum',
        value_col: 'sum'
    }).reset_index()

    daily_totals['盈虧'] = daily_totals[value_col] - daily_totals[cost_col]
    daily_totals['盈虧率'] = (daily_totals['盈虧'] / daily_totals[cost_col] * 100).fillna(0)

    fig = make_subplots(
        rows=2, cols=2,
        subplot_titles=('總成本 vs 總市值', '成本趨勢（按標籤）', '市值趨勢（按標籤）', '盈虧金額 & 盈虧率'),
        specs=[[{}, {}], [{}, {"secondary_y": True}]]
    )

    # 1. 總成本 vs 總市值折線圖
    fig.add_trace(
        go.Scatter(x=daily_totals[date_col], y=daily_totals[cost_col],
                   name=t('columns.total_cost'), mode='lines+markers',
                   line=dict(color='orange', width=2),
                   hovertemplate=f"{t('columns.total_cost')}: NT$ %{{y:,.0f}}<extra></extra>"),
        row=1, col=1
    )
    fig.add_trace(
        go.Scatter(x=daily_totals[date_col], y=daily_totals[value_col],
                   name=t('columns.market_value'), mode='lines+markers',
                   line=dict(color='blue', width=2),
                   hovertemplate=f"{t('columns.market_value')}: NT$ %{{y:,.0f}}<extra></extra>"),
        row=1, col=1
    )

    # 2. 成本趨勢（按標籤堆叠）
    pivot_cost = df.pivot_table(
        index=date_col, columns=tag_col, values=cost_col, aggfunc='sum'
    ).fillna(0)

    # 按最後日期的成本排序
    last_cost = pivot_cost.iloc[-1].sort_values(ascending=True)
    ordered_tags = last_cost.index.tolist()
    pivot_cost = pivot_cost[ordered_tags]

    for tag_name in ordered_tags:
        color = color_map.get(tag_name, '#6c757d')
        fig.add_trace(
            go.Scatter(x=pivot_cost.index, y=pivot_cost[tag_name],
                       name=tag_name, mode='lines', line=dict(width=0.5, color=color),
                       fill='tonexty', fillcolor=color, stackgroup='cost',
                       showlegend=False,
                       hovertemplate=f'{tag_name}<br>成本: NT$ %{{y:,.0f}}<extra></extra>'),
            row=1, col=2
        )

    # 3. 市值趨勢（按標籤堆叠）
    pivot_value = df.pivot_table(
        index=date_col, columns=tag_col, values=value_col, aggfunc='sum'
    ).fillna(0)
    pivot_value = pivot_value[ordered_tags]

    for tag_name in ordered_tags:
        color = color_map.get(tag_name, '#6c757d')
        fig.add_trace(
            go.Scatter(x=pivot_value.index, y=pivot_value[tag_name],
                       name=tag_name, mode='lines', line=dict(width=0.5, color=color),
                       fill='tonexty', fillcolor=color, stackgroup='value',
                       showlegend=False,
                       hovertemplate=f'{tag_name}<br>市值: NT$ %{{y:,.0f}}<extra></extra>'),
            row=2, col=1
        )

    # 4. 盈虧金額 + 盈虧率
    pnl_colors = ['red' if x >= 0 else 'green' for x in daily_totals['盈虧']]
    fig.add_trace(
        go.Bar(x=daily_totals[date_col], y=daily_totals['盈虧'],
               name='盈虧金額', marker_color=pnl_colors, opacity=0.7,
               hovertemplate='盈虧: NT$ %{y:+,.0f}<extra></extra>'),
        row=2, col=2, secondary_y=False
    )
    fig.add_trace(
        go.Scatter(x=daily_totals[date_col], y=daily_totals['盈虧率'],
                   name='盈虧率', mode='lines+markers',
                   line=dict(color='purple', width=2),
                   marker=dict(size=6),
                   hovertemplate='盈虧率: %{y:+.2f}%<extra></extra>'),
        row=2, col=2, secondary_y=True
    )

    fig.update_yaxes(tickformat=',', row=1, col=1)
    fig.update_yaxes(tickformat=',', row=1, col=2)
    fig.update_yaxes(tickformat=',', row=2, col=1)
    fig.update_yaxes(title_text="盈虧金額", tickformat=',', row=2, col=2, secondary_y=False)
    fig.update_yaxes(title_text="盈虧率(%)", ticksuffix="%", row=2, col=2, secondary_y=True)

    fig.update_layout(
        title='標籤成本 vs 市值趨勢',
        height=600,
        showlegend=True,
        legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='right', x=1),
        hovermode='x unified'
    )

    return fig


def create_single_tag_time_series_chart(df, tag_name, color):
    """
    建立單一標籤的時間序列分析圖

    Args:
        df: 該標籤的時間序列 DataFrame
        tag_name: 標籤名稱
        color: 標籤顏色

    Returns:
        Plotly Figure
    """
    if df.empty or len(df) < 2:
        return None

    fig = make_subplots(
        rows=2, cols=2,
        subplot_titles=('成本 vs 市值', '市值變化', '盈虧金額', '盈虧率'),
        specs=[[{}, {}], [{}, {}]]
    )

    # 1. 成本 vs 市值
    fig.add_trace(
        go.Scatter(x=df['date'], y=df['台幣成本'],
                   name='cost', mode='lines+markers',
                   line=dict(color='orange', width=2)),
        row=1, col=1
    )
    fig.add_trace(
        go.Scatter(x=df['date'], y=df['台幣市值'],
                   name='market_value', mode='lines+markers',
                   line=dict(color=color, width=2)),
        row=1, col=1
    )

    # 2. 市值變化（填充區域）
    fig.add_trace(
        go.Scatter(x=df['date'], y=df['台幣市值'],
                   name='market_value', mode='lines', fill='tozeroy',
                   line=dict(color=color), fillcolor=color,
                   showlegend=False),
        row=1, col=2
    )

    # 3. 盈虧金額
    pnl_colors = ['red' if x >= 0 else 'green' for x in df['盈虧']]
    fig.add_trace(
        go.Bar(x=df['date'], y=df['盈虧'],
               name='盈虧', marker_color=pnl_colors, opacity=0.7,
               showlegend=False),
        row=2, col=1
    )

    # 4. 盈虧率
    fig.add_trace(
        go.Scatter(x=df['date'], y=df['盈虧率'],
                   name='盈虧率', mode='lines+markers',
                   line=dict(color='purple', width=2),
                   showlegend=False),
        row=2, col=2
    )
    fig.add_hline(y=0, line_dash='dash', line_color='gray', row=2, col=2)

    fig.update_yaxes(tickformat=',', row=1, col=1)
    fig.update_yaxes(tickformat=',', row=1, col=2)
    fig.update_yaxes(tickformat=',', row=2, col=1)
    fig.update_yaxes(ticksuffix='%', row=2, col=2)

    fig.update_layout(
        title=dict(text=f'{tag_name} 時間序列分析', x=0.5, xanchor='center'),
        height=500,
        showlegend=True,
        legend=dict(orientation='h', yanchor='bottom', y=1.02, xanchor='right', x=1),
        hovermode='x unified'
    )

    return fig


def show_stock_analysis(config):
    """顯示股票持倉分析（使用交易記錄計算）"""
    from db_operations import (calculate_all_holdings_at_date, calculate_holdings_at_date,
                               load_stock_metadata, load_daily_prices,
                               load_stock_transactions, get_db_connection)

    st.subheader(f"📉 {t('overview.sections.holdings_analysis')}")
    st.write("基於交易記錄計算的持倉分析")

    # Analysis mode: Individual or Group
    mode_col1, mode_col2 = st.columns([1, 3])
    with mode_col1:
        analysis_mode = st.radio(
            t('relationship.group.select_mode'),
            [t('relationship.group.individual'), t('relationship.group.group_mode')],
            key='analysis_mode_radio',
            horizontal=True,
        )
    is_group_mode = (analysis_mode == t('relationship.group.group_mode'))

    # 選擇分析日期和姓名/群組
    selected_name = None
    selected_group_id = None

    col1, col2, col3 = st.columns(3)
    with col1:
        analysis_date = st.date_input("分析日期", value=datetime.now(), key='stock_analysis_date')
    with col2:
        if is_group_mode:
            groups = cached_get_groups_with_members()
            group_names = [g['name'] for g in groups]
            if group_names:
                selected_group_name = st.selectbox("群組", group_names, key='stock_analysis_group')
                selected_group = next(g for g in groups if g['name'] == selected_group_name)
                selected_group_id = selected_group['id']
            else:
                st.info(t('relationship.group.no_groups'))
        else:
            analysis_name = st.selectbox("name", get_system_user_names_with_all(), key='stock_analysis_name')
            selected_name = analysis_name if analysis_name != '全部' else None
    with col3:
        merge_holdings = st.checkbox("合併持倉分析", value=True, key='merge_holdings',
                                      help="勾選時將不同姓名的同一股票合併計算")

    analysis_date_str = analysis_date.strftime('%Y-%m-%d')

    # 計算當前持倉（使用快取版本）
    if is_group_mode and selected_group_id:
        # Load holdings for all group members
        from db_operations import get_group_members
        members = get_group_members(selected_group_id)
        member_names = [m['name'] for m in members]
        frames = []
        for mname in member_names:
            mdf = cached_calculate_all_holdings_at_date(analysis_date_str, mname)
            if not mdf.empty:
                frames.append(mdf)
        holdings_df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    else:
        holdings_df = cached_calculate_all_holdings_at_date(analysis_date_str, selected_name)

    if holdings_df.empty:
        st.info(t('messages.info.no_holdings_data'))
        return

    # 獲取股票基本資料
    stock_meta = cached_load_stock_metadata(include_closed=False)

    # 為每支股票加入市價和計算市值
    holdings_data = []
    for _, holding in holdings_df.iterrows():
        code = holding['code']
        shares = holding['shares']
        total_cost = holding['total_cost']
        avg_cost = holding['avg_cost']
        currency = holding['currency']

        # 獲取市價（使用快取版本）
        market_price = cached_get_closing_price(code, analysis_date_str)
        if market_price is None:
            # 嘗試從 stock_meta 獲取
            meta_row = stock_meta[stock_meta['code'] == code]
            market_price = avg_cost  # 預設使用平均成本

        # 獲取匯率（使用分析日期）
        rate = get_rate_for_date(config, analysis_date_str, currency)

        # 計算市值
        market_value_orig = shares * market_price
        market_value_twd = market_value_orig * rate
        _twd = holding.get('twd_total_cost')
        cost_twd = _twd if (_twd and pd.notna(_twd)) else (total_cost * rate)

        # 計算盈虧
        profit = market_value_twd - cost_twd
        profit_rate = (profit / cost_twd * 100) if cost_twd > 0 else 0

        # 獲取stock_name和stock_market
        meta_row = stock_meta[stock_meta['code'] == code]
        stock_name = meta_row['stock_name'].iloc[0] if not meta_row.empty else code
        stock_market = meta_row['stock_market'].iloc[0] if not meta_row.empty else 'TW'

        holdings_data.append({
            'name': holding['name'],
            'code': code,
            'stock_name': stock_name,
            'stock_market': stock_market,
            'currency': currency,
            'shares': shares,
            'avg_cost': avg_cost,
            'market_price': market_price,
            'twd_cost': cost_twd,
            'twd_market_value': market_value_twd,
            '盈虧': profit,
            '盈虧率': profit_rate
        })

    stock_grouped = pd.DataFrame(holdings_data)

    if stock_grouped.empty:
        st.info(t('messages.info.no_holdings_data'))
        return

    # 如果選擇合併分析，按股票代號合併不同姓名的持倉
    if merge_holdings and 'name' in stock_grouped.columns:
        # 合併同一股票的持倉
        merged_data = []
        for code in stock_grouped['code'].unique():
            code_data = stock_grouped[stock_grouped['code'] == code]
            total_shares = code_data['shares'].sum()
            total_cost_twd = code_data['twd_cost'].sum()
            total_value_twd = code_data['twd_market_value'].sum()

            # 加權平均成本
            weighted_avg_cost = (code_data['avg_cost'] * code_data['shares']).sum() / total_shares if total_shares > 0 else 0

            merged_data.append({
                'name': '合併',
                'code': code,
                'stock_name': code_data['stock_name'].iloc[0],
                'stock_market': code_data['stock_market'].iloc[0],
                'currency': code_data['currency'].iloc[0],
                'shares': total_shares,
                'avg_cost': weighted_avg_cost,
                'market_price': code_data['market_price'].iloc[0],
                'twd_cost': total_cost_twd,
                'twd_market_value': total_value_twd,
                '盈虧': total_value_twd - total_cost_twd,
                '盈虧率': ((total_value_twd - total_cost_twd) / total_cost_twd * 100) if total_cost_twd > 0 else 0
            })
        stock_grouped = pd.DataFrame(merged_data)

    st.write(f"📅 分析日期: {analysis_date_str}")

    # 總覽指標
    total_cost = stock_grouped['twd_cost'].sum()
    total_value = stock_grouped['twd_market_value'].sum()
    total_profit = total_value - total_cost
    total_profit_rate = (total_profit / total_cost * 100) if total_cost > 0 else 0

    col1, col2, col3, col4 = st.columns(4)
    col1.metric(t('overview.metrics.stock_count'), f"{len(stock_grouped)} 檔")
    col2.metric(t('columns.total_cost'), f"NT$ {total_cost:,.0f}")
    col3.metric(t('overview.metrics.total_market_value'), f"NT$ {total_value:,.0f}")
    col4.metric(t('overview.metrics.total_pnl'), f"NT$ {total_profit:+,.0f}", f"{total_profit_rate:+.2f}%")

    st.divider()

    col_left, col_right = st.columns(2)

    with col_left:
        st.subheader(t('overview.sections.holdings_distribution'))
        if not stock_grouped.empty and stock_grouped['twd_market_value'].sum() > 0:
            stock_name_col = get_column_name('stock_name')
            stock_grouped_display = stock_grouped.copy()
            stock_grouped_display = stock_grouped_display.rename(columns={'stock_name': stock_name_col, 'twd_market_value': get_column_name('twd_market_value')})
            fig_pie = px.pie(stock_grouped_display, values=get_column_name('twd_market_value'), names=stock_name_col, hole=0.4)
            st.plotly_chart(fig_pie, width='stretch')

    with col_right:
        st.subheader(t('overview.sections.pnl_distribution'))
        if not stock_grouped.empty:
            fig_dual = make_subplots(specs=[[{"secondary_y": True}]])

            colors = ['red' if x >= 0 else 'green' for x in stock_grouped['盈虧']]
            fig_dual.add_trace(
                go.Bar(
                    x=stock_grouped['stock_name'],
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
                    x=stock_grouped['stock_name'],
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

            st.plotly_chart(fig_dual, width='stretch')

    # 個股明細
    st.subheader(t('overview.sections.stock_details'))
    display_df = stock_grouped[['code', 'stock_name', 'shares', 'avg_cost', 'market_price', 'currency', 'twd_cost', 'twd_market_value', '盈虧', '盈虧率']].copy()

    # 讀取盈虧顏色設定
    color_convention = config.get('chart_settings', {}).get('pnl_color_convention', 'taiwan')
    if color_convention in ['taiwan', 'china']:
        profit_color = 'red'
        loss_color = 'green'
    else:  # us
        profit_color = 'green'
        loss_color = 'red'

    def style_pnl(val, col_name):
        if col_name in ['盈虧', '盈虧率']:
            if isinstance(val, (int, float)):
                if val > 0:
                    return f'color: {profit_color}'
                elif val < 0:
                    return f'color: {loss_color}'
        return ''

    format_dict = {
        'shares': '{:,.0f}',
        'avg_cost': '{:,.2f}',
        'market_price': '{:,.2f}',
        'twd_cost': '{:,.0f}',
        'twd_market_value': '{:,.0f}',
        '盈虧': '{:+,.0f}',
        '盈虧率': '{:+.2f}%'
    }

    styled_df = display_df.style.apply(
        lambda x: [style_pnl(v, x.name) for v in x], axis=0
    ).format(format_dict, na_rep='-')

    st.dataframe(styled_df, hide_index=True, width='stretch')

    # 整體持倉時間序列分析
    st.divider()
    time_series_title = "📊 整體持倉時間序列分析"
    if selected_name:
        time_series_title += f" ({selected_name})"
    st.subheader(time_series_title)

    # 獲取所有日期
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("""
        SELECT DISTINCT date FROM (
            SELECT date FROM stock_transactions
            UNION
            SELECT date FROM stock_daily_prices
            UNION
            SELECT base_date as date FROM stock_initial_holdings
        ) ORDER BY date
    """)
    portfolio_dates = [row[0] for row in cursor.fetchall()]
    conn.close()

    if portfolio_dates:
        # 計算每個日期的總體投資組合價值
        portfolio_time_series = []

        # 過濾出需要計算的日期
        dates_to_process = [d for d in portfolio_dates if d <= analysis_date_str]

        with st.spinner(f"正在計算投資組合歷史數據... ({len(dates_to_process)} 個日期)"):
            progress_bar = st.progress(0)
            for idx, date_str in enumerate(dates_to_process):
                # 更新進度
                progress_bar.progress((idx + 1) / len(dates_to_process))

                # 使用快照功能取得該日期的持倉（優先讀取快照，無則計算並儲存）
                holdings_on_date = get_or_calculate_holdings(date_str, selected_name)

                if holdings_on_date is None or holdings_on_date.empty:
                    continue

                # 計算該日期的總成本和總市值
                day_total_cost = 0
                day_total_value = 0

                for _, row in holdings_on_date.iterrows():
                    code = row['code']
                    shares = row['shares']
                    total_cost = row['total_cost']
                    currency = row.get('currency', '臺幣')

                    if shares <= 0:
                        continue

                    # 獲取市價（使用快取版本）
                    price = cached_get_closing_price(code, date_str)
                    if price is None:
                        avg_cost = total_cost / shares if shares > 0 else 0
                        price = avg_cost

                    # 匯率換算（使用當日匯率）
                    rate = get_rate_for_date(config, date_str, currency)
                    twd_cost_item = row.get('twd_total_cost')
                    day_total_cost += twd_cost_item if (twd_cost_item and pd.notna(twd_cost_item)) else (total_cost * rate)
                    day_total_value += shares * price * rate

                if day_total_cost > 0:
                    day_pnl = day_total_value - day_total_cost
                    day_pnl_rate = (day_pnl / day_total_cost * 100) if day_total_cost > 0 else 0

                    portfolio_time_series.append({
                        'date': date_str,
                        'total_cost': day_total_cost,
                        '總市值': day_total_value,
                        '盈虧金額': day_pnl,
                        '盈虧率': day_pnl_rate
                    })

        if len(portfolio_time_series) >= 2:
            portfolio_df = pd.DataFrame(portfolio_time_series)
            portfolio_df['date'] = pd.to_datetime(portfolio_df['date'])

            # 顯示統計摘要
            latest = portfolio_df.iloc[-1]
            earliest = portfolio_df.iloc[0]

            col1, col2, col3 = st.columns(3)
            with col1:
                value_change = latest['總市值'] - earliest['總市值']
                st.metric(
                    t('overview.metrics.value_change'),
                    f"NT$ {latest['總市值']:,.0f}",
                    f"{value_change:+,.0f}"
                )
            with col2:
                pnl_change = latest['盈虧金額'] - earliest['盈虧金額']
                st.metric(
                    t('overview.metrics.pnl_change'),
                    f"NT$ {latest['盈虧金額']:+,.0f}",
                    f"{pnl_change:+,.0f}"
                )
            with col3:
                rate_change = latest['盈虧率'] - earliest['盈虧率']
                st.metric(
                    t('overview.metrics.pnl_rate_change'),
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
                go.Scatter(x=portfolio_df['date'], y=portfolio_df['total_cost'],
                          name=t('columns.total_cost'), mode='lines+markers',
                          line=dict(color='orange', width=2)),
                row=1, col=1
            )
            fig_portfolio.add_trace(
                go.Scatter(x=portfolio_df['date'], y=portfolio_df['總市值'],
                          name=t('columns.market_value'), mode='lines+markers',
                          line=dict(color='blue', width=2)),
                row=1, col=1
            )

            # 市值走勢（填充區域）
            fig_portfolio.add_trace(
                go.Scatter(x=portfolio_df['date'], y=portfolio_df['總市值'],
                          name=t('columns.market_value'), mode='lines', fill='tozeroy',
                          line=dict(color='steelblue'), showlegend=False),
                row=1, col=2
            )

            # 盈虧金額走勢
            pnl_colors = ['red' if x >= 0 else 'green' for x in portfolio_df['盈虧金額']]
            fig_portfolio.add_trace(
                go.Bar(x=portfolio_df['date'], y=portfolio_df['盈虧金額'],
                      name='盈虧金額', marker_color=pnl_colors, opacity=0.7,
                      showlegend=False),
                row=2, col=1
            )

            # 盈虧率走勢
            fig_portfolio.add_trace(
                go.Scatter(x=portfolio_df['date'], y=portfolio_df['盈虧率'],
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

            st.plotly_chart(fig_portfolio, width='stretch')

            # 顯示歷史數據表格
            with st.expander("📋 查看歷史數據"):
                display_portfolio = portfolio_df.copy()
                display_portfolio['date'] = display_portfolio['date'].dt.strftime('%Y-%m-%d')
                display_portfolio['total_cost'] = display_portfolio['total_cost'].apply(lambda x: f"{x:,.0f}")
                display_portfolio['總市值'] = display_portfolio['總市值'].apply(lambda x: f"{x:,.0f}")
                display_portfolio['盈虧金額'] = display_portfolio['盈虧金額'].apply(lambda x: f"{x:+,.0f}")
                display_portfolio['盈虧率'] = display_portfolio['盈虧率'].apply(lambda x: f"{x:+.2f}%")
                st.dataframe(translate_columns(display_portfolio, {
                    'total_cost': t('columns.total_cost'),
                    '總市值': t('columns.market_value'),
                    '盈虧金額': t('columns.profit_loss'),
                    '盈虧率': t('columns.return_rate')
                }), hide_index=True, width='stretch')
        else:
            info_msg = "需要至少 2 個日期的數據才能進行時間序列分析"
            if selected_name:
                info_msg += f"（{selected_name}）"
            st.info(info_msg)
    else:
        info_msg = "沒有歷史資料可供分析"
        if selected_name:
            info_msg += f"（{selected_name}）"
        st.info(info_msg)

    # ========== 基於標籤的時間序列分析 ==========
    st.divider()
    tag_ts_title = "🏷️ 基於標籤的時間序列分析"
    if selected_name:
        tag_ts_title += f" ({selected_name})"
    st.subheader(tag_ts_title)

    # 設置欄（3列）
    tag_col1, tag_col2, tag_col3 = st.columns(3)

    with tag_col1:
        # 獲取所有標籤分類
        tags_by_category = load_stock_tags_by_category()
        categories = ['全部'] + list(tags_by_category.keys())
        selected_category = st.selectbox(
            "標籤分類",
            categories,
            key='tag_ts_category',
            help="選擇要分析的標籤分類，例如：類型、產業、特性、市場等"
        )

    with tag_col2:
        granularity_options = {'日': 'day', '週': 'week', '月': 'month'}
        selected_granularity = st.selectbox(
            "時間粒度",
            list(granularity_options.keys()),
            index=2,  # 預設為月
            key='tag_ts_granularity',
            help="選擇數據聚合的時間粒度"
        )
        granularity = granularity_options[selected_granularity]

    with tag_col3:
        include_untagged = st.checkbox(
            "包含無標籤股票",
            value=True,
            key='tag_ts_include_untagged',
            help="是否將沒有標籤的股票歸類為「無標籤」"
        )

    # 計算標籤時間序列數據
    # 獲取日期範圍（使用與整體持倉時間序列相同的日期範圍）
    if portfolio_dates and len(portfolio_dates) >= 2:
        tag_start_date = portfolio_dates[0]
        tag_end_date = analysis_date_str

        # 根據選擇的分類過濾
        tag_category = None if selected_category == '全部' else selected_category

        with st.spinner("正在計算標籤時間序列數據..."):
            tag_time_series = calculate_holdings_time_series_by_tag(
                tag_start_date,
                tag_end_date,
                tag_category=tag_category,
                name=selected_name,
                granularity=granularity,
                config=config
            )

        # 如果不包含無標籤，過濾掉
        if not include_untagged and not tag_time_series.empty:
            tag_time_series = tag_time_series[tag_time_series['tag_name'] != '無標籤']

        if not tag_time_series.empty and len(tag_time_series['date'].unique()) >= 2:
            # 顯示統計摘要
            latest_date = tag_time_series['date'].max()
            latest_data = tag_time_series[tag_time_series['date'] == latest_date]

            total_value = latest_data['台幣市值'].sum()
            total_cost = latest_data['台幣成本'].sum()
            total_pnl = total_value - total_cost
            total_pnl_rate = (total_pnl / total_cost * 100) if total_cost > 0 else 0

            tag_stat_col1, tag_stat_col2, tag_stat_col3, tag_stat_col4 = st.columns(4)
            with tag_stat_col1:
                st.metric(t('overview.metrics.tag_count'), f"{len(latest_data)}")
            with tag_stat_col2:
                st.metric(t('overview.metrics.total_market_value'), f"NT$ {total_value:,.0f}")
            with tag_stat_col3:
                st.metric(t('overview.metrics.total_pnl'), f"NT$ {total_pnl:+,.0f}")
            with tag_stat_col4:
                st.metric(t('overview.metrics.total_pnl_rate'), f"{total_pnl_rate:+.2f}%")

            # 渲染圖表
            # 1. 成本 vs 市值對比圖（綜合儀表板）
            st.markdown("#### 📊 成本 vs 市值趨勢")
            fig_cost_value = create_tag_cost_value_chart(tag_time_series)
            if fig_cost_value:
                st.plotly_chart(fig_cost_value, width='stretch')

            # 2. 盈虧率對比
            st.markdown("#### 📈 盈虧率對比")
            fig_pnl = create_tag_pnl_comparison_chart(tag_time_series)
            if fig_pnl:
                fig_pnl.update_layout(height=400)
                st.plotly_chart(fig_pnl, width='stretch')

            # 3. 占比變化
            st.markdown("#### 📉 占比變化")
            fig_pct = create_tag_percentage_area_chart(tag_time_series)
            if fig_pct:
                fig_pct.update_layout(height=400)
                st.plotly_chart(fig_pct, width='stretch')

            # 詳細數據表格
            with st.expander("📋 查看詳細數據"):
                display_tag_ts = tag_time_series.copy()
                display_tag_ts['台幣成本'] = display_tag_ts['台幣成本'].apply(lambda x: f"{x:,.0f}")
                display_tag_ts['台幣市值'] = display_tag_ts['台幣市值'].apply(lambda x: f"{x:,.0f}")
                display_tag_ts['盈虧'] = display_tag_ts['盈虧'].apply(lambda x: f"{x:+,.0f}")
                display_tag_ts['盈虧率'] = display_tag_ts['盈虧率'].apply(lambda x: f"{x:+.2f}%")

                display_cols = ['date', 'tag_name', '台幣成本', '台幣市值', '盈虧', '盈虧率']
                st.dataframe(display_tag_ts[display_cols], hide_index=True, width='stretch')

            # ========== 各標籤時間序列分析 ==========
            st.markdown("---")

            # 全開/全關控制
            tag_ts_header_col1, tag_ts_header_col2 = st.columns([3, 1])
            with tag_ts_header_col1:
                st.markdown("#### 🏷️ 各標籤時間序列分析")
            with tag_ts_header_col2:
                if 'tag_ts_expand_all' not in st.session_state:
                    st.session_state.tag_ts_expand_all = True
                if st.button("📂 展開" if not st.session_state.tag_ts_expand_all else "📁 收合",
                           key='tag_ts_expand_toggle', width='stretch'):
                    st.session_state.tag_ts_expand_all = not st.session_state.tag_ts_expand_all
                    st.rerun()

            # 獲取各標籤的持股明細
            tag_holdings_detail = get_holdings_detail_by_tag(
                analysis_date_str,
                tag_category=tag_category,
                name=selected_name,
                config=config
            )

            # 按最新市值排序標籤
            sorted_tags = latest_data.sort_values('台幣市值', ascending=False)

            # 計算各標籤的實際總市值（用於正確的占比計算）
            actual_total_value = sum(
                tag_holdings_detail[tn]['twd_value'].sum()
                for tn in tag_holdings_detail
                if tn in [r['tag_name'] for _, r in sorted_tags.iterrows()]
            )

            for _, tag_row in sorted_tags.iterrows():
                tag_name = tag_row['tag_name']
                tag_color = tag_row['color']

                # 使用 tag_holdings_detail 計算準確的數值（避免多標籤分攤的問題）
                if tag_name in tag_holdings_detail and not tag_holdings_detail[tag_name].empty:
                    holdings_df_for_tag = tag_holdings_detail[tag_name]
                    tag_cost = holdings_df_for_tag['twd_cost'].sum()
                    tag_value = holdings_df_for_tag['twd_value'].sum()
                    tag_pnl = tag_value - tag_cost
                    tag_pnl_rate = (tag_pnl / tag_cost * 100) if tag_cost > 0 else 0
                else:
                    # 回退到時間序列數據
                    tag_value = tag_row['台幣市值']
                    tag_cost = tag_row['台幣成本']
                    tag_pnl = tag_row['盈虧']
                    tag_pnl_rate = tag_row['盈虧率']

                # 計算占比（使用實際總市值）
                tag_pct = (tag_value / actual_total_value * 100) if actual_total_value > 0 else 0

                # 標題帶顏色標記
                expander_title = f"🏷️ {tag_name} | 市值: NT$ {tag_value:,.0f} ({tag_pct:.1f}%) | 盈虧: NT$ {tag_pnl:+,.0f} ({tag_pnl_rate:+.2f}%)"

                with st.expander(expander_title, expanded=st.session_state.tag_ts_expand_all):
                    # 顯示摘要統計
                    tag_detail_col1, tag_detail_col2, tag_detail_col3, tag_detail_col4 = st.columns(4)
                    with tag_detail_col1:
                        st.metric(t('columns.cost'), f"NT$ {tag_cost:,.0f}")
                    with tag_detail_col2:
                        st.metric(t('columns.market_value'), f"NT$ {tag_value:,.0f}")
                    with tag_detail_col3:
                        st.metric(t('overview.metrics.pnl'), f"NT$ {tag_pnl:+,.0f}")
                    with tag_detail_col4:
                        st.metric(t('overview.metrics.pnl_rate'), f"{tag_pnl_rate:+.2f}%")

                    # 獲取該標籤的時間序列數據
                    tag_ts_data = tag_time_series[tag_time_series['tag_name'] == tag_name].copy()
                    tag_ts_data = tag_ts_data.sort_values('date')

                    if len(tag_ts_data) >= 2:
                        # 轉換日期格式
                        tag_ts_data['date'] = pd.to_datetime(tag_ts_data['date'])

                        # 顯示時間序列圖表
                        fig_tag = create_single_tag_time_series_chart(tag_ts_data, tag_name, tag_color)
                        if fig_tag:
                            st.plotly_chart(fig_tag, width='stretch')

                        # 計算變化
                        earliest = tag_ts_data.iloc[0]
                        latest = tag_ts_data.iloc[-1]

                        change_col1, change_col2, change_col3 = st.columns(3)
                        with change_col1:
                            cost_change = latest['台幣成本'] - earliest['台幣成本']
                            st.metric(
                                t('overview.metrics.cost_change'),
                                f"NT$ {latest['台幣成本']:,.0f}",
                                f"{cost_change:+,.0f}"
                            )
                        with change_col2:
                            value_change = latest['台幣市值'] - earliest['台幣市值']
                            st.metric(
                                t('overview.metrics.value_change'),
                                f"NT$ {latest['台幣市值']:,.0f}",
                                f"{value_change:+,.0f}"
                            )
                        with change_col3:
                            rate_change = latest['盈虧率'] - earliest['盈虧率']
                            st.metric(
                                t('overview.metrics.pnl_rate_change'),
                                f"{latest['盈虧率']:+.2f}%",
                                f"{rate_change:+.2f}%"
                            )
                    else:
                        st.info(t('messages.info.tag_no_history_for_analysis'))

                    # 顯示該標籤的持股明細表格
                    if tag_name in tag_holdings_detail:
                        st.markdown("##### 📊 目前持股")
                        holdings_df = tag_holdings_detail[tag_name].copy()
                        if not holdings_df.empty:
                            # 重命名欄位為中文顯示
                            display_holdings = holdings_df.rename(columns={
                                'code': '代號',
                                'stock_name': '股票名稱',
                                'shares': '股數',
                                'avg_cost': '均價',
                                'current_price': '現價',
                                'twd_cost': '成本(NT$)',
                                'twd_value': '市值(NT$)',
                                'pnl': '盈虧(NT$)',
                                'pnl_rate': '報酬率(%)'
                            })
                            # 格式化數字
                            display_holdings['股數'] = display_holdings['股數'].apply(lambda x: f"{x:,.0f}")
                            display_holdings['均價'] = display_holdings['均價'].apply(lambda x: f"{x:,.2f}")
                            display_holdings['現價'] = display_holdings['現價'].apply(lambda x: f"{x:,.2f}")
                            display_holdings['成本(NT$)'] = display_holdings['成本(NT$)'].apply(lambda x: f"{x:,.0f}")
                            display_holdings['市值(NT$)'] = display_holdings['市值(NT$)'].apply(lambda x: f"{x:,.0f}")
                            display_holdings['盈虧(NT$)'] = display_holdings['盈虧(NT$)'].apply(lambda x: f"{x:+,.0f}")
                            display_holdings['報酬率(%)'] = display_holdings['報酬率(%)'].apply(lambda x: f"{x:+.2f}%")

                            st.dataframe(
                                display_holdings[['代號', '股票名稱', '股數', '均價', '現價', '成本(NT$)', '市值(NT$)', '盈虧(NT$)', '報酬率(%)']],
                                hide_index=True,
                                width='stretch'
                            )
        else:
            st.info(t('messages.info.tag_time_series_insufficient'))
    else:
        st.info(t('messages.info.no_history_for_tag_analysis'))

    # 個股時間序列分析
    st.divider()

    # 全開/全關控制
    stock_ts_header_col1, stock_ts_header_col2 = st.columns([3, 1])
    with stock_ts_header_col1:
        stock_ts_title = "📈 個股時間序列分析"
        if selected_name:
            stock_ts_title += f" ({selected_name})"
        st.subheader(stock_ts_title)
    with stock_ts_header_col2:
        if 'stock_ts_expand_all' not in st.session_state:
            st.session_state.stock_ts_expand_all = True
        if st.button("📂 全開" if not st.session_state.stock_ts_expand_all else "📁 全關",
                   key='stock_ts_expand_toggle', width='stretch'):
            st.session_state.stock_ts_expand_all = not st.session_state.stock_ts_expand_all
            st.rerun()

    # 獲取所有交易日期和收盤價日期
    conn = get_db_connection()
    cursor = conn.cursor()

    # 從交易記錄和收盤價表獲取所有日期
    cursor.execute("""
        SELECT DISTINCT date FROM (
            SELECT date FROM stock_transactions
            UNION
            SELECT date FROM stock_daily_prices
            UNION
            SELECT base_date as date FROM stock_initial_holdings
        ) ORDER BY date
    """)
    all_dates = [row[0] for row in cursor.fetchall()]
    conn.close()

    if not all_dates:
        st.info(t('messages.info.no_history_for_analysis'))
        return

    # 按市值排序股票
    sorted_stocks = stock_grouped.sort_values('twd_market_value', ascending=False)

    for _, stock_row in sorted_stocks.iterrows():
        code = stock_row['code']
        stock_name = stock_row['stock_name']
        stock_market = stock_row['stock_market']

        # 建立 Yahoo Finance 連結
        if stock_market in ['US', '美股']:
            yahoo_url = f"https://finance.yahoo.com/quote/{code}/"
        else:
            yahoo_url = f"https://finance.yahoo.com/quote/{code}.TW/"

        # 標題顯示：合併模式不顯示姓名，分開模式顯示姓名
        if merge_holdings:
            expander_title = f"📊 {code} - {stock_name}"
        else:
            holder_display = stock_row['name'] if 'name' in stock_row else ''
            expander_title = f"📊 {code} - {stock_name}【{holder_display}】"

        with st.expander(expander_title, expanded=st.session_state.stock_ts_expand_all):
            col_link1, col_link2 = st.columns([3, 1])
            with col_link1:
                st.write(f"**stock_market:** {stock_market}")
            with col_link2:
                st.link_button("🔗 Yahoo Finance", yahoo_url)

            # 計算每個日期的持倉狀態（使用快照，已由上方的投資組合分析建立）
            time_series_data = []

            # 過濾出需要處理的日期
            dates_to_check = [d for d in all_dates if d <= analysis_date_str]

            for date_str in dates_to_check:
                # 使用快照功能取得該日期的持倉（快照應該已存在）
                holdings_on_date = get_or_calculate_holdings(date_str, selected_name)

                if holdings_on_date is None or holdings_on_date.empty:
                    continue

                # 篩選出當前股票的持倉
                stock_holdings = holdings_on_date[holdings_on_date['code'] == code]

                if stock_holdings.empty:
                    continue

                # 合併該股票的所有持倉
                total_shares = stock_holdings['shares'].sum()
                total_cost = stock_holdings['total_cost'].sum()
                _twd_sum = stock_holdings['twd_total_cost'].sum() if 'twd_total_cost' in stock_holdings.columns and stock_holdings['twd_total_cost'].notna().any() else None
                currency = stock_holdings['currency'].iloc[0] if not stock_holdings.empty else '臺幣'

                if total_shares > 0:
                    # 獲取市價（使用快取版本）
                    price = cached_get_closing_price(code, date_str)
                    avg_cost = total_cost / total_shares if total_shares > 0 else 0
                    if price is None:
                        price = avg_cost

                    # 計算市值和盈虧（使用當日匯率）
                    rate = get_rate_for_date(config, date_str, currency)
                    market_value = total_shares * price * rate
                    cost_twd = _twd_sum if _twd_sum else (total_cost * rate)
                    profit = market_value - cost_twd
                    profit_rate = (profit / cost_twd * 100) if cost_twd > 0 else 0

                    time_series_data.append({
                        'date': date_str,
                        'shares': total_shares,
                        'avg_cost': avg_cost,
                        'market_price': price,
                        'twd_cost': cost_twd,
                        'twd_market_value': market_value,
                        '盈虧金額': profit,
                        '盈虧率': profit_rate
                    })

            if len(time_series_data) >= 2:
                ts_df = pd.DataFrame(time_series_data)
                ts_df['date'] = pd.to_datetime(ts_df['date'])

                # 建立子圖
                fig = make_subplots(
                    rows=2, cols=2,
                    subplot_titles=('市價 vs 平均成本', '持股數量', '市值變化', '盈虧金額 & 盈虧率'),
                    specs=[[{}, {}], [{}, {"secondary_y": True}]]
                )

                # 市價 vs 平均成本
                fig.add_trace(go.Scatter(x=ts_df['date'], y=ts_df['market_price'],
                                        name='market_price', mode='lines+markers',
                                        line=dict(color='blue')), row=1, col=1)
                fig.add_trace(go.Scatter(x=ts_df['date'], y=ts_df['avg_cost'],
                                        name='avg_cost', mode='lines+markers',
                                        line=dict(color='orange')), row=1, col=1)

                # 持股數量
                fig.add_trace(go.Bar(x=ts_df['date'], y=ts_df['shares'],
                                    name='shares', marker_color='#3498db', showlegend=False), row=1, col=2)

                # 市值變化
                fig.add_trace(go.Scatter(x=ts_df['date'], y=ts_df['twd_market_value'],
                                        name='market_value', mode='lines+markers', fill='tozeroy',
                                        showlegend=False), row=2, col=1)

                # 盈虧金額 + 盈虧率
                pnl_colors = ['red' if x >= 0 else 'green' for x in ts_df['盈虧金額']]
                fig.add_trace(go.Bar(x=ts_df['date'], y=ts_df['盈虧金額'],
                                    name='盈虧金額', marker_color=pnl_colors, opacity=0.7),
                             row=2, col=2, secondary_y=False)

                fig.add_trace(go.Scatter(x=ts_df['date'], y=ts_df['盈虧率'],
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
                    holder_display = stock_row['name'] if 'name' in stock_row else ''
                    chart_title = f"{stock_name} ({code}) 時間序列分析【{holder_display}】"

                fig.update_layout(
                    title=dict(text=chart_title, x=0.5, xanchor='center'),
                    height=550,
                    showlegend=True,
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1)
                )
                st.plotly_chart(fig, width='stretch')

            elif len(time_series_data) == 1:
                # 只有一筆資料
                data = time_series_data[0]
                col1, col2, col3, col4 = st.columns(4)
                col1.metric("shares", f"{data['shares']:,.0f}")
                col2.metric("market_price", f"{data['market_price']:,.2f}")
                col3.metric("market_value", f"NT$ {data['twd_market_value']:,.0f}")
                col4.metric("盈虧率", f"{data['盈虧率']:+.2f}%")
            else:
                st.info(t('messages.info.stock_no_history'))

# ==================== 分析圖表 ====================
def show_combined_asset_analysis(config):
    """合併的資產分析圖表（包含分布圖和趨勢分析）"""

    # 使用子 Tab 組織內容
    sub_tab1, sub_tab2 = st.tabs([f"📊 {t('overview.tabs.distribution')}", f"📈 {t('overview.tabs.trend')}"])

    with sub_tab1:
        show_asset_distribution(config)
        gc.collect()  # 釋放記憶體

    with sub_tab2:
        show_net_worth_trend(config)

def show_asset_distribution(config):
    """資產分布分析"""
    st.subheader(t('overview.sections.asset_distribution'))
    st.caption("💡 基於快照資料，請先在「資產概覽」頁面點擊「重新計算」")

    # 使用今天日期
    today_str = datetime.now().strftime('%Y-%m-%d')

    # 使用快照載入資產（不自動計算）
    assets_df = load_asset_snapshot(today_str)
    if assets_df is None:
        assets_df = pd.DataFrame()
    latest_asset_total = assets_df['twd_amount'].sum() if not assets_df.empty else 0
    latest_asset_count = len(assets_df) if not assets_df.empty else 0

    # 使用快照載入股票（不自動計算）
    holdings_df = load_holdings_snapshot(today_str)
    if holdings_df is None:
        holdings_df = pd.DataFrame()
    latest_stock_total = 0
    latest_stock_count = 0
    stock_rows = []

    if not holdings_df.empty:
        latest_stock_count = len(holdings_df)
        # 批次獲取所有股票收盤價（減少查詢次數和記憶體使用）
        stock_codes = tuple(holdings_df['code'].unique())
        prices_map = cached_get_closing_prices_batch(stock_codes, today_str)

        for _, row in holdings_df.iterrows():
            price = prices_map.get(row['code'])
            if price and row['shares'] > 0:
                currency = row.get('currency', '臺幣')
                rate = get_rate_for_date(config, today_str, currency)
                twd_value = row['shares'] * price * rate
                latest_stock_total += twd_value
                stock_rows.append({
                    'name': row.get('name', ''),
                    'institution': '',
                    'type': '股票',
                    'currency': currency,
                    'date': datetime.now().date(),
                    'twd_amount': twd_value
                })

    # 計算民間借出（應收款項）
    loan_summary = get_loan_summary(None, config)
    loans_out = loan_summary.get('借出進行中', 0)
    loans_out_count = loan_summary.get('借出筆數', 0)

    # 加入民間借出到資料中（快取版本）
    loan_rows = []
    if loans_out > 0:
        loans_df = cached_load_personal_loans()
        if not loans_df.empty:
            active_loans_out = loans_df[(loans_df['loan_type'] == '借出') & (loans_df['status'] == '進行中')]
            for _, loan in active_loans_out.iterrows():
                loan_currency = loan.get('currency', '臺幣')
                loan_amount = loan.get('amount', 0)
                if loan_currency != '臺幣':
                    rate = get_rate_for_date(config, today_str, loan_currency)
                    twd_amount = loan_amount * rate
                else:
                    twd_amount = loan_amount
                loan_rows.append({
                    'name': loan.get('owner_name', ''),
                    'institution': loan.get('other_name', ''),
                    'type': '民間借貸',
                    'currency': loan_currency,
                    'date': datetime.now().date(),
                    'twd_amount': twd_amount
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
        st.warning(t('messages.warning.no_data_for_analysis'))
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
    st.subheader(t('overview.sections.analysis_options'))
    col1, col2, col3 = st.columns(3)
    with col1:
        show_pie_person = st.checkbox("依姓名分布", value=True)
        show_pie_type = st.checkbox("依類型分布", value=True)
    with col2:
        show_bar_org = st.checkbox("依機構分布", value=True)
        show_liquidity = st.checkbox("依流動性分布", value=True)
    with col3:
        show_pie_currency = st.checkbox("依幣種分布", value=True)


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
    combined_df['流動性'] = combined_df['type'].map(liquidity_map).fillna('其他')

    st.divider()

    # 使用計算後的資料顯示分布圖
    if show_pie_person:
        st.subheader(f"{t('overview.charts.by_name')} ({today_str})")
        name_data = combined_df.groupby('name')['twd_amount'].sum().reset_index()
        name_col = get_column_name('name')
        name_data.columns = [name_col, get_column_name('twd_amount')]
        fig = px.pie(name_data, values=get_column_name('twd_amount'), names=name_col, hole=0.4)
        fig.update_traces(textposition='inside', textinfo='percent+label')
        st.plotly_chart(fig, width='stretch', key='asset_analysis_pie_person')

    if show_pie_type:
        st.subheader(f"{t('overview.charts.by_type')} ({today_str})")
        type_data = combined_df.groupby('type')['twd_amount'].sum().reset_index()
        type_col = get_column_name('type')
        type_data.columns = [type_col, get_column_name('twd_amount')]
        fig = px.pie(type_data, values=get_column_name('twd_amount'), names=type_col, hole=0.4)
        fig.update_traces(textposition='inside', textinfo='percent+label')
        st.plotly_chart(fig, width='stretch', key='asset_analysis_pie_type')

    if show_bar_org:
        st.subheader(f"{t('overview.charts.by_institution')} ({today_str})")
        org_data = combined_df.groupby('institution')['twd_amount'].sum().sort_values(ascending=True).reset_index()
        inst_col = get_column_name('institution')
        org_data.columns = [inst_col, get_column_name('twd_amount')]
        fig = px.bar(org_data, x=get_column_name('twd_amount'), y=inst_col, orientation='h',
                    color=get_column_name('twd_amount'), color_continuous_scale='Blues')
        fig.update_layout(height=max(300, len(org_data) * 30))
        st.plotly_chart(fig, width='stretch', key='asset_analysis_bar_org')

    if show_liquidity:
        st.subheader(f"{t('overview.charts.by_liquidity')} ({today_str})")

        # 流動性順序
        liquidity_order = ['高流動性', '中流動性', '低流動性', '不動產', '消耗品', '其他']

        liquidity_data = combined_df.groupby('流動性')['twd_amount'].sum().reset_index()
        liquidity_data['流動性'] = pd.Categorical(liquidity_data['流動性'], categories=liquidity_order, ordered=True)
        liquidity_data = liquidity_data.sort_values('流動性')

        # 計算百分比
        total = liquidity_data['twd_amount'].sum()
        liquidity_data['百分比'] = (liquidity_data['twd_amount'] / total * 100).round(1)

        col_left, col_right = st.columns(2)

        with col_left:
            # 圓餅圖
            colors = {'高流動性': '#2ecc71', '中流動性': '#3498db', '低流動性': '#f39c12', '不動產': '#9b59b6', '消耗品': '#e74c3c', '其他': '#95a5a6'}
            fig_pie = px.pie(liquidity_data, values='twd_amount', names='流動性', hole=0.4,
                            color='流動性', color_discrete_map=colors)
            fig_pie.update_traces(textposition='inside', textinfo='percent+label')
            st.plotly_chart(fig_pie, width='stretch', key='asset_analysis_pie_liquidity')

        with col_right:
            # 長條圖顯示金額
            fig_bar = go.Figure()
            bar_colors = [colors.get(x, '#95a5a6') for x in liquidity_data['流動性']]
            fig_bar.add_trace(go.Bar(
                x=liquidity_data['流動性'],
                y=liquidity_data['twd_amount'],
                marker_color=bar_colors,
                text=[f"NT$ {x:,.0f}<br>({p:.1f}%)" for x, p in zip(liquidity_data['twd_amount'], liquidity_data['百分比'])],
                textposition='outside'
            ))
            fig_bar.update_layout(
                yaxis_title="金額 (NT$)",
                yaxis_tickformat=",",
                showlegend=False
            )
            st.plotly_chart(fig_bar, width='stretch', key='asset_analysis_bar_liquidity')

        # 流動性明細表
        detail_data = combined_df.groupby(['流動性', 'type'])['twd_amount'].sum().reset_index()
        detail_data['流動性'] = pd.Categorical(detail_data['流動性'], categories=liquidity_order, ordered=True)
        detail_data = detail_data.sort_values(['流動性', 'twd_amount'], ascending=[True, False])
        detail_data['金額'] = detail_data['twd_amount'].apply(lambda x: f"NT$ {x:,.0f}")
        detail_data['佔比'] = (detail_data['twd_amount'] / total * 100).apply(lambda x: f"{x:.1f}%")
        # 使用 i18n 翻譯欄位名稱
        liquidity_col_mapping = {
            '流動性': get_column_name('liquidity'),
            'type': get_column_name('type'),
            '金額': get_column_name('amount'),
            '佔比': get_column_name('percentage')
        }
        display_liquidity = detail_data[['流動性', 'type', '金額', '佔比']].rename(columns=liquidity_col_mapping)
        st.dataframe(display_liquidity, hide_index=True, width='stretch')

    if show_pie_currency:
        st.subheader(f"{t('overview.charts.by_currency')} ({today_str})")
        currency_data = combined_df.groupby('currency')['twd_amount'].sum().reset_index()
        currency_col = get_column_name('currency')
        currency_data.columns = [currency_col, get_column_name('twd_amount')]
        fig = px.pie(currency_data, values=get_column_name('twd_amount'), names=currency_col, hole=0.4)
        fig.update_traces(textposition='inside', textinfo='percent+label')
        st.plotly_chart(fig, width='stretch', key='asset_analysis_pie_currency')

def show_net_worth_trend(config):
    """淨資產趨勢分析"""
    st.subheader(t('overview.sections.net_worth_trend'))
    st.caption("💡 點擊「開始分析」按鈕進行計算（計算較耗時）")

    # 日期範圍和間隔選擇
    col1, col2, col3, col4 = st.columns([2, 2, 2, 1])
    with col1:
        # 預設起始日期為6個月前
        default_start = datetime.now().date() - timedelta(days=180)
        start_date = st.date_input("起始日期", value=default_start, key='networth_start')
    with col2:
        end_date = st.date_input("結束日期", value=datetime.now().date(), key='networth_end')
    with col3:
        interval = st.selectbox("分析間隔", ['每月', '每週', '每日'], index=0, key='networth_interval')
    with col4:
        st.write("")  # 空行對齊
        run_analysis = st.button("📊 開始分析", key='run_networth_analysis', type='primary')

    if not run_analysis:
        st.info("👆 設定好日期範圍和間隔後，點擊「開始分析」按鈕")
        return

    if start_date >= end_date:
        st.warning(t('messages.warning.start_must_be_before_end'))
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
        st.warning(t('messages.warning.date_range_too_short'))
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
    asset_type_data = []  # 資產類型明細

    # 預先快取 config JSON（避免重複序列化）
    config_json = json.dumps(config) if config else None

    progress_bar = st.progress(0, text="計算中...")
    for i, date in enumerate(analysis_dates):
        date_str = date.strftime('%Y-%m-%d')
        progress_bar.progress((i + 1) / len(analysis_dates), text=f"計算 {date_str}...")

        # 使用快取計算引擎計算資產
        assets_on_date = cached_calculate_all_assets_at_date(date_str, config_json)
        asset_on_date = assets_on_date['twd_amount'].sum() if not assets_on_date.empty else 0

        # 收集資產類型明細
        if not assets_on_date.empty and 'type' in assets_on_date.columns:
            type_summary = assets_on_date.groupby('type')['twd_amount'].sum().to_dict()
            for asset_type, amount in type_summary.items():
                asset_type_data.append({
                    'date': date,
                    'type': asset_type,
                    '金額': amount
                })

        # 使用快取計算引擎計算股票市值
        holdings_on_date = cached_calculate_all_holdings_at_date(date_str)
        stock_on_date = 0
        if not holdings_on_date.empty:
            for _, row in holdings_on_date.iterrows():
                price = cached_get_closing_price(row['code'], date_str)
                if price and row['shares'] > 0:
                    currency = row.get('currency', '臺幣')
                    rate = get_rate_for_date(config, date_str, currency)
                    stock_on_date += row['shares'] * price * rate

        # 將股票市值加入資產類型明細
        if stock_on_date > 0:
            asset_type_data.append({
                'date': date,
                'type': '股票',
                '金額': stock_on_date
            })

        # 計算負債總額
        liability_on_date = get_total_liabilities_by_date(date_str)
        credit_card_on_date = get_unpaid_credit_card_total(as_of_date=date_str, include_future=False)

        # 計算淨資產 (包含民間借貸和信用卡帳單)
        total_asset = asset_on_date + stock_on_date + loans_out
        total_liability = liability_on_date + loans_in + credit_card_on_date
        net_worth = total_asset - total_liability

        net_worth_data.append({
            'date': date,
            '非股票資產': asset_on_date,
            '股票市值': stock_on_date,
            '借出應收': loans_out,
            '總資產': total_asset,
            '銀行負債': liability_on_date,
            '信用卡帳單': credit_card_on_date,
            '借入應付': loans_in,
            '總負債': total_liability,
            '淨資產': net_worth
        })

    progress_bar.empty()  # 清除進度條
    net_worth_df = pd.DataFrame(net_worth_data)

    if net_worth_df.empty:
        st.warning(t('messages.warning.insufficient_data_for_analysis'))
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
    col1, col2, col3, col4, col5 = st.columns(5)
    col1.metric("銀行負債", f"NT$ {latest['銀行負債']:,.0f}")
    col2.metric("信用卡帳單", f"NT$ {latest.get('信用卡帳單', 0):,.0f}")
    col3.metric("借入應付", f"NT$ {latest['借入應付']:,.0f}")
    col4.metric("總負債", f"NT$ {latest['總負債']:,.0f}")
    col5.metric("淨資產", f"NT$ {latest['淨資產']:,.0f}")

    # 計算資產淨值率
    if latest['總資產'] > 0:
        equity_ratio = (latest['淨資產'] / latest['總資產']) * 100
        col4.metric("資產淨值率", f"{equity_ratio:.1f}%")
    else:
        col4.metric("資產淨值率", "N/A")

    st.divider()

    # 分析選項
    col1, col2, col3 = st.columns(3)
    with col1:
        show_net_worth_trend = st.checkbox("淨資產趨勢", value=True, key='show_net_worth_trend')
        show_asset_liability_trend = st.checkbox("資產負債趨勢", value=True, key='show_asset_liability_trend')
    with col2:
        show_composition = st.checkbox("資產負債組成", value=True, key='show_composition')
        show_ratio_trend = st.checkbox("淨值率趨勢", value=True, key='show_ratio_trend')
    with col3:
        show_asset_type_trend = st.checkbox("資產類型趨勢", value=False, key='show_asset_type_trend')

    # 淨資產趨勢圖
    if show_net_worth_trend and len(net_worth_df) >= 2:
        st.subheader(t('overview.sections.net_worth_change'))

        # 計算變動
        net_worth_df['淨資產變動'] = net_worth_df['淨資產'].diff().fillna(0)
        first_val = net_worth_df['淨資產'].iloc[0]
        net_worth_df['成長率'] = ((net_worth_df['淨資產'] - first_val) / abs(first_val) * 100).fillna(0) if first_val != 0 else 0

        fig = make_subplots(specs=[[{"secondary_y": True}]])

        # 淨資產金額
        fig.add_trace(
            go.Bar(
                x=net_worth_df['date'],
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
                x=net_worth_df['date'],
                y=net_worth_df['成長率'],
                name='成長率',
                mode='lines+markers',
                line=dict(color='purple', width=2)
            ),
            secondary_y=True
        )

        # 計算 Y 軸範圍（可配置起始百分比）
        y_axis_pct = config.get('chart_settings', {}).get('y_axis_start_percent', 90) / 100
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

        st.plotly_chart(fig, width='stretch')

    elif show_net_worth_trend:
        st.info(t('messages.info.need_two_dates_for_trend'))

    # 資產負債趨勢圖
    if show_asset_liability_trend and len(net_worth_df) >= 2:
        st.subheader(t('overview.sections.asset_liability_trend'))

        fig = go.Figure()

        # 總資產
        fig.add_trace(go.Scatter(
            x=net_worth_df['date'],
            y=net_worth_df['總資產'],
            name='總資產',
            mode='lines+markers',
            fill='tozeroy',
            line=dict(color='#2ecc71'),
            fillcolor='rgba(46, 204, 113, 0.3)'
        ))

        # 總負債
        fig.add_trace(go.Scatter(
            x=net_worth_df['date'],
            y=net_worth_df['總負債'],
            name='總負債',
            mode='lines+markers',
            fill='tozeroy',
            line=dict(color='#e74c3c'),
            fillcolor='rgba(231, 76, 60, 0.3)'
        ))

        # 淨資產
        fig.add_trace(go.Scatter(
            x=net_worth_df['date'],
            y=net_worth_df['淨資產'],
            name='淨資產',
            mode='lines+markers',
            line=dict(color='#3498db', width=3)
        ))

        # 計算 Y 軸範圍（可配置起始百分比）
        y_axis_pct = config.get('chart_settings', {}).get('y_axis_start_percent', 90) / 100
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

        st.plotly_chart(fig, width='stretch')

    elif show_asset_liability_trend:
        st.info(t('messages.info.need_two_dates_for_trend'))

    # 資產負債組成圓餅圖
    if show_composition:
        st.subheader(t('overview.sections.latest_composition'))

        col1, col2 = st.columns(2)

        with col1:
            # 資產組成
            asset_composition = pd.DataFrame({
                '類別': ['非股票資產', '股票市值'],
                '金額': [latest['非股票資產'], latest['股票市值']]
            })
            asset_composition = asset_composition[asset_composition['金額'] > 0]

            if not asset_composition.empty:
                # 添加縮寫金額欄位用於顯示
                asset_composition['金額標籤'] = asset_composition['金額'].apply(format_amount_for_chart)

                fig_asset = px.pie(
                    asset_composition,
                    values='金額',
                    names='類別',
                    title='資產組成',
                    color_discrete_sequence=['#3498db', '#9b59b6'],
                    hover_data={'金額標籤': True}
                )
                # 使用自訂文字標籤，顯示類別和縮寫金額
                fig_asset.update_traces(
                    textposition='inside',
                    textinfo='percent+label',
                    textfont_size=12,
                    hovertemplate='%{label}<br>%{customdata[0]}<br>%{percent}<extra></extra>',
                    customdata=asset_composition[['金額標籤']].values
                )
                fig_asset.update_layout(
                    uniformtext_minsize=10,
                    uniformtext_mode='hide'
                )
                st.plotly_chart(fig_asset, width='stretch')
            else:
                st.info(t('messages.info.no_asset_data'))

        with col2:
            # 資產 vs 負債
            if latest['總資產'] > 0 or latest['總負債'] > 0:
                balance_data = pd.DataFrame({
                    '類別': ['總資產', '總負債'],
                    '金額': [latest['總資產'], latest['總負債']]
                })
                # 添加縮寫金額欄位用於顯示
                balance_data['金額標籤'] = balance_data['金額'].apply(format_amount_for_chart)

                fig_balance = px.bar(
                    balance_data,
                    x='類別',
                    y='金額',
                    title='資產 vs 負債',
                    color='類別',
                    color_discrete_map={'總資產': '#2ecc71', '總負債': '#e74c3c'},
                    text='金額標籤'
                )
                fig_balance.update_layout(showlegend=False)
                fig_balance.update_traces(textposition='outside', textfont_size=12)
                st.plotly_chart(fig_balance, width='stretch')
            else:
                st.info(t('messages.info.no_data'))

    # 淨值率趨勢
    if show_ratio_trend and len(net_worth_df) >= 2:
        st.subheader(t('overview.sections.net_ratio_trend'))

        # 計算淨值率
        net_worth_df['淨值率'] = (net_worth_df['淨資產'] / net_worth_df['總資產'] * 100).fillna(0)
        net_worth_df['負債比率'] = (net_worth_df['總負債'] / net_worth_df['總資產'] * 100).fillna(0)

        fig = go.Figure()

        # 淨值率
        fig.add_trace(go.Scatter(
            x=net_worth_df['date'],
            y=net_worth_df['淨值率'],
            name='淨值率',
            mode='lines+markers',
            fill='tozeroy',
            line=dict(color='#2ecc71')
        ))

        # 負債比率
        fig.add_trace(go.Scatter(
            x=net_worth_df['date'],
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

        st.plotly_chart(fig, width='stretch')

        # 顯示數據表格
        st.write("**歷史數據**")
        display_df = net_worth_df[['date', '總資產', '總負債', '淨資產', '淨值率', '負債比率']].copy()
        display_df['date'] = display_df['date'].apply(lambda x: x.strftime('%Y-%m-%d') if hasattr(x, 'strftime') else str(x))
        display_df['總資產'] = display_df['總資產'].apply(lambda x: f"${x:,.0f}")
        display_df['總負債'] = display_df['總負債'].apply(lambda x: f"${x:,.0f}")
        display_df['淨資產'] = display_df['淨資產'].apply(lambda x: f"${x:,.0f}")
        display_df['淨值率'] = display_df['淨值率'].apply(lambda x: f"{x:.1f}%")
        display_df['負債比率'] = display_df['負債比率'].apply(lambda x: f"{x:.1f}%")
        # 使用 i18n 翻譯欄位名稱
        nw_col_mapping = {
            'date': get_column_name('date'),
            '總資產': get_column_name('total_assets'),
            '總負債': get_column_name('total_liabilities'),
            '淨資產': get_column_name('net_worth'),
            '淨值率': get_column_name('net_worth_ratio'),
            '負債比率': get_column_name('debt_ratio')
        }
        display_df = display_df.rename(columns=nw_col_mapping)
        st.dataframe(display_df, width='stretch', hide_index=True)

    elif show_ratio_trend:
        st.info(t('messages.info.need_two_dates_for_trend'))

    # 資產類型趨勢圖
    if show_asset_type_trend and len(asset_type_data) > 0:
        st.subheader(t('overview.sections.asset_type_trend'))

        asset_type_df = pd.DataFrame(asset_type_data)

        if not asset_type_df.empty:
            # 創建樞紐表：日期為行，類型為列
            pivot_df = asset_type_df.pivot_table(
                index='date',
                columns='type',
                values='金額',
                aggfunc='sum'
            ).fillna(0)

            # 確保有多個日期
            if len(pivot_df) >= 2:
                # 顯示選項
                chart_col1, chart_col2 = st.columns(2)
                with chart_col1:
                    chart_type = st.radio(
                        "圖表類型",
                        ["堆疊面積圖", "折線圖", "堆疊長條圖"],
                        key='asset_type_chart_type',
                        horizontal=True
                    )
                with chart_col2:
                    show_percentage = st.checkbox("顯示百分比", value=False, key='asset_type_show_pct')

                # 重置索引以便繪圖
                plot_df = pivot_df.reset_index()

                # 計算百分比（如果需要）
                if show_percentage:
                    type_cols = [c for c in plot_df.columns if c != 'date']
                    total = plot_df[type_cols].sum(axis=1)
                    for col in type_cols:
                        plot_df[col] = (plot_df[col] / total * 100).fillna(0)

                # 轉換為長格式以便繪圖
                type_cols = [c for c in plot_df.columns if c != 'date']
                plot_long = plot_df.melt(
                    id_vars=['date'],
                    value_vars=type_cols,
                    var_name='type',
                    value_name='金額' if not show_percentage else '百分比'
                )

                # 定義顏色
                color_map = {
                    '股票': '#9b59b6',
                    '定存': '#3498db',
                    '活存': '#2ecc71',
                    '外幣': '#f39c12',
                    '基金': '#e74c3c',
                    'ibrain': '#e67e22',
                    '保險': '#1abc9c',
                    '黃金': '#f1c40f',
                    '債券': '#34495e',
                    '其他': '#95a5a6'
                }

                value_col = '金額' if not show_percentage else '百分比'

                if chart_type == "堆疊面積圖":
                    fig = px.area(
                        plot_long,
                        x='date',
                        y=value_col,
                        color='type',
                        color_discrete_map=color_map,
                        title='各資產類型變化趨勢'
                    )
                elif chart_type == "折線圖":
                    fig = px.line(
                        plot_long,
                        x='date',
                        y=value_col,
                        color='type',
                        color_discrete_map=color_map,
                        title='各資產類型變化趨勢',
                        markers=True
                    )
                else:  # 堆疊長條圖
                    fig = px.bar(
                        plot_long,
                        x='date',
                        y=value_col,
                        color='type',
                        color_discrete_map=color_map,
                        title='各資產類型變化趨勢',
                        barmode='stack'
                    )

                fig.update_layout(
                    yaxis_title="百分比 (%)" if show_percentage else "金額 (NT$)",
                    yaxis_ticksuffix="%" if show_percentage else "",
                    hovermode='x unified',
                    legend=dict(orientation="h", yanchor="bottom", y=1.02)
                )

                st.plotly_chart(fig, width='stretch')

                # 顯示最新資產類型組成
                st.write("**最新資產類型組成**")
                latest_type = pivot_df.iloc[-1]
                latest_type_df = pd.DataFrame({
                    'type': latest_type.index,
                    'amount': latest_type.values
                })
                latest_type_df = latest_type_df[latest_type_df['amount'] > 0].sort_values('amount', ascending=False)

                if not latest_type_df.empty:
                    total_assets = latest_type_df['amount'].sum()
                    latest_type_df['percentage'] = (latest_type_df['amount'] / total_assets * 100).round(1)

                    # 顯示圓餅圖和表格
                    pie_col, table_col = st.columns(2)

                    with pie_col:
                        fig_pie = px.pie(
                            latest_type_df,
                            values='amount',
                            names='type',
                            title='資產類型分布',
                            color='type',
                            color_discrete_map=color_map
                        )
                        fig_pie.update_traces(textposition='inside', textinfo='percent+label')
                        st.plotly_chart(fig_pie, width='stretch')

                    with table_col:
                        display_type_df = latest_type_df.copy()
                        display_type_df['amount'] = display_type_df['amount'].apply(lambda x: f"${x:,.0f}")
                        display_type_df['percentage'] = display_type_df['percentage'].apply(lambda x: f"{x:.1f}%")
                        # 使用 i18n 翻譯欄位名稱
                        type_col_mapping = {col: get_column_name(col) for col in display_type_df.columns}
                        display_type_df = display_type_df.rename(columns=type_col_mapping)
                        st.dataframe(display_type_df, width='stretch', hide_index=True)
            else:
                st.info(t('messages.info.need_two_dates_for_trend'))
        else:
            st.info(t('messages.info.no_asset_type_data'))

    elif show_asset_type_trend:
        st.info(t('messages.info.no_asset_type_data_for_analysis'))

    # 負債明細
    st.divider()
    st.subheader(t('overview.sections.liability_details'))

    latest_date_str = latest['date'].strftime('%Y-%m-%d') if pd.notna(latest['date']) and hasattr(latest['date'], 'strftime') else str(latest['date']) if pd.notna(latest['date']) else None
    if latest_date_str:
        liability_detail = get_liability_snapshot_by_date(latest_date_str)
        if not liability_detail.empty:
            # 按負債類型分組
            liability_by_type = liability_detail.groupby('liability_type').agg({
                'twd_amount': 'sum'
            }).reset_index()

            col1, col2 = st.columns(2)

            with col1:
                if not liability_by_type.empty:
                    fig = px.pie(
                        liability_by_type,
                        values='twd_amount',
                        names='liability_type',
                        title='負債類型分布',
                        color_discrete_sequence=px.colors.sequential.Reds
                    )
                    fig.update_traces(textposition='inside', textinfo='percent+label')
                    st.plotly_chart(fig, width='stretch')

            with col2:
                st.write("**負債明細表**")
                display_cols = ['name', 'institution', 'liability_type', 'remaining_principal', 'twd_amount']
                available_cols = [c for c in display_cols if c in liability_detail.columns]
                liability_display = liability_detail[available_cols].copy()
                # 使用 i18n 翻譯欄位名稱
                liability_col_mapping = {col: get_column_name(col) for col in liability_display.columns}
                liability_display = liability_display.rename(columns=liability_col_mapping)
                st.dataframe(liability_display, width='stretch', hide_index=True)
        else:
            st.info(t('messages.info.no_liability_inventory_for_date'))
    else:
        st.info(t('messages.info.cannot_get_date_info'))

def show_diff_analysis(config):
    """差異分析 - 比較兩個時間點的資產變化（使用計算引擎）"""
    st.subheader(t('overview.sections.asset_diff_analysis'))
    st.caption("💡 基於快照資料比較，請先在「資產概覽」產生快照")

    # 快速選擇預設期間
    today = datetime.now().date()
    yesterday = today - timedelta(days=1)
    last_week = today - timedelta(days=7)
    last_month = today - timedelta(days=30)

    st.write("**快速比較：**")
    quick_col1, quick_col2, quick_col3, quick_col4 = st.columns(4)
    with quick_col1:
        if st.button("📅 與昨天比較", key='diff_yesterday', width='stretch'):
            st.session_state['diff_start_date'] = yesterday
            st.session_state['diff_end_date'] = today
            st.rerun()
    with quick_col2:
        if st.button("📅 與上週比較", key='diff_last_week', width='stretch'):
            st.session_state['diff_start_date'] = last_week
            st.session_state['diff_end_date'] = today
            st.rerun()
    with quick_col3:
        if st.button("📅 與上月比較", key='diff_last_month', width='stretch'):
            st.session_state['diff_start_date'] = last_month
            st.session_state['diff_end_date'] = today
            st.rerun()
    with quick_col4:
        if st.button("🔄 自訂日期", key='diff_custom', width='stretch'):
            st.session_state['diff_start_date'] = last_month
            st.session_state['diff_end_date'] = today
            st.rerun()

    # 預設值
    preset_start = last_month
    preset_end = today

    # 人員選擇（置頂顯示）
    user_names = cached_get_system_user_names_with_all()
    col_person, col_start, col_end = st.columns([1, 1, 1])
    with col_person:
        selected_person = st.selectbox("👤 人員", user_names, key='diff_person_filter')

    with col_start:
        start_date_input = st.date_input("起始日期", value=preset_start, key='diff_start_date')
        start_date = start_date_input.strftime('%Y-%m-%d')

    with col_end:
        end_date_input = st.date_input("結束日期", value=preset_end, key='diff_end_date')
        end_date = end_date_input.strftime('%Y-%m-%d')

    # 匯率與顯示幣種選擇
    col_rate, col_curr = st.columns([2, 1])
    with col_rate:
        rate_mode = st.radio(
            "匯率計算方式",
            ["統一使用結束日匯率", "各用當日匯率（含匯率影響）"],
            key='diff_rate_mode',
            horizontal=True,
            help="統一使用結束日匯率可消除匯率波動影響，更準確反映實際資產變化"
        )
        use_unified_rate = rate_mode == "統一使用結束日匯率"

    with col_curr:
        currency_options = list(config.get('exchange_rate', {'臺幣': 1}).keys())
        default_currency = config.get('default_display_currency', '臺幣')
        default_idx = currency_options.index(default_currency) if default_currency in currency_options else 0
        display_currency = st.selectbox("顯示幣種", currency_options, index=default_idx, key='diff_display_currency')

    # 取得顯示幣種的匯率（使用結束日匯率）
    display_rate = get_rate_for_date(config, end_date, display_currency)
    currency_symbol = {'臺幣': 'NT$', '美金': 'US$', '人民幣': '¥', '英鎊': '£'}.get(display_currency, display_currency)

    # 換算函數
    def to_display_currency(twd_amount):
        if display_currency == '臺幣':
            return twd_amount
        return twd_amount / display_rate if display_rate else twd_amount

    if start_date == end_date:
        st.warning(t('messages.warning.select_different_dates'))
        return

    if start_date > end_date:
        start_date, end_date = end_date, start_date
        st.info(f"已自動調整日期順序: {start_date} → {end_date}")

    # ========== 檢查快照是否存在 ==========
    has_start_snap = has_asset_snapshot(start_date) or has_holdings_snapshot(start_date)
    has_end_snap = has_asset_snapshot(end_date) or has_holdings_snapshot(end_date)

    missing_dates = []
    if not has_start_snap:
        missing_dates.append(start_date)
    if not has_end_snap:
        missing_dates.append(end_date)

    if missing_dates:
        st.warning(f"⚠️ 以下日期缺少快照資料：{', '.join(missing_dates)}")
        col_gen1, col_gen2 = st.columns([1, 3])
        with col_gen1:
            if st.button("🔄 產生缺少的快照", key='gen_missing_snapshots', type='primary'):
                for missing_date in missing_dates:
                    with st.spinner(f"正在計算 {missing_date} 的資料..."):
                        # 計算並儲存資產快照
                        assets_df = calculate_all_assets_at_date(missing_date, config)
                        if not assets_df.empty:
                            save_asset_snapshot(missing_date, assets_df)
                        # 計算並儲存股票快照
                        holdings_df = calculate_all_holdings_at_date(missing_date, config=config)
                        if not holdings_df.empty:
                            save_holdings_snapshot(missing_date, holdings_df)
                st.success("✅ 快照產生完成！")
                st.rerun()
        with col_gen2:
            st.caption("點擊按鈕產生缺少日期的快照資料")
        return

    # ========== 篩選選項 ==========
    # 使用快照載入資料
    all_start_assets = load_asset_snapshot(start_date)
    if all_start_assets is None:
        all_start_assets = pd.DataFrame()
    all_end_assets = load_asset_snapshot(end_date)
    if all_end_assets is None:
        all_end_assets = pd.DataFrame()

    # 使用快照載入股票持倉
    all_start_holdings = load_holdings_snapshot(start_date)
    if all_start_holdings is None:
        all_start_holdings = pd.DataFrame()
    all_end_holdings = load_holdings_snapshot(end_date)
    if all_end_holdings is None:
        all_end_holdings = pd.DataFrame()

    # 檢查是否有快照資料
    if all_start_assets.empty and all_end_assets.empty and all_start_holdings.empty and all_end_holdings.empty:
        st.warning("⚠️ 尚無快照資料，請先在「資產概覽」頁面點擊「重新計算」產生快照")
        return

    # 合併所有可用的選項
    all_types = set()
    all_names = set()
    all_institutions = set()

    for df in [all_start_assets, all_end_assets]:
        if not df.empty:
            if 'type' in df.columns:
                all_types.update(df['type'].dropna().unique())
            if 'name' in df.columns:
                all_names.update(df['name'].dropna().unique())
            if 'institution' in df.columns:
                all_institutions.update(df['institution'].dropna().unique())

    # 從股票持倉中添加姓名選項
    for df in [all_start_holdings, all_end_holdings]:
        if not df.empty and 'name' in df.columns:
            all_names.update(df['name'].dropna().unique())

    # 篩選選項UI
    with st.expander("🔍 更多篩選條件", expanded=False):
        filter_col1, filter_col2 = st.columns(2)

        with filter_col1:
            type_options = ['全部'] + sorted(list(all_types))
            selected_type = st.selectbox("資產類型", type_options, key='diff_filter_type')

        with filter_col2:
            inst_options = ['全部'] + sorted(list(all_institutions))
            selected_inst = st.selectbox("機構", inst_options, key='diff_filter_inst')

    # 套用篩選（使用頂部的人員選擇器）
    def apply_filters(df):
        if df.empty:
            return df
        filtered = df.copy()
        # 人員篩選（使用頂部選擇器）
        if selected_person != '全部' and 'name' in filtered.columns:
            filtered = filtered[filtered['name'] == selected_person]
        if selected_type != '全部' and 'type' in filtered.columns:
            filtered = filtered[filtered['type'] == selected_type]
        if selected_inst != '全部' and 'institution' in filtered.columns:
            filtered = filtered[filtered['institution'] == selected_inst]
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
            currency = row['currency']
            orig_amount = row['original_amount']
            end_rate = get_rate_for_date(config, end_date, currency)
            start_rate = row['exchange_rate']  # 原本使用的匯率

            # 使用結束日匯率計算
            new_twd = orig_amount * end_rate
            start_assets.at[idx, 'twd_amount'] = new_twd
            start_assets.at[idx, 'exchange_rate'] = end_rate

            # 計算匯率影響（原本金額 - 新金額）
            if currency != '臺幣':
                fx_impact_assets += (orig_amount * start_rate) - new_twd
    else:
        start_assets = start_assets_raw

    start_asset_total = start_assets['twd_amount'].sum() if not start_assets.empty else 0
    end_asset_total = end_assets['twd_amount'].sum() if not end_assets.empty else 0

    # ========== 計算股票市值 ==========
    # 使用之前載入的資料，並套用姓名篩選
    start_holdings = all_start_holdings.copy() if not all_start_holdings.empty else pd.DataFrame()
    end_holdings = all_end_holdings.copy() if not all_end_holdings.empty else pd.DataFrame()

    if selected_person != '全部':
        if not start_holdings.empty and 'name' in start_holdings.columns:
            start_holdings = start_holdings[start_holdings['name'] == selected_person]
        if not end_holdings.empty and 'name' in end_holdings.columns:
            end_holdings = end_holdings[end_holdings['name'] == selected_person]

    start_stock_total = 0
    end_stock_total = 0
    start_stock_cost_total = 0  # 起始日股票成本
    end_stock_cost_total = 0    # 結束日股票成本
    fx_impact_stocks = 0  # 股票匯率影響

    start_stocks_rows = []
    start_missing_price = []  # 記錄缺少價格的股票
    if not start_holdings.empty:
        for _, row in start_holdings.iterrows():
            if row['shares'] <= 0:
                continue
            price = cached_get_closing_price(row['code'], start_date)
            currency = row.get('currency', '臺幣')
            cost = row.get('total_cost', 0)

            # 如果沒有收盤價，使用平均成本作為估價
            if not price:
                avg_cost = row.get('avg_cost', 0)
                if avg_cost and avg_cost > 0:
                    price = avg_cost
                    start_missing_price.append(f"{row['code']} (使用平均成本)")
                else:
                    # 完全沒有價格資料，使用 0
                    price = 0
                    start_missing_price.append(f"{row['code']} (無價格)")

            if use_unified_rate:
                rate = get_rate_for_date(config, end_date, currency)
                orig_rate = get_rate_for_date(config, start_date, currency)
                if currency != '臺幣' and price > 0:
                    fx_impact_stocks += row['shares'] * price * (orig_rate - rate)
            else:
                rate = get_rate_for_date(config, start_date, currency)
            twd_value = row['shares'] * price * rate
            _twd = row.get('twd_total_cost')
            twd_cost = _twd if (_twd and pd.notna(_twd)) else (cost * rate)
            start_stock_total += twd_value
            start_stock_cost_total += twd_cost
            start_stocks_rows.append({
                'code': row['code'],
                'stock_name': row.get('stock_name', ''),
                'name': row.get('name', ''),
                'shares': row['shares'],
                'market_price': price,
                'currency': currency,
                'twd_market_value': twd_value,
                'twd_cost': twd_cost
            })
    start_stocks_detail = pd.DataFrame(start_stocks_rows) if start_stocks_rows else pd.DataFrame()

    end_stocks_rows = []
    end_missing_price = []  # 記錄缺少價格的股票
    if not end_holdings.empty:
        for _, row in end_holdings.iterrows():
            if row['shares'] <= 0:
                continue
            price = cached_get_closing_price(row['code'], end_date)
            currency = row.get('currency', '臺幣')
            cost = row.get('total_cost', 0)

            # 如果沒有收盤價，使用平均成本作為估價
            if not price:
                avg_cost = row.get('avg_cost', 0)
                if avg_cost and avg_cost > 0:
                    price = avg_cost
                    end_missing_price.append(f"{row['code']} (使用平均成本)")
                else:
                    price = 0
                    end_missing_price.append(f"{row['code']} (無價格)")

            rate = get_rate_for_date(config, end_date, currency)
            twd_value = row['shares'] * price * rate
            _twd = row.get('twd_total_cost')
            twd_cost = _twd if (_twd and pd.notna(_twd)) else (cost * rate)
            end_stock_total += twd_value
            end_stock_cost_total += twd_cost
            end_stocks_rows.append({
                'code': row['code'],
                'stock_name': row.get('stock_name', ''),
                'name': row.get('name', ''),
                'shares': row['shares'],
                'market_price': price,
                'currency': currency,
                'twd_market_value': twd_value,
                'twd_cost': twd_cost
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

    # 取得信用卡帳單（歷史分析用 include_future=False）
    filter_person = selected_person if selected_person != '全部' else None
    start_credit_card = get_unpaid_credit_card_total(name=filter_person, as_of_date=start_date, include_future=False)
    end_credit_card = get_unpaid_credit_card_total(name=filter_person, as_of_date=end_date, include_future=False)

    # 取得民間借貸（根據日期計算歷史金額）
    start_loan_summary = get_loan_summary_at_date(start_date, person=filter_person, config=config)
    end_loan_summary = get_loan_summary_at_date(end_date, person=filter_person, config=config)

    start_loans_out = start_loan_summary.get('借出進行中', 0)  # 起始日借出應收
    start_loans_in = start_loan_summary.get('借入進行中', 0)   # 起始日借入應付
    end_loans_out = end_loan_summary.get('借出進行中', 0)      # 結束日借出應收
    end_loans_in = end_loan_summary.get('借入進行中', 0)       # 結束日借入應付

    # 計算總額（借出應收計入資產）
    start_total = start_asset_total + start_stock_total + start_loans_out
    end_total = end_asset_total + end_stock_total + end_loans_out

    # 淨資產 = 總資產 - 負債 - 借入應付 - 信用卡帳單
    start_net_worth = start_total - start_liability - start_loans_in - start_credit_card
    end_net_worth = end_total - end_liability - end_loans_in - end_credit_card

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
                currency = row['currency']
                if currency != '臺幣':
                    orig_amount = row['original_amount']
                    start_rate = get_rate_for_date(config, start_date, currency)
                    end_rate = get_rate_for_date(config, end_date, currency)
                    temp_fx_impact += orig_amount * (start_rate - end_rate)

        if not start_holdings.empty:
            for _, row in start_holdings.iterrows():
                price = cached_get_closing_price(row['code'], start_date)
                if price and row['shares'] > 0:
                    currency = row.get('currency', '臺幣')
                    if currency != '臺幣':
                        start_rate = get_rate_for_date(config, start_date, currency)
                        end_rate = get_rate_for_date(config, end_date, currency)
                        temp_fx_impact += row['shares'] * price * (start_rate - end_rate)

        if abs(temp_fx_impact) > 1000:
            st.info(f"💱 **匯率影響提示**: 若使用統一匯率計算，起始資產將{'增加' if temp_fx_impact < 0 else '減少'} ${abs(temp_fx_impact):,.0f}")

    # 顯示總覽摘要
    st.subheader(f"📅 {start_date} → {end_date} 總覽")
    if use_unified_rate:
        st.caption(f"📌 使用結束日匯率計算，已消除匯率波動影響 | 顯示幣種: {display_currency}")
    else:
        st.caption(f"💡 顯示幣種: {display_currency}")

    col1, col2, col3, col4 = st.columns(4)

    def format_change(value):
        """格式化變化金額（已換算為顯示幣種）"""
        display_val = to_display_currency(value)
        if display_val >= 0:
            return f"+{currency_symbol} {display_val:,.0f}"
        else:
            return f"-{currency_symbol} {abs(display_val):,.0f}"

    def format_pct(start_val, end_val):
        if start_val == 0:
            return "N/A"
        pct = ((end_val - start_val) / abs(start_val)) * 100
        return f"{pct:+.1f}%"

    def format_value(value):
        """格式化金額（已換算為顯示幣種）"""
        return f"{to_display_currency(value):,.0f}"

    with col1:
        st.metric(t('overview.metrics.total_asset_change'), format_change(total_change), format_pct(start_total, end_total))
        st.caption(f"{format_value(start_total)} → {format_value(end_total)}（{format_change(total_change)}）")

    with col2:
        st.metric(t('overview.metrics.non_stock_asset_change'), format_change(asset_change), format_pct(start_asset_total, end_asset_total))
        st.caption(f"{format_value(start_asset_total)} → {format_value(end_asset_total)}（{format_change(asset_change)}）")

    with col3:
        st.metric(t('overview.metrics.stock_value_change'), format_change(stock_change), format_pct(start_stock_total, end_stock_total))
        st.caption(f"{format_value(start_stock_total)} → {format_value(end_stock_total)}（{format_change(stock_change)}）")

    with col4:
        st.metric(t('overview.metrics.net_worth_change'), format_change(net_worth_change), format_pct(start_net_worth, end_net_worth))
        st.caption(f"{format_value(start_net_worth)} → {format_value(end_net_worth)}（{format_change(net_worth_change)}）")

    # 股票成本變化與負債變化
    col5, col6, col7, col8 = st.columns(4)

    with col5:
        cost_change_label = "增購" if stock_cost_change >= 0 else "減持"
        st.metric(f"股票成本變化（{cost_change_label}）", format_change(stock_cost_change), format_pct(start_stock_cost_total, end_stock_cost_total))
        st.caption(f"{format_value(start_stock_cost_total)} → {format_value(end_stock_cost_total)}（{format_change(stock_cost_change)}）")

    with col6:
        # 計算股票損益變化
        start_stock_profit = start_stock_total - start_stock_cost_total
        end_stock_profit = end_stock_total - end_stock_cost_total
        stock_profit_change = end_stock_profit - start_stock_profit
        st.metric(t('overview.metrics.stock_pnl_change'), format_change(stock_profit_change), format_pct(start_stock_profit, end_stock_profit) if start_stock_profit != 0 else "N/A")
        st.caption(f"{format_value(start_stock_profit)} → {format_value(end_stock_profit)}（{format_change(stock_profit_change)}）")

    with col7:
        if start_loans_out > 0 or end_loans_out > 0:
            st.metric(t('overview.metrics.loans_out_change'), format_change(loans_out_change), format_pct(start_loans_out, end_loans_out) if start_loans_out > 0 else "N/A")
            st.caption(f"{format_value(start_loans_out)} → {format_value(end_loans_out)}（{format_change(loans_out_change)}）")

    with col8:
        if start_liability > 0 or end_liability > 0:
            st.metric(t('overview.metrics.liability_change'), format_change(liability_change), format_pct(start_liability, end_liability))
            st.caption(f"{format_value(start_liability)} → {format_value(end_liability)}（{format_change(liability_change)}）")

    # ========== 顯示匯率比較表 ==========
    all_currencies = [c for c in config.get('exchange_rate', {}).keys() if c != '臺幣']
    if all_currencies:
        with st.expander("💱 匯率變化比較", expanded=False):
            fx_comparison = []
            for currency in all_currencies:
                start_rate = get_rate_for_date(config, start_date, currency)
                end_rate = get_rate_for_date(config, end_date, currency)
                rate_change = end_rate - start_rate
                rate_pct = (rate_change / start_rate * 100) if start_rate > 0 else 0

                fx_comparison.append({
                    'currency': currency,
                    f'{start_date} 匯率': start_rate,
                    f'{end_date} 匯率': end_rate,
                    '變化': rate_change,
                    '變化率': f"{rate_pct:+.2f}%"
                })

            if fx_comparison:
                fx_df = pd.DataFrame(fx_comparison)
                # 使用 i18n 翻譯欄位名稱
                fx_col_mapping = {'currency': get_column_name('currency')}
                fx_df = fx_df.rename(columns=fx_col_mapping)
                st.dataframe(fx_df, hide_index=True, width='stretch')

                # 匯率影響說明
                if not use_unified_rate:
                    st.info("⚠️ 目前使用「各用當日匯率」模式，匯率變動會影響資產計算結果。如需消除匯率影響，請切換為「統一使用結束日匯率」模式。")

    st.divider()

    # 變化瀑布圖
    st.subheader(f"資產變化瀑布圖 ({currency_symbol})")

    waterfall_data = []
    waterfall_data.append({'類別': f'起始總資產\n({start_date})', '金額': to_display_currency(start_total), 'type': 'absolute'})

    # 按類型計算變化
    if not start_assets.empty or not end_assets.empty:
        all_types = set()
        if not start_assets.empty and 'type' in start_assets.columns:
            all_types.update(start_assets['type'].dropna().unique())
        if not end_assets.empty and 'type' in end_assets.columns:
            all_types.update(end_assets['type'].dropna().unique())

        for asset_type in sorted(all_types):
            start_val = start_assets[start_assets['type'] == asset_type]['twd_amount'].sum() if not start_assets.empty and 'type' in start_assets.columns else 0
            end_val = end_assets[end_assets['type'] == asset_type]['twd_amount'].sum() if not end_assets.empty and 'type' in end_assets.columns else 0
            change = end_val - start_val
            if change != 0:
                waterfall_data.append({'類別': asset_type, '金額': to_display_currency(change), 'type': 'relative'})

    # 股票變化
    if stock_change != 0:
        waterfall_data.append({'類別': '股票', '金額': to_display_currency(stock_change), 'type': 'relative'})

    # 民間借貸（借出應收）變化
    if loans_out_change != 0:
        waterfall_data.append({'類別': '借出應收', '金額': to_display_currency(loans_out_change), 'type': 'relative'})

    waterfall_data.append({'類別': f'結束總資產\n({end_date})', '金額': to_display_currency(end_total), 'type': 'total'})

    if len(waterfall_data) > 2:
        fig_waterfall = go.Figure(go.Waterfall(
            name="資產變化",
            orientation="v",
            measure=[d['type'] for d in waterfall_data],
            x=[d['類別'] for d in waterfall_data],
            y=[d['金額'] for d in waterfall_data],
            textposition="outside",
            text=[f"{currency_symbol}{d['金額']:,.0f}" if d['type'] == 'absolute' or d['type'] == 'total'
                  else f"{'+' if d['金額'] >= 0 else ''}{d['金額']:,.0f}" for d in waterfall_data],
            connector={"line": {"color": "rgb(63, 63, 63)"}},
            increasing={"marker": {"color": "#2ecc71"}},
            decreasing={"marker": {"color": "#e74c3c"}},
            totals={"marker": {"color": "#3498db"}}
        ))

        # 計算 Y 軸範圍（可配置起始百分比，使用顯示幣種金額）
        y_axis_pct = config.get('chart_settings', {}).get('y_axis_start_percent', 90) / 100
        display_start = to_display_currency(start_total)
        display_end = to_display_currency(end_total)
        min_val = min(display_start, display_end)
        max_val = max(display_start, display_end)
        y_base = min_val * y_axis_pct if min_val > 0 else 0
        y_top = max_val * 1.05 if max_val > 0 else max_val

        fig_waterfall.update_layout(
            title=f"資產變化瀑布圖（Y軸從{int(y_axis_pct*100)}%起始值開始以凸顯變化）",
            showlegend=False,
            height=400,
            yaxis=dict(
                range=[y_base, y_top],
                tickformat=",",
                tickprefix=currency_symbol
            )
        )

        st.plotly_chart(fig_waterfall, width='stretch')

    # ========== 股票-銀行連動分析 ==========
    st.divider()
    st.subheader(f"🔗 {t('overview.sections.stock_bank_linkage')}")

    # 載入期間內的股票交易記錄
    stock_trans_df = load_stock_transactions(start_date=start_date, end_date=end_date)

    # 依據人員篩選
    if not stock_trans_df.empty and selected_person != '全部':
        stock_trans_df = stock_trans_df[stock_trans_df['name'] == selected_person]

    if not stock_trans_df.empty:
        # 只保留買入/賣出交易
        buy_sell_trans = stock_trans_df[stock_trans_df['transaction_type'].isin(['買入', '賣出'])].copy()

        if not buy_sell_trans.empty:
            # 載入銀行賬戶資訊
            all_bank_assets = load_asset_metadata(include_closed=False)
            bank_assets = all_bank_assets[all_bank_assets['type'].isin(['活儲', '股票現金'])] if not all_bank_assets.empty else pd.DataFrame()
            bank_id_to_name = {}
            if not bank_assets.empty:
                for _, row in bank_assets.iterrows():
                    bank_id_to_name[row['id']] = f"{row['institution']}-{row['type']}({row['currency']})"

            # 為每筆交易查詢連接的銀行賬戶
            linkage_data = []
            total_buy_amount = 0
            total_sell_amount = 0

            for _, trans in buy_sell_trans.iterrows():
                trans_type = trans['transaction_type']
                trans_amount = trans.get('twd_amount', 0) or (trans.get('amount', 0) * trans.get('exchange_rate', 1))

                # 查詢此股票的連接銀行賬戶
                linked_bank_id = get_holding_linked_bank(trans['name'], trans['code'])
                linked_bank_name = bank_id_to_name.get(linked_bank_id, '未設定') if linked_bank_id else '未設定'

                if trans_type == '買入':
                    bank_effect = -trans_amount  # 買入時銀行減少
                    total_buy_amount += trans_amount
                else:  # 賣出
                    bank_effect = trans_amount  # 賣出時銀行增加
                    total_sell_amount += trans_amount

                linkage_data.append({
                    'date': trans['date'].strftime('%Y-%m-%d') if hasattr(trans['date'], 'strftime') else str(trans['date'])[:10],
                    'name': trans['name'],
                    '股票': f"{trans['stock_name']}({trans['code']})",
                    'transaction_type': trans_type,
                    'shares': trans['shares'],
                    '金額': trans_amount,
                    '連接銀行': linked_bank_name,
                    '銀行影響': bank_effect
                })

            if linkage_data:
                # 顯示摘要（轉換為顯示幣種）
                col1, col2, col3 = st.columns(3)
                with col1:
                    buy_display = to_display_currency(total_buy_amount)
                    st.metric(t('overview.metrics.buy_total'), f"{currency_symbol}{buy_display:,.0f}", delta=f"-{currency_symbol}{buy_display:,.0f} (銀行)", delta_color="inverse")
                with col2:
                    sell_display = to_display_currency(total_sell_amount)
                    st.metric(t('overview.metrics.sell_total'), f"{currency_symbol}{sell_display:,.0f}", delta=f"+{currency_symbol}{sell_display:,.0f} (銀行)")
                with col3:
                    net_flow = total_sell_amount - total_buy_amount
                    net_display = to_display_currency(net_flow)
                    st.metric(t('overview.metrics.net_cash_flow'), f"{currency_symbol}{net_display:+,.0f}",
                              delta="資金流入銀行" if net_flow > 0 else "資金流出銀行" if net_flow < 0 else "平衡")

                # 顯示連動明細表
                with st.expander("📋 股票交易連動明細", expanded=False):
                    linkage_df = pd.DataFrame(linkage_data)
                    # 格式化顯示（轉換為顯示幣種）
                    display_linkage = linkage_df.copy()
                    display_linkage['shares'] = display_linkage['shares'].apply(lambda x: f"{x:,.0f}")
                    display_linkage['金額'] = display_linkage['金額'].apply(lambda x: f"{currency_symbol}{to_display_currency(x):,.0f}")
                    display_linkage['銀行影響'] = display_linkage['銀行影響'].apply(lambda x: f"{'+' if x >= 0 else ''}{to_display_currency(x):,.0f}")

                    st.dataframe(display_linkage, width='stretch', hide_index=True)

                # 按銀行賬戶匯總影響
                st.write("**按銀行賬戶匯總**")
                bank_summary = {}
                for item in linkage_data:
                    bank = item['連接銀行']
                    if bank not in bank_summary:
                        bank_summary[bank] = {'買入扣款': 0, '賣出入帳': 0}
                    if item['transaction_type'] == '買入':
                        bank_summary[bank]['買入扣款'] += item['金額']
                    else:
                        bank_summary[bank]['賣出入帳'] += item['金額']

                bank_summary_data = []
                for bank, amounts in bank_summary.items():
                    net = amounts['賣出入帳'] - amounts['買入扣款']
                    bank_summary_data.append({
                        '銀行賬戶': bank,
                        '買入扣款': f"-{currency_symbol}{to_display_currency(amounts['買入扣款']):,.0f}" if amounts['買入扣款'] > 0 else "-",
                        '賣出入帳': f"+{currency_symbol}{to_display_currency(amounts['賣出入帳']):,.0f}" if amounts['賣出入帳'] > 0 else "-",
                        '淨影響': f"{'+' if net >= 0 else ''}{to_display_currency(net):,.0f}"
                    })

                if bank_summary_data:
                    st.dataframe(pd.DataFrame(bank_summary_data), width='stretch', hide_index=True)

                # 連動說明
                st.caption("💡 **說明**: 股票買入時，連接銀行賬戶會自動扣款；賣出時，資金會自動入帳。上表顯示期間內股票交易對各銀行賬戶的影響。")
        else:
            st.info("📭 期間內沒有股票買入/賣出交易記錄")
    else:
        st.info("📭 期間內沒有股票交易記錄")

    st.divider()

    # 詳細比較表格
    st.subheader(t('overview.sections.type_comparison'))

    # 合併資料建立比較表
    comparison_data = []

    # 非股票資產按類型
    all_types = set()
    if not start_assets.empty and 'type' in start_assets.columns:
        all_types.update(start_assets['type'].dropna().unique())
    if not end_assets.empty and 'type' in end_assets.columns:
        all_types.update(end_assets['type'].dropna().unique())

    for asset_type in sorted(all_types):
        start_val = start_assets[start_assets['type'] == asset_type]['twd_amount'].sum() if not start_assets.empty and 'type' in start_assets.columns else 0
        end_val = end_assets[end_assets['type'] == asset_type]['twd_amount'].sum() if not end_assets.empty and 'type' in end_assets.columns else 0
        change = end_val - start_val
        pct = ((end_val - start_val) / abs(start_val) * 100) if start_val != 0 else (100 if end_val > 0 else 0)

        comparison_data.append({
            'type': asset_type,
            f'{start_date}': start_val,
            f'{end_date}': end_val,
            '變化金額': change,
            '變化率': pct
        })

    # 加入股票
    if start_stock_total > 0 or end_stock_total > 0:
        pct = ((end_stock_total - start_stock_total) / abs(start_stock_total) * 100) if start_stock_total != 0 else (100 if end_stock_total > 0 else 0)
        comparison_data.append({
            'type': '股票',
            f'{start_date}': start_stock_total,
            f'{end_date}': end_stock_total,
            '變化金額': stock_change,
            '變化率': pct
        })

    # 加入借出應收（民間借貸）
    if start_loans_out > 0 or end_loans_out > 0:
        pct = ((end_loans_out - start_loans_out) / abs(start_loans_out) * 100) if start_loans_out != 0 else (100 if end_loans_out > 0 else 0)
        comparison_data.append({
            'type': '借出應收',
            f'{start_date}': start_loans_out,
            f'{end_date}': end_loans_out,
            '變化金額': loans_out_change,
            '變化率': pct
        })

    if comparison_data:
        comparison_df = pd.DataFrame(comparison_data)

        # 加入合計行
        total_row = {
            'type': '合計',
            f'{start_date}': start_total,
            f'{end_date}': end_total,
            '變化金額': total_change,
            '變化率': ((end_total - start_total) / abs(start_total) * 100) if start_total != 0 else 0
        }
        comparison_df = pd.concat([comparison_df, pd.DataFrame([total_row])], ignore_index=True)

        # 格式化顯示（轉換為顯示幣種）
        display_df = comparison_df.copy()
        display_df[f'{start_date}'] = display_df[f'{start_date}'].apply(lambda x: f"{currency_symbol}{to_display_currency(x):,.0f}")
        display_df[f'{end_date}'] = display_df[f'{end_date}'].apply(lambda x: f"{currency_symbol}{to_display_currency(x):,.0f}")
        display_df['變化金額'] = display_df['變化金額'].apply(lambda x: f"{'+' if x >= 0 else ''}{to_display_currency(x):,.0f}")
        display_df['變化率'] = display_df['變化率'].apply(lambda x: f"{x:+.1f}%")
        # 使用 i18n 翻譯欄位名稱
        comp_col_mapping = {
            'type': get_column_name('type'),
            '變化金額': get_column_name('change_amount'),
            '變化率': get_column_name('change_rate')
        }
        display_df = display_df.rename(columns=comp_col_mapping)

        st.dataframe(display_df, width='stretch', hide_index=True)

    # ========== 差異細項展示 ==========
    st.divider()
    st.subheader(f"📋 {t('overview.sections.diff_details')}")

    # 建立資產差異細項比較
    if not start_assets.empty or not end_assets.empty:
        # 取得所有資產ID
        start_ids = set(start_assets['asset_id'].tolist()) if not start_assets.empty and 'asset_id' in start_assets.columns else set()
        end_ids = set(end_assets['asset_id'].tolist()) if not end_assets.empty and 'asset_id' in end_assets.columns else set()
        all_asset_ids = start_ids | end_ids

        # 載入現有的差異備註
        existing_notes = get_diff_notes_dict(start_date, end_date)

        diff_items = []
        for asset_id in all_asset_ids:
            start_row = start_assets[start_assets['asset_id'] == asset_id].iloc[0] if not start_assets.empty and asset_id in start_ids else None
            end_row = end_assets[end_assets['asset_id'] == asset_id].iloc[0] if not end_assets.empty and asset_id in end_ids else None

            # 取得現有備註
            note_key = f"asset_{asset_id}"
            existing_note = existing_notes.get(note_key, '')

            if start_row is not None and end_row is not None:
                # 兩邊都有 - 計算差異
                start_val = start_row['twd_amount']
                end_val = end_row['twd_amount']
                change = end_val - start_val

                if abs(change) >= 1:  # 只顯示有變化的
                    diff_items.append({
                        '_asset_id': asset_id,
                        'type': end_row['type'],
                        'institution': end_row['institution'],
                        'name': end_row['name'],
                        'currency': end_row['currency'],
                        f'{start_date}': start_val,
                        f'{end_date}': end_val,
                        '變化金額': change,
                        'status': '📊 變更',
                        '異動內容': existing_note
                    })
            elif start_row is not None:
                # 只有起始 - 已結清或移除
                diff_items.append({
                    '_asset_id': asset_id,
                    'type': start_row['type'],
                    'institution': start_row['institution'],
                    'name': start_row['name'],
                    'currency': start_row['currency'],
                    f'{start_date}': start_row['twd_amount'],
                    f'{end_date}': 0,
                    '變化金額': -start_row['twd_amount'],
                    'status': '🔴 結清',
                    '異動內容': existing_note
                })
            else:
                # 只有結束 - 新增
                diff_items.append({
                    '_asset_id': asset_id,
                    'type': end_row['type'],
                    'institution': end_row['institution'],
                    'name': end_row['name'],
                    'currency': end_row['currency'],
                    f'{start_date}': 0,
                    f'{end_date}': end_row['twd_amount'],
                    '變化金額': end_row['twd_amount'],
                    'status': '🟢 新增',
                    '異動內容': existing_note
                })

        if diff_items:
            # 按變化金額絕對值排序
            diff_items.sort(key=lambda x: abs(x['變化金額']), reverse=True)
            diff_df = pd.DataFrame(diff_items)

            # 顯示差異項目數量
            changed_count = len([d for d in diff_items if d['status'] == '📊 變更'])
            added_count = len([d for d in diff_items if d['status'] == '🟢 新增'])
            closed_count = len([d for d in diff_items if d['status'] == '🔴 結清'])

            st.caption(f"共 {len(diff_items)} 項有差異：變更 {changed_count} 項 / 新增 {added_count} 項 / 結清 {closed_count} 項")

            # 格式化顯示（轉換為顯示幣種）
            display_diff_df = diff_df.copy()
            display_diff_df[f'{start_date}_fmt'] = display_diff_df[f'{start_date}'].apply(lambda x: f"{currency_symbol}{to_display_currency(x):,.0f}")
            display_diff_df[f'{end_date}_fmt'] = display_diff_df[f'{end_date}'].apply(lambda x: f"{currency_symbol}{to_display_currency(x):,.0f}")
            display_diff_df['變化金額_fmt'] = display_diff_df['變化金額'].apply(lambda x: f"{'+' if x >= 0 else ''}{to_display_currency(x):,.0f}")

            # 使用 data_editor 讓用戶可編輯異動內容
            edited_df = st.data_editor(
                display_diff_df[['status', 'type', 'institution', 'name', 'currency', f'{start_date}_fmt', f'{end_date}_fmt', '變化金額_fmt', '異動內容']].rename(columns={
                    f'{start_date}_fmt': start_date,
                    f'{end_date}_fmt': end_date,
                    '變化金額_fmt': '變化金額'
                }),
                width='stretch',
                hide_index=True,
                disabled=['status', 'type', 'institution', 'name', 'currency', start_date, end_date, '變化金額'],
                column_config={
                    'status': st.column_config.TextColumn('status', width='small'),
                    'type': st.column_config.TextColumn('type', width='small'),
                    'institution': st.column_config.TextColumn('institution', width='small'),
                    'name': st.column_config.TextColumn('name', width='small'),
                    'currency': st.column_config.TextColumn('currency', width='small'),
                    '異動內容': st.column_config.TextColumn('異動內容', width='large', help='輸入變動原因說明'),
                },
                key='asset_diff_editor'
            )

            # 儲存異動內容按鈕
            if st.button("💾 儲存異動內容", key='save_asset_diff_notes'):
                saved_count = 0
                for idx, row in edited_df.iterrows():
                    asset_id = diff_df.iloc[idx]['_asset_id']
                    new_note = row['異動內容'] if pd.notna(row['異動內容']) else ''
                    if new_note:
                        save_diff_note('asset', asset_id, start_date, end_date, new_note)
                        saved_count += 1
                if saved_count > 0:
                    st.success(f"已儲存 {saved_count} 筆異動內容")
                else:
                    st.info(t('messages.info.no_changes_to_save'))
        else:
            st.info(t('messages.info.no_non_stock_changes'))
    else:
        st.info(t('messages.info.no_asset_data_to_compare'))

    # ========== 民間借貸差異細項 ==========
    loans_df = load_personal_loans(include_closed=True)
    if not loans_df.empty:
        # 篩選在日期範圍內有效的借貸
        start_date_obj = datetime.strptime(start_date, '%Y-%m-%d').date()
        end_date_obj = datetime.strptime(end_date, '%Y-%m-%d').date()

        # 載入現有的借貸差異備註
        loan_existing_notes = get_diff_notes_dict(start_date, end_date)

        loan_diff_items = []
        for _, loan in loans_df.iterrows():
            loan_id = loan.get('id', 0)
            loan_start_str = loan.get('loan_date', '')
            loan_end_str = loan.get('closed_date', '')
            loan_start = datetime.strptime(loan_start_str, '%Y-%m-%d').date() if loan_start_str and pd.notna(loan_start_str) else None
            loan_end = datetime.strptime(loan_end_str, '%Y-%m-%d').date() if loan_end_str and pd.notna(loan_end_str) else None

            # 判斷在起始日和結束日的狀態
            in_start = loan_start and loan_start <= start_date_obj and (not loan_end or loan_end > start_date_obj)
            in_end = loan_start and loan_start <= end_date_obj and (not loan_end or loan_end > end_date_obj)

            # 如果姓名篩選有值，則過濾
            if selected_person != '全部':
                if loan.get('owner_name') != selected_person:
                    continue

            # 只顯示借出（資產），借入（負債）另外處理
            if loan['loan_type'] != '借出':
                continue

            # 計算臺幣金額
            currency = loan.get('currency', '臺幣')
            amount = loan.get('amount', 0)
            rate = get_rate_for_date(config, end_date, currency)
            twd_amount = amount * rate

            # 取得現有備註
            loan_note_key = f"loan_{loan_id}"
            loan_existing_note = loan_existing_notes.get(loan_note_key, '')

            if in_start and in_end:
                # 兩邊都有 - 無變化（或金額變化，但民間借貸金額通常不變）
                pass  # 不顯示無變化的項目
            elif in_start and not in_end:
                # 起始有，結束沒有 - 已還清
                loan_diff_items.append({
                    '_loan_id': loan_id,
                    'type': '民間借貸',
                    'institution': loan.get('other_name', ''),
                    'name': loan.get('owner_name', ''),
                    'currency': currency,
                    f'{start_date}': twd_amount,
                    f'{end_date}': 0,
                    '變化金額': -twd_amount,
                    'status': '🔴 已還清',
                    '異動內容': loan_existing_note
                })
            elif not in_start and in_end:
                # 起始沒有，結束有 - 新增
                loan_diff_items.append({
                    '_loan_id': loan_id,
                    'type': '民間借貸',
                    'institution': loan.get('other_name', ''),
                    'name': loan.get('owner_name', ''),
                    'currency': currency,
                    f'{start_date}': 0,
                    f'{end_date}': twd_amount,
                    '變化金額': twd_amount,
                    'status': '🟢 新增',
                    '異動內容': loan_existing_note
                })

        if loan_diff_items:
            st.divider()
            st.subheader(f"🤝 {t('overview.sections.loan_diff_details')}")

            loan_diff_items.sort(key=lambda x: abs(x['變化金額']), reverse=True)
            loan_diff_df = pd.DataFrame(loan_diff_items)

            added_count = len([d for d in loan_diff_items if d['status'] == '🟢 新增'])
            cleared_count = len([d for d in loan_diff_items if d['status'] == '🔴 已還清'])
            st.caption(f"共 {len(loan_diff_items)} 筆有變化：新增 {added_count} 筆 / 已還清 {cleared_count} 筆")

            # 格式化顯示（轉換為顯示幣種）
            display_loan_df = loan_diff_df.copy()
            display_loan_df[f'{start_date}_fmt'] = display_loan_df[f'{start_date}'].apply(lambda x: f"{currency_symbol}{to_display_currency(x):,.0f}")
            display_loan_df[f'{end_date}_fmt'] = display_loan_df[f'{end_date}'].apply(lambda x: f"{currency_symbol}{to_display_currency(x):,.0f}")
            display_loan_df['變化金額_fmt'] = display_loan_df['變化金額'].apply(lambda x: f"{'+' if x >= 0 else ''}{to_display_currency(x):,.0f}")

            # 使用 data_editor 讓用戶可編輯異動內容
            edited_loan_df = st.data_editor(
                display_loan_df[['status', 'type', 'institution', 'name', 'currency', f'{start_date}_fmt', f'{end_date}_fmt', '變化金額_fmt', '異動內容']].rename(columns={
                    f'{start_date}_fmt': start_date,
                    f'{end_date}_fmt': end_date,
                    '變化金額_fmt': '變化金額'
                }),
                width='stretch',
                hide_index=True,
                disabled=['status', 'type', 'institution', 'name', 'currency', start_date, end_date, '變化金額'],
                column_config={
                    'status': st.column_config.TextColumn('status', width='small'),
                    'type': st.column_config.TextColumn('type', width='small'),
                    'institution': st.column_config.TextColumn('對方', width='small'),
                    'name': st.column_config.TextColumn('己方', width='small'),
                    'currency': st.column_config.TextColumn('currency', width='small'),
                    '異動內容': st.column_config.TextColumn('異動內容', width='large', help='輸入變動原因說明'),
                },
                key='loan_diff_editor'
            )

            # 儲存異動內容按鈕
            if st.button("💾 儲存借貸異動內容", key='save_loan_diff_notes'):
                saved_count = 0
                for idx, row in edited_loan_df.iterrows():
                    loan_id = loan_diff_df.iloc[idx]['_loan_id']
                    new_note = row['異動內容'] if pd.notna(row['異動內容']) else ''
                    if new_note:
                        save_diff_note('loan', loan_id, start_date, end_date, new_note)
                        saved_count += 1
                if saved_count > 0:
                    st.success(f"已儲存 {saved_count} 筆借貸異動內容")
                else:
                    st.info(t('messages.info.no_changes_to_save'))

    # 變化率圓環圖
    st.divider()
    st.subheader(t('overview.sections.change_contribution'))

    col1, col2 = st.columns(2)

    with col1:
        # 正向變化
        positive_changes = [d for d in comparison_data if d['變化金額'] > 0 and d['type'] != '合計']
        if positive_changes:
            pos_df = pd.DataFrame(positive_changes)
            type_col = get_column_name('type')
            change_col = t('columns.change_amount')
            pos_df = pos_df.rename(columns={'type': type_col, '變化金額': change_col})
            fig_pos = px.pie(pos_df, values=change_col, names=type_col,
                            title=t('analysis.charts.increased_items'),
                            color_discrete_sequence=px.colors.sequential.Greens)
            fig_pos.update_traces(textposition='inside', textinfo='percent+label')
            st.plotly_chart(fig_pos, width='stretch')
        else:
            st.info(t('messages.info.no_added_items'))

    with col2:
        # 負向變化
        negative_changes = [{'type': d['type'], '變化金額': abs(d['變化金額'])} for d in comparison_data if d['變化金額'] < 0 and d['type'] != '合計']
        if negative_changes:
            neg_df = pd.DataFrame(negative_changes)
            type_col = get_column_name('type')
            change_col = t('columns.change_amount')
            neg_df = neg_df.rename(columns={'type': type_col, '變化金額': change_col})
            fig_neg = px.pie(neg_df, values=change_col, names=type_col,
                            title=t('analysis.charts.decreased_items'),
                            color_discrete_sequence=px.colors.sequential.Reds)
            fig_neg.update_traces(textposition='inside', textinfo='percent+label')
            st.plotly_chart(fig_neg, width='stretch')
        else:
            st.info(t('messages.info.no_reduced_items'))

    # 股票個股差異分析
    if not start_stocks_detail.empty or not end_stocks_detail.empty:
        st.divider()
        st.subheader(f"📈 {t('overview.sections.stock_diff_analysis')}")

        # 收集所有股票代號
        all_stock_codes = set()
        if not start_stocks_detail.empty and 'code' in start_stocks_detail.columns:
            all_stock_codes.update(start_stocks_detail['code'].dropna().unique())
        if not end_stocks_detail.empty and 'code' in end_stocks_detail.columns:
            all_stock_codes.update(end_stocks_detail['code'].dropna().unique())

        stock_comparison = []
        for code in sorted(all_stock_codes):
            # 起始資料
            start_stock_data = start_stocks_detail[start_stocks_detail['code'] == code] if not start_stocks_detail.empty and 'code' in start_stocks_detail.columns else pd.DataFrame()
            # 結束資料
            end_stock_data = end_stocks_detail[end_stocks_detail['code'] == code] if not end_stocks_detail.empty and 'code' in end_stocks_detail.columns else pd.DataFrame()

            # 取得stock_name
            stock_name = ''
            if not start_stock_data.empty and 'stock_name' in start_stock_data.columns:
                stock_name = start_stock_data['stock_name'].iloc[0]
            elif not end_stock_data.empty and 'stock_name' in end_stock_data.columns:
                stock_name = end_stock_data['stock_name'].iloc[0]

            # 計算各項數值
            start_shares = start_stock_data['shares'].sum() if not start_stock_data.empty and 'shares' in start_stock_data.columns else 0
            end_shares = end_stock_data['shares'].sum() if not end_stock_data.empty and 'shares' in end_stock_data.columns else 0

            start_price = start_stock_data['market_price'].iloc[0] if not start_stock_data.empty and 'market_price' in start_stock_data.columns and len(start_stock_data) > 0 else 0
            end_price = end_stock_data['market_price'].iloc[0] if not end_stock_data.empty and 'market_price' in end_stock_data.columns and len(end_stock_data) > 0 else 0

            start_value = start_stock_data['twd_market_value'].sum() if not start_stock_data.empty and 'twd_market_value' in start_stock_data.columns else 0
            end_value = end_stock_data['twd_market_value'].sum() if not end_stock_data.empty and 'twd_market_value' in end_stock_data.columns else 0

            # 持股成本
            start_cost = start_stock_data['twd_cost'].sum() if not start_stock_data.empty and 'twd_cost' in start_stock_data.columns else 0
            end_cost = end_stock_data['twd_cost'].sum() if not end_stock_data.empty and 'twd_cost' in end_stock_data.columns else 0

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
                'code': code,
                'stock_name': stock_name,
                'start_shares': start_shares,
                'end_shares': end_shares,
                'shares_change': shares_change,
                'start_price': start_price,
                'end_price': end_price,
                'price_change': price_change,
                'price_change_rate': price_pct,
                'start_cost': start_cost,
                'end_cost': end_cost,
                'cost_change': cost_change,
                'cost_change_rate': cost_pct,
                'start_value': start_value,
                'end_value': end_value,
                'value_change': value_change,
                'value_change_rate': value_pct,
                'start_pnl': start_profit,
                'end_pnl': end_profit,
                'pnl_change': profit_change
            })

        if stock_comparison:
            stock_comp_df = pd.DataFrame(stock_comparison)

            # ===== 總結說明 =====
            st.write("**📊 個股差異總結**")

            total_stocks = len(stock_comp_df)
            # 基於股價變化計算漲跌家數（只計算期初期末都有持股的）
            held_stocks = stock_comp_df[(stock_comp_df['start_shares'] > 0) & (stock_comp_df['end_shares'] > 0)]
            gainers = len(held_stocks[held_stocks['price_change'] > 0]) if not held_stocks.empty else 0
            losers = len(held_stocks[held_stocks['price_change'] < 0]) if not held_stocks.empty else 0

            total_value_change = stock_comp_df['value_change'].sum()
            total_cost_change = stock_comp_df['cost_change'].sum()
            total_profit_change = stock_comp_df['pnl_change'].sum()

            # 找出表現最好和最差的股票（基於股價變化率，排除新買入/完全賣出的股票）
            if not held_stocks.empty:
                best_stock = held_stocks.loc[held_stocks['price_change_rate'].idxmax()]
                worst_stock = held_stocks.loc[held_stocks['price_change_rate'].idxmin()]
            else:
                best_stock = stock_comp_df.loc[stock_comp_df['value_change'].idxmax()]
                worst_stock = stock_comp_df.loc[stock_comp_df['value_change'].idxmin()]

            sum_col1, sum_col2, sum_col3, sum_col4 = st.columns(4)
            with sum_col1:
                st.metric(t('overview.metrics.stock_count_label'), f"{total_stocks}",
                         delta=f"📈{gainers} 📉{losers}" if gainers + losers > 0 else None,
                         delta_color="off")
            with sum_col2:
                st.metric(t('overview.metrics.value_change'), f"{currency_symbol}{to_display_currency(total_value_change):+,.0f}",
                         delta=f"{'增加' if total_value_change >= 0 else '減少'}",
                         delta_color="normal" if total_value_change >= 0 else "inverse")
            with sum_col3:
                st.metric(t('overview.metrics.cost_change'), f"{currency_symbol}{to_display_currency(total_cost_change):+,.0f}",
                         delta=f"{'增購' if total_cost_change > 0 else '減持' if total_cost_change < 0 else '持平'}",
                         delta_color="off")
            with sum_col4:
                st.metric(t('overview.metrics.pnl_change'), f"{currency_symbol}{to_display_currency(total_profit_change):+,.0f}",
                         delta=f"{'獲利增加' if total_profit_change >= 0 else '獲利減少'}",
                         delta_color="normal" if total_profit_change >= 0 else "inverse")

            # 顯示最佳與最差（基於股價變化率）
            best_worst_col1, best_worst_col2 = st.columns(2)
            with best_worst_col1:
                best_color = "🔴" if best_stock['price_change_rate'] > 0 else "🟢"
                best_price_change = best_stock['price_change_rate']
                st.success(f"**最佳表現**: {best_color} {best_stock['code']} {best_stock['stock_name']} ({best_price_change:+.1f}%)")
            with best_worst_col2:
                worst_color = "🟢" if worst_stock['price_change_rate'] < 0 else "🔴"
                worst_price_change = worst_stock['price_change_rate']
                st.error(f"**最差表現**: {worst_color} {worst_stock['code']} {worst_stock['stock_name']} ({worst_price_change:+.1f}%)")

            # ===== 期間內已實現盈虧 =====
            all_trans = load_stock_transactions()
            if not all_trans.empty:
                # 篩選期間內的賣出交易
                sell_trans = all_trans[all_trans['transaction_type'] == '賣出'].copy()
                if not sell_trans.empty:
                    sell_trans = sell_trans[(sell_trans['date'] >= start_date) & (sell_trans['date'] <= end_date)]

                    # 若有姓名篩選
                    if selected_person != '全部' and 'name' in sell_trans.columns:
                        sell_trans = sell_trans[sell_trans['name'] == selected_person]

                    if not sell_trans.empty:
                        # 計算盈虧：盈虧 = 價金 - (賣出股數 × 平均成本) - 手續費 - 交易稅
                        diff_problem_count = 0
                        def calc_realized_profit(row):
                            nonlocal diff_problem_count
                            if pd.isna(row['holding_cost']) or row['holding_cost'] <= 0:
                                return 0
                            shares_before = row.get('shares_before_sell', 0) or 0
                            if pd.notna(shares_before) and shares_before > 0:
                                avg_cost = row['holding_cost'] / shares_before
                                sell_cost = row['shares'] * avg_cost
                                return row['amount'] - sell_cost - row['fee'] - row['tax']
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
                            st.metric(t('overview.metrics.realized_pnl'), f"{currency_symbol}{to_display_currency(realized_profit):+,.0f}",
                                     delta=f"{profit_color} {'獲利' if realized_profit >= 0 else '虧損'}",
                                     delta_color="off")
                        with realized_col2:
                            st.metric(t('overview.metrics.sell_count'), f"{realized_sell_count}",
                                     delta=f"🔴{realized_win}勝 🟢{realized_loss}敗",
                                     delta_color="off")
                        with realized_col3:
                            # 顯示賣出個股明細
                            sell_by_stock = sell_trans.groupby('stock_name')['盈虧'].sum().sort_values(ascending=False)
                            if len(sell_by_stock) > 0:
                                top_sell = sell_by_stock.iloc[0]
                                top_name = sell_by_stock.index[0]
                                st.metric(t('overview.metrics.best_sell'), f"{top_name}",
                                         delta=f"{currency_symbol}{to_display_currency(top_sell):+,.0f}",
                                         delta_color="normal" if top_sell >= 0 else "inverse")

            st.divider()

            # ===== 市值變化與成本變化長條圖 =====
            fig_stock = go.Figure()

            # 按市值變化排序
            stock_comp_df_sorted = stock_comp_df.sort_values('value_change', ascending=True)

            # 使用更清晰的標籤格式（加上股價變化率）
            stock_labels = [f"<b>{row['code']}</b> {row['stock_name']} ({row['price_change_rate']:+.1f}%)" for _, row in stock_comp_df_sorted.iterrows()]

            # 市值變化（紅賺綠賠，轉換為顯示幣種）
            display_value_change = stock_comp_df_sorted['value_change'].apply(to_display_currency)
            value_colors = ['#FF4136' if x >= 0 else '#2ECC40' for x in display_value_change]
            fig_stock.add_trace(go.Bar(
                name='📈 市值變化',
                y=stock_labels,
                x=display_value_change,
                orientation='h',
                marker=dict(
                    color=value_colors,
                    line=dict(color='rgba(0,0,0,0.3)', width=1)
                ),
                text=[f"<b>{'+' if x >= 0 else ''}{x:,.0f}</b>" for x in display_value_change],
                textposition='outside',
                textfont=dict(size=11),
                hovertemplate='<b>%{y}</b><br>市值變化: ' + currency_symbol + '%{x:,.0f}<extra></extra>'
            ))

            # 成本變化（藍色=增購，橙色=減持，轉換為顯示幣種）
            display_cost_change = stock_comp_df_sorted['cost_change'].apply(to_display_currency)
            cost_colors = ['#0074D9' if x >= 0 else '#FF851B' for x in display_cost_change]
            fig_stock.add_trace(go.Bar(
                name='💰 成本變化',
                y=stock_labels,
                x=display_cost_change,
                orientation='h',
                marker=dict(
                    color=cost_colors,
                    line=dict(color='rgba(0,0,0,0.2)', width=1),
                    opacity=0.75
                ),
                text=[f"{'+' if x >= 0 else ''}{x:,.0f}" for x in display_cost_change],
                textposition='outside',
                textfont=dict(size=10),
                hovertemplate='<b>%{y}</b><br>成本變化: ' + currency_symbol + '%{x:,.0f}<extra></extra>'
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
                title=f"📊 個股變化分析（市值變化 vs 成本變化）- {display_currency}",
                xaxis_title=f"金額變化 ({currency_symbol})",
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

            st.plotly_chart(fig_stock, width='stretch')

            # 圖例說明
            legend_col1, legend_col2 = st.columns(2)
            with legend_col1:
                st.caption("📈 **市值變化**: 🔴 紅色=增加 | 🟢 綠色=減少")
            with legend_col2:
                st.caption("💰 **成本變化**: 🔵 藍色=增購 | ⚪ 灰色=減持")

            # 詳細表格
            st.write("**個股詳細比較**")

            # 建立用於樣式的原始數值 DataFrame
            style_df = stock_comp_df[['code', 'stock_name',
                                       'start_shares', 'end_shares', 'shares_change',
                                       'start_price', 'end_price', 'price_change', 'price_change_rate',
                                       'start_value', 'end_value', 'value_change',
                                       'start_cost', 'end_cost', 'cost_change',
                                       'start_pnl', 'end_pnl', 'pnl_change']].copy()

            # 讀取盈虧顏色設定
            color_convention = config.get('chart_settings', {}).get('pnl_color_convention', 'taiwan')
            if color_convention in ['taiwan', 'china']:
                profit_color = 'red'
                loss_color = 'green'
            else:  # us
                profit_color = 'green'
                loss_color = 'red'

            # 轉換成本和市值為顯示幣種
            for col in ['start_cost', 'end_cost', 'cost_change', 'start_value', 'end_value', 'value_change', 'start_pnl', 'end_pnl', 'pnl_change']:
                if col in style_df.columns:
                    style_df[col] = style_df[col].apply(to_display_currency)

            # 使用 i18n 翻譯欄位名稱
            stock_col_mapping = {col: get_column_name(col) for col in style_df.columns}
            style_df = style_df.rename(columns=stock_col_mapping)

            # 取得翻譯後的欄位名稱
            translated_profit_cols = [get_column_name(c) for c in ['start_pnl', 'end_pnl', 'pnl_change', 'value_change', 'price_change_rate']]

            # 定義樣式函數
            def style_profit_loss(val, col_name):
                if col_name in translated_profit_cols:
                    if isinstance(val, (int, float)):
                        if val > 0:
                            return f'color: {profit_color}; font-weight: bold'
                        elif val < 0:
                            return f'color: {loss_color}'
                return ''

            # 格式化字典（使用翻譯後的欄位名稱）
            format_dict = {
                get_column_name('start_shares'): '{:,.0f}',
                get_column_name('end_shares'): '{:,.0f}',
                get_column_name('shares_change'): '{:+,.0f}',
                get_column_name('start_price'): '{:,.2f}',
                get_column_name('end_price'): '{:,.2f}',
                get_column_name('price_change'): '{:+,.2f}',
                get_column_name('price_change_rate'): '{:+.1f}%',
                get_column_name('start_cost'): currency_symbol + '{:,.0f}',
                get_column_name('end_cost'): currency_symbol + '{:,.0f}',
                get_column_name('cost_change'): '{:+,.0f}',
                get_column_name('start_value'): currency_symbol + '{:,.0f}',
                get_column_name('end_value'): currency_symbol + '{:,.0f}',
                get_column_name('value_change'): '{:+,.0f}',
                get_column_name('start_pnl'): '{:+,.0f}',
                get_column_name('end_pnl'): '{:+,.0f}',
                get_column_name('pnl_change'): '{:+,.0f}'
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

            st.dataframe(styled_stock_df, width='stretch', hide_index=True)

            # 股價變化 vs 市值變化散點圖
            if len(stock_comparison) > 1:
                st.write("**📈 股價變化率 vs 市值變化率分析**")

                fig_scatter = px.scatter(
                    stock_comp_df,
                    x='price_change_rate',
                    y='value_change_rate',
                    size=stock_comp_df['end_value'].abs() + 1,
                    color='value_change',
                    color_continuous_scale=['#2ECC40', '#FFDC00', '#FF4136'],  # 綠→黃→紅（紅漲綠跌）
                    hover_name=stock_comp_df.apply(lambda r: f"{r['code']} {r['stock_name']}", axis=1),
                    hover_data={
                        'price_change_rate': ':.1f',
                        'value_change_rate': ':.1f',
                        'value_change': ':,.0f',
                        'pnl_change': ':,.0f'
                    },
                    labels={'price_change_rate': '股價變化率 (%)', 'value_change_rate': '市值變化率 (%)'}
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

                st.plotly_chart(fig_scatter, width='stretch')
                st.caption("💡 氣泡大小代表結束市值，顏色代表市值變化（紅漲綠跌）")

    # 按姓名比較
    st.divider()
    st.subheader(t('overview.sections.holder_comparison'))

    person_comparison = []
    all_persons = set()
    if not start_assets.empty and 'name' in start_assets.columns:
        all_persons.update(start_assets['name'].dropna().unique())
    if not end_assets.empty and 'name' in end_assets.columns:
        all_persons.update(end_assets['name'].dropna().unique())

    # 加入股票持有人
    if not start_stocks_detail.empty and 'name' in start_stocks_detail.columns:
        all_persons.update(start_stocks_detail['name'].dropna().unique())
    if not end_stocks_detail.empty and 'name' in end_stocks_detail.columns:
        all_persons.update(end_stocks_detail['name'].dropna().unique())

    for person in sorted(all_persons):
        # 非股票資產
        start_asset = start_assets[start_assets['name'] == person]['twd_amount'].sum() if not start_assets.empty and 'name' in start_assets.columns else 0
        end_asset = end_assets[end_assets['name'] == person]['twd_amount'].sum() if not end_assets.empty and 'name' in end_assets.columns else 0

        # 股票
        start_stock = start_stocks_detail[start_stocks_detail['name'] == person]['twd_market_value'].sum() if not start_stocks_detail.empty and 'name' in start_stocks_detail.columns else 0
        end_stock = end_stocks_detail[end_stocks_detail['name'] == person]['twd_market_value'].sum() if not end_stocks_detail.empty and 'name' in end_stocks_detail.columns else 0

        start_val = start_asset + start_stock
        end_val = end_asset + end_stock
        change = end_val - start_val
        pct = ((end_val - start_val) / abs(start_val) * 100) if start_val != 0 else (100 if end_val > 0 else 0)

        person_comparison.append({
            'name': person,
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
            x=[p['name'] for p in person_comparison],
            y=[p[f'{start_date}'] for p in person_comparison],
            marker_color='#3498db'
        ))
        fig_person.add_trace(go.Bar(
            name=end_date,
            x=[p['name'] for p in person_comparison],
            y=[p[f'{end_date}'] for p in person_comparison],
            marker_color='#2ecc71'
        ))

        # 計算 Y 軸範圍（可配置起始百分比）
        y_axis_pct = config.get('chart_settings', {}).get('y_axis_start_percent', 90) / 100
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

        st.plotly_chart(fig_person, width='stretch')

        # 顯示表格
        display_person_df = person_df.copy()
        display_person_df[f'{start_date}'] = display_person_df[f'{start_date}'].apply(lambda x: f"${x:,.0f}")
        display_person_df[f'{end_date}'] = display_person_df[f'{end_date}'].apply(lambda x: f"${x:,.0f}")
        display_person_df['變化金額'] = display_person_df['變化金額'].apply(lambda x: f"{'+' if x >= 0 else ''}{x:,.0f}")
        display_person_df['變化率'] = display_person_df['變化率'].apply(lambda x: f"{x:+.1f}%")

        st.dataframe(display_person_df, width='stretch', hide_index=True)


# ==================== 信用卡管理 ====================
