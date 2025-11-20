# app.py
# (*** 已升級 "輪詢" 路由 ***)

import sys
import os
import webbrowser
from flask import Flask, jsonify, request, render_template
from datetime import datetime, time
import pytz
import json
import config
# ----------------------------------------------------------------
# 1. 載入 "業務邏輯層" 和 "資料存取層"
# ----------------------------------------------------------------
try:
    from screener_logic import run_screener,get_enriched_positions,get_static_cache
except ImportError:
    print("錯誤：找不到 screener_logic.py 檔案。")
    sys.exit(1)

try:
    from api_fetcher import (
        exchange_code_for_token,
        fetch_capital_data,
        fetch_daily_data,
        fetch_minute_bars,
        fetch_live_quotes,  # <--- (*** 1. 匯入新函式 ***)
        fetch_account_positions,
        TZ_ET,
        TZ_UTC,
        MARKET_OPEN_TIME_ET
    )
except ImportError:
    print("錯誤：找不到 api_fetcher.py 檔案。")
    sys.exit(1)


# ----------------------------------------------------------------
# 2. Flask 應用程式初始化
# ----------------------------------------------------------------

if getattr(sys, 'frozen', False):
    template_folder = os.path.join(sys._MEIPASS, 'templates')
    static_folder = os.path.join(sys._MEIPASS, 'static')
    app = Flask(__name__, template_folder=template_folder, static_folder=static_folder)
else:
    app = Flask(__name__, template_folder='templates', static_folder='static')


# ----------------------------------------------------------------
# 3. Flask 應用程式路由 (App Routes)
# ----------------------------------------------------------------

@app.route('/')
def home():
    """提供前端網頁 (index.html)"""
    return render_template('index.html')

# --- (*** 新增：Token 更新路由 ***) ---

# --- (*** 新增：手動輸入 Code 交換 Token 路由 ***) ---
@app.route('/api/manual_exchange', methods=['POST'])
def manual_exchange():
    """接收前端輸入的 Code，進行 Token 交換"""
    try:
        data = request.json
        code = data.get('code')
        
        if not code:
            return jsonify({"status": "error", "message": "Code 不能為空"}), 400
            
        # 呼叫 api_fetcher 進行交換
        success, msg = exchange_code_for_token(code)
        
        if success:
            return jsonify({"status": "success", "message": msg})
        else:
            return jsonify({"status": "error", "message": msg}), 500
            
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500
    
@app.route('/api/screen', methods=['POST'])
def screen_stocks():
    """(API 路由) 執行完整的篩選"""
    filters = request.json
    print(f"收到篩選請求，條件: {filters}")

    (success, data) = run_screener(filters)

    if not success:
        if data.get("error") == "找不到 stock_list.txt":
            return jsonify(data), 500
        else:
            return jsonify(data)
    
    return jsonify(data)


# --- (*** 2. 這是您的新 "輪詢" 路由 ***) ---
@app.route('/api/get_quotes', methods=['POST'])
def get_live_quotes():
    """
    (API 路由)
    專門用於前端 "輪詢" 即時價格。
    """
    # 從前端接收 {"symbols": ["AAPL", "NVDA"]}
    symbols_list = request.json.get('symbols', [])
    
    if not symbols_list:
        return jsonify([]) # 回傳空陣列

    # 呼叫 api_fetcher
    quotes_data = fetch_live_quotes(symbols_list)
    
    # 將 API 回應直接回傳給前端
    return jsonify(quotes_data)
    
# --- (*** 這就是您的新「下單」路由 ***) ---
@app.route('/api/place_order', methods=['POST'])
def place_order():
    """
    (API 路由)
    接收前端的模擬下單請求，並寫入 txt 檔案。
    """
    try:
        # 1. 從前端接收訂單 JSON
        order = request.json
        
        symbol = order.get('symbol')
        quantity = order.get('quantity')
        order_type = order.get('type')
        price = order.get('price') # 這是使用者輸入的價格

        if not all([symbol, quantity, order_type, price]):
            return jsonify({"status": "error", "message": "訂單資料不完整"}), 400

        # 2. 建立日誌條目
        # 取得目前時間 (台北時間)
        now_taipei = datetime.now(pytz.timezone('Asia/Taipei'))
        timestamp = now_taipei.strftime('%Y-%m-%d %H:%M:%S')
        
        # 確保 order_logs 資料夾存在
        os.makedirs('order_logs', exist_ok=True)
        log_file = os.path.join('order_logs', 'orders.txt')

        log_entry = f"{timestamp} | {order_type.upper()} | {symbol} | {quantity} @ {price}\n"

        # 3. 將訂單附加 (append) 到日誌檔案
        with open(log_file, 'a', encoding='utf-8') as f:
            f.write(log_entry)

        print(f"日誌：已記錄訂單 -> {log_entry.strip()}")

        # 4. 回傳成功訊息
        return jsonify({"status": "success", "message": f"委託送出：{order_type} {symbol} {quantity} 股"})

    except Exception as e:
        print(f"!!! [Order Error] 記錄訂單時失敗: {e}")
        return jsonify({"status": "error", "message": "伺服器內部錯誤"}), 500

