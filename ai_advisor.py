"""
AI 投資建議模組
支援 Claude, OpenAI, Gemini, Ollama 等多種 AI 模型

API Keys 優先順序 (由高到低):
1. 環境變數 (CLAUDE_API_KEY, OPENAI_API_KEY, GEMINI_API_KEY)
2. 設定檔 (assessment_config.json)

建議在生產環境使用環境變數以避免 API Key 暴露
"""

import os
import re
import glob
import requests
from datetime import datetime
from pathlib import Path


def get_api_key(ai_config, provider_prefix, config_key):
    """
    取得 API Key，優先使用環境變數

    Args:
        ai_config: AI 設定字典
        provider_prefix: 環境變數前綴 (如 'CLAUDE', 'OPENAI', 'GEMINI')
        config_key: 設定檔中的 key 名稱 (如 'claude_api_key')

    Returns:
        str: API Key，若未設定則返回空字串
    """
    # 優先使用環境變數
    env_key = os.environ.get(f'{provider_prefix}_API_KEY', '')
    if env_key:
        return env_key

    # 退回使用設定檔
    return ai_config.get(config_key, '')


def get_api_key_source(ai_config, provider_prefix, config_key):
    """
    檢查 API Key 的來源

    Args:
        ai_config: AI 設定字典
        provider_prefix: 環境變數前綴 (如 'CLAUDE', 'OPENAI', 'GEMINI')
        config_key: 設定檔中的 key 名稱

    Returns:
        str: 'env' (環境變數), 'config' (設定檔), 或 'none' (未設定)
    """
    if os.environ.get(f'{provider_prefix}_API_KEY', ''):
        return 'env'
    if ai_config.get(config_key, ''):
        return 'config'
    return 'none'


def search_stock_news(stock_name, stock_code):
    """
    搜尋股票相關新聞（使用 DuckDuckGo）
    """
    try:
        # 使用 DuckDuckGo HTML 搜尋
        query = f"{stock_name} {stock_code} 股票 新聞 分析"
        url = f"https://html.duckduckgo.com/html/?q={query}"
        headers = {'User-Agent': 'Mozilla/5.0'}

        response = requests.get(url, headers=headers, timeout=10)

        if response.status_code == 200:
            # 簡單提取搜尋結果摘要
            from html.parser import HTMLParser

            class NewsParser(HTMLParser):
                def __init__(self):
                    super().__init__()
                    self.results = []
                    self.in_result = False
                    self.current_text = ""

                def handle_starttag(self, tag, attrs):
                    if tag == 'a' and any('result__a' in str(attr) for attr in attrs):
                        self.in_result = True

                def handle_endtag(self, tag):
                    if tag == 'a' and self.in_result:
                        if self.current_text.strip():
                            self.results.append(self.current_text.strip())
                        self.in_result = False
                        self.current_text = ""

                def handle_data(self, data):
                    if self.in_result:
                        self.current_text += data

            parser = NewsParser()
            parser.feed(response.text)

            return parser.results[:5]  # 返回前5條結果
    except Exception as e:
        return [f"無法取得新聞: {str(e)}"]

    return []


def call_claude_api(api_key, model, prompt):
    """呼叫 Claude API"""
    try:
        url = "https://api.anthropic.com/v1/messages"
        headers = {
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "content-type": "application/json"
        }
        data = {
            "model": model,
            "max_tokens": 4096,
            "system": "你是一位專業的投資顧問，擅長分析股票投資組合並提供建議。請用繁體中文回答。",
            "messages": [{"role": "user", "content": prompt}]
        }

        response = requests.post(url, headers=headers, json=data, timeout=60)

        if response.status_code == 200:
            result = response.json()
            return result['content'][0]['text']
        else:
            return f"API 錯誤: {response.status_code} - {response.text}"
    except Exception as e:
        return f"呼叫失敗: {str(e)}"


def call_openai_api(api_key, model, prompt):
    """呼叫 OpenAI API"""
    try:
        url = "https://api.openai.com/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json"
        }
        data = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "max_tokens": 4096
        }

        response = requests.post(url, headers=headers, json=data, timeout=60)

        if response.status_code == 200:
            result = response.json()
            return result['choices'][0]['message']['content']
        else:
            return f"API 錯誤: {response.status_code} - {response.text}"
    except Exception as e:
        return f"呼叫失敗: {str(e)}"


def call_gemini_api(api_key, model, prompt):
    """呼叫 Google Gemini API"""
    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}
        data = {
            "contents": [{"parts": [{"text": prompt}]}]
        }

        response = requests.post(url, headers=headers, json=data, timeout=60)

        if response.status_code == 200:
            result = response.json()
            return result['candidates'][0]['content']['parts'][0]['text']
        else:
            return f"API 錯誤: {response.status_code} - {response.text}"
    except Exception as e:
        return f"呼叫失敗: {str(e)}"


def call_ollama_api(url, model, prompt):
    """呼叫 Ollama 本地 API"""
    try:
        api_url = f"{url}/api/generate"
        data = {
            "model": model,
            "prompt": prompt,
            "stream": False
        }

        response = requests.post(api_url, json=data, timeout=120)

        if response.status_code == 200:
            result = response.json()
            return result.get('response', '無回應')
        else:
            return f"API 錯誤: {response.status_code} - {response.text}"
    except Exception as e:
        return f"呼叫失敗: {str(e)}"


def gather_market_data(holdings_data):
    """
    收集市場指數和個股近期表現數據

    Args:
        holdings_data: 持倉資料列表

    Returns:
        dict: {indices, stock_performance, gather_time}
    """
    from stock_data import get_market_indices, get_stock_performance_summary

    indices = get_market_indices()
    codes = [h['code'] for h in holdings_data]
    stock_performance = get_stock_performance_summary(codes)

    return {
        'indices': indices,
        'stock_performance': stock_performance,
        'gather_time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
    }


