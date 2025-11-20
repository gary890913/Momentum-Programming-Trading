import time
import random
import os
import json
import webbrowser
from flask import Flask, render_template, request, jsonify
from datetime import datetime

# --- 初始化 Flask 應用 ---
app = Flask(__name__)

# ==============================================================================
# 1. 模擬資料庫 (MOCK_DB) - 精心設計的測試情境
# ==============================================================================
MOCK_DB = [
    # -------------------------------------------------------
    # [情境 A] 完美突破 (Bullish Breakout)
    # 條件：量大、價格 > $10、動能強、昨收 < 中軌、現價 > 中軌
    # -------------------------------------------------------
    {
        'symbol': 'BREAKOUT_KING', 
        'market_cap': 2000000000000,
        'base_volume': 50000000,     # > 200k
        'prev_close': 100.00,        # < 中軌 (105)
        'prev_close_2d': 98.00,      # 兩日前更低
        'mid_band_sma20': 105.00,
        'atr_10': 5.00,             
        'base_price': 108.00,        # > 中軌 (突破!)
        'exchange': 'NASDAQ'
    },
    # -------------------------------------------------------
    # [情境 B] 接近中軌 (Near Mid - Setup)
    # 條件：昨收 < 中軌、現價 < 中軌、但現價 > (中軌 - 0.5*ATR)
    # 假設：中軌 100, ATR 4. 下限 = 100 - 2 = 98. 現價 99 (在區間內)
    # -------------------------------------------------------
    {
        'symbol': 'NEAR_MID_OK', 
        'market_cap': 50000000000, 
        'base_volume': 15000000, 
        'prev_close': 95.00,
        'prev_close_2d': 94.00,
        'mid_band_sma20': 100.00, 
        'atr_10': 4.00,
        'base_price': 99.00,         # 通過 "接近中軌" 篩選
        'exchange': 'NASDAQ'
    },
    # -------------------------------------------------------
    # [情境 C] 接近中軌失敗 (Too Low)
    # 條件：雖然在中軌下，但跌太深，低於 (中軌 - 0.5*ATR)
    # 假設：中軌 100, ATR 4. 下限 98. 現價 97 (太低)
    # -------------------------------------------------------
    {
        'symbol': 'NEAR_MID_FAIL', 
        'market_cap': 50000000000, 
        'base_volume': 15000000, 
        'prev_close': 95.00, 
        'prev_close_2d': 94.00,
        'mid_band_sma20': 100.00, 
        'atr_10': 4.00,
        'base_price': 97.00,         # 失敗
        'exchange': 'NASDAQ'
    },
    # -------------------------------------------------------
    # [情境 D] 成交量不足 (Low Volume)
    # -------------------------------------------------------
    {
        'symbol': 'FAIL_VOL', 
        'market_cap': 600000000000, 
        'base_volume': 50000,        # < 100k
        'prev_close': 100.00, 
        'prev_close_2d': 98.00,
        'mid_band_sma20': 105.00, 
        'atr_10': 2.00,
        'base_price': 108.00, 
        'exchange': 'NYSE'
    },
    # -------------------------------------------------------
    # [情境 E] 動能不足 (Low Momentum)
    # 漲幅 0.5%。若門檻設 1% 應消失，設 0.1% 應出現
    # -------------------------------------------------------
    {
        'symbol': 'LOW_MOMENTUM', 
        'market_cap': 600000000000, 
        'base_volume': 50000000, 
        'prev_close': 100.00,        
        'prev_close_2d': 100.00,
        'mid_band_sma20': 105.00, 
        'atr_10': 3.00,
        'base_price': 100.50,        # +0.5%
        'exchange': 'NASDAQ'
    },
    # -------------------------------------------------------
    # [情境 F] 趨勢反轉失敗 (Fail GT 2D)
    # 現價雖然漲，但仍低於兩天前的收盤價 (死貓反彈)
    # -------------------------------------------------------
    {
        'symbol': 'FAIL_GT_2D', 
        'market_cap': 600000000000, 
        'base_volume': 50000000, 
        'prev_close': 90.00,        
        'prev_close_2d': 98.00,      # 兩日前價格較高
        'mid_band_sma20': 100.00, 
        'atr_10': 2.00,
        'base_price': 95.00,         # < 98
        'exchange': 'NASDAQ'
    },
    # -------------------------------------------------------
    # [情境 G] 已經是強勢股 (Prev High)
    # 昨收已經在中軌之上 (不符合 "底部起漲" 條件)
    # -------------------------------------------------------
    {
        'symbol': 'ALREADY_HIGH', 
        'market_cap': 600000000000, 
        'base_volume': 50000000, 
        'prev_close': 110.00,        # > 中軌 105
        'prev_close_2d': 108.00,
        'mid_band_sma20': 105.00, 
        'atr_10': 3.00,
        'base_price': 115.00, 
        'exchange': 'NASDAQ'
    },
    # -------------------------------------------------------
    # [持倉測試] 大型股 (用於 positions 頁面)
    # -------------------------------------------------------
    {
        'symbol': 'AAPL', 
        'market_cap': 3000000000000, 
        'base_volume': 60000000, 
        'prev_close': 170.00,        
        'prev_close_2d': 168.00,
        'mid_band_sma20': 175.00,
        'atr_10': 3.50,
        'base_price': 172.00,
        'exchange': 'NASDAQ'
    },
]

