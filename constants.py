# constants.py
"""
系統常數定義
統一管理應用程式中使用的常數值
"""

# =============================================================================
# 過濾選項
# =============================================================================
FILTER_ALL = '全部'

# =============================================================================
# 欄位名稱
# =============================================================================
class ColumnNames:
    NAME = 'name'
    OWNER_NAME = '己方姓名'
    INSTITUTION = 'institution'
    TYPE = 'type'
    CURRENCY = 'currency'
    AMOUNT = '金額'
    STATUS = 'status'
    DATE = 'date'
    CODE = 'code'
    STOCK_NAME = 'stock_name'
    MARKET = 'stock_market'
    SHARES = 'shares'
    TWD_AMOUNT = 'twd_amount'
    TWD_COST = 'twd_cost'
    TWD_VALUE = 'twd_market_value'


# =============================================================================
# 預設幣種
# =============================================================================
DEFAULT_CURRENCY = '臺幣'

# =============================================================================
# 資產/股票狀態常數 (與資料庫欄位值一致)
# =============================================================================
class AssetStatus:
    ACTIVE = '啟用'      # 資產/股票啟用狀態
    CLOSED = '結清'      # 資產/股票已結清

# 負債狀態常數
class LiabilityStatus:
    REPAYING = '還款中'  # 負債還款中
    CLOSED = '結清'      # 負債已結清

# 使用者狀態常數
class UserStatus:
    ACTIVE = '啟用'      # 使用者啟用
    DISABLED = '停用'    # 使用者停用

# =============================================================================
# 快取 TTL 常數 (單位：秒)
# =============================================================================
class CacheTTL:
    SHORT = 60           # 1 分鐘 - 用於經常變動的計算結果
    DEFAULT = 300        # 5 分鐘 - 預設快取時間
    LONG = 600           # 10 分鐘 - 用於較穩定的資料

# =============================================================================
# 日期格式常數
# =============================================================================
class DateFormat:
    DATE = '%Y-%m-%d'
    DATETIME = '%Y-%m-%d %H:%M:%S'
    MONTH = '%Y-%m'
    DATETIME_SHORT = '%Y-%m-%d %H:%M'
    FILE = '%Y%m%d'      # 用於檔案命名

# =============================================================================
# 盈虧顏色常數
# =============================================================================
class ProfitLossColors:
    # 台灣/中國慣例：紅色=獲利，綠色=虧損
    TW_PROFIT = '#dc3545'   # 紅色
    TW_LOSS = '#28a745'     # 綠色

    # 美國慣例：綠色=獲利，紅色=虧損
    US_PROFIT = '#28a745'   # 綠色
    US_LOSS = '#dc3545'     # 紅色


# 交易類型
class TransactionType:
    BUY = '買入'
    SELL = '賣出'
    DIVIDEND = '股息'
    STOCK_DIVIDEND = '股票股利'


# 除權息類型
class DividendType:
    CASH = '現金股利'
    STOCK = '股票股利'


# 借貸類型
class LoanType:
    LEND = '借出'
    BORROW = '借入'


# 定期定額頻率
class RecurringFrequency:
    MONTHLY = '每月'
    WEEKLY = '每週'
    QUARTERLY = '每季'


# 定期定額計畫狀態
class RecurringPlanStatus:
    ACTIVE = '啟用'
    PAUSED = '暫停'
    CLOSED = '結清'


# 定期定額執行狀態
class RecurringExecutionStatus:
    EXECUTED = '已執行'
    SKIPPED = '跳過'
    FAILED = '失敗'


# 使用者關係類型
class RelationshipType:
    FAMILY = ['父親', '母親', '配偶', '兒子', '女兒', '兄弟', '姊妹']


# =============================================================================
# 工具函數 (Utility Functions)
# Note: These also exist in utils.py. New code should import from utils.
# =============================================================================
from datetime import datetime


def get_profit_loss_colors(config: dict) -> tuple:
    """根據設定取得盈虧顏色"""
    color_convention = config.get('圖表設定', {}).get('盈虧顏色慣例', 'taiwan')
    if color_convention in ['taiwan', 'china']:
        return ProfitLossColors.TW_PROFIT, ProfitLossColors.TW_LOSS
    else:  # us
        return ProfitLossColors.US_PROFIT, ProfitLossColors.US_LOSS


def get_date_str(dt: datetime = None) -> str:
    """取得日期字串 (格式: YYYY-MM-DD)"""
    if dt is None:
        dt = datetime.now()
    return dt.strftime(DateFormat.DATE)


def get_timestamp_str(dt: datetime = None) -> str:
    """取得時間戳字串 (格式: YYYY-MM-DD HH:MM:SS)"""
    if dt is None:
        dt = datetime.now()
    return dt.strftime(DateFormat.DATETIME)


def get_month_str(dt: datetime = None) -> str:
    """取得月份字串 (格式: YYYY-MM)"""
    if dt is None:
        dt = datetime.now()
    return dt.strftime(DateFormat.MONTH)


def get_file_date_str(dt: datetime = None) -> str:
    """取得檔案日期字串 (格式: YYYYMMDD)"""
    if dt is None:
        dt = datetime.now()
    return dt.strftime(DateFormat.FILE)


def build_bank_id_to_name_map(bank_df, include_currency: bool = True) -> dict:
    """建立銀行 ID 到名稱的映射字典"""
    bank_id_to_name = {}
    if bank_df is not None and not bank_df.empty:
        for _, row in bank_df.iterrows():
            if include_currency and 'currency' in bank_df.columns:
                bank_id_to_name[row['id']] = f"{row['institution']}-{row['type']}({row['currency']})"
            else:
                bank_id_to_name[row['id']] = f"{row['institution']} ({row['type']})"
    return bank_id_to_name
