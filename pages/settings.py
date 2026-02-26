# -*- coding: utf-8 -*-
"""Settings and user management pages."""

import streamlit as st
import pandas as pd
import json
import os
import io
from datetime import datetime, timedelta

from i18n import t, get_current_language, set_language, SUPPORTED_LANGUAGES, translate_columns, get_column_name
from db_operations import (
    get_db_connection,
    load_config, save_config, get_rate_for_date,
    load_asset_metadata, load_stock_metadata, load_stock_transactions,
    load_asset_initial_holdings, load_asset_transactions,
    load_stock_initial_holdings,
    load_liability_metadata, load_liabilities,
    load_personal_loans, load_credit_cards,
    load_all_loan_payments,
    load_change_history, get_change_history_stats,
    fetch_exchange_rates_from_api, CURRENCY_CODES,
    convert_to_twd, clear_rate_cache,
    fetch_and_save_today_rates, should_update_rates_today,
    get_missing_rate_dates, fill_missing_rate_dates,
    should_update_stocks_today, update_all_stock_prices,
    get_system_user_names, get_system_user_names_with_all,
    DB_FILE, CONFIG_FILE,
)
from cache import (
    cached_load_asset_metadata,
    cached_load_stock_metadata,
    cached_load_change_history,
    cached_get_system_user_names,
    cached_get_system_user_names_with_all,
    clear_all_cache,
)
from utils import apply_filter, apply_filters, to_name_filter, get_holder_names

