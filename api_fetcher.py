# api_fetcher.py

import requests
import sys
import os
import json
import threading
from datetime import datetime, time
import config 
import pytz
from storage_manager import load_json, save_json
# --- 1. Token 管理邏輯 ---

TOKEN_FILE = os.path.join('userdata', 'token.json')

def load_saved_token():
    """嘗試從 userdata/token.json 讀取 Token"""
    data = load_json(TOKEN_FILE)
    saved_token = data.get('access_token')
    
    if saved_token:
        print("日誌：已載入儲存的 Token。")
        return f"Bearer {saved_token}"
    
    return config.TRADESTATION_TOKEN

def save_tokens(token_data):
    """
    將 API 回傳的完整 JSON (含 access & refresh token) 存檔
    """
    global TRADESTATION_HEADERS
    
    # 讀取舊資料，為了保留舊的 refresh_token (如果 API 沒回傳新的)
    old_data = load_json(TOKEN_FILE)
    
    # 確保 refresh_token 不會遺失
    if 'refresh_token' not in token_data and 'refresh_token' in old_data:
        token_data['refresh_token'] = old_data['refresh_token']
    
    save_json(TOKEN_FILE, token_data)

    # 立即更新記憶體中的 Header
    TRADESTATION_HEADERS['Authorization'] = f"Bearer {token_data['access_token']}"
    print(f"日誌：Token 已更新 (時間: {datetime.now().strftime('%H:%M:%S')})。")

def exchange_code_for_token(auth_code):
    """用 Authorization Code 交換 Access/Refresh Token (只需執行一次)"""
    url = config.TS_SIGNIN_URL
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
            save_tokens(data) 
            
            # (*** 交換成功後，立即啟動自動刷新排程 ***)
            start_token_scheduler()
            
            return True, "交換成功！Token 已儲存並啟動自動刷新。"
        else:
            error_msg = f"交換失敗 ({response.status_code}): {response.text}"
            print(f"!!! {error_msg}")
            return False, error_msg
    except Exception as e:
        return False, str(e)

def refresh_access_token():
    """
    使用 Refresh Token 換取新的 Access Token
    """
    if not os.path.exists(TOKEN_FILE):
        print("錯誤：找不到 Token 檔案，無法刷新。請先重新登入。")
        return False

    try:
        saved_data = load_json(TOKEN_FILE)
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

        # print("日誌：執行背景自動刷新 Token...") 
        response = requests.post(url, data=payload, headers=headers)
        
        if response.ok:
            new_data = response.json()
            save_tokens(new_data)
            return True
        else:
            print(f"錯誤：刷新 Token 失敗 ({response.status_code}): {response.text}")
            return False

    except Exception as e:
        print(f"錯誤：刷新過程發生例外: {e}")
        return False

# ----------------------------------------------------------------
# (*** 新增 ***) 背景排程器邏輯
# ----------------------------------------------------------------
_scheduler_started = False

def _auto_refresh_loop():
    """背景迴圈：每隔固定時間刷新一次 Token"""
    while True:
        # TradeStation Token 20分鐘過期，我們設定 18 分鐘 (1080秒) 刷新一次比較保險
        # 如果您堅持半小時，這裡請改為 1800，但極有可能會遇到過期錯誤
        INTERVAL_SECONDS = 18 * 60 
        
        time.sleep(INTERVAL_SECONDS)
        
        print("排程器：準備刷新 Token...")
        success = refresh_access_token()
        if not success:
            print("排程器警報：刷新失敗，將在 1 分鐘後重試...")
            time.sleep(60) # 失敗的話短時間重試

def start_token_scheduler():
    """啟動背景執行緒"""
    global _scheduler_started
    if _scheduler_started:
        return # 避免重複啟動

    # 只有在有 refresh_token 的情況下才啟動
    saved_data = load_json(TOKEN_FILE)
    if not saved_data.get('refresh_token'):
        print("日誌：尚未登入 (無 Refresh Token)，暫不啟動自動刷新。")
        return

    thread = threading.Thread(target=_auto_refresh_loop, daemon=True)
    thread.start()
    _scheduler_started = True
    print("日誌：已啟動 Token 自動刷新排程 (每 18 分鐘)。")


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
    params = {'unit': 'Daily', 'barsback': '50'}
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