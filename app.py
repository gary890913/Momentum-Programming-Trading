# app.py
# (*** 已升級 "輪詢" 路由 ***)

import sys
import os
import webbrowser
from flask import Flask, jsonify, request, render_template
from datetime import datetime, time
import pytz
# ----------------------------------------------------------------
# 1. 載入 "業務邏輯層" 和 "資料存取層"
# ----------------------------------------------------------------
try:
    from screener_logic import run_screener
except ImportError:
    print("錯誤：找不到 screener_logic.py 檔案。")
    sys.exit(1)

try:
    from api_fetcher import (
        fetch_capital_data,
        fetch_daily_data,
        fetch_minute_bars,
        fetch_live_quotes,  # <--- (*** 1. 匯入新函式 ***)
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


# ----------------------------------------------------------------
# 4. 啟動應用程式
# ----------------------------------------------------------------

if __name__ == '__main__':
    print("正在啟動 Flask 伺服器...")
    print("您的股票篩選器將在 http://127.0.0.1:5000 上開啟")
    
    webbrowser.open_new("http://127.0.0.1:5000")
    
    app.run(debug=False, port=5000, use_reloader=False)