def generate_investment_advice(config, holdings_data, search_news=True,
                                dca_plans=None, market_data=None):
    """
    生成投資建議

    Args:
        config: 系統設定（包含 AI 設定）
        holdings_data: 持倉資料列表，每項包含:
            - 代號, stock_name, 股數, 總成本, 現價, 市值, 損益, 損益率
        search_news: 是否搜尋新聞
        dca_plans: 定期定額計畫列表（可選）
        market_data: 市場數據 dict（可選），由 gather_market_data() 生成

    Returns:
        str: AI 生成的投資建議
    """
    ai_config = config.get('ai_settings', config.get('AI設定', {}))
    provider = ai_config.get('provider', '')

    if not provider:
        return "❌ 請先在「系統設定 > AI 設定」中設定 AI 模型"

    # 整理持倉資料
    holdings_text = "## 目前持倉狀況\n\n"
    holdings_text += "| 股票 | 代號 | 股數 | 成本 | 現價 | 市值 | 損益 | 損益率 |\n"
    holdings_text += "|------|------|------|------|------|------|------|--------|\n"

    total_cost = 0
    total_value = 0

    for h in holdings_data:
        market_price = h.get('market_price', h.get('現價', 0))
        profit_loss = h.get('profit_loss', h.get('損益', 0))
        profit_loss_rate = h.get('profit_loss_rate', h.get('損益率', 0))
        holdings_text += f"| {h['stock_name']} | {h['code']} | {h['shares']:,.0f} | {h['total_cost']:,.0f} | {market_price:,.2f} | {h['market_value']:,.0f} | {profit_loss:+,.0f} | {profit_loss_rate:+.1f}% |\n"
        total_cost += h['total_cost']
        total_value += h['market_value']

    total_profit = total_value - total_cost
    total_profit_rate = (total_profit / total_cost * 100) if total_cost > 0 else 0

    holdings_text += f"\n**總成本:** {total_cost:,.0f}\n"
    holdings_text += f"**總市值:** {total_value:,.0f}\n"
    holdings_text += f"**總損益:** {total_profit:+,.0f} ({total_profit_rate:+.1f}%)\n"

    # 整理定期定額資料
    dca_text = ""
    if dca_plans:
        dca_text = "\n## 定期定額（DCA）計畫\n\n"
        dca_text += "| 股票 | 代號 | 頻率 | 每次金額 | 累計投入 | 累計股數 | 平均成本 | 執行次數 | 狀態 |\n"
        dca_text += "|------|------|------|----------|----------|----------|----------|----------|------|\n"
        monthly_total = 0
        for p in dca_plans:
            dca_text += f"| {p['stock_name']} | {p['code']} | {p['frequency']} | {p['amount_per_purchase']:,.0f} | {p['total_invested']:,.0f} | {p['total_shares']:,.2f} | {p['avg_price']:,.2f} | {p['executed_count']} | {p['status']} |\n"
            amt = p['amount_per_purchase']
            if p['frequency'] == '每週':
                monthly_total += amt * 4
            elif p['frequency'] == '每季':
                monthly_total += amt / 3
            else:
                monthly_total += amt
        dca_text += f"\n**預估每月定期定額支出:** {monthly_total:,.0f}\n"

    # 市場數據
    market_text = ""
    if market_data:
        indices = market_data.get('indices', [])
        if indices:
            market_text += "\n## 主要市場指數\n\n"
            market_text += "| 指數 | 現價 | 日漲跌% | 週漲跌% | 月漲跌% |\n"
            market_text += "|------|------|---------|---------|--------|\n"
            for idx in indices:
                market_text += f"| {idx['name']} | {idx['current_price']:,.2f} | {idx['change_1d_pct']:+.2f}% | {idx['change_5d_pct']:+.2f}% | {idx['change_1m_pct']:+.2f}% |\n"

        stock_perf = market_data.get('stock_performance', [])
        if stock_perf:
            market_text += "\n## 個股近期表現 (近30日)\n\n"
            market_text += "| 代號 | 現價 | 30日漲跌% | 30日最高 | 30日最低 | 趨勢 |\n"
            market_text += "|------|------|-----------|----------|----------|------|\n"
            for sp in stock_perf:
                market_text += f"| {sp['code']} | {sp['current_price']:,.2f} | {sp['change_pct']:+.2f}% | {sp['high_30d']:,.2f} | {sp['low_30d']:,.2f} | {sp['trend']} |\n"

    # 搜尋新聞
    news_text = ""
    if search_news:
        news_text = "\n## 相關新聞摘要\n\n"
        for h in holdings_data[:5]:  # 最多搜尋前5支股票
            news = search_stock_news(h['stock_name'], h['code'])
            if news:
                news_text += f"### {h['stock_name']} ({h['code']})\n"
                for n in news[:3]:
                    news_text += f"- {n}\n"
                news_text += "\n"

    # 組合 prompt
    today = datetime.now().strftime('%Y-%m-%d')
    # 定期定額分析項目（僅在有 DCA 計畫時加入）
    dca_analysis_section = ""
    if dca_plans:
        dca_analysis_section = """
5. **定期定額計畫評估**
   - 目前定期定額策略是否合理（標的選擇、金額分配）
   - 是否建議調整扣款金額或頻率
   - 是否建議新增或停止某些標的的定期定額
   - 定期定額的平均成本與當前股價比較分析
"""

    # 市場環境分析（僅在有市場數據時加入）
    market_analysis_section = ""
    if market_data and (market_data.get('indices') or market_data.get('stock_performance')):
        market_analysis_section = """
5. **市場環境分析**
   - 根據市場指數判斷當前整體環境（牛市/熊市/盤整）
   - 各持股在近期市場中的相對表現（跑贏/落後大盤）
   - 基於市場趨勢的配置建議
"""
        # 有市場分析時，DCA 順延為第 6 點
        if dca_plans:
            dca_analysis_section = dca_analysis_section.replace("5.", "6.")

    prompt = f"""你是一位專業的投資顧問。請根據以下持倉資料和市場資訊，提供投資建議。

日期: {today}

{holdings_text}
{dca_text}
{market_text}
{news_text}

## 台灣掛牌 ETF 替代方案參考

當建議「減碼」或「換股」時，請從以下清單中推薦具體替代標的：

### 槓桿/反向 ETF → 原型 ETF 替代
| 槓桿/反向 ETF | 原型替代 | 追蹤指數 | 說明 |
|---------------|----------|----------|------|
| 00637L 元大滬深正2 | **0061 元大寶滬深** | 滬深300 | 同投信、同指數的原型版本 |
| 00637L 元大滬深正2 | **006207 復華滬深** | 滬深300 | 另一檔滬深300原型 |
| 00655L 國泰A50正2 | **00636 國泰中國A50** | 富時中國A50 | 同投信原型，前50大A股 |
| 00663L 國泰臺灣加權正2 | **0050 元大台灣50** | 台灣50 | 台股市值型原型 |
| 00631L 元大台灣50正2 | **0050 元大台灣50** | 台灣50 | 同投信原型 |
| 00675L 富邦臺灣加權正2 | **006208 富邦台50** | 台灣50 | 同投信原型 |

### 陸股原型 ETF 參考
| 代號 | 名稱 | 追蹤指數 | 特色 |
|------|------|----------|------|
| 0061 | 元大寶滬深 | 滬深300 | 上海+深圳前300大A股 |
| 006207 | 復華滬深 | 滬深300 | 另一檔滬深300 |
| 00636 | 國泰中國A50 | 富時中國A50 | 前50大市值A股 |
| 00703 | 台新MSCI中國 | MSCI中國 | 涵蓋A股+H股+ADR，最廣 |
| 00639 | 富邦深100 | 深證100 | 偏深圳科技成長股 |
| 00643 | 群益深証中小 | 深證中小板 | 偏中小型成長股 |
| 00934 | 中信中國高股息 | 中證高股息 | 高股息策略 |

### 台股常見原型 ETF 參考
| 代號 | 名稱 | 追蹤指數 | 特色 |
|------|------|----------|------|
| 0050 | 元大台灣50 | 台灣50 | 台股市值前50大 |
| 006208 | 富邦台50 | 台灣50 | 費用率較低的台灣50 |
| 0056 | 元大高股息 | 台灣高股息 | 高股息策略 |
| 00878 | 國泰永續高股息 | MSCI台灣ESG永續高股息 | ESG+高股息 |
| 00919 | 群益台灣精選高息 | 特選台灣精選高息 | 月配高股息 |

**重要原則：**
- 槓桿/反向 ETF 有每日重新平衡耗損，不適合長期持有，應建議轉換為原型 ETF
- 建議減碼時，請同時推薦 1-2 檔具體替代標的及理由
- 債券 ETF（如 00679B、00937B）適合作為防禦配置，但須注意利率風險

**回覆格式要求：** 請在分析報告的最開頭，先用表格列出所有持股的完整摘要（代號、名稱、持有股數、成本、現價、市值、盈虧、盈虧%），再進行以下分析。

請提供以下分析：

1. **整體投資組合評估**
   - 投資組合的風險分散程度
   - 目前的獲利/虧損狀況分析

2. **個股分析與建議**
   - 針對每支持股給出「持有」、「加碼」或「減碼」的建議
   - 若建議「減碼」，請同時推薦具體替代標的（參考上方 ETF 清單）
   - 說明建議的理由

3. **風險提示**
   - 目前投資組合面臨的主要風險
   - 需要特別關注的股票（尤其是槓桿/反向 ETF）

4. **操作建議**
   - 短期（1-3個月）操作建議
   - 中長期（6-12個月）策略建議
   - 具體的換股/調整建議（標的代號+名稱+理由）
{market_analysis_section}{dca_analysis_section}
請用繁體中文回答，並以清晰的格式呈現。

**免責聲明**: 此為 AI 生成的分析建議，僅供參考，不構成投資建議。投資有風險，請謹慎決策。
"""

    # 根據 provider 呼叫對應的 API (優先使用環境變數中的 API Key)
    if provider == 'Claude Code (CLI)':
        return call_claude_code_cli(prompt, timeout=300)

    elif provider == 'Claude (Anthropic)':
        api_key = get_api_key(ai_config, 'CLAUDE', 'claude_api_key')
        model = ai_config.get('claude_model', 'claude-sonnet-4-6')
        if not api_key:
            return "❌ 請設定 Claude API Key (環境變數: CLAUDE_API_KEY 或設定檔)"
        return call_claude_api(api_key, model, prompt)

    elif provider == 'OpenAI (GPT)':
        api_key = get_api_key(ai_config, 'OPENAI', 'openai_api_key')
        model = ai_config.get('openai_model', 'gpt-4o')
        if not api_key:
            return "❌ 請設定 OpenAI API Key (環境變數: OPENAI_API_KEY 或設定檔)"
        return call_openai_api(api_key, model, prompt)

    elif provider == 'Google (Gemini)':
        api_key = get_api_key(ai_config, 'GEMINI', 'gemini_api_key')
        model = ai_config.get('gemini_model', 'gemini-2.0-flash')
        if not api_key:
            return "❌ 請設定 Gemini API Key (環境變數: GEMINI_API_KEY 或設定檔)"
        return call_gemini_api(api_key, model, prompt)

    elif provider == 'Ollama (本地)':
        url = ai_config.get('ollama_url', 'http://localhost:11434')
        model = ai_config.get('ollama_model', 'llama3.1')
        return call_ollama_api(url, model, prompt)

    return "❌ 未知的 AI 提供者"


