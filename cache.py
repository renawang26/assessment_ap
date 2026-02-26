# -*- coding: utf-8 -*-
"""
Cache layer for database operations using Streamlit's cache_data.
"""

import json
import streamlit as st
from datetime import datetime

from db_operations import (
    load_asset_metadata, load_stock_metadata, load_liability_metadata,
    load_personal_loans, load_credit_cards, load_stock_transactions,
    load_daily_prices, get_closing_price, get_closing_prices_batch,
    load_change_history, load_stock_tags, load_stock_tags_by_category,
    get_all_stock_tags_mapping, get_stock_tags, get_person_stock_banks,
    get_system_user_names, get_system_user_names_with_all, get_person_brokers,
    calculate_all_assets_at_date, calculate_all_holdings_at_date, load_config,
    delete_asset_snapshots, delete_holdings_snapshots,
    load_recurring_plans, load_recurring_executions,
    get_relationships, get_analysis_groups, get_group_members,
    get_groups_with_members,
)


# ==================== make_cached factory ====================

def make_cached(func, ttl=60):
    """Create a Streamlit cached version of a db_operations function"""
    def wrapper(*args, **kwargs):
        return func(*args, **kwargs)
    # Set unique name BEFORE applying st.cache_data so Streamlit
    # captures the correct identity for cache key differentiation
    wrapper.__name__ = f"cached_{func.__name__}"
    wrapper.__qualname__ = f"cached_{func.__name__}"
    wrapper.__module__ = func.__module__
    return st.cache_data(ttl=ttl)(wrapper)


# ==================== Simple cached wrappers (via factory) ====================

cached_load_asset_metadata = make_cached(load_asset_metadata)
cached_load_stock_metadata = make_cached(load_stock_metadata)
cached_load_liability_metadata = make_cached(load_liability_metadata)
cached_load_personal_loans = make_cached(load_personal_loans)
cached_load_credit_cards = make_cached(load_credit_cards)
cached_load_stock_transactions = make_cached(load_stock_transactions)
cached_load_daily_prices = make_cached(load_daily_prices)
cached_get_closing_price = make_cached(get_closing_price)
cached_load_change_history = make_cached(load_change_history, ttl=120)
cached_load_stock_tags = make_cached(load_stock_tags)
cached_load_stock_tags_by_category = make_cached(load_stock_tags_by_category)
cached_get_all_stock_tags_mapping = make_cached(get_all_stock_tags_mapping)
cached_get_stock_tags = make_cached(get_stock_tags)
cached_get_person_stock_banks = make_cached(get_person_stock_banks)
cached_get_system_user_names = make_cached(get_system_user_names)
cached_get_system_user_names_with_all = make_cached(get_system_user_names_with_all)
cached_get_person_brokers = make_cached(get_person_brokers)
cached_load_recurring_plans = make_cached(load_recurring_plans)
cached_load_recurring_executions = make_cached(load_recurring_executions)
cached_get_relationships = make_cached(get_relationships)
cached_get_analysis_groups = make_cached(get_analysis_groups)
cached_get_group_members = make_cached(get_group_members)
cached_get_groups_with_members = make_cached(get_groups_with_members)


# ==================== Complex cached functions (need JSON deserialization) ====================

@st.cache_data(ttl=60)
def cached_calculate_all_assets_at_date(target_date, config_json, name=None):
    """快取版本的資產計算（config 需轉為 JSON 字串）"""
    config = json.loads(config_json) if config_json else None
    return calculate_all_assets_at_date(target_date, config, name)


@st.cache_data(ttl=60)
def cached_calculate_all_holdings_at_date(target_date, name=None, config_json=None):
    """快取版本的持倉計算"""
    config = json.loads(config_json) if config_json else load_config()
    return calculate_all_holdings_at_date(target_date, name, config)


@st.cache_data(ttl=60)
def cached_get_closing_prices_batch(codes_tuple, date):
    """快取版本的批次收盤價查詢（codes 需轉為 tuple 以支援快取）"""
    return get_closing_prices_batch(list(codes_tuple), date)


# ==================== Cache clearing functions ====================

def clear_all_cache():
    """清除所有快取"""
    cached_load_asset_metadata.clear()
    cached_load_stock_metadata.clear()
    cached_load_liability_metadata.clear()
    cached_load_personal_loans.clear()
    cached_load_credit_cards.clear()
    cached_calculate_all_assets_at_date.clear()
    cached_calculate_all_holdings_at_date.clear()
    cached_load_stock_transactions.clear()
    cached_load_daily_prices.clear()
    cached_get_closing_price.clear()
    cached_load_change_history.clear()
    cached_load_stock_tags.clear()
    cached_load_stock_tags_by_category.clear()
    cached_get_all_stock_tags_mapping.clear()
    cached_get_stock_tags.clear()
    cached_get_person_stock_banks.clear()
    cached_get_system_user_names.clear()
    cached_get_system_user_names_with_all.clear()
    cached_get_person_brokers.clear()
    cached_load_recurring_plans.clear()
    cached_load_recurring_executions.clear()
    cached_get_relationships.clear()
    cached_get_analysis_groups.clear()
    cached_get_group_members.clear()
    cached_get_groups_with_members.clear()
    # 刪除今日及之後的快照（強制重新計算）
    today = datetime.now().strftime('%Y-%m-%d')
    delete_asset_snapshots(after_date=today)
    delete_holdings_snapshots(after_date=today)


def clear_asset_cache(transaction_date=None):
    """清除資產相關快取和快照"""
    cached_load_asset_metadata.clear()
    cached_calculate_all_assets_at_date.clear()
    # 刪除交易日期及之後的快照
    if transaction_date:
        delete_asset_snapshots(after_date=transaction_date)
    else:
        # 預設刪除今日及之後的快照
        today = datetime.now().strftime('%Y-%m-%d')
        delete_asset_snapshots(after_date=today)


def clear_stock_tags_cache():
    """清除股票標籤相關快取"""
    cached_load_stock_tags.clear()
    cached_load_stock_tags_by_category.clear()
    cached_get_all_stock_tags_mapping.clear()
    cached_get_stock_tags.clear()


def clear_recurring_cache():
    """清除定期定額相關快取"""
    cached_load_recurring_plans.clear()
    cached_load_recurring_executions.clear()


def clear_relationship_cache():
    """清除關係與群組相關快取"""
    cached_get_relationships.clear()
    cached_get_analysis_groups.clear()
    cached_get_group_members.clear()
    cached_get_groups_with_members.clear()