# 初始化全域即時價格字典 (Symbol -> Price)
CURRENT_PRICES = {}
for s in MOCK_DB:
    CURRENT_PRICES[s['symbol']] = s['base_price']

# ==============================================================================
# 2. 模擬帳戶持倉 (MOCK_POSITIONS)
# ==============================================================================
MOCK_POSITIONS = [
    {
        "Symbol": "BREAKOUT_KING",
        "LongShort": "Long",
        "Quantity": 10,
        "AveragePrice": 100.00  # 成本 100 (現價 108, 賺錢)
    },
    {
        "Symbol": "NEAR_MID_OK",
        "LongShort": "Long",
        "Quantity": 200,
        "AveragePrice": 102.50  # 成本 102.5 (現價 99, 賠錢)
    },
    {
        "Symbol": "AAPL",     
        "LongShort": "Short",   # 空單
        "Quantity": 50,
        "AveragePrice": 180.00  # 空在 180 (現價 172, 賺錢)
    }
]

# 簡單的記憶體內 Watchlist (重啟後會重置)
MOCK_WATCHLIST = {} 

# ==============================================================================
# 3. Flask 路由
# ==============================================================================

@app.route('/')
def index():
    """主頁面"""
    return render_template('index.html')

@app.route('/positions')
def positions_page():
    """(相容性) 持倉頁面"""
    return render_template('positions.html') # 雖然 index.html 已經整合，保留此路由以防萬一