# ============================================================================
# 分析報告檔案 I/O
# ============================================================================

ANALYSIS_RESULT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'analysis_result')


def save_analysis_report_file(report_content, selected_name, holdings_data,
                               market_data, provider, model_name,
                               total_cost, total_value,
                               comprehensive_data=None):
    """
    儲存分析報告為 markdown 檔案

    Returns:
        str: 儲存的檔案路徑
    """
    os.makedirs(ANALYSIS_RESULT_DIR, exist_ok=True)

    now = datetime.now()
    date_str = now.strftime('%Y%m%d')
    time_str = now.strftime('%H%M%S')
    safe_name = re.sub(r'[^\w]', '', selected_name or '全部')
    filename = f"{date_str}_{safe_name}_{time_str}.md"
    filepath = os.path.join(ANALYSIS_RESULT_DIR, filename)

    total_pnl = total_value - total_cost
    pnl_rate = (total_pnl / total_cost * 100) if total_cost > 0 else 0

    extra_yaml = ""
    if comprehensive_data:
        net_worth = comprehensive_data.get('summary', {}).get('net_worth_twd', 0)
        extra_yaml = f"\nanalysis_type: comprehensive\nnet_worth: {net_worth:,.0f}"

    header = f"""---
date: {now.strftime('%Y-%m-%d %H:%M:%S')}
holder: {selected_name or '全部'}
provider: {provider}
model: {model_name}
total_cost: {total_cost:,.0f}
total_value: {total_value:,.0f}
total_pnl: {total_pnl:+,.0f}
pnl_rate: {pnl_rate:+.1f}%
holdings_count: {len(holdings_data)}
market_data: {'yes' if market_data else 'no'}{extra_yaml}
---

# AI 投資分析報告

- **日期:** {now.strftime('%Y-%m-%d %H:%M:%S')}
- **持倉人:** {selected_name or '全部'}
- **AI 模型:** {provider} / {model_name}
- **總成本:** NT$ {total_cost:,.0f}
- **總市值:** NT$ {total_value:,.0f}
- **總損益:** NT$ {total_pnl:+,.0f} ({pnl_rate:+.1f}%)

---

"""

    footer = """

---

> **免責聲明**: 此為 AI 生成的分析建議，僅供參考，不構成投資建議。投資有風險，請謹慎決策。
"""

    with open(filepath, 'w', encoding='utf-8') as f:
        f.write(header + report_content + footer)

    return filepath


