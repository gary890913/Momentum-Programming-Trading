# api_fetcher.py

import requests
import sys
import os
import json
from datetime import datetime, time
import config 
import pytz

# --- 1. Token 管理邏輯 (*** 大幅升級 ***) ---

TOKEN_FILE = os.path.join('userdata', 'token.json')

def load_saved_token():
    """讀取 Access Token"""
    if os.path.exists(TOKEN_FILE):
        try:
            with open(TOKEN_FILE, 'r', encoding='utf-8') as f:
                data = json.load(f)
                return f"Bearer {data.get('access_token')}"
        except Exception:
            pass
    return config.TRADESTATION_TOKEN

def save_tokens(token_data):
    """
    (*** 新增 ***) 將 API 回傳的完整 JSON (含 access & refresh token) 存檔
    """
    global TRADESTATION_HEADERS
    
    os.makedirs('userdata', exist_ok=True)
    
    # 存檔
    with open(TOKEN_FILE, 'w', encoding='utf-8') as f:
        json.dump(token_data, f, indent=4)
    
    # 立即更新記憶體中的 Header
    TRADESTATION_HEADERS['Authorization'] = f"Bearer {token_data['access_token']}"
    print("日誌：Token (Access & Refresh) 已更新並儲存。")

def exchange_code_for_token(auth_code):
    """
    (*** 核心功能 ***) 用 Authorization Code 交換 Access/Refresh Token
    """
    url = config.TS_SIGNIN_URL # "https://signin.tradestation.com/oauth/token"
    
    # 這是標準的 OAuth 交換參數
    payload = {
        'grant_type': 'authorization_code',
        'client_id': config.TS_CLIENT_ID,
        'client_secret': config.TS_CLIENT_SECRET,
        'code': auth_code,
        'redirect_uri': config.TS_REDIRECT_URI 
    }
    headers = {'content-type': 'application/x-www-form-urlencoded'}
    
    try:
        print(f"日誌：正在使用 Code 交換 Token...")
        response = requests.post(url, data=payload, headers=headers)
        
        if response.ok:
            data = response.json()
            # 呼叫存檔函式 (這會更新記憶體 Headers 並寫入 token.json)
            save_tokens(data) 
            return True, "交換成功！Token 已儲存。"
        else:
            error_msg = f"交換失敗 ({response.status_code}): {response.text}"
            print(f"!!! {error_msg}")
            return False, error_msg
    except Exception as e:
        return False, str(e)

def refresh_access_token():
    """
    (*** 新增 ***) 使用 Refresh Token 換取新的 Access Token
    """
    if not os.path.exists(TOKEN_FILE):
        print("錯誤：找不到 Token 檔案，無法刷新。請先重新登入。")
        return False

    try:
        with open(TOKEN_FILE, 'r') as f:
            saved_data = json.load(f)
        
        refresh_token = saved_data.get('refresh_token')
        if not refresh_token:
            print("錯誤：檔案中沒有 refresh_token。")
            return False

        url = config.TS_SIGNIN_URL
        payload = {
            'grant_type': 'refresh_token',
            'client_id': config.TS_CLIENT_ID,
            'client_secret': config.TS_CLIENT_SECRET,
            'refresh_token': refresh_token
        }
        headers = {'content-type': 'application/x-www-form-urlencoded'}

        print("日誌：嘗試自動刷新 Token...")
        response = requests.post(url, data=payload, headers=headers)
        
        if response.ok:
            new_data = response.json()
            # API 有時只回傳新的 access_token，不一定回傳新的 refresh_token
            # 如果沒有新的 refresh_token，我們保留舊的
            if 'refresh_token' not in new_data:
                new_data['refresh_token'] = refresh_token
                
            save_tokens(new_data)
            return True
        else:
            print(f"錯誤：刷新 Token 失敗 ({response.status_code}): {response.text}")
            return False

    except Exception as e:
        print(f"錯誤：刷新過程發生例外: {e}")
        return False

# --- 全域變數 ---
TRADESTATION_HEADERS = {
    'Authorization': load_saved_token()
}

# --- 時間處理 ---
TZ_ET = pytz.timezone('America/New_York')
TZ_UTC = pytz.timezone('UTC')
MARKET_OPEN_TIME_ET = time(9, 30, 0)
FILTER_LOCK_TIME_ET = time(10, 30, 0)


# ----------------------------------------------------------------
# 2. 資料抓取函式 (*** 加入自動重試邏輯 ***)
# ----------------------------------------------------------------