def show_user_management():
    """人名維護功能"""
    from db_operations import (load_system_users, add_system_user, update_system_user,
                               delete_system_user, check_user_has_data,
                               add_relationship, get_relationships, delete_relationship,
                               create_analysis_group, update_analysis_group, delete_analysis_group,
                               add_group_member, remove_group_member,
                               get_groups_with_members, get_group_members)
    from cache import clear_relationship_cache

    st.header(f"👤 {t('user.title')}")
    st.write(t('user.description'))

    # 載入使用者列表
    users_df = load_system_users(include_inactive=True)

    # 建立分頁
    tab1, tab2, tab3, tab4 = st.tabs([
        f"📋 {t('user.tabs.list')}",
        f"➕ {t('user.tabs.add')}",
        f"🔗 {t('relationship.tabs.relationships')}",
        f"📊 {t('relationship.tabs.groups')}"
    ])

    with tab1:
        st.subheader(t('user.sections.existing_users'))

        if users_df.empty:
            st.info(t('messages.info.no_user_data'))
        else:
            # 顯示使用者列表
            for idx, user in users_df.iterrows():
                user_id = user['id']
                user_name = user['name']
                user_sort = user['sort_order']
                user_status = user['status']

                with st.expander(f"{'✅' if user_status == '啟用' else '⏸️'} {user_name}", expanded=False):
                    col1, col2, col3 = st.columns([2, 1, 1])

                    with col1:
                        new_name = st.text_input("name", value=user_name, key=f"user_name_{user_id}")

                    with col2:
                        new_sort = st.number_input("sort_order", value=int(user_sort), min_value=0, key=f"user_sort_{user_id}")

                    with col3:
                        new_status = st.selectbox("status", ["啟用", "停用"],
                                                  index=0 if user_status == '啟用' else 1,
                                                  key=f"user_status_{user_id}")

                    # 檢查是否有資料關聯
                    data_count = check_user_has_data(user_name)
                    if data_count:
                        st.info(f"此使用者有關聯資料：{', '.join([f'{k}: {v}筆' for k, v in data_count.items()])}")

                    col_btn1, col_btn2 = st.columns(2)

                    with col_btn1:
                        if st.button("💾 儲存變更", key=f"save_user_{user_id}"):
                            # 檢查是否有變更
                            if new_name != user_name or new_sort != user_sort or new_status != user_status:
                                success, msg = update_system_user(
                                    user_id,
                                    name=new_name if new_name != user_name else None,
                                    sort_order=new_sort if new_sort != user_sort else None,
                                    status=new_status if new_status != user_status else None
                                )
                                if success:
                                    st.success(msg)
                                    cached_get_system_user_names.clear()
                                    cached_get_system_user_names_with_all.clear()
                                    st.rerun()
                                else:
                                    st.error(msg)
                            else:
                                st.info(t('messages.info.no_changes'))

                    with col_btn2:
                        if user_status == '啟用':
                            if st.button("⏸️ 停用", key=f"disable_user_{user_id}"):
                                if data_count:
                                    st.warning(t('messages.warning.user_has_linked_data'))
                                success, msg = delete_system_user(user_id)
                                if success:
                                    st.success(t('messages.success.user_disabled'))
                                    cached_get_system_user_names.clear()
                                    cached_get_system_user_names_with_all.clear()
                                    st.rerun()
                                else:
                                    st.error(msg)
                        else:
                            if st.button("✅ 啟用", key=f"enable_user_{user_id}"):
                                success, msg = update_system_user(user_id, status='啟用')
                                if success:
                                    st.success(t('messages.success.user_enabled'))
                                    cached_get_system_user_names.clear()
                                    cached_get_system_user_names_with_all.clear()
                                    st.rerun()
                                else:
                                    st.error(msg)

    with tab2:
        st.subheader(t('user.sections.add_user'))

        with st.form("add_user_form"):
            new_user_name = st.text_input(f"{t('user.form.name')} *", placeholder=t('user.messages.name_required'))

            # 取得最大排序值
            max_sort = users_df['sort_order'].max() if not users_df.empty else 0
            new_user_sort = st.number_input("sort_order", value=int(max_sort) + 1, min_value=0,
                                            help="數字越小排序越前")

            submitted = st.form_submit_button("➕ 新增使用者")

            if submitted:
                if not new_user_name or not new_user_name.strip():
                    st.error(t('messages.error.enter_name'))
                else:
                    success, msg, user_id = add_system_user(new_user_name.strip(), new_user_sort)
                    if success:
                        st.success(msg)
                        cached_get_system_user_names.clear()
                        cached_get_system_user_names_with_all.clear()
                        st.rerun()
                    else:
                        st.error(msg)

    with tab3:
        st.subheader(f"🔗 {t('relationship.title')}")
        st.write(t('relationship.description'))

        config = load_config()
        rel_types = config.get('relationship_types', {})
        family_types = rel_types.get('family', [])
        custom_types = rel_types.get('custom', [])
        all_rel_types = family_types + custom_types

        # Select base user
        active_users = load_system_users(include_inactive=False)
        if active_users.empty:
            st.info(t('messages.info.no_user_data'))
        else:
            user_names = active_users['name'].tolist()
            user_id_map = dict(zip(active_users['name'], active_users['id']))

            base_name = st.selectbox(t('relationship.base_user'), user_names, key='rel_base_user')
            base_id = user_id_map[base_name]

            # Show existing relationships
            rels = get_relationships(base_id)
            if rels:
                for rel in rels:
                    col1, col2 = st.columns([4, 1])
                    with col1:
                        st.write(f"{rel['related_user_name']} — {rel['relationship_type']}")
                    with col2:
                        if st.button("🗑️", key=f"del_rel_{rel['id']}"):
                            delete_relationship(rel['id'])
                            clear_relationship_cache()
                            st.rerun()
            else:
                st.info(t('relationship.no_relationships'))

            # Add new relationship
            st.divider()
            with st.form("add_relationship_form"):
                other_names = [n for n in user_names if n != base_name]
                # Also exclude users already linked
                linked_names = [r['related_user_name'] for r in rels]
                available_names = [n for n in other_names if n not in linked_names]

                if available_names and all_rel_types:
                    related_name = st.selectbox(t('relationship.related_user'), available_names)
                    rel_type = st.selectbox(t('relationship.relationship_type'), all_rel_types)
                    if st.form_submit_button(f"➕ {t('relationship.add_relationship')}"):
                        related_id = user_id_map[related_name]
                        success, msg = add_relationship(base_id, related_id, rel_type)
                        if success:
                            st.success(msg)
                            clear_relationship_cache()
                            st.rerun()
                        else:
                            st.error(msg)
                else:
                    st.info("沒有可新增的關係")
                    st.form_submit_button(f"➕ {t('relationship.add_relationship')}", disabled=True)

            # Custom relationship types management
            st.divider()
            st.subheader(t('relationship.custom_types'))
            for i, ct in enumerate(custom_types):
                col1, col2 = st.columns([4, 1])
                with col1:
                    st.write(ct)
                with col2:
                    if st.button("🗑️", key=f"del_custom_type_{i}"):
                        custom_types.pop(i)
                        config['relationship_types']['custom'] = custom_types
                        save_config(config)
                        st.rerun()

            with st.form("add_custom_type_form"):
                new_type = st.text_input(t('relationship.add_custom_type'))
                if st.form_submit_button("➕"):
                    if new_type and new_type.strip():
                        new_type = new_type.strip()
                        if new_type not in family_types and new_type not in custom_types:
                            custom_types.append(new_type)
                            config['relationship_types']['custom'] = custom_types
                            save_config(config)
                            st.rerun()
                        else:
                            st.error("此類型已存在")

    with tab4:
        st.subheader(f"📊 {t('relationship.group.title')}")
        st.write(t('relationship.group.description'))

        active_users = load_system_users(include_inactive=False)
        if active_users.empty:
            st.info(t('messages.info.no_user_data'))
        else:
            user_names = active_users['name'].tolist()
            user_id_map = dict(zip(active_users['name'], active_users['id']))

            groups = get_groups_with_members()

            # Existing groups
            if groups:
                for group in groups:
                    with st.expander(f"📊 {group['name']} ({len(group['members'])} 人)", expanded=False):
                        # Edit name/description
                        new_name = st.text_input(t('relationship.group.name'),
                                                 value=group['name'],
                                                 key=f"grp_name_{group['id']}")
                        new_desc = st.text_input(t('relationship.group.group_description'),
                                                 value=group.get('description') or '',
                                                 key=f"grp_desc_{group['id']}")

                        if st.button("💾 儲存", key=f"save_grp_{group['id']}"):
                            update_analysis_group(
                                group['id'],
                                name=new_name if new_name != group['name'] else None,
                                description=new_desc if new_desc != (group.get('description') or '') else None,
                            )
                            clear_relationship_cache()
                            st.rerun()

                        # Members list
                        st.write(f"**{t('relationship.group.members')}:**")
                        member_names = [m['name'] for m in group['members']]
                        for m in group['members']:
                            col1, col2 = st.columns([4, 1])
                            with col1:
                                st.write(m['name'])
                            with col2:
                                if st.button("🗑️", key=f"rm_member_{group['id']}_{m['user_id']}"):
                                    remove_group_member(group['id'], m['user_id'])
                                    clear_relationship_cache()
                                    st.rerun()

                        # Add member
                        available = [n for n in user_names if n not in member_names]
                        if available:
                            add_name = st.selectbox("新增成員", available, key=f"add_mem_{group['id']}")
                            if st.button("➕ 新增成員", key=f"add_mem_btn_{group['id']}"):
                                add_group_member(group['id'], user_id_map[add_name])
                                clear_relationship_cache()
                                st.rerun()

                        # Delete group
                        st.divider()
                        if st.button(f"🗑️ {t('relationship.group.delete_group')}", key=f"del_grp_{group['id']}"):
                            delete_analysis_group(group['id'])
                            clear_relationship_cache()
                            st.rerun()
            else:
                st.info(t('relationship.group.no_groups'))

            # New group form
            st.divider()
            with st.form("create_group_form"):
                grp_name = st.text_input(f"{t('relationship.group.name')} *")
                grp_desc = st.text_input(t('relationship.group.group_description'))
                grp_members = st.multiselect(t('relationship.group.members'), user_names)

                # Auto from relationships option
                auto_from_rel = st.checkbox(t('relationship.group.auto_from_relationships'))
                auto_base_name = None
                if auto_from_rel:
                    auto_base_name = st.selectbox("基準人員", user_names, key='auto_base')

                if st.form_submit_button(f"➕ {t('relationship.group.add_group')}"):
                    if not grp_name or not grp_name.strip():
                        st.error("請輸入群組名稱")
                    else:
                        success, msg, group_id = create_analysis_group(grp_name.strip(), grp_desc or None)
                        if success:
                            # Add selected members
                            for name in grp_members:
                                add_group_member(group_id, user_id_map[name])
                            # Auto-add from relationships
                            if auto_from_rel and auto_base_name:
                                base_id = user_id_map[auto_base_name]
                                rels = get_relationships(base_id)
                                # Add base user
                                add_group_member(group_id, base_id)
                                for rel in rels:
                                    add_group_member(group_id, rel['related_user_id'])
                            clear_relationship_cache()
                            st.success(msg)
                            st.rerun()
                        else:
                            st.error(msg)