def list_analysis_reports(name_filter=None):
    """
    列出所有分析報告

    Args:
        name_filter: 姓名篩選（可選）

    Returns:
        list[dict]: [{filepath, filename, date, name, timestamp, size_kb}]
    """
    if not os.path.exists(ANALYSIS_RESULT_DIR):
        return []

    reports = []
    for filepath in glob.glob(os.path.join(ANALYSIS_RESULT_DIR, '*.md')):
        filename = os.path.basename(filepath)
        # 解析檔名: YYYYMMDD_name_HHMMSS.md
        match = re.match(r'^(\d{8})_(.+?)_(\d{6})\.md$', filename)
        if not match:
            continue

        date_str, name, time_str = match.groups()

        if name_filter and name_filter != '全部' and name != re.sub(r'[^\w]', '', name_filter):
            continue

        try:
            date_display = f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:8]}"
            time_display = f"{time_str[:2]}:{time_str[2:4]}:{time_str[4:6]}"
        except (IndexError, ValueError):
            date_display = date_str
            time_display = time_str

        size_kb = os.path.getsize(filepath) / 1024

        reports.append({
            'filepath': filepath,
            'filename': filename,
            'date': date_display,
            'name': name,
            'timestamp': time_display,
            'size_kb': round(size_kb, 1),
        })

    # 按日期降序
    reports.sort(key=lambda x: x['filename'], reverse=True)
    return reports


def read_analysis_report(filepath):
    """
    讀取分析報告內容

    Args:
        filepath: 報告檔案路徑

    Returns:
        str: 報告內容
    """
    # 驗證路徑在 analysis_result/ 內
    real_path = os.path.realpath(filepath)
    real_dir = os.path.realpath(ANALYSIS_RESULT_DIR)
    if not real_path.startswith(real_dir):
        return "錯誤：無效的檔案路徑"

    if not os.path.exists(filepath):
        return "錯誤：檔案不存在"

    with open(filepath, 'r', encoding='utf-8') as f:
        return f.read()


def delete_analysis_report(filepath):
    """
    刪除分析報告

    Args:
        filepath: 報告檔案路徑

    Returns:
        bool: 是否成功刪除
    """
    real_path = os.path.realpath(filepath)
    real_dir = os.path.realpath(ANALYSIS_RESULT_DIR)
    if not real_path.startswith(real_dir):
        return False

    if os.path.exists(filepath):
        os.remove(filepath)
        return True
    return False


# ============================================================================
# 綜合資產分析
# ============================================================================