# --- (*** 新增：加入觀察清單路由 ***) ---
@app.route('/api/add_watchlist', methods=['POST'])
def add_watchlist():
    """
    接收前端請求，將股票加入 watchlist.json。
    若重複則覆蓋舊資料，並更新時間戳記。
    """
    try:
        data = request.json
        symbol = data.get('symbol')
        
        if not symbol:
            return jsonify({"status": "error", "message": "無效的股票代號"}), 400

        # 定義檔案路徑
        folder = 'userdata'
        os.makedirs(folder, exist_ok=True)
        file_path = os.path.join(folder, 'watchlist.json')

        # 1. 讀取現有清單
        watchlist = {}
        if os.path.exists(file_path):
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    watchlist = json.load(f)
            except json.JSONDecodeError:
                watchlist = {}

        # (*** 新增：取得目前時間 ***)
        # 這裡使用系統時間，您也可以指定時區例如 pytz.timezone('Asia/Taipei')
        now_str = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

        # 2. 更新或新增資料
        watchlist[symbol] = {
            "symbol": symbol,
            "price": data.get('price'),
            "change": data.get('change'),
            "mid_band": data.get('mid_band'),
            
            # (*** 這就是您要加入的欄位 ***)
            "timestamp": now_str 
        }

        # 3. 寫回檔案
        with open(file_path, 'w', encoding='utf-8') as f:
            json.dump(watchlist, f, indent=4, ensure_ascii=False)

        print(f"日誌：已加入觀察清單 -> {symbol} (時間: {now_str})")
        return jsonify({"status": "success", "message": f"{symbol} 已加入觀察清單"})

    except Exception as e:
        print(f"!!! [Watchlist Error] 加入失敗: {e}")
        return jsonify({"status": "error", "message": "伺服器內部錯誤"}), 500
    
@app.route('/api/test', methods=['GET'])
def test_api_endpoints():
    """(API 路由) 測試 3 個 API 服務是否正常運作"""
    print("日誌：收到 /api/test 請求...")
    results = {}
    TEST_SYMBOL = "AAPL" 

    # (此函式的其餘部分... 保持不變 ...)
    try:
        data = fetch_capital_data(TEST_SYMBOL)
        if data and data.get('market_cap'):
            results['Capital_API'] = "OK"
        else:
            results['Capital_API'] = "FAIL (API 回應，但資料為空或格式不符)"
    except Exception as e:
        results['Capital_API'] = f"FAIL (呼叫時發生例外): {str(e)}"
    try:
        data = fetch_daily_data(TEST_SYMBOL)
        if data is not None and len(data) > 0: 
            results['Daily_API'] = f"OK (收到 {len(data)} 根 K 棒)"
        else:
            results['Daily_API'] = "FAIL (API 呼叫失敗，請檢查 Terminal)"
    except Exception as e:
        results['Daily_API'] = f"FAIL (呼叫時發生例外): {str(e)}"
    try:
        now_et = datetime.now(TZ_ET)
        today_str = now_et.strftime('%Y-%m-%d')
        market_open_et = TZ_ET.localize(datetime.strptime(f"{today_str} {MARKET_OPEN_TIME_ET}", '%Y-%m-%d %H:%M:%S'))
        start_utc_str = market_open_et.astimezone(TZ_UTC).strftime('%Y-%m-%dT%H:%M:%SZ')
        data = fetch_minute_bars(TEST_SYMBOL, start_utc_str, None)
        if data is not None: 
            results['Hourly_API'] = f"OK (收到 {len(data)} 根 1 分鐘 K 棒)"
        else:
            results['Hourly_API'] = "FAIL (API 呼叫失敗，請檢查 Terminal)"
    except Exception as e:
        results['Hourly_API'] = f"FAIL (呼叫時發生例外): {str(e)}"

    print(f"日誌：API 測試結果: {results}")
    return jsonify(results)

# app.py (找到原本的 get_watchlist 路由並替換)

@app.route('/api/get_watchlist', methods=['GET'])
def get_watchlist():
    """
    讀取 watchlist.json，並結合 get_static_cache 取得 "今日最新" 的中軌數據。
    """
    try:
        file_path = os.path.join('userdata', 'watchlist.json')
        if not os.path.exists(file_path):
            return jsonify([])

        with open(file_path, 'r', encoding='utf-8') as f:
            watchlist_data = json.load(f)
        
        if not watchlist_data:
            return jsonify([])

        symbols = list(watchlist_data.keys())
        
        # 取得 "今日最新" 的技術指標
        now_et = datetime.now(pytz.timezone('America/New_York'))
        fresh_tech_data = get_static_cache(symbols, now_et, allow_stale_cache=False)

        results = []
        for symbol, saved_info in watchlist_data.items():
            item = saved_info.copy()
            
            # (*** 關鍵修改：不要覆蓋 item['mid_band']，那是記錄值 ***)
            # 我們將最新的中軌存入一個新欄位 'latest_mid_band'
            if symbol in fresh_tech_data:
                item['latest_mid_band'] = fresh_tech_data[symbol]['mid_band_sma20']
            else:
                item['latest_mid_band'] = 0 # 或 None

            results.append(item)
        
        return jsonify(results)

    except Exception as e:
        print(f"!!! [Watchlist Error] 讀取失敗: {e}")
        return jsonify([])

@app.route('/api/positions', methods=['GET'])
def get_positions():
    """(API) 獲取持倉資料 (含技術指標)"""
    # 取得目前時間 (用於快取判斷)
    now_et = datetime.now(pytz.timezone('America/New_York'))
    
    positions = get_enriched_positions(now_et)
    return jsonify(positions)



# ----------------------------------------------------------------
# 4. 啟動應用程式
# ----------------------------------------------------------------

if __name__ == '__main__':
    print("正在啟動 Flask 伺服器...")
    print("您的股票篩選器將在 http://127.0.0.1:8080 上開啟")
    
    webbrowser.open_new("http://127.0.0.1:8080")
    
    app.run(debug=False, port=8080, use_reloader=False)