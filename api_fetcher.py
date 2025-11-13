# api_fetcher.py
# 這是您的「資料存取層」
# (*** Capital API 已更新為 REST GET ***)

import requests
import pytz
import sys
from datetime import datetime, time
# from massive import RESTClient  <-- (*** 已移除 ***)
import config

# --- 全域 API 用戶端與常數 ---
# MASSIVE_CLIENT = RESTClient(config.MASSIVE_API_KEY)  <-- (*** 已移除 ***)
TRADESTATION_HEADERS = {
    'Authorization': config.TRADESTATION_TOKEN
}

# --- 時間處理 (非常重要) ---
TZ_ET = pytz.timezone('America/New_York') # 美東時區
TZ_UTC = pytz.timezone('UTC') # API 使用的 UTC 時區

# 定義美股開盤與篩選鎖定時間 (美東時間)
MARKET_OPEN_TIME_ET = time(9, 30, 0)
FILTER_LOCK_TIME_ET = time(10, 30, 0)


# ----------------------------------------------------------------
# 2. 獨立的資料抓取函式 (*** Capital API 已更新 ***)
# ----------------------------------------------------------------

def fetch_capital_data(symbol):
    """
    抓取 Capital API (市值)
    (*** 已更新為 REST GET ***)
    """
    url = f"https://api.massive.com/v3/reference/tickers/{symbol}"
    
    # 將 API Key 作為參數傳送，而不是寫死在 URL 中
    params = {
        'apiKey': config.MASSIVE_API_KEY
    }
    
    try:
        response = requests.get(url, params=params, timeout=10)
        
        # *** 套用我們新的錯誤處理 ***
        if not response.ok:
            print(f"!!! [API Error] {symbol} Capital 失敗 ({response.status_code}): {response.text}")
            return None
            
        # 根據您的範例，資料在 'results' 鍵中
        return response.json().get('results', {})

    except requests.exceptions.RequestException as e:
        print(f"!!! [Network Error] {symbol} Capital 網路連線失敗: {e}")
        return None
    except Exception as e:
        print(f"!!! [Internal Error] {symbol} Capital 處理時出錯: {e}")
        return None

def fetch_daily_data(symbol):
    """抓取 Daily API (最近 20 日 K)"""
    url = f"https://api.tradestation.com/v3/marketdata/barcharts/{symbol}"
    params = {
        'unit': 'Daily',
        'barsback': '20'
    }
    try:
        response = requests.get(url, headers=TRADESTATION_HEADERS, params=params, timeout=10)
        
        if not response.ok:
            print(f"!!! [API Error] {symbol} Daily 失敗 ({response.status_code}): {response.text}")
            return None
            
        return response.json().get('Bars', [])

    except requests.exceptions.RequestException as e:
        print(f"!!! [Network Error] {symbol} Daily 網路連線失敗: {e}")
        return None
    except Exception as e:
        print(f"!!! [Internal Error] {symbol} Daily 處理時出錯: {e}")
        return None

def fetch_minute_bars(symbol, start_utc_str, end_utc_str=None):
    """抓取 1 分鐘 K 棒"""
    url = f"https://api.tradestation.com/v3/marketdata/barcharts/{symbol}"
    params = {
        'unit': 'Minute',
        'firstdate': start_utc_str
    }
    
    if end_utc_str:
        params['lastdate'] = end_utc_str

    try:
        response = requests.get(url, headers=TRADESTATION_HEADERS, params=params, timeout=10)

        if not response.ok:
            print(f"!!! [API Error] {symbol} Hourly 失敗 ({response.status_code}): {response.text}")
            return None
            
        return response.json().get('Bars', [])
        
    except requests.exceptions.RequestException as e:
        print(f"!!! [Network Error] {symbol} Hourly 網路連線失敗: {e}")
        return None
    except Exception as e:
        print(f"!!! [Internal Error] {symbol} Hourly 處理時出錯: {e}")
        return None
    
def fetch_live_quotes(symbols_list):
    """
    (*** 新函式 ***)
    抓取多個 symbol 的即時報價 (用於輪詢)。
    """
    # 1. API 需要一個逗號分隔的字串
    symbols_str = ",".join(symbols_list)
    
    url = f"https://api.tradestation.com/v3/marketdata/quotes/{symbols_str}"
    
    try:
        response = requests.get(url, headers=TRADESTATION_HEADERS, timeout=5) # 5 秒 timeout
        
        if not response.ok:
            print(f"!!! [API Error] Live Quotes 失敗 ({response.status_code}): {response.text}")
            return [] # 回傳空列表
            
        # 根據您的範例，資料在 'Quotes' 鍵中
        return response.json().get('Quotes', [])

    except requests.exceptions.RequestException as e:
        print(f"!!! [Network Error] Live Quotes 網路連線失敗: {e}")
        return []
    except Exception as e:
        print(f"!!! [Internal Error] Live Quotes 處理時出錯: {e}")
        return []