# ------------------------------------------------------------------------------
# API: 篩選器 (Screener Logic Simulation)
# ------------------------------------------------------------------------------
@app.route('/api/screen', methods=['POST'])
def api_screen():
    filters = request.json
    print(f"MOCK LOG: 收到篩選條件 -> {filters}")

    results = []
    time.sleep(0.3) # 模擬運算延遲

    for stock_data in MOCK_DB:
        # 1. 模擬價格與成交量的微幅波動 (讓每次篩選看起來是活的)
        current_price = stock_data['base_price'] * random.uniform(0.998, 1.002)
        current_volume = stock_data['base_volume'] * random.uniform(0.9, 1.1)
        
        # 更新全域價格 (供其他 API 使用)
        CURRENT_PRICES[stock_data['symbol']] = current_price

        # 計算即時數據
        prev_close = stock_data['prev_close']
        mid_band = stock_data['mid_band_sma20']
        prev_close_2d = stock_data['prev_close_2d']
        atr = stock_data['atr_10']
        
        change_pct = ((current_price - prev_close) / prev_close) * 100 if prev_close != 0 else 0

        # -------------------------------------------------------
        # [邏輯層] 開始過濾
        # -------------------------------------------------------
        
        # A. 基礎過濾
        if filters.get('volume') and current_volume < float(filters['volume']): 
            continue
        if filters.get('cap') and stock_data['market_cap'] < float(filters['cap']): 
            continue
        if filters.get('price') and current_price < float(filters['price']): 
            continue
        
        # B. 動能過濾 (支援自定義閾值)
        if filters.get('momentum'):
            threshold = float(filters.get('momentum_threshold', 1.0))
            if change_pct < threshold: 
                continue
            
        # C. 第二階段：昨收 < 中軌 (確認趨勢尚未完全噴出)
        if filters.get('stage2_prev_close') and not (prev_close < mid_band): 
            continue
        
        # D. 第二階段：現價 > 兩日前收盤 (確認不是死貓反彈)
        if filters.get('stage2_gt_2d') and not (current_price > prev_close_2d): 
            continue

        # E. 第二階段：接近中軌 (Near Mid)
        #    邏輯：還沒突破 ( < Mid ) 但已經在射程範圍內 ( > Mid - N*ATR )
        if filters.get('stage2_near_mid'):
            multiplier = float(filters.get('atr_multiplier', 0.5))
            lower_limit = mid_band - (multiplier * atr)
            if not (current_price < mid_band and current_price > lower_limit): 
                continue

        # F. 第二階段：突破中軌 (Breakout)
        #    邏輯：價格正式站上中軌
        if filters.get('stage2_breakout') and not (current_price > mid_band): 
            continue
        
        # --- 通過所有篩選，加入結果 ---
        results.append({
            "symbol": stock_data['symbol'],
            "price": f"{current_price:.2f}",
            "change": f"{change_pct:.2f}%",
            "volume": f"{int(current_volume // 1000)}k",
            "mid_band": f"{mid_band:.2f}"
        })

    # --- 排序 (Client-side logic simulation) ---
    sort_by = filters.get('sort_by', 'momentum_desc')
    if sort_by == 'momentum_desc':
        results.sort(key=lambda x: float(x['change'].replace('%', '')), reverse=True)
    elif sort_by == 'volume_desc':
        results.sort(key=lambda x: int(x['volume'].replace('k', '')), reverse=True)

    return jsonify(results)

# ------------------------------------------------------------------------------
# API: 即時報價輪詢 (Polling)
# ------------------------------------------------------------------------------
@app.route('/api/get_quotes', methods=['POST'])
def api_get_quotes():
    data = request.json
    symbols = data.get('symbols', [])
    quotes = []
    
    for symbol in symbols:
        # 找 Mock 資料
        stock_record = next((item for item in MOCK_DB if item["symbol"] == symbol), None)
        prev_close = stock_record['prev_close'] if stock_record else 100.0
        
        # 取得當前價格並隨機跳動 (模擬 Tick)
        old_price = CURRENT_PRICES.get(symbol, 100.0)
        tick = old_price * random.uniform(-0.0015, 0.0015) # +/- 0.15% 波動
        new_price = old_price + tick
        CURRENT_PRICES[symbol] = new_price # 更新全域
        
        change_pct = ((new_price - prev_close) / prev_close) * 100
        
        quotes.append({
            "Symbol": symbol,
            "Last": f"{new_price:.2f}", 
            "NetChangePct": f"{change_pct:.2f}",
            "Volume": str(int(stock_record['base_volume'])) if stock_record else "0"
        })
    return jsonify(quotes)

