# -*- coding: utf-8 -*-
"""AI 綜合資產分析頁面"""

import os
import json
import streamlit as st
from datetime import datetime

from i18n import t
from ai_advisor import (
    gather_comprehensive_data, format_comprehensive_prompt,
    call_claude_code_cli, gather_market_data, search_stock_news,
    call_claude_api, call_openai_api, call_gemini_api, call_ollama_api,
    get_api_key,
    save_analysis_report_file, list_analysis_reports,
    read_analysis_report, delete_analysis_report,
)
from db_operations import (
    get_system_user_names_with_all,
    save_ai_analysis, load_ai_analysis_history, delete_ai_analysis,
)


def show_ai_analysis(config):
    st.header(f"🤖 {t('ai_analysis.title')}")

    tab1, tab2, tab3 = st.tabs([
        f"🔮 {t('ai_analysis.tabs.generate')}",
        f"📜 {t('ai_analysis.tabs.history')}",
        f"📂 {t('ai_analysis.tabs.reports')}",
    ])

    with tab1:
        show_ai_generate(config)
    with tab2:
        show_ai_history(config)
    with tab3:
        show_ai_report_viewer(config)


def show_ai_generate(config):
    """核心分析生成 Tab"""

    # Row 1: 分析對象 + AI 提供者 + 模型選擇
    ai_config = config.get('ai_settings', {})

    col1, col2, col3 = st.columns(3)
    with col1:
        selected_name = st.selectbox(
            t('ai_analysis.select_holder'),
            get_system_user_names_with_all(),
            key='ai_gen_name'
        )
    with col2:
        provider_options = [
            'Claude Code (CLI)',
            'Claude (Anthropic)',
            'OpenAI (GPT)',
            'Google (Gemini)',
            'Ollama (本地)',
        ]
        sys_provider = ai_config.get('provider', 'Claude Code (CLI)')
        default_idx = provider_options.index(sys_provider) if sys_provider in provider_options else 0

        selected_provider = st.selectbox(
            t('ai_analysis.select_provider'),
            provider_options,
            index=default_idx,
            key='ai_gen_provider'
        )
    with col3:
        # 根據提供者顯示對應的模型選項
        _model_options = {
            'Claude Code (CLI)': ['claude-opus-4-6 (預設)'],
            'Claude (Anthropic)': ['claude-opus-4-6', 'claude-sonnet-4-6', 'claude-sonnet-4-20250514', 'claude-haiku-4-5-20251001'],
            'OpenAI (GPT)': ['gpt-4o', 'gpt-4o-mini', 'gpt-4-turbo'],
            'Google (Gemini)': ['gemini-2.0-flash', 'gemini-1.5-pro', 'gemini-1.5-flash'],
            'Ollama (本地)': [ai_config.get('ollama_model', 'llama3.1')],
        }
        models = _model_options.get(selected_provider, ['default'])
        # 嘗試匹配已儲存的模型
        saved_model = ''
        if selected_provider == 'Claude (Anthropic)':
            saved_model = ai_config.get('claude_model', '')
        elif selected_provider == 'OpenAI (GPT)':
            saved_model = ai_config.get('openai_model', '')
        elif selected_provider == 'Google (Gemini)':
            saved_model = ai_config.get('gemini_model', '')
        model_idx = models.index(saved_model) if saved_model in models else 0

        selected_model = st.selectbox(
            t('ai_analysis.select_model') if 'ai_analysis.select_model' != t('ai_analysis.select_model') else '模型',
            models,
            index=model_idx,
            key='ai_gen_model'
        )

    # Row 2: 資產類別勾選
    st.write(f"**{t('ai_analysis.preview_title')}**")
    chk_cols = st.columns(7)
    with chk_cols[0]:
        inc_stocks = st.checkbox(t('ai_analysis.include_stocks'), value=True, key='ai_inc_stocks')
    with chk_cols[1]:
        inc_bank = st.checkbox(t('ai_analysis.include_bank_assets'), value=True, key='ai_inc_bank')
    with chk_cols[2]:
        inc_liab = st.checkbox(t('ai_analysis.include_liabilities'), value=True, key='ai_inc_liab')
    with chk_cols[3]:
        inc_loans = st.checkbox(t('ai_analysis.include_loans'), value=True, key='ai_inc_loans')
    with chk_cols[4]:
        inc_cards = st.checkbox(t('ai_analysis.include_credit_cards'), value=True, key='ai_inc_cards')
    with chk_cols[5]:
        inc_market = st.checkbox(t('ai_analysis.include_market_data'), value=True, key='ai_inc_market')
    with chk_cols[6]:
        inc_news = st.checkbox(t('ai_analysis.search_news'), value=True, key='ai_inc_news')

    # 預覽：收集數據摘要
    options = {
        'include_stocks': inc_stocks,
        'include_bank_assets': inc_bank,
        'include_liabilities': inc_liab,
        'include_loans': inc_loans,
        'include_credit_cards': inc_cards,
    }

    name_filter = selected_name if selected_name != '全部' else None

    # Row 3: 指標預覽
    preview_data = gather_comprehensive_data(config, name_filter, options)

    mcols = st.columns(4)
    stock_count = len(preview_data['stocks']['holdings_list'])
    bank_count = len(preview_data['bank_assets']['assets_list'])
    liab_count = len(preview_data['liabilities']['items_list'])
    net_worth = preview_data['summary']['net_worth_twd']

    mcols[0].metric(f"📈 {t('stock.title')}", f"{stock_count} 支")
    mcols[1].metric(f"🏦 {t('ai_analysis.include_bank_assets')}", f"{bank_count} 戶")
    mcols[2].metric(f"💳 {t('ai_analysis.include_liabilities')}", f"{liab_count} 項")
    mcols[3].metric(f"💰 {t('ai_analysis.net_worth')}", f"NT$ {net_worth:,.0f}")

    st.divider()

    # Row 4: 開始分析按鈕
    if st.button(f"🚀 {t('ai_analysis.start_analysis')}", type="primary", width='stretch'):
        _run_analysis(config, preview_data, selected_provider, selected_name,
                      name_filter, inc_market, inc_news, ai_config, selected_model)

    # Row 5: 顯示之前的分析結果（從 session_state）
    if 'ai_analysis_result' in st.session_state:
        st.write("### 📝 AI 分析結果")
        st.markdown(st.session_state['ai_analysis_result'])
        st.download_button(
            label="📥 下載分析報告",
            data=st.session_state['ai_analysis_result'],
            file_name=f"ai_analysis_{datetime.now().strftime('%Y%m%d')}.md",
            mime="text/markdown",
            key='ai_dl_result'
        )