def gather_comprehensive_data(config, selected_name=None, options=None, group_id=None):
    """
    收集所有資產類型數據

    Args:
        config: 系統設定
        selected_name: 篩選姓名，None 或 '全部' 表示不過濾
        options: dict，key 為 include_stocks 等，預設全 True

    Returns:
        dict: 包含 stocks, bank_assets, liabilities, personal_loans, credit_cards, summary
    """
    from db_operations import (
        calculate_all_holdings_at_date, load_recurring_plans,
        get_recurring_plan_summary,
        calculate_all_assets_at_date,
        load_liability_metadata, load_personal_loans,
        load_credit_cards, get_rate_for_date,
        get_closing_price, get_latest_closing_price,
    )
    import pandas as pd

    if options is None:
        options = {}

    include_stocks = options.get('include_stocks', True)
    include_bank = options.get('include_bank_assets', True)
    include_liabilities = options.get('include_liabilities', True)
    include_loans = options.get('include_loans', True)
    include_cards = options.get('include_credit_cards', True)

    name_filter = selected_name if selected_name and selected_name != '全部' else None
    today = datetime.now().strftime('%Y-%m-%d')

    # Group mode: gather data for all members
    if group_id is not None:
        from db_operations import get_group_members, get_analysis_groups, get_relationships
        members = get_group_members(group_id)
        groups = get_analysis_groups()
        group_data = next((g for g in groups if g['id'] == group_id), None)
        member_names = [m['name'] for m in members]

        # Build relationship context
        group_members_info = []
        for m in members:
            rel_label = ''
            for other in members:
                if other['user_id'] == m['user_id']:
                    continue
                rels = get_relationships(other['user_id'])
                for r in rels:
                    if r['related_user_id'] == m['user_id']:
                        rel_label = f"{other['name']} 的{r['relationship_type']}"
                        break
                if rel_label:
                    break
            group_members_info.append({
                'name': m['name'],
                'relationship': rel_label or '成員',
            })

        group_info = {
            'name': group_data['name'] if group_data else f'群組 {group_id}',
            'members': group_members_info,
        }

        # Gather data for each member and merge
        result = {
            'stocks': {'holdings_list': [], 'total_cost': 0, 'total_value': 0, 'dca_plans': []},
            'bank_assets': {'assets_list': [], 'total_twd': 0},
            'liabilities': {'items_list': [], 'total_twd': 0},
            'personal_loans': {'loans_list': [], 'lend_total': 0, 'borrow_total': 0, 'overdue_list': []},
            'credit_cards': {'cards_list': [], 'unpaid_total': 0},
            'summary': {'total_assets_twd': 0, 'total_liabilities_twd': 0, 'net_worth_twd': 0},
            'gather_time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        }

        for mname in member_names:
            member_data = gather_comprehensive_data(config, selected_name=mname, options=options)
            # Merge stocks
            for h in member_data['stocks']['holdings_list']:
                h['holder'] = mname
            result['stocks']['holdings_list'].extend(member_data['stocks']['holdings_list'])
            result['stocks']['total_cost'] += member_data['stocks']['total_cost']
            result['stocks']['total_value'] += member_data['stocks']['total_value']
            result['stocks']['dca_plans'].extend(member_data['stocks']['dca_plans'])
            # Merge bank assets
            for a in member_data['bank_assets']['assets_list']:
                a['holder'] = mname
            result['bank_assets']['assets_list'].extend(member_data['bank_assets']['assets_list'])
            result['bank_assets']['total_twd'] += member_data['bank_assets']['total_twd']
            # Merge liabilities
            result['liabilities']['items_list'].extend(member_data['liabilities']['items_list'])
            result['liabilities']['total_twd'] += member_data['liabilities']['total_twd']
            # Merge loans
            result['personal_loans']['loans_list'].extend(member_data['personal_loans']['loans_list'])
            result['personal_loans']['lend_total'] += member_data['personal_loans']['lend_total']
            result['personal_loans']['borrow_total'] += member_data['personal_loans']['borrow_total']
            # Merge credit cards
            result['credit_cards']['cards_list'].extend(member_data['credit_cards']['cards_list'])
            result['credit_cards']['unpaid_total'] += member_data['credit_cards']['unpaid_total']

        # Recalculate summary
        total_assets = (result['stocks']['total_value'] +
                       result['bank_assets']['total_twd'] +
                       result['personal_loans']['lend_total'])
        total_liab = (result['liabilities']['total_twd'] +
                     result['personal_loans']['borrow_total'] +
                     result['credit_cards']['unpaid_total'])
        result['summary'] = {
            'total_assets_twd': total_assets,
            'total_liabilities_twd': total_liab,
            'net_worth_twd': total_assets - total_liab,
        }
        result['group_info'] = group_info
        return result

    result = {
        'stocks': {'holdings_list': [], 'total_cost': 0, 'total_value': 0, 'dca_plans': []},
        'bank_assets': {'assets_list': [], 'total_twd': 0},
        'liabilities': {'items_list': [], 'total_twd': 0},
        'personal_loans': {'loans_list': [], 'lend_total': 0, 'borrow_total': 0, 'overdue_list': []},
        'credit_cards': {'cards_list': [], 'unpaid_total': 0},
        'summary': {'total_assets_twd': 0, 'total_liabilities_twd': 0, 'net_worth_twd': 0},
        'gather_time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
    }

    # 1. 股票持倉
    if include_stocks:
        holdings_df = calculate_all_holdings_at_date(today, name_filter)
        if not holdings_df.empty:
            for _, row in holdings_df.iterrows():
                code = row['code']
                stock_name = row.get('stock_name', code)
                shares = row['shares']
                cost = row['total_cost']
                currency = row.get('currency', '臺幣')

                price = get_closing_price(code, today)
                if not price:
                    price = get_latest_closing_price(code)
                market_value = shares * price if price else 0

                rate = get_rate_for_date(config, today, currency) if currency != '臺幣' else 1
                _twd = row.get('twd_total_cost')
                twd_cost = _twd if (_twd and pd.notna(_twd)) else (cost * rate)
                twd_value = market_value * rate
                pnl = twd_value - twd_cost
                pnl_rate = (pnl / twd_cost * 100) if twd_cost > 0 else 0

                result['stocks']['total_cost'] += twd_cost
                result['stocks']['total_value'] += twd_value
                result['stocks']['holdings_list'].append({
                    'code': code, 'stock_name': stock_name,
                    'name': row['name'], 'shares': shares,
                    'total_cost': twd_cost, 'market_price': price or 0,
                    'market_value': twd_value, 'profit_loss': pnl,
                    'profit_loss_rate': pnl_rate, 'currency': currency,
                })

        # DCA 計畫
        recurring_df = load_recurring_plans(name=name_filter, include_inactive=False)
        if not recurring_df.empty:
            for _, plan in recurring_df.iterrows():
                summary = get_recurring_plan_summary(plan['id'])
                result['stocks']['dca_plans'].append({
                    'code': plan['code'], 'stock_name': plan['stock_name'],
                    'frequency': plan['frequency'],
                    'amount_per_purchase': plan['amount_per_purchase'],
                    'status': plan['status'],
                    'total_invested': summary.get('total_invested') or 0,
                    'total_shares': summary.get('total_shares') or 0,
                    'avg_price': summary.get('avg_price') or 0,
                    'executed_count': summary.get('executed_count') or 0,
                })

    # 2. 銀行資產（使用 calculate_all_assets_at_date 計算實際餘額）
    if include_bank:
        calculated_assets = calculate_all_assets_at_date(today, config, name=name_filter)
        if not calculated_assets.empty:
            for _, row in calculated_assets.iterrows():
                balance = row.get('original_amount', 0) or 0
                twd_val = row.get('twd_amount', 0) or 0
                result['bank_assets']['total_twd'] += twd_val
                result['bank_assets']['assets_list'].append({
                    'name': row.get('name', ''),
                    'institution': row.get('institution', ''),
                    'asset_type': row.get('type', ''),
                    'currency': row.get('currency', '臺幣'),
                    'balance': balance,
                    'twd_value': twd_val,
                })

    # 3. 負債
    if include_liabilities:
        liability_df = load_liability_metadata(include_closed=False)
        if not liability_df.empty:
            if name_filter:
                liability_df = liability_df[liability_df['name'] == name_filter]
            for _, row in liability_df.iterrows():
                currency = row.get('currency', '臺幣')
                balance = row.get('balance', 0) or 0
                rate = get_rate_for_date(config, today, currency) if currency != '臺幣' else 1
                twd_val = balance * rate
                result['liabilities']['total_twd'] += twd_val
                result['liabilities']['items_list'].append({
                    'name': row.get('name', ''),
                    'institution': row.get('institution', ''),
                    'liability_type': row.get('liability_type', ''),
                    'currency': currency, 'balance': balance,
                    'interest_rate': row.get('interest_rate', 0) or 0,
                    'twd_value': twd_val,
                })

    # 4. 民間借貸
    if include_loans:
        loans_df = load_personal_loans(include_closed=False)
        if not loans_df.empty:
            if name_filter:
                loans_df = loans_df[
                    (loans_df['owner_name'] == name_filter) |
                    (loans_df.get('other_name', pd.Series()) == name_filter)
                ]
            for _, row in loans_df.iterrows():
                currency = row.get('currency', '臺幣')
                amount = row.get('amount', 0) or 0
                paid = row.get('paid_amount', 0) or 0
                remaining = amount - paid
                loan_type = row.get('loan_type', '')
                rate = get_rate_for_date(config, today, currency) if currency != '臺幣' else 1
                twd_val = remaining * rate

                if loan_type == '借出':
                    result['personal_loans']['lend_total'] += twd_val
                else:
                    result['personal_loans']['borrow_total'] += twd_val

                # 逾期檢查
                expected_date = row.get('expected_repayment_date', '')
                is_overdue = False
                if expected_date and str(expected_date) < today:
                    is_overdue = True
                    result['personal_loans']['overdue_list'].append({
                        'other_name': row.get('other_name', ''),
                        'amount': remaining, 'currency': currency,
                        'expected_date': expected_date,
                    })

                result['personal_loans']['loans_list'].append({
                    'loan_type': loan_type,
                    'owner_name': row.get('owner_name', ''),
                    'other_name': row.get('other_name', ''),
                    'amount': amount, 'paid_amount': paid,
                    'remaining': remaining, 'currency': currency,
                    'expected_repayment_date': str(expected_date) if expected_date else '',
                    'is_overdue': is_overdue,
                })

    # 5. 信用卡
    if include_cards:
        cards_df = load_credit_cards(name=name_filter, include_closed=False)
        if not cards_df.empty:
            for _, row in cards_df.iterrows():
                unpaid = row.get('unpaid_amount', 0) or 0
                result['credit_cards']['unpaid_total'] += unpaid
                result['credit_cards']['cards_list'].append({
                    'name': row.get('name', ''),
                    'bank': row.get('bank', ''),
                    'card_name': row.get('card_name', ''),
                    'unpaid_amount': unpaid,
                })

    # 彙總
    total_assets = (
        result['stocks']['total_value'] +
        result['bank_assets']['total_twd'] +
        result['personal_loans']['lend_total']
    )
    total_liabilities = (
        result['liabilities']['total_twd'] +
        result['personal_loans']['borrow_total'] +
        result['credit_cards']['unpaid_total']
    )
    result['summary'] = {
        'total_assets_twd': total_assets,
        'total_liabilities_twd': total_liabilities,
        'net_worth_twd': total_assets - total_liabilities,
    }

    return result


def format_comprehensive_prompt(data, market_data=None, news_text=''):
    """
    格式化綜合資產分析 prompt

    Args:
        data: gather_comprehensive_data() 的返回值
        market_data: 市場數據 dict（可選）
        news_text: 新聞文字（可選）

    Returns:
        str: 格式化的 prompt
    """
    today = datetime.now().strftime('%Y-%m-%d')
    sections = []

    sections.append(f"""你是一位專業的理財顧問，擅長綜合資產配置分析。請根據以下完整資產資料，提供全面的理財建議。

日期: {today}
""")

    # Group context
    group_info = data.get('group_info')
    if group_info:
        sections.append(f"\n=== 群組分析：{group_info['name']} ===")
        sections.append("成員：")
        for m in group_info['members']:
            sections.append(f"- {m['name']}（{m['relationship']}）")
        sections.append("\n請以群組整體角度分析以下資產配置，並考慮成員間的關係與財務規劃需求。\n")

    # 股票持倉
    holdings = data['stocks']['holdings_list']
    if holdings:
        sections.append("## 股票持倉\n")
        sections.append("| 代號 | 名稱 | 股數 | 成本(NT$) | 現價 | 市值(NT$) | 損益 | 報酬率 |")
        sections.append("|------|------|------|-----------|------|-----------|------|--------|")
        for h in holdings:
            sections.append(
                f"| {h['code']} | {h['stock_name']} | {h['shares']:,.0f} | "
                f"{h['total_cost']:,.0f} | {h['market_price']:,.2f} | "
                f"{h['market_value']:,.0f} | {h['profit_loss']:+,.0f} | "
                f"{h['profit_loss_rate']:+.1f}% |"
            )
        tc = data['stocks']['total_cost']
        tv = data['stocks']['total_value']
        tp = tv - tc
        tr = (tp / tc * 100) if tc > 0 else 0
        sections.append(f"\n**股票總成本:** NT$ {tc:,.0f} | **總市值:** NT$ {tv:,.0f} | **總損益:** NT$ {tp:+,.0f} ({tr:+.1f}%)\n")

    # DCA 計畫
    dca = data['stocks']['dca_plans']
    if dca:
        sections.append("## 定期定額（DCA）計畫\n")
        sections.append("| 股票 | 代號 | 頻率 | 每次金額 | 累計投入 | 累計股數 | 平均成本 | 執行次數 | 狀態 |")
        sections.append("|------|------|------|----------|----------|----------|----------|----------|------|")
        monthly_total = 0
        for p in dca:
            sections.append(
                f"| {p['stock_name']} | {p['code']} | {p['frequency']} | "
                f"{p['amount_per_purchase']:,.0f} | {p['total_invested']:,.0f} | "
                f"{p['total_shares']:,.2f} | {p['avg_price']:,.2f} | "
                f"{p['executed_count']} | {p['status']} |"
            )
            amt = p['amount_per_purchase']
            if p['frequency'] == '每週':
                monthly_total += amt * 4
            elif p['frequency'] == '每季':
                monthly_total += amt / 3
            else:
                monthly_total += amt
        sections.append(f"\n**預估每月定期定額支出:** NT$ {monthly_total:,.0f}\n")

    # 銀行資產
    bank = data['bank_assets']['assets_list']
    if bank:
        sections.append("## 銀行資產\n")
        sections.append("| 姓名 | 機構 | 類型 | 幣別 | 餘額 | 臺幣等值 |")
        sections.append("|------|------|------|------|------|----------|")
        for a in bank:
            sections.append(
                f"| {a['name']} | {a['institution']} | {a['asset_type']} | "
                f"{a['currency']} | {a['balance']:,.0f} | NT$ {a['twd_value']:,.0f} |"
            )
        sections.append(f"\n**銀行資產合計:** NT$ {data['bank_assets']['total_twd']:,.0f}\n")

    # 負債
    liab = data['liabilities']['items_list']
    if liab:
        sections.append("## 負債\n")
        sections.append("| 姓名 | 機構 | 類型 | 幣別 | 餘額 | 利率 | 臺幣等值 |")
        sections.append("|------|------|------|------|------|------|----------|")
        for l in liab:
            sections.append(
                f"| {l['name']} | {l['institution']} | {l['liability_type']} | "
                f"{l['currency']} | {l['balance']:,.0f} | {l['interest_rate']:.2f}% | "
                f"NT$ {l['twd_value']:,.0f} |"
            )
        sections.append(f"\n**負債合計:** NT$ {data['liabilities']['total_twd']:,.0f}\n")

    # 民間借貸
    loans = data['personal_loans']['loans_list']
    if loans:
        sections.append("## 民間借貸\n")
        sections.append("| 類型 | 己方 | 對方 | 金額 | 已還 | 剩餘 | 幣別 | 還款日 | 逾期 |")
        sections.append("|------|------|------|------|------|------|------|--------|------|")
        for ln in loans:
            overdue_mark = "⚠️是" if ln['is_overdue'] else "否"
            sections.append(
                f"| {ln['loan_type']} | {ln['owner_name']} | {ln['other_name']} | "
                f"{ln['amount']:,.0f} | {ln['paid_amount']:,.0f} | {ln['remaining']:,.0f} | "
                f"{ln['currency']} | {ln['expected_repayment_date'] or '-'} | {overdue_mark} |"
            )
        sections.append(
            f"\n**借出合計:** NT$ {data['personal_loans']['lend_total']:,.0f} | "
            f"**借入合計:** NT$ {data['personal_loans']['borrow_total']:,.0f}\n"
        )

    # 信用卡
    cards = data['credit_cards']['cards_list']
    if cards:
        sections.append("## 信用卡\n")
        sections.append("| 姓名 | 發卡行 | 卡名 | 未繳金額 |")
        sections.append("|------|--------|------|----------|")
        for c in cards:
            sections.append(
                f"| {c['name']} | {c['bank']} | {c['card_name']} | "
                f"NT$ {c['unpaid_amount']:,.0f} |"
            )
        sections.append(f"\n**信用卡未繳合計:** NT$ {data['credit_cards']['unpaid_total']:,.0f}\n")

    # 淨資產摘要
    s = data['summary']
    sections.append("## 淨資產摘要\n")
    sections.append(f"- **總資產:** NT$ {s['total_assets_twd']:,.0f}")
    sections.append(f"- **總負債:** NT$ {s['total_liabilities_twd']:,.0f}")
    sections.append(f"- **淨資產:** NT$ {s['net_worth_twd']:,.0f}\n")

    # 市場數據
    if market_data:
        indices = market_data.get('indices', [])
        if indices:
            sections.append("## 主要市場指數\n")
            sections.append("| 指數 | 現價 | 日漲跌% | 週漲跌% | 月漲跌% |")
            sections.append("|------|------|---------|---------|---------|")
            for idx in indices:
                sections.append(
                    f"| {idx['name']} | {idx['current_price']:,.2f} | "
                    f"{idx['change_1d_pct']:+.2f}% | {idx['change_5d_pct']:+.2f}% | "
                    f"{idx['change_1m_pct']:+.2f}% |"
                )

        stock_perf = market_data.get('stock_performance', [])
        if stock_perf:
            sections.append("\n## 個股近期表現 (近30日)\n")
            sections.append("| 代號 | 現價 | 30日漲跌% | 30日最高 | 30日最低 | 趨勢 |")
            sections.append("|------|------|-----------|----------|----------|------|")
            for sp in stock_perf:
                sections.append(
                    f"| {sp['code']} | {sp['current_price']:,.2f} | "
                    f"{sp['change_pct']:+.2f}% | {sp['high_30d']:,.2f} | "
                    f"{sp['low_30d']:,.2f} | {sp['trend']} |"
                )

    # 新聞
    if news_text:
        sections.append(f"\n{news_text}")

    # ETF 替代方案參考資料
    sections.append("""
## 台灣掛牌 ETF 替代方案參考

當建議「減碼」或「換股」時，請從以下清單中推薦具體替代標的：

### 槓桿/反向 ETF → 原型 ETF 替代
| 槓桿/反向 ETF | 原型替代 | 追蹤指數 | 說明 |
|---------------|----------|----------|------|
| 00637L 元大滬深正2 | **0061 元大寶滬深** | 滬深300 | 同投信、同指數的原型版本 |
| 00637L 元大滬深正2 | **006207 復華滬深** | 滬深300 | 另一檔滬深300原型 |
| 00655L 國泰A50正2 | **00636 國泰中國A50** | 富時中國A50 | 同投信原型，前50大A股 |
| 00663L 國泰臺灣加權正2 | **0050 元大台灣50** | 台灣50 | 台股市值型原型 |
| 00631L 元大台灣50正2 | **0050 元大台灣50** | 台灣50 | 同投信原型 |
| 00675L 富邦臺灣加權正2 | **006208 富邦台50** | 台灣50 | 同投信原型 |

### 陸股原型 ETF 參考
| 代號 | 名稱 | 追蹤指數 | 特色 |
|------|------|----------|------|
| 0061 | 元大寶滬深 | 滬深300 | 上海+深圳前300大A股 |
| 006207 | 復華滬深 | 滬深300 | 另一檔滬深300 |
| 00636 | 國泰中國A50 | 富時中國A50 | 前50大市值A股 |
| 00703 | 台新MSCI中國 | MSCI中國 | 涵蓋A股+H股+ADR，最廣 |
| 00639 | 富邦深100 | 深證100 | 偏深圳科技成長股 |
| 00643 | 群益深証中小 | 深證中小板 | 偏中小型成長股 |
| 00934 | 中信中國高股息 | 中證高股息 | 高股息策略 |

### 台股常見原型 ETF 參考
| 代號 | 名稱 | 追蹤指數 | 特色 |
|------|------|----------|------|
| 0050 | 元大台灣50 | 台灣50 | 台股市值前50大 |
| 006208 | 富邦台50 | 台灣50 | 費用率較低的台灣50 |
| 0056 | 元大高股息 | 台灣高股息 | 高股息策略 |
| 00878 | 國泰永續高股息 | MSCI台灣ESG永續高股息 | ESG+高股息 |
| 00919 | 群益台灣精選高息 | 特選台灣精選高息 | 月配高股息 |

**重要原則：**
- 槓桿/反向 ETF 有每日重新平衡耗損，不適合長期持有，應建議轉換為原型 ETF
- 建議減碼時，請同時推薦 1-2 檔具體替代標的及理由
- 債券 ETF（如 00679B、00937B）適合作為防禦配置，但須注意利率風險
""")

    # 分析要求
    analysis_items = [
        "1. **整體資產配置評估**：股票/現金/固收/其他的比例是否合理",
        "2. **股票組合分析**：集中度、個股持有/加碼/減碼建議，若建議減碼請同時推薦具體替代標的（參考上方 ETF 清單）",
        "3. **現金配置建議**：活儲 vs 定存 vs 理財，利率優化",
        "4. **負債管理**：還款優先順序、利率比較、優化建議",
        "5. **借貸風險**：逾期追蹤、曝險分析",
        "6. **幣別曝險分析**：各幣別佔比及風險",
        "7. **風險警示**：需要特別關注的項目（尤其是槓桿/反向 ETF）",
        "8. **短中期操作建議**：1-3個月及6-12個月策略，含具體換股/調整建議（標的代號+名稱+理由）",
    ]

    if market_data and (market_data.get('indices') or market_data.get('stock_performance')):
        analysis_items.append("9. **市場環境分析**：根據指數判斷整體環境及配置建議")

    if dca:
        n = len(analysis_items) + 1
        analysis_items.append(f"{n}. **DCA 計畫評估**：標的選擇、金額分配、頻率是否合理")

    sections.append("\n**回覆格式要求：** 請在分析報告的最開頭，先用表格列出所有資產的完整摘要（包含：股票持倉明細表（代號、名稱、股數、成本、現價、市值、盈虧）、銀行資產/現金/定存明細表、負債明細表、借貸明細表），讓讀者一目了然全部資產狀況，再進行以下分析。\n")
    sections.append("\n請提供以下分析：\n")
    sections.append("\n".join(analysis_items))
    sections.append("\n\n請用繁體中文回答，並以清晰的格式呈現。")
    sections.append("\n**免責聲明**: 此為 AI 生成的分析建議，僅供參考，不構成投資建議。投資有風險，請謹慎決策。")

    return "\n".join(sections)


def call_claude_code_cli(prompt, timeout=300):
    """
    呼叫 Claude Code CLI (claude -p) 進行深度分析

    Args:
        prompt: 分析 prompt
        timeout: 超時秒數（預設 180）

    Returns:
        str: 分析結果或錯誤訊息
    """
    import subprocess
    import shutil

    claude_path = shutil.which('claude')
    if not claude_path:
        return "❌ Claude Code CLI 未安裝或不在 PATH 中"

    try:
        result = subprocess.run(
            [claude_path, '-p', prompt],
            capture_output=True, text=True, timeout=timeout,
            cwd=os.path.dirname(os.path.abspath(__file__))
        )
        if result.returncode == 0 and result.stdout.strip():
            return result.stdout.strip()
        elif result.stderr.strip():
            return f"❌ Claude Code 錯誤: {result.stderr.strip()}"
        else:
            return result.stdout.strip() or "❌ Claude Code 無回應"
    except subprocess.TimeoutExpired:
        return f"❌ Claude Code 分析超時（{timeout} 秒）"
    except FileNotFoundError:
        return "❌ Claude Code CLI 未安裝"
    except Exception as e:
        return f"❌ 呼叫 Claude Code 失敗: {str(e)}"