# ------------------------------------------------------------------------------
# API: 帳戶持倉 (Positions)
# ------------------------------------------------------------------------------
@app.route('/api/positions', methods=['GET'])
def api_positions():
    time.sleep(0.2)
    response_data = []
    
    for pos in MOCK_POSITIONS:
        symbol = pos['Symbol']
        qty = pos['Quantity']
        avg_price = pos['AveragePrice']
        side = pos['LongShort'] 
        
        # 1. 取得即時價格
        current_price = CURRENT_PRICES.get(symbol, avg_price)
            
        # 2. 查找技術指標 (從 MOCK_DB)
        stock_info = next((s for s in MOCK_DB if s['symbol'] == symbol), None)
        
        mid_band = None
        diff_from_mid_pct = None
        prev_close = None
        
        if stock_info:
            mid_band = stock_info['mid_band_sma20']
            prev_close = stock_info['prev_close']
            # 計算距離中軌百分比
            if mid_band:
                diff_from_mid_pct = ((current_price - mid_band) / mid_band) * 100

        # 3. 計算損益 (P&L)
        market_value = current_price * qty
        if side == "Long":
            pnl = (current_price - avg_price) * qty
        else: # Short
            pnl = (avg_price - current_price) * qty
            
        total_cost = avg_price * qty
        pnl_percent = (pnl / total_cost) * 100 if total_cost != 0 else 0

        # 4. 組合回傳資料
        response_data.append({
            "Symbol": symbol,
            "LongShort": side,
            "Quantity": qty,
            "AveragePrice": avg_price,
            "Last": current_price,
            "MarketValue": market_value,
            "UnrealizedProfitLoss": pnl,
            "UnrealizedProfitLossPercent": pnl_percent,
            "MidBand": mid_band,             
            "DiffFromMidPct": diff_from_mid_pct,
            "PrevClose": prev_close
        })

    return jsonify(response_data)

# ------------------------------------------------------------------------------
# API: 觀察清單 (Watchlist)
# ------------------------------------------------------------------------------
@app.route('/api/add_watchlist', methods=['POST'])
def api_add_watchlist():
    data = request.json
    symbol = data.get('symbol')
    if not symbol: return jsonify({"status": "error", "message": "無效代號"}), 400
    
    # 儲存到記憶體 Mock DB
    MOCK_WATCHLIST[symbol] = {
        "symbol": symbol,
        "price": data.get('price'),
        "change": data.get('change'),
        "mid_band": data.get('mid_band'), # 這是加入當時的中軌
        "timestamp": datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    }
    print(f"MOCK LOG: {symbol} 加入觀察清單")
    return jsonify({"status": "success", "message": f"{symbol} 已加入模擬觀察清單"})

@app.route('/api/get_watchlist', methods=['GET'])
def api_get_watchlist():
    results = []
    for symbol, info in MOCK_WATCHLIST.items():
        item = info.copy()
        # 取得最新技術指標
        stock_info = next((s for s in MOCK_DB if s['symbol'] == symbol), None)
        if stock_info:
            item['latest_mid_band'] = stock_info['mid_band_sma20']
        else:
            item['latest_mid_band'] = 0
        results.append(item)
    return jsonify(results)

# ------------------------------------------------------------------------------
# API: 下單 (Place Order)
# ------------------------------------------------------------------------------
@app.route('/api/place_order', methods=['POST'])
def api_place_order():
    order = request.json
    symbol = order.get('symbol')
    qty = order.get('quantity')
    price = order.get('price')
    type_ = order.get('type')
    
    if not symbol: return jsonify({"status": "error", "message": "缺代號"}), 400
    
    time.sleep(0.5) # 模擬延遲
    msg = f"模擬委託成功：{type_} {qty} 股 {symbol} @ ${price}"
    print(f"MOCK LOG: {msg}")
    
    return jsonify({"status": "success", "message": msg})

# ------------------------------------------------------------------------------
# 啟動
# ------------------------------------------------------------------------------
if __name__ == '__main__':
    print("----------------------------------------------------------------")
    print("  Mock Server 已啟動 (模擬模式)")
    print("  請開啟瀏覽器: http://127.0.0.1:5000")
    print("  提示：所有數據皆為模擬生成，用於測試前端與篩選邏輯。")
    print("----------------------------------------------------------------")
    
    # 自動開啟瀏覽器
    webbrowser.open("http://127.0.0.1:5000")
    
    app.run(debug=True, port=5000)