# 我們建立一個 helper 來處理 "401 -> Refresh -> Retry" 的邏輯
def make_api_request(method, url, **kwargs):
    """
    發送請求，如果遇到 401 (Token 過期)，自動刷新並重試一次。
    """
    # 第一次嘗試
    try:
        # 確保使用最新的 Headers
        kwargs['headers'] = TRADESTATION_HEADERS
        response = requests.request(method, url, **kwargs)
        
        if response.status_code == 401:
            print("警告：Token 過期 (401)，嘗試自動刷新...")
            if refresh_access_token():
                # 刷新成功，更新 Headers 並重試
                kwargs['headers'] = TRADESTATION_HEADERS
                print("日誌：刷新成功，重試請求...")
                response = requests.request(method, url, **kwargs)
            else:
                print("錯誤：自動刷新失敗，請手動重新登入。")
        
        return response
    except Exception as e:
        raise e

# --- 以下函式修改為使用 make_api_request ---

def fetch_capital_data(symbol):
    # Capital API 用的是 Massive，通常 Key 不會過期，維持原樣
    url = f"https://api.massive.com/v3/reference/tickers/{symbol}"
    params = {'apiKey': config.MASSIVE_API_KEY}
    try:
        response = requests.get(url, params=params, timeout=10)
        if not response.ok: return None
        return response.json().get('results', {})
    except: return None

def fetch_daily_data(symbol):
    url = f"https://api.tradestation.com/v3/marketdata/barcharts/{symbol}"
    params = {'unit': 'Daily', 'barsback': '20'}
    try:
        # (*** 改用 make_api_request ***)
        response = make_api_request('GET', url, params=params, timeout=10)
        if not response.ok: return None
        return response.json().get('Bars', [])
    except Exception: return None

def fetch_minute_bars(symbol, start_utc_str, end_utc_str=None):
    url = f"https://api.tradestation.com/v3/marketdata/barcharts/{symbol}"
    params = {'unit': 'Minute', 'firstdate': start_utc_str}
    if end_utc_str: params['lastdate'] = end_utc_str
    try:
        # (*** 改用 make_api_request ***)
        response = make_api_request('GET', url, params=params, timeout=10)
        if not response.ok: return None
        return response.json().get('Bars', [])
    except Exception: return None

def fetch_live_quotes(symbols_list):
    symbols_str = ",".join(symbols_list)
    url = f"https://api.tradestation.com/v3/marketdata/quotes/{symbols_str}"
    try:
        # (*** 改用 make_api_request ***)
        response = make_api_request('GET', url, timeout=5)
        if not response.ok: return []
        return response.json().get('Quotes', [])
    except Exception: return []

def fetch_account_positions():
    account_id = getattr(config, 'TRADESTATION_ACCOUNT_ID', 'SIM_DEFAULT')
    url = f"https://sim-api.tradestation.com/v3/brokerage/accounts/{account_id}/positions"
    try:
        # (*** 改用 make_api_request ***)
        response = make_api_request('GET', url, timeout=10)
        if not response.ok: return []
        return response.json().get('Positions', [])
    except Exception: return []

# 4. 下單執行函式 (*** 新增 ***)
# ----------------------------------------------------------------
def execute_tradestation_order(account_id, symbol, quantity, trade_action, order_type, price=None):
    """
    發送真實訂單到 TradeStation (模擬環境)
    - order_type: 'market' 或 'limit'
    - trade_action: 'BUY' 或 'SELL'
    """
    # 模擬環境下單 URL
    url = "https://sim-api.tradestation.com/v3/orderexecution/orders"
    
    # 1. 建構基礎 Payload
    payload = {
        "AccountID": account_id,
        "Symbol": symbol,
        "Quantity": str(quantity),
        "TradeAction": trade_action.upper(), # 轉大寫 (BUY/SELL)
        "Route": "Intelligent"
    }

    # 2. 根據市價/限價調整 Payload
    if order_type == "market":
        payload["OrderType"] = "Market"
        payload["TimeInForce"] = {"Duration": "DAY"} # 市價單通常是當日有效
    
    elif order_type == "limit":
        payload["OrderType"] = "Limit"
        payload["LimitPrice"] = str(price)
        payload["TimeInForce"] = {"Duration": "GTC"} # 限價單依您的範例設為 GTC (取消前有效)
    
    try:
        # 使用 make_api_request 自動處理 Token 刷新
        # 注意：這裡是 POST 請求，且需要 json=payload
        response = make_api_request('POST', url, json=payload, timeout=10)
        
        if response.ok:
            return True, response.json() # 回傳: (成功, API回應資料)
        else:
            return False, response.text  # 回傳: (失敗, 錯誤訊息)
            
    except Exception as e:
        return False, str(e)