def _run_analysis(config, data, provider, selected_name, name_filter,
                  inc_market, inc_news, ai_config, selected_model=None):
    """執行 AI 分析"""
    today = datetime.now().strftime('%Y-%m-%d')

    # 1. 市場數據
    market_data = None
    if inc_market and data['stocks']['holdings_list']:
        with st.spinner(t('stock.ai.gathering_market_data')):
            market_data = gather_market_data(data['stocks']['holdings_list'])

    # 2. 新聞
    news_text = ""
    if inc_news and data['stocks']['holdings_list']:
        with st.spinner("搜尋相關新聞..."):
            news_text = "\n## 相關新聞摘要\n\n"
            for h in data['stocks']['holdings_list'][:5]:
                news = search_stock_news(h['stock_name'], h['code'])
                if news:
                    news_text += f"### {h['stock_name']} ({h['code']})\n"
                    for n in news[:3]:
                        news_text += f"- {n}\n"
                    news_text += "\n"

    # 3. 建構 prompt
    prompt = format_comprehensive_prompt(data, market_data, news_text)

    # 4. 呼叫 AI
    if provider == 'Claude Code (CLI)':
        with st.spinner(t('ai_analysis.generating_claude_code')):
            advice = call_claude_code_cli(prompt, timeout=300)
        model_name = 'claude-opus-4-6'
    else:
        with st.spinner(t('ai_analysis.generating')):
            advice = _call_api_provider(provider, ai_config, prompt, selected_model)
        model_name = selected_model or _get_model_name(provider, ai_config)

    # 5. 儲存到 DB
    try:
        save_ai_analysis({
            'analysis_date': today,
            'analysis_time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'name': selected_name,
            'ai_provider': provider,
            'ai_model': model_name,
            'holdings_count': len(data['stocks']['holdings_list']),
            'total_cost': data['stocks']['total_cost'],
            'total_market_value': data['stocks']['total_value'],
            'total_profit_loss': data['stocks']['total_value'] - data['stocks']['total_cost'],
            'search_news': 1 if inc_news else 0,
            'analysis_result': advice,
            'holdings_snapshot': json.dumps(data, ensure_ascii=False, default=str),
        })
    except Exception:
        pass

    # 6. 儲存為 markdown 檔案
    try:
        report_path = save_analysis_report_file(
            report_content=advice,
            selected_name=selected_name,
            holdings_data=data['stocks']['holdings_list'],
            market_data=market_data,
            provider=provider,
            model_name=model_name,
            total_cost=data['stocks']['total_cost'],
            total_value=data['stocks']['total_value'],
            comprehensive_data=data,
        )
        st.success(t('ai_analysis.report_saved').format(path=os.path.basename(report_path)))
    except Exception as e:
        st.warning(f"⚠️ 儲存報告失敗: {e}")

    # 7. 存入 session_state 並顯示
    st.session_state['ai_analysis_result'] = advice
    st.write("### 📝 AI 分析結果")
    st.markdown(advice)
    st.download_button(
        label="📥 下載分析報告",
        data=advice,
        file_name=f"ai_analysis_{today}.md",
        mime="text/markdown",
        key='ai_dl_new'
    )