# ==================== 系統設定 ====================
def show_settings(config):
    st.header(f"⚙️ {t('settings.title')}")

    tab1, tab2, tab3, tab4 = st.tabs([f"💱 {t('settings.tabs.exchange_rate')}", f"📋 {t('settings.tabs.options')}", f"🤖 {t('settings.tabs.ai')}", f"📜 {t('settings.tabs.history')}"])

    with tab1:
        # 取得所有幣種（排除臺幣）
        all_currencies = [c for c in config.get('exchange_rate', {}).keys() if c != '臺幣']
        all_currencies_with_twd = ['臺幣'] + all_currencies

        # === 預設顯示幣種 ===
        st.subheader(f"🌐 {t('settings.sections.default_currency')}")
        st.caption("設定資產分析報表的預設顯示幣種")

        col_default1, col_default2 = st.columns([1, 2])
        with col_default1:
            current_default_currency = config.get('default_display_currency', '臺幣')
            default_idx = all_currencies_with_twd.index(current_default_currency) if current_default_currency in all_currencies_with_twd else 0
            new_default_currency = st.selectbox(
                "預設顯示幣種",
                all_currencies_with_twd,
                index=default_idx,
                key='default_display_currency'
            )
        with col_default2:
            st.write("")  # 對齊
            if st.button("💾 儲存預設幣種", key='save_default_currency'):
                config['default_display_currency'] = new_default_currency
                save_config(config)
                st.success(f"已設定預設顯示幣種為：{new_default_currency}")
                st.rerun()

        st.divider()

        # === 幣種管理 ===
        st.subheader(f"💰 {t('settings.sections.currency_management')}")

        col_currency1, col_currency2 = st.columns(2)

        with col_currency1:
            st.write("**目前支援的幣種**")
            if all_currencies:
                currency_df = pd.DataFrame({
                    'currency': all_currencies,
                    '代碼': [CURRENCY_CODES.get(c, c) for c in all_currencies],
                    '目前匯率': [config.get('exchange_rate', {}).get(c, 0) for c in all_currencies]
                })
                st.dataframe(currency_df, hide_index=True, width='stretch')
            else:
                st.info(t('messages.info.no_currency_set'))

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
                                st.error(t('messages.error.cannot_get_rate'))
                    else:
                        st.warning(t('messages.warning.please_select_currency'))

            if st.button("➕ 新增幣種", key='add_currency_btn'):
                currency_to_add = custom_currency.strip() if custom_currency.strip() else new_currency
                if currency_to_add and currency_to_add not in config.get('exchange_rate', {}):
                    config['exchange_rate'][currency_to_add] = new_rate
                    save_config(config)
                    clear_rate_cache()  # 清除快取以使用新匯率
                    st.session_state.fetched_new_rate = 1.0  # 重置獲取的匯率
                    st.success(f"已新增幣種：{currency_to_add}")
                    st.rerun()
                elif currency_to_add in config.get('exchange_rate', {}):
                    st.warning(t('messages.warning.currency_exists'))
                else:
                    st.warning(t('messages.warning.select_or_enter_currency'))

            # 刪除幣種
            st.write("**刪除幣種**")
            if all_currencies:
                delete_currency = st.selectbox("選擇要刪除的幣種", all_currencies, key='delete_currency_select')
                if st.button("🗑️ 刪除幣種", key='delete_currency_btn'):
                    del config['exchange_rate'][delete_currency]
                    # 同時從歷史記錄中刪除
                    for date_str in config.get('exchange_rate_history', {}):
                        if delete_currency in config['exchange_rate_history'][date_str]:
                            del config['exchange_rate_history'][date_str][delete_currency]
                    save_config(config)
                    clear_rate_cache()  # 清除快取以使用新匯率
                    st.success(f"已刪除幣種：{delete_currency}")
                    st.rerun()

        st.divider()

        # === 預設匯率 ===
        st.subheader(f"📊 {t('settings.sections.default_rates')}")
        st.caption("設定各幣種的預設匯率（當沒有歷史記錄時使用）")

        # 動態顯示所有幣種的輸入框
        rate_cols = st.columns(min(4, len(all_currencies))) if all_currencies else []
        rate_values = {}
        for idx, currency in enumerate(all_currencies):
            col_idx = idx % len(rate_cols) if rate_cols else 0
            with rate_cols[col_idx] if rate_cols else st.container():
                rate_values[currency] = st.number_input(
                    currency,
                    value=config['exchange_rate'].get(currency, 1.0),
                    format="%.4f",
                    key=f'rate_{currency}'
                )

        col_save, col_fetch = st.columns(2)
        with col_save:
            if st.button("💾 儲存匯率設定", key='save_rates'):
                for currency, rate in rate_values.items():
                    config['exchange_rate'][currency] = rate
                save_config(config)
                clear_rate_cache()  # 清除快取以使用新匯率
                st.success(t('messages.success.exchange_rate_saved'))

        with col_fetch:
            if st.button("🔄 自動獲取今日匯率", key='fetch_today_rates'):
                with st.spinner("正在獲取匯率..."):
                    fetched_rates = fetch_exchange_rates_from_api(all_currencies)
                    if fetched_rates:
                        for currency, rate in fetched_rates.items():
                            config['exchange_rate'][currency] = rate
                        save_config(config)
                        clear_rate_cache()  # 清除快取以使用新匯率
                        st.success(f"已更新 {len(fetched_rates)} 個幣種的匯率")
                        st.rerun()
                    else:
                        st.error(t('messages.error.cannot_get_rate_retry'))

        st.divider()

        # === 匯率歷史 ===
        st.subheader(f"📅 {t('settings.sections.rate_history')}")

        # 說明
        st.info("💡 **每日快照設計**：系統每天自動獲取並儲存當日匯率。歷史匯率來自過去累積的記錄。")

        # 初始日期設定
        rate_start_date = config.get('exchange_settings', {}).get('start_date', '2024-01-01')
        col_date1, col_date2 = st.columns(2)
        with col_date1:
            start_date_input = st.date_input(
                "匯率起始日期",
                value=datetime.strptime(rate_start_date, '%Y-%m-%d') if isinstance(rate_start_date, str) else rate_start_date,
                key='rate_start_date',
                help="用於檢查缺少記錄的日期範圍"
            )
            if st.button("💾 儲存起始日期", key='save_start_date'):
                if 'exchange_settings' not in config:
                    config['exchange_settings'] = {}
                config['exchange_settings']['start_date'] = start_date_input.strftime('%Y-%m-%d')
                save_config(config)
                st.success(t('messages.success.start_date_saved'))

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
                            st.info(t('messages.info.no_dates_to_fill'))
            else:
                st.success("✅ 所有工作日都有匯率記錄")

        st.divider()

        # 手動新增匯率記錄
        with st.expander("➕ 手動新增匯率記錄", expanded=False):
            with st.form("add_rate_history"):
                col1 = st.columns(1)[0]
                with col1:
                    rate_date = st.date_input("date", value=datetime.now(), key='rate_history_date')

                # 動態生成幣種輸入
                hist_values = {}
                hist_cols = st.columns(min(4, len(all_currencies))) if all_currencies else []
                for idx, currency in enumerate(all_currencies):
                    col_idx = idx % len(hist_cols) if hist_cols else 0
                    with hist_cols[col_idx] if hist_cols else st.container():
                        hist_values[currency] = st.number_input(
                            currency,
                            value=config['exchange_rate'].get(currency, 1.0),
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
                    if 'exchange_rate_history' not in config:
                        config['exchange_rate_history'] = {}

                    if fetch_single:
                        # 使用當前匯率（API 只能獲取當前匯率）
                        fetched = fetch_exchange_rates_from_api(all_currencies)
                        if fetched:
                            config['exchange_rate_history'][date_str] = fetched
                            save_config(config)
                            clear_rate_cache()
                            st.success(f"已使用當前匯率儲存至 {date_str}")
                            st.rerun()
                        else:
                            st.error(t('messages.error.cannot_get_rate_short'))
                    else:
                        # 手動儲存
                        config['exchange_rate_history'][date_str] = hist_values
                        save_config(config)
                        clear_rate_cache()
                        st.success(f"已新增 {date_str} 的匯率記錄")
                        st.rerun()

        # 顯示歷史記錄
        if config.get('exchange_rate_history'):
            st.write("**歷史記錄**（勾選後點擊刪除按鈕）")

            # 建立可編輯的表格資料（帶勾選框）
            history_data = []
            for date_str, rates in sorted(config['exchange_rate_history'].items(), reverse=True):
                row = {'選擇': False, 'date': date_str}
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
                    "date": st.column_config.TextColumn(
                        "date",
                        disabled=True,
                        width="medium"
                    )
                },
                disabled=[col for col in history_df.columns if col != '選擇'],
                hide_index=True,
                width='stretch',
                key='rate_history_editor'
            )

            # 刪除選中的記錄
            selected_dates = edited_df[edited_df['選擇'] == True]['date'].tolist()
            if selected_dates:
                if st.button(f"🗑️ 刪除選中的 {len(selected_dates)} 筆記錄", key='delete_selected_rates', type='primary'):
                    for date_str in selected_dates:
                        if date_str in config['exchange_rate_history']:
                            del config['exchange_rate_history'][date_str]
                    save_config(config)
                    clear_rate_cache()
                    st.success(f"已刪除 {len(selected_dates)} 筆記錄！")
                    st.rerun()

    with tab2:
        st.subheader(f"📊 {t('settings.sections.chart_settings')}")

        # Y 軸起始值設定
        st.write("**Y 軸起始值百分比**")
        st.caption("設定資產相關圖表的 Y 軸起始值，以凸顯變化幅度。例如設定 90% 表示 Y 軸從最小值的 90% 開始。")

        current_y_axis_start = config.get('chart_settings', {}).get('y_axis_start_percent', 90)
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
            if 'chart_settings' not in config:
                config['chart_settings'] = {}
            config['chart_settings']['y_axis_start_percent'] = y_axis_start
            save_config(config)
            st.success(t('messages.success.chart_settings_saved'))

        st.divider()

        # 股票盈虧顏色慣例設定
        st.subheader(f"🎨 {t('settings.sections.pnl_color_settings')}")
        st.caption("設定股票盈虧顯示的顏色慣例")

        color_conventions = {
            '台股（紅漲綠跌）': 'taiwan',
            '陸股（紅漲綠跌）': 'china',
            '美股（綠漲紅跌）': 'us'
        }
        current_convention = config.get('chart_settings', {}).get('pnl_color_convention', 'taiwan')

        # 反向查找顯示名稱
        convention_display = '台股（紅漲綠跌）'
        for display_name, code in color_conventions.items():
            if code == current_convention:
                convention_display = display_name
                break

        selected_convention = st.selectbox(
            "顏色慣例",
            list(color_conventions.keys()),
            index=list(color_conventions.keys()).index(convention_display),
            key='stock_color_convention',
            help="台股/陸股：紅色=獲利，綠色=虧損；美股：綠色=獲利，紅色=虧損"
        )

        col_color1, col_color2 = st.columns(2)
        with col_color1:
            if color_conventions[selected_convention] in ['taiwan', 'china']:
                st.markdown("🔴 **紅色** = 獲利")
                st.markdown("🟢 **綠色** = 虧損")
            else:
                st.markdown("🟢 **綠色** = 獲利")
                st.markdown("🔴 **紅色** = 虧損")

        if st.button("💾 儲存顏色設定", key='save_color_settings'):
            if 'chart_settings' not in config:
                config['chart_settings'] = {}
            config['chart_settings']['pnl_color_convention'] = color_conventions[selected_convention]
            save_config(config)
            st.success(t('messages.success.color_settings_saved'))

        st.divider()
        st.subheader(f"📋 {t('settings.sections.dropdown_options')}")

        options_config = config.get('options', {})
        org_options = options_config.get('institution', [])
        org_text = st.text_area("機構 (每行一個)", value='\n'.join(org_options), height=150, key='org_options')

        type_options = options_config.get('type', [])
        type_text = st.text_area("類型 (每行一個)", value='\n'.join(type_options), height=150, key='type_options')

        if st.button("💾 儲存選項設定", key='save_options'):
            if 'options' not in config:
                config['options'] = {}
            config['options']['institution'] = [x.strip() for x in org_text.split('\n') if x.strip()]
            config['options']['type'] = [x.strip() for x in type_text.split('\n') if x.strip()]
            save_config(config)
            st.success(t('messages.success.options_saved'))

    with tab3:
        st.subheader(f"🤖 {t('settings.sections.ai_settings')}")
        st.write("設定 AI 模型用於分析持股並提供投資建議")

        # AI 設定
        ai_config = config.get('ai_settings', {})

        # AI 提供者選擇
        _provider_options = ['Claude Code (CLI)', 'Claude (Anthropic)', 'OpenAI (GPT)', 'Google (Gemini)', 'Ollama (本地)']
        _saved_provider = ai_config.get('provider', 'Claude Code (CLI)')
        _default_idx = _provider_options.index(_saved_provider) if _saved_provider in _provider_options else 0
        ai_provider = st.selectbox(
            "AI 模型提供者",
            _provider_options,
            index=_default_idx,
            key='ai_provider'
        )

        st.divider()

        # 根據選擇的提供者顯示不同的設定
        if ai_provider == 'Claude Code (CLI)':
            st.write("**Claude Code CLI 設定**")
            import shutil
            claude_path = shutil.which('claude')
            if claude_path:
                st.success(f"Claude Code CLI 已安裝：{claude_path}")
            else:
                st.error("Claude Code CLI 未安裝或不在 PATH 中")
            st.caption("使用 Claude Code CLI (claude -p) 進行分析，不需要額外的 API Key")

        elif ai_provider == 'Claude (Anthropic)':
            st.write("**Claude API 設定**")
            env_claude_key = os.environ.get('CLAUDE_API_KEY', '')
            if env_claude_key:
                st.success("API Key 來源：環境變數 (CLAUDE_API_KEY)")
                claude_api_key = env_claude_key
            else:
                claude_api_key = st.text_input(
                    "Anthropic API Key",
                    value=ai_config.get('claude_api_key', ''),
                    type="password",
                    key='claude_api_key',
                    help="從 https://console.anthropic.com/ 取得。建議改用環境變數 CLAUDE_API_KEY"
                )
                if ai_config.get('claude_api_key'):
                    st.caption("建議改用環境變數 CLAUDE_API_KEY 以避免明文儲存")
            claude_model = st.selectbox(
                "模型",
                ['claude-opus-4-6', 'claude-sonnet-4-6', 'claude-sonnet-4-20250514', 'claude-haiku-4-5-20251001', 'claude-3-5-sonnet-20241022'],
                index=0,
                key='claude_model'
            )

        elif ai_provider == 'OpenAI (GPT)':
            st.write("**OpenAI API 設定**")
            env_openai_key = os.environ.get('OPENAI_API_KEY', '')
            if env_openai_key:
                st.success("API Key 來源：環境變數 (OPENAI_API_KEY)")
                openai_api_key = env_openai_key
            else:
                openai_api_key = st.text_input(
                    "OpenAI API Key",
                    value=ai_config.get('openai_api_key', ''),
                    type="password",
                    key='openai_api_key',
                    help="從 https://platform.openai.com/ 取得。建議改用環境變數 OPENAI_API_KEY"
                )
                if ai_config.get('openai_api_key'):
                    st.caption("建議改用環境變數 OPENAI_API_KEY 以避免明文儲存")
            openai_model = st.selectbox(
                "模型",
                ['gpt-4o', 'gpt-4o-mini', 'gpt-4-turbo'],
                index=0,
                key='openai_model'
            )

        elif ai_provider == 'Google (Gemini)':
            st.write("**Google Gemini API 設定**")
            env_gemini_key = os.environ.get('GEMINI_API_KEY', '')
            if env_gemini_key:
                st.success("API Key 來源：環境變數 (GEMINI_API_KEY)")
                gemini_api_key = env_gemini_key
            else:
                gemini_api_key = st.text_input(
                    "Google API Key",
                    value=ai_config.get('gemini_api_key', ''),
                    type="password",
                    key='gemini_api_key',
                    help="從 https://aistudio.google.com/ 取得。建議改用環境變數 GEMINI_API_KEY"
                )
                if ai_config.get('gemini_api_key'):
                    st.caption("建議改用環境變數 GEMINI_API_KEY 以避免明文儲存")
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
            if 'ai_settings' not in config:
                config['ai_settings'] = {}

            config['ai_settings']['provider'] = ai_provider

            if ai_provider == 'Claude Code (CLI)':
                pass  # Claude Code CLI 不需要額外設定
            elif ai_provider == 'Claude (Anthropic)':
                # 只在非環境變數來源時才存入 config
                if not os.environ.get('CLAUDE_API_KEY'):
                    config['ai_settings']['claude_api_key'] = claude_api_key
                config['ai_settings']['claude_model'] = claude_model
            elif ai_provider == 'OpenAI (GPT)':
                if not os.environ.get('OPENAI_API_KEY'):
                    config['ai_settings']['openai_api_key'] = openai_api_key
                config['ai_settings']['openai_model'] = openai_model
            elif ai_provider == 'Google (Gemini)':
                if not os.environ.get('GEMINI_API_KEY'):
                    config['ai_settings']['gemini_api_key'] = gemini_api_key
                config['ai_settings']['gemini_model'] = gemini_model
            elif ai_provider == 'Ollama (本地)':
                config['ai_settings']['ollama_url'] = ollama_url
                config['ai_settings']['ollama_model'] = ollama_model

            save_config(config)
            st.success("AI 設定已儲存！")

        # 顯示目前狀態
        st.divider()
        st.write("**目前設定狀態**")
        current_provider = ai_config.get('provider', '未設定')
        st.info(f"目前使用: {current_provider}")

        # 顯示 API Key 來源狀態
        def _show_key_status(env_var, config_key):
            if os.environ.get(env_var):
                st.success(f"API Key 來源：環境變數 ({env_var})")
            elif ai_config.get(config_key):
                st.warning(f"API Key 存在配置檔中（建議改用環境變數 {env_var}）")
            else:
                st.error("未設定 API Key")

        if current_provider == 'Claude Code (CLI)':
            import shutil
            if shutil.which('claude'):
                st.success("Claude Code CLI 已就緒（不需要 API Key）")
            else:
                st.error("Claude Code CLI 未安裝")
        elif current_provider == 'Claude (Anthropic)':
            _show_key_status('CLAUDE_API_KEY', 'claude_api_key')
        elif current_provider == 'OpenAI (GPT)':
            _show_key_status('OPENAI_API_KEY', 'openai_api_key')
        elif current_provider == 'Google (Gemini)':
            _show_key_status('GEMINI_API_KEY', 'gemini_api_key')
        elif current_provider == 'Ollama (本地)':
            st.success("Ollama 本地模式（不需要 API Key）")
        else:
            st.warning("請設定 API Key 後才能使用 AI 投資建議功能")

    with tab4:
        st.subheader(f"📜 {t('settings.sections.change_history')}")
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
                all_names = ['全部'] + sorted(names_df['name'].unique().tolist()) if not names_df.empty else ['全部']
            except Exception as e:
                st.warning(f"載入姓名列表失敗: {e}")
                all_names = ['全部']
            name_filter = st.selectbox("name", all_names, key='history_name_filter')

        with col_filter4:
            limit_options = [50, 100, 200, 500]
            limit_filter = st.selectbox("顯示筆數", limit_options, key='history_limit_filter')

        col_date1, col_date2 = st.columns(2)
        with col_date1:
            start_date_filter = st.date_input("start_date", value=datetime.now() - timedelta(days=30), key='history_start_date')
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
                st.metric(t('overview.metrics.total_record_count'), len(history_df))
            with stat_col2:
                insert_count = len(history_df[history_df['operation'] == 'INSERT'])
                st.metric(t('overview.metrics.insert_count'), insert_count)
            with stat_col3:
                update_count = len(history_df[history_df['operation'] == 'UPDATE'])
                st.metric(t('overview.metrics.update_count'), update_count)
            with stat_col4:
                delete_count = len(history_df[history_df['operation'] == 'DELETE'])
                st.metric(t('overview.metrics.delete_count'), delete_count)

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
            display_df['name'] = display_df['related_name'].fillna('-')
            display_df['機構/對象'] = display_df['related_institution'].fillna('-')
            display_df['變更欄位'] = display_df['changed_fields'].fillna('-')

            st.dataframe(
                display_df[['時間', '操作', '資料表', 'name', '機構/對象', '變更欄位']],
                width='stretch',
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
            st.metric(t('overview.metrics.total_change_records'), stats.get('total', 0))

            if stats.get('by_table'):
                stats_data = []
                for table, op, count in stats['by_table']:
                    stats_data.append({
                        '資料表': table_name_map.get(table, table),
                        '操作類型': operation_map.get(op, op),
                        '次數': count
                    })
                if stats_data:
                    st.dataframe(pd.DataFrame(stats_data), width='stretch', hide_index=True)
        except Exception as e:
            st.warning(f"無法載入統計資訊: {e}")

# ==================== 匯出資料 ====================
def show_export(config):
    """匯出資料功能"""
    st.subheader(f"📥 {t('settings.sections.export_import')}")

    export_tab1, export_tab2, export_tab3, export_tab4 = st.tabs([f"📱 {t('settings.export.mobile_sync')}", f"📊 {t('settings.export.excel')}", f"📄 {t('settings.export.csv')}", f"📋 {t('settings.export.db_info')}"])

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
                stock_meta = cached_load_stock_metadata(include_closed=True)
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
                                st.warning(t('messages.warning.cleared_existing_data'))

                            # 匯入資產
                            imported_assets = 0
                            for asset in mobile_data.get('assets', []):
                                if 'name' in asset and 'institution' in asset:
                                    cursor.execute("""
                                        INSERT INTO asset_metadata (姓名, 機構, 類型, 幣種, 名稱, 狀態, 備註)
                                        VALUES (?, ?, ?, ?, ?, ?, ?)
                                    """, (
                                        asset.get('name', ''),
                                        asset.get('institution', ''),
                                        asset.get('type', '其他'),
                                        asset.get('currency', '臺幣'),
                                        asset.get('名稱', ''),
                                        asset.get('status', '啟用'),
                                        asset.get('notes', '')
                                    ))
                                    imported_assets += 1

                            # 匯入交易記錄
                            imported_trans = 0
                            for trans in mobile_data.get('transactions', []):
                                if 'date' in trans:
                                    cursor.execute("""
                                        INSERT INTO asset_transactions (asset_id, date, transaction_type, original_amount, notes)
                                        VALUES (?, ?, ?, ?, ?)
                                    """, (
                                        trans.get('asset_id', 1),
                                        trans.get('date', ''),
                                        trans.get('type', '存入'),
                                        trans.get('amount', trans.get('金額', 0)),
                                        trans.get('notes', '')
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
            stock_meta = cached_load_stock_metadata(include_closed=True)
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
                st.info(t('messages.info.no_asset_transactions'))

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
                st.info(t('messages.info.no_stock_transactions'))

    with export_tab4:
        st.write("**資料庫資訊**")

        st.write(f"**資料庫檔案:** {DB_FILE}")
        st.write(f"**設定檔:** {CONFIG_FILE}")

        asset_meta = load_asset_metadata(include_closed=True)
        st.write(f"**資產項目數:** {len(asset_meta)} 項（啟用: {len(asset_meta[asset_meta['status']=='啟用'])}，結清: {len(asset_meta[asset_meta['status']=='結清'])}）")

        asset_trans = load_asset_transactions()
        st.write(f"**資產交易記錄數:** {len(asset_trans)} 筆")

        stock_meta = cached_load_stock_metadata(include_closed=True)
        st.write(f"**股票項目數:** {len(stock_meta)} 檔")

        stock_trans = load_stock_transactions()
        st.write(f"**股票交易記錄數:** {len(stock_trans)} 筆")

