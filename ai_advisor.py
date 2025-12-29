"""
AI 投資建議模組
支援 Claude, OpenAI, Gemini, Ollama 等多種 AI 模型
"""

import requests
from datetime import datetime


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
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        headers = {"Content-Type": "application/json"}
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


def generate_investment_advice(config, holdings_data, search_news=True):
    """
    生成投資建議

    Args:
        config: 系統設定（包含 AI 設定）
        holdings_data: 持倉資料列表，每項包含:
            - 代號, 股票名稱, 股數, 總成本, 現價, 市值, 損益, 損益率
        search_news: 是否搜尋新聞

    Returns:
        str: AI 生成的投資建議
    """
    ai_config = config.get('AI設定', {})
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
        holdings_text += f"| {h['股票名稱']} | {h['代號']} | {h['股數']:,.0f} | {h['總成本']:,.0f} | {h['現價']:,.2f} | {h['市值']:,.0f} | {h['損益']:+,.0f} | {h['損益率']:+.1f}% |\n"
        total_cost += h['總成本']
        total_value += h['市值']

    total_profit = total_value - total_cost
    total_profit_rate = (total_profit / total_cost * 100) if total_cost > 0 else 0

    holdings_text += f"\n**總成本:** {total_cost:,.0f}\n"
    holdings_text += f"**總市值:** {total_value:,.0f}\n"
    holdings_text += f"**總損益:** {total_profit:+,.0f} ({total_profit_rate:+.1f}%)\n"

    # 搜尋新聞
    news_text = ""
    if search_news:
        news_text = "\n## 相關新聞摘要\n\n"
        for h in holdings_data[:5]:  # 最多搜尋前5支股票
            news = search_stock_news(h['股票名稱'], h['代號'])
            if news:
                news_text += f"### {h['股票名稱']} ({h['代號']})\n"
                for n in news[:3]:
                    news_text += f"- {n}\n"
                news_text += "\n"

    # 組合 prompt
    today = datetime.now().strftime('%Y-%m-%d')
    prompt = f"""你是一位專業的投資顧問。請根據以下持倉資料和市場資訊，提供投資建議。

日期: {today}

{holdings_text}
{news_text}

請提供以下分析：

1. **整體投資組合評估**
   - 投資組合的風險分散程度
   - 目前的獲利/虧損狀況分析

2. **個股分析與建議**
   - 針對每支持股給出「持有」、「加碼」或「減碼」的建議
   - 說明建議的理由

3. **風險提示**
   - 目前投資組合面臨的主要風險
   - 需要特別關注的股票

4. **操作建議**
   - 短期（1-3個月）操作建議
   - 中長期（6-12個月）策略建議

請用繁體中文回答，並以清晰的格式呈現。

**免責聲明**: 此為 AI 生成的分析建議，僅供參考，不構成投資建議。投資有風險，請謹慎決策。
"""

    # 根據 provider 呼叫對應的 API
    if provider == 'Claude (Anthropic)':
        api_key = ai_config.get('claude_api_key', '')
        model = ai_config.get('claude_model', 'claude-sonnet-4-20250514')
        if not api_key:
            return "❌ 請設定 Claude API Key"
        return call_claude_api(api_key, model, prompt)

    elif provider == 'OpenAI (GPT)':
        api_key = ai_config.get('openai_api_key', '')
        model = ai_config.get('openai_model', 'gpt-4o')
        if not api_key:
            return "❌ 請設定 OpenAI API Key"
        return call_openai_api(api_key, model, prompt)

    elif provider == 'Google (Gemini)':
        api_key = ai_config.get('gemini_api_key', '')
        model = ai_config.get('gemini_model', 'gemini-1.5-pro')
        if not api_key:
            return "❌ 請設定 Gemini API Key"
        return call_gemini_api(api_key, model, prompt)

    elif provider == 'Ollama (本地)':
        url = ai_config.get('ollama_url', 'http://localhost:11434')
        model = ai_config.get('ollama_model', 'llama3.1')
        return call_ollama_api(url, model, prompt)

    return "❌ 未知的 AI 提供者"