def _call_api_provider(provider, ai_config, prompt, selected_model=None):
    """根據提供者呼叫對應 API"""
    if provider == 'Claude (Anthropic)':
        api_key = get_api_key(ai_config, 'CLAUDE', 'claude_api_key')
        model = selected_model or ai_config.get('claude_model', 'claude-sonnet-4-6')
        if not api_key:
            return "❌ 請設定 Claude API Key"
        return call_claude_api(api_key, model, prompt)
    elif provider == 'OpenAI (GPT)':
        api_key = get_api_key(ai_config, 'OPENAI', 'openai_api_key')
        model = selected_model or ai_config.get('openai_model', 'gpt-4o')
        if not api_key:
            return "❌ 請設定 OpenAI API Key"
        return call_openai_api(api_key, model, prompt)
    elif provider == 'Google (Gemini)':
        api_key = get_api_key(ai_config, 'GEMINI', 'gemini_api_key')
        model = selected_model or ai_config.get('gemini_model', 'gemini-2.0-flash')
        if not api_key:
            return "❌ 請設定 Gemini API Key"
        return call_gemini_api(api_key, model, prompt)
    elif provider == 'Ollama (本地)':
        url = ai_config.get('ollama_url', 'http://localhost:11434')
        model = selected_model or ai_config.get('ollama_model', 'llama3.1')
        return call_ollama_api(url, model, prompt)
    return "❌ 未知的 AI 提供者"


def _get_model_name(provider, ai_config):
    """取得模型名稱"""
    if provider == 'Claude (Anthropic)':
        return ai_config.get('claude_model', 'claude-sonnet-4-6')
    elif provider == 'OpenAI (GPT)':
        return ai_config.get('openai_model', 'gpt-4o')
    elif provider == 'Google (Gemini)':
        return ai_config.get('gemini_model', 'gemini-2.0-flash')
    elif provider == 'Ollama (本地)':
        return ai_config.get('ollama_model', 'llama3.1')
    return ''


