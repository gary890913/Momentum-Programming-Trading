import time
import random
from flask import Flask, render_template, request, jsonify

# --- 初始化 Flask 應用 ---
app = Flask(__name__)

# --- 模擬的股票資料庫 ---
# 我們建立一個基礎資料庫，後端會從這裡"生成"資料
MOCK_DB = [
    {'symbol': 'AAPL', 'base_price': 180.00, 'base_volume': 25000000, 'exchange': 'NASDAQ'},
    {'symbol': 'MSFT', 'base_price': 310.50, 'base_volume': 18000000, 'exchange': 'NASDAQ'},
    {'symbol': 'NVDA', 'base_price': 850.75, 'base_volume': 45000000, 'exchange': 'NASDAQ'},
    {'symbol': 'GOOGL', 'base_price': 140.20, 'base_volume': 22000000, 'exchange': 'NASDAQ'},
    {'symbol': 'TSLA', 'base_price': 175.00, 'base_volume': 35000000, 'exchange': 'NASDAQ'},
    {'symbol': 'AMD', 'base_price': 160.80, 'base_volume': 31000000, 'exchange': 'NASDAQ'},
    {'symbol': 'AMZN', 'base_price': 185.00, 'base_volume': 28000000, 'exchange': 'NASDAQ'},
    {'symbol': 'JPM', 'base_price': 200.00, 'base_volume': 15000000, 'exchange': 'NYSE'},
    {'symbol': 'V', 'base_price': 275.00, 'base_volume': 9000000, 'exchange': 'NYSE'},
    {'symbol': 'ELI', 'base_price': 15.50, 'base_volume': 800000, 'exchange': 'NASDAQ'}, # 模擬一支價格較低的股票
]

# 用來儲存"即時"價格，模擬價格跳動
CURRENT_PRICES = {}

# --- 1. 服務前端頁面 ---
@app.route('/')
def index():
    """
    提供主頁面 (index.html)。
    Flask 會自動在 "templates" 資料夾中尋找它。
    """
    return render_template('index.html')

# --- 2. 處理篩選請求 (script.js 中的 /api/screen) ---
@app.route('/api/screen', methods=['POST'])
def api_screen():
    """
    模擬篩選過程。
    """
    filters = request.json
    print(f"收到篩選條件: {filters}")

    results = []
    
    # 模擬篩選邏輯
    for stock in MOCK_DB:
        # 模擬價格和成交量
        price = stock['base_price'] * random.uniform(0.98, 1.05)
        volume = stock['base_volume'] * random.uniform(0.8, 1.2)
        change_pct = (price - stock['base_price']) / stock['base_price'] * 100
        
        # (簡易模擬) 檢查篩選條件
        passes = True
        if filters.get('volume') and volume < int(filters.get('volume', 0)):
            passes = False
        if filters.get('price') and price < int(filters.get('price', 0)):
            passes = False
        
        # ... 這裡可以加入更多對 'cap', 'momentum' 等的模擬檢查 ...

        if passes:
            # 儲存目前價格，供 /api/get_quotes 使用
            CURRENT_PRICES[stock['symbol']] = price
            
            results.append({
                "symbol": stock['symbol'],
                "price": f"{price:.2f}", # 格式化為字串
                "change": f"{change_pct:.2f}%", # 格式化為字串
                "volume": f"{int(volume):,}", # 格式化為字串 (e.g., 1,234,567)
                "exchange": stock['exchange'] # (***) 為了讓 TradingView 更準確
            })

    # 模擬排序
    sort_by = filters.get('sort_by', 'momentum_desc')
    if sort_by == 'momentum_desc':
        results.sort(key=lambda x: float(x['change'].replace('%', '')), reverse=True)
    elif sort_by == 'volume_desc':
        results.sort(key=lambda x: int(x['volume'].replace(',', '')), reverse=True)

    # 模擬 API 延遲
    time.sleep(0.5) 

    return jsonify(results)


# --- 3. 處理即時報價 (script.js 中的 /api/get_quotes) ---
@app.route('/api/get_quotes', methods=['POST'])
def api_get_quotes():
    """
    模擬即時報價輪詢。
    """
    data = request.json
    symbols = data.get('symbols', [])
    
    quotes = []
    for symbol in symbols:
        old_price = CURRENT_PRICES.get(symbol, random.uniform(100, 900))
        tick = old_price * random.uniform(-0.0005, 0.0005) 
        new_price = old_price + tick
        CURRENT_PRICES[symbol] = new_price
        
        mock_change_pct = random.uniform(-0.03, 0.03) 
        
        quotes.append({
            "Symbol": symbol,
            "Last": f"{new_price:.2f}", 
            "NetChangePct": f"{mock_change_pct:.4f}" 
        })

    return jsonify(quotes)

# --- 4. (*** 新增 ***) 處理下單請求 (script.js 中的 /api/place_order) ---
@app.route('/api/place_order', methods=['POST'])
def api_place_order():
    """
    模擬下單。
    """
    order_data = request.json
    print(f"收到下單請求: {order_data}")

    try:
        symbol = order_data.get('symbol')
        quantity = int(order_data.get('quantity'))
        order_type = order_data.get('type') # "Buy" or "Sell"
        price = float(order_data.get('price'))

        # 模擬驗證
        if not symbol:
            return jsonify({"status": "error", "message": "未提供股票代號"}), 400
        if quantity <= 0:
            return jsonify({"status": "error", "message": "數量必須大於 0"}), 400
        if price <= 0:
            return jsonify({"status": "error", "message": "價格必須大於 0"}), 400

        # 模擬下單延遲
        time.sleep(1) # 延遲 1 秒

        # 模擬成功
        action = "買入" if order_type == "Buy" else "賣出"
        message = f"訂單成功：{action} {quantity} 股 {symbol} @ ${price:.2f}"
        return jsonify({"status": "success", "message": message})

    except Exception as e:
        print(f"下單處理錯誤: {e}")
        return jsonify({"status": "error", "message": "伺服器內部錯誤"}), 500


# --- 執行 App ---
if __name__ == '__main__':
    app.run(debug=True, port=8080)