def show_ai_history(config):
    """歷史分析 Tab"""
    st.write("📜 查看過去的 AI 分析記錄")

    col1, col2, col3 = st.columns(3)
    with col1:
        filter_name = st.selectbox(
            t('common.name'),
            get_system_user_names_with_all(),
            key='ai_hist_name'
        )
    with col2:
        start_date = st.date_input("起始日期", value=None, key='ai_hist_start')
    with col3:
        end_date = st.date_input("結束日期", value=None, key='ai_hist_end')

    history_df = load_ai_analysis_history(
        name=filter_name if filter_name != '全部' else None,
        start_date=start_date,
        end_date=end_date
    )

    if history_df.empty:
        st.info(t('messages.info.no_history_analysis_records'))
        return

    st.write(f"共 **{len(history_df)}** 筆記錄")

    for idx, row in history_df.iterrows():
        analysis_id = row['id']
        analysis_date = row.get('analysis_date', '')
        analysis_name = row.get('name', '') or '全部'
        ai_provider = row.get('ai_provider', '')
        ai_model = row.get('ai_model', '')

        with st.expander(f"📅 {analysis_date} - {analysis_name} ({ai_provider} / {ai_model})"):
            col1, col2, col3, col4 = st.columns(4)
            col1.metric(t('overview.metrics.stock_count'),
                        f"{int(row.get('holdings_count', 0) or 0)} 檔")
            col2.metric(t('columns.total_cost'),
                        f"NT$ {row.get('total_cost', 0) or 0:,.0f}")
            col3.metric(t('overview.metrics.total_market_value'),
                        f"NT$ {row.get('total_market_value', 0) or 0:,.0f}")
            total_pnl = row.get('total_profit_loss', 0) or 0
            col4.metric(t('overview.metrics.total_pnl'),
                        f"NT$ {total_pnl:+,.0f}")

            news_status = "✅ 有" if row.get('search_news', 0) == 1 else "❌ 無"
            st.write(f"**搜尋新聞:** {news_status} | **分析時間:** {row.get('analysis_time', '-')}")

            st.divider()
            st.markdown(row.get('analysis_result', ''))
            st.divider()

            if st.button("🗑️ 刪除", key=f"del_ai_{analysis_id}"):
                delete_ai_analysis(analysis_id)
                st.success(t('messages.success.record_deleted'))
                st.rerun()


def show_ai_report_viewer(config):
    """分析報告瀏覽器 Tab"""
    st.write(f"📂 {t('stock.ai.report_viewer_desc')}")

    col1, col2 = st.columns(2)
    with col1:
        filter_name = st.selectbox(
            t('common.name'),
            get_system_user_names_with_all(),
            key='ai_rpt_name'
        )
    with col2:
        sort_option = st.selectbox(
            t('stock.ai.sort_by'),
            [t('stock.ai.sort_newest'), t('stock.ai.sort_oldest')],
            key='ai_rpt_sort'
        )

    name_filter = filter_name if filter_name != '全部' else None
    reports = list_analysis_reports(name_filter=name_filter)

    if sort_option == t('stock.ai.sort_oldest'):
        reports = list(reversed(reports))

    if not reports:
        st.info(t('stock.ai.no_reports'))
        return

    st.write(f"**{t('stock.ai.report_count').format(count=len(reports))}**")

    for i, report in enumerate(reports):
        label = f"📄 {report['date']} {report['timestamp']} - {report['name']} ({report['size_kb']} KB)"
        with st.expander(label):
            content = read_analysis_report(report['filepath'])
            st.markdown(content)

            col_a, col_b, col_c = st.columns([2, 2, 6])
            with col_a:
                st.download_button(
                    label=t('stock.ai.download_report'),
                    data=content,
                    file_name=report['filename'],
                    mime="text/markdown",
                    key=f"ai_dl_rpt_{i}"
                )
            with col_b:
                if st.button(t('common.delete'), key=f"ai_del_rpt_{i}"):
                    if delete_analysis_report(report['filepath']):
                        st.success(t('messages.success.deleted'))
                        st.rerun()
                    else:
                        st.error(t('stock.ai.delete_failed'))
