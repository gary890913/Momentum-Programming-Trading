# screener_logic.py
# 這是您的「業務邏輯層」(*** 已升級 "盤前測試模式" ***)

import os
import json
import pytz
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, time

# ----------------------------------------------------------------
# 1. 載入 "資料層" 和時間常數
# ----------------------------------------------------------------

try:
    from api_fetcher import (
        fetch_capital_data,
        fetch_daily_data,
        fetch_minute_bars,
        fetch_account_positions,
        TZ_ET,
        TZ_UTC,
        MARKET_OPEN_TIME_ET,
        FILTER_LOCK_TIME_ET
    )
except ImportError:
    print("錯誤：找不到 api_fetcher.py。")
    import sys
    sys.exit(1)

# ----------------------------------------------------------------
# 2. 快取設定
# ----------------------------------------------------------------

CACHE_DIR = "cache"
STATIC_CACHE_FILE = os.path.join(CACHE_DIR, "daily_static_cache.json")
STAGE1_CACHE_FILE = os.path.join(CACHE_DIR, "stage1_locked_cache.json")

os.makedirs(CACHE_DIR, exist_ok=True)

# ----------------------------------------------------------------
# 3. 快取管理函式 (*** 已更新 ***)
# ----------------------------------------------------------------

def get_static_cache(stock_list, now_et, allow_stale_cache=False):
    """
    (快取 1)
    讀取或建立 "每日靜態快取" (市值, SMA, 前收)。
    - allow_stale_cache: (新) 允許在盤前載入舊資料
    """
    today_str = now_et.strftime('%Y-%m-%d')
    
    if os.path.exists(STATIC_CACHE_FILE):
        try:
            with open(STATIC_CACHE_FILE, 'r') as f:
                cache = json.load(f)
            
            # 檢查快取日期是否為 "今天"
            if cache.get('date') == today_str:
                print("日誌：成功載入 '靜態快取' (今日)。")
                return cache.get('data', {})
                
            # *** 新增：盤前測試模式 ***
            elif allow_stale_cache and cache.get('data'):
                print(f"日誌：(測試模式) 成功載入 '靜態快取' (舊資料 {cache.get('date')})。")
                return cache.get('data', {}) # 回傳舊資料

        except Exception as e:
            print(f"警告：讀取靜態快取失敗: {e}")

    # --- 快取失效或不存在 ---
    
    # *** 新增：如果是盤前，我們 "絕不能" 重建快取 (API 資料可能不準確)
    if allow_stale_cache:
        print("日誌：(測試模式) 找不到可用的 '靜態快取' 舊檔案。")
        return {} # 回傳空值

    # --- (非盤前) 快取失效，開始重建 ---
    print("日誌：'靜態快取' 失效，開始重建...")
    static_data_pool = {}
    
    with ThreadPoolExecutor(max_workers=50) as executor:
        future_to_stock = {}
        for symbol in stock_list:
            future_to_stock[executor.submit(fetch_capital_data, symbol)] = (symbol, 'cap')
            future_to_stock[executor.submit(fetch_daily_data, symbol)] = (symbol, 'daily')

        raw_results = {symbol: {} for symbol in stock_list}
        for future in as_completed(future_to_stock):
            symbol, data_type = future_to_stock[future]
            try:
                raw_results[symbol][data_type] = future.result()
            except Exception as e:
                print(f"[{symbol}] 重建快取時抓取 {data_type} 失敗: {e}")

    for symbol, data in raw_results.items():
        try:
            if 'cap' not in data or 'daily' not in data or not data['cap'] or not data['daily']:
                print(f"[{symbol}] 缺少 Capital 或 Daily 資料，無法建立快取。")
                continue

            daily_bars = data['daily']
            if len(daily_bars) < 20:
                print(f"[{symbol}] Daily API 資料不足 20 根。")
                continue
            # daily_bars[0] 是前一日 (T-1)
            # daily_bars[1] 是兩日前 (T-2)
            prev_close_2d = float(daily_bars[1]['Close'])

            # (*** 新增：計算 10日 ATR ***)
            tr_list = []
            # 計算最近 10 天的 TR (索引 0 到 9)
            # 注意：daily_bars[i] 是當天, daily_bars[i+1] 是前一天
            for i in range(10):
                h = float(daily_bars[i]['High'])
                l = float(daily_bars[i]['Low'])
                pc = float(daily_bars[i+1]['Close']) # 前一日收盤
                
                # TR 公式
                tr = max(h - l, abs(h - pc), abs(l - pc))
                tr_list.append(tr)
            
            # 計算平均
            atr_10 = sum(tr_list) / 10

            static_data_pool[symbol] = {
                'market_cap': float(data['cap']['market_cap']),
                'prev_close': float(daily_bars[0]['Close']),
                'prev_close_2d': prev_close_2d,
                'mid_band_sma20': sum(float(b['Close']) for b in daily_bars) / 20,
                'atr_10': atr_10
            }
        except Exception as e:
            print(f"[{symbol}] 處理靜態快取時出錯: {e}")

    try:
        with open(STATIC_CACHE_FILE, 'w') as f:
            json.dump({"date": today_str, "data": static_data_pool}, f)
        print("日誌：'靜態快取' 重建完畢並已儲存。")
    except Exception as e:
        print(f"錯誤：寫入靜態快取失敗: {e}")

    return static_data_pool


def get_stage1_data(stock_list, now_et, allow_stale_cache=False):
    """
    (快取 2)
    取得 "第一階段" (成交量, 價格, 動能) 的資料。
    """
    today_str = now_et.strftime('%Y-%m-%d')
    stage1_data_pool = {}

    # --- 1. 計算時間範圍 ---
    market_open_et = TZ_ET.localize(datetime.strptime(f"{today_str} {MARKET_OPEN_TIME_ET}", '%Y-%m-%d %H:%M:%S'))
    start_utc_str = market_open_et.astimezone(TZ_UTC).strftime('%Y-%m-%dT%H:%M:%SZ')
    
    end_utc_str = None # 預設 (抓到 "現在")

    # --- 2. 決定是「即時」還是「鎖定/測試」 ---
    if now_et.time() > FILTER_LOCK_TIME_ET or allow_stale_cache:
        # ** 鎖定模式 (10:30 AM 之後) 或 盤前測試模式 **
        
        # 檢查快取
        if os.path.exists(STAGE1_CACHE_FILE):
            try:
                with open(STAGE1_CACHE_FILE, 'r') as f:
                    cache = json.load(f)
                
                # 如果是今天 10:30 後，用今天的快取
                if cache.get('date') == today_str:
                    print("日誌：成功載入 '10:30 鎖定快取' (今日)。")
                    return cache.get('data', {})
                
                # *** 新增：盤前測試模式 ***
                elif allow_stale_cache and cache.get('data'):
                    print(f"日誌：(測試模式) 成功載入 '10:30 鎖定快取' (舊資料 {cache.get('date')})。")
                    return cache.get('data', {}) # 回傳舊資料

            except Exception as e:
                print(f"警告：讀取 10:30 快取失敗: {e}")
        
        # *** 新增：如果是盤前，我們 "絕不能" 重建快取
        if allow_stale_cache:
            print("日誌：(測試模式) 找不到可用的 '10:30 鎖定快取' 舊檔案。")
            return {} # 回傳空值

        # (非盤前) 快取失效，設定 10:30 的結束時間
        print("日誌：'10:30 鎖定快取' 失效，開始重建...")
        filter_lock_et = TZ_ET.localize(datetime.strptime(f"{today_str} {FILTER_LOCK_TIME_ET}", '%Y-%m-%d %H:%M:%S'))
        end_utc_str = filter_lock_et.astimezone(TZ_UTC).strftime('%Y-%m-%dT%H:%M:%SZ')
        
    else:
        # ** 即時模式 (9:30 AM - 10:30 AM) **
        print("日誌：在 10:30 AM 之前，抓取 '即時' Stage 1 資料。")
        # end_utc_str 保持為 None

    # --- 3. 平行抓取資料 (即時 或 鎖定) ---
    with ThreadPoolExecutor(max_workers=50) as executor:
        future_to_stock = {
            executor.submit(fetch_minute_bars, symbol, start_utc_str, end_utc_str): symbol
            for symbol in stock_list
        }
        
        for future in as_completed(future_to_stock):
            symbol = future_to_stock[future]
            try:
                hourly_bars = future.result()
                if not hourly_bars:
                    continue
                
                stage1_data_pool[symbol] = {
                    'open_price': float(hourly_bars[0]['Open']),
                    'price': float(hourly_bars[-1]['Close']),
                    'volume': sum(int(b['TotalVolume']) for b in hourly_bars),
                }
            except Exception as e:
                print(f"[{symbol}] 抓取 Stage 1 資料失敗: {e}")

    # 4. 如果是鎖定模式，儲存快取
    if now_et.time() > FILTER_LOCK_TIME_ET:
        try:
            with open(STAGE1_CACHE_FILE, 'w') as f:
                json.dump({"date": today_str, "data": stage1_data_pool}, f)
            print("日誌：'10:30 鎖定快取' 重建完畢並已儲存。")
        except Exception as e:
            print(f"錯誤：寫入 10:30 快取失敗: {e}")

    return stage1_data_pool


def get_live_prices(stock_list, now_et):
    """(快取 3 - 即時) "永遠" 即時抓取 9:30 AM 到 "現在" 的資料。"""
    print(f"日誌：為 {len(stock_list)} 支股票抓取 '即時' Stage 2 價格...")
    live_price_pool = {}

    today_str = now_et.strftime('%Y-%m-%d')
    market_open_et = TZ_ET.localize(datetime.strptime(f"{today_str} {MARKET_OPEN_TIME_ET}", '%Y-%m-%d %H:%M:%S'))
    start_utc_str = market_open_et.astimezone(TZ_UTC).strftime('%Y-%m-%dT%H:%M:%SZ')

    with ThreadPoolExecutor(max_workers=50) as executor:
        future_to_stock = {
            executor.submit(fetch_minute_bars, symbol, start_utc_str, None): symbol
            for symbol in stock_list
        }
        
        for future in as_completed(future_to_stock):
            symbol = future_to_stock[future]
            try:
                hourly_bars = future.result()
                if hourly_bars:
                    live_price_pool[symbol] = float(hourly_bars[-1]['Close'])
            except Exception as e:
                print(f"[{symbol}] 抓取 Stage 2 即時價格失敗: {e}")
                
    return live_price_pool

# ----------------------------------------------------------------
# 4. 主協調器 (Main Orchestrator) (*** 已更新 ***)
# ----------------------------------------------------------------

def run_screener(filters_from_frontend):
    """(主協調器) 由 app.py 呼叫此函式。"""
    
    # 1. 讀取股票清單
    try:
        with open('stock_list.txt', 'r') as f:
            stock_list = [line.strip() for line in f if line.strip()]
    except FileNotFoundError:
        print("錯誤：找不到 stock_list.txt")
        return (False, {"error": "找不到 stock_list.txt"})
    
    # 2. 取得目前時間
    now_et = datetime.now(TZ_ET)
    
    # 3. 檢查開市狀態 (*** 已更新 ***)
    allow_stale_cache = False
    is_weekday = now_et.weekday() < 5 # 檢查是否為週一至週五
    
    if not is_weekday:
        return (False, {"error": "市場週末休市"})
        
    if now_et.time() < MARKET_OPEN_TIME_ET:
        # ** 進入盤前測試模式 **
        print("日誌：市場尚未開盤。將嘗試載入 '舊快取' 供測試...")
        allow_stale_cache = True
    
    # (如果超過 9:30 AM, allow_stale_cache 會是 False, 系統會自動進入即時/鎖定模式)

    # --- 4. 載入資料 (使用快取系統) ---
    # 傳入 allow_stale_cache 旗標
    static_data_pool = get_static_cache(stock_list, now_et, allow_stale_cache)
    stage1_data_pool = get_stage1_data(stock_list, now_et, allow_stale_cache)

    # *** 新增：檢查測試模式是否成功載入 ***
    if (not static_data_pool or not stage1_data_pool):
        if allow_stale_cache:
            return (False, {"error": "市場尚未開盤，且找不到任何 '舊快取' 供測試。"})
        else:
            # (這代表是盤中，但 API 抓取失敗)
            return (False, {"error": "盤中 API 資料抓取失敗，請檢查 Terminal。"})

    # 5. 執行第一階段篩選
    print("日誌：開始執行第一階段篩選...")
    passed_stage1 = []
    
    for symbol in stock_list:
        try:
            static_data = static_data_pool[symbol]
            stage1_data = stage1_data_pool[symbol]

            stock = {
                'symbol': symbol,
                'market_cap': static_data['market_cap'],
                'volume': stage1_data['volume'],
                'price': stage1_data['price'],
                'open_price': stage1_data['open_price'],
                'prev_close_2d': static_data.get('prev_close_2d', 0),
                'atr_10': static_data.get('atr_10', 0),
                # 修改
                'momentum_pct': ((stage1_data['price'] - static_data['prev_close']) / static_data['prev_close']) * 100 if static_data['prev_close'] != 0 else 0,'prev_close': static_data['prev_close'],
                'mid_band_sma20': static_data['mid_band_sma20']
            }

            if filters_from_frontend.get('volume') and stock['volume'] < float(filters_from_frontend['volume']): continue
            if filters_from_frontend.get('cap') and stock['market_cap'] < float(filters_from_frontend['cap']): continue
            # if filters_from_frontend.get('momentum') and stock['momentum_pct'] < float(filters_from_frontend['momentum']): continue
            if filters_from_frontend.get('price') and stock['price'] < float(filters_from_frontend['price']): continue
            if filters_from_frontend.get('momentum'):
                # 取得使用者輸入的數值，如果沒傳或為空，預設為 1.0 (%)
                threshold = float(filters_from_frontend.get('momentum_threshold', 1.0))
                
                # 進行比對
                if stock['momentum_pct'] < threshold: 
                    continue
            passed_stage1.append(stock)

        except KeyError:
            pass
        except Exception as e:
            print(f"[{symbol}] Stage 1 篩選時出錯: {e}")

    print(f"日誌：第一階段篩選完成。共 {len(passed_stage1)} 支股票通過。")

    # ----------------------------------------------------------------
    # 6. 執行第二階段篩選 (*** 已修正價格落差問題 ***)
    # ----------------------------------------------------------------
    final_passed_list = []
    
    # 情境 A: 使用者勾選了 "盤中突破"
    if filters_from_frontend.get('stage2_breakout'):
        
        live_prices = {}
        if allow_stale_cache:
            print("日誌：(測試模式) 使用 Stage 1 舊價格進行模擬。")
            live_prices = {s['symbol']: s['price'] for s in passed_stage1}
        else:
            live_prices = get_live_prices([s['symbol'] for s in passed_stage1], now_et)
        
        for stock in passed_stage1:
            try:
                # 條件 1: 前日收盤 < 中軌
                if filters_from_frontend.get('stage2_prev_close'):
                    if not (stock['prev_close'] < stock['mid_band_sma20']):
                        continue

                # 準備比對用的價格 (如果有抓即時就用即時，否則用 Stage 1 價格)
                current_live_price = stock['price']
                if stock['symbol'] in live_prices:
                    current_live_price = live_prices[stock['symbol']]

                # -------------------------------------------------------
                # (*** 新增 ***) 條件: 接近中軌 (價格 < 中軌 且 > 下軌)
                # -------------------------------------------------------
                if filters_from_frontend.get('stage2_near_mid'):
                    mid_band = stock['mid_band_sma20']
                    atr = stock['atr_10']
                    
                    # 取得使用者輸入的倍數，預設 0.5
                    multiplier = float(filters_from_frontend.get('atr_multiplier', 0.5))
                    
                    # 計算下軌
                    lower_band = mid_band - (multiplier * atr)
                    
                    # 邏輯：必須在 (下軌 ~ 中軌) 之間
                    # 1. 必須小於中軌 (還沒突破，但在蓄勢)
                    if not (current_live_price < mid_band):
                        continue
                    # 2. 必須大於下軌 (沒有跌太深)
                    if not (current_live_price > lower_band):
                        continue

                # -------------------------------------------------------
                # (*** 新增 ***) 條件 2: 當前價 > 兩日前收盤
                # -------------------------------------------------------
                if filters_from_frontend.get('stage2_gt_2d'):
                    # 確保資料存在
                    if stock['prev_close_2d'] == 0: 
                        continue # 或視為通過，取決於您的嚴格程度
                    
                    if not (current_live_price > stock['prev_close_2d']):
                        continue

                # 條件 3: 盤中突破 (使用即時價格)
                if not (current_live_price > stock['mid_band_sma20']):
                    continue 
                
                # 通過！
                stock['price'] = current_live_price 
                final_passed_list.append(stock)

            except Exception as e:
                print(f"[{stock['symbol']}] Stage 2 篩選時出錯: {e}")

    # 情境 B: 使用者 "沒有" 勾選 "盤中突破"
    else:
        live_prices_for_display = {}
        if not allow_stale_cache:
             live_prices_for_display = get_live_prices([s['symbol'] for s in passed_stage1], now_et)

        for stock in passed_stage1:
            try:
                # 條件 1: 前日收盤 < 中軌
                if filters_from_frontend.get('stage2_prev_close'):
                    if not (stock['prev_close'] < stock['mid_band_sma20']):
                        continue
                
                # (*** 新增條件: 目前價格 > 兩日前收盤 ***)
                # 先決定要用哪個價格來比對 (即時價格 或 舊快取價格)
                check_price = stock['price'] # 預設用 Stage 1 價格
                if stock['symbol'] in live_prices_for_display:
                    check_price = live_prices_for_display[stock['symbol']]
                
                # 執行檢查 (這裡假設您希望即使沒勾突破，也要檢查這個條件。如果不希望，可以把這段拿掉)
                # 注意：如果您的需求是 "這個條件是第二階段的一個獨立選項"，您需要在前端加 Checkbox
                # 這裡我先假設它是 "隱含" 在第二階段邏輯裡的
                if check_price <= stock['prev_close_2d']:
                    continue

                # 更新顯示價格
                stock['price'] = check_price
                final_passed_list.append(stock)

            except Exception as e:
                print(f"[{stock['symbol']}] Stage 2 篩選時出錯: {e}")

    # ----------------------------------------------------------------
    # 7. 格式化並排序 (*** 這是您要修改的地方 ***)
    # ----------------------------------------------------------------
    formatted_list = []
    for stock in final_passed_list:
        
        # (*** 舊的計算 - 錯誤的 ***)
        # display_momentum = ((stock['price'] - stock['open_price']) / stock['open_price']) * 100 if stock['open_price'] != 0 else 0
        
        # (*** 修正後的計算 ***)
        # 漲幅% 統一使用 "相對於前日收盤價"
        # 這樣才能和 script.js 的輪詢 (NetChangePct) 保持一致
        if stock['prev_close'] == 0:
            display_change_pct = 0.0
        else:
            display_change_pct = ((stock['price'] - stock['prev_close']) / stock['prev_close']) * 100

        formatted_list.append({
            "symbol": stock['symbol'],
            "price": f"{stock['price']:.2f}",
            "change": f"{display_change_pct:.2f}%", # <--- (*** 使用修正後的變數 ***)
            "volume": f"{stock['volume'] // 1000}k",  # 成交量 仍使用 10:30 的
            "mid_band": f"{stock['mid_band_sma20']:.2f}"
        })

    # (排序邏輯保持不變)
    sort_by = filters_from_frontend.get('sort_by', 'momentum_desc')
    if sort_by == 'momentum_desc':
        # (*** 修正：排序欄位 ***)
        # 我們現在必須對 "change" 欄位排序
        formatted_list.sort(key=lambda s: float(s['change'].replace('%', '')), reverse=True)
    elif sort_by == 'volume_desc':
         formatted_list.sort(key=lambda s: int(s['volume'].replace('k', '')), reverse=True)

    print(f"篩選完成。共 {len(formatted_list)} 支股票通過。")
    return (True, formatted_list)

def get_enriched_positions(now_et):
    """
    取得帳戶持倉，並補上 "中軌" 和 "昨日收盤" 等技術指標。
    """
    # 1. 抓取原始持倉
    raw_positions = fetch_account_positions()
    if not raw_positions:
        return []

    # 2. 取得持倉股票的清單
    held_symbols = [p['Symbol'] for p in raw_positions]
    
    # 3. 取得這些股票的技術指標 (重複利用 get_static_cache 邏輯)
    #    注意：這會自動讀取快取，如果快取沒這支股票，會自動去抓 API
    static_data = get_static_cache(held_symbols, now_et, allow_stale_cache=False)

    enriched_list = []
    
    for pos in raw_positions:
        symbol = pos['Symbol']
        tech_data = static_data.get(symbol, {})
        
        # 取得中軌與昨日收盤
        mid_band = tech_data.get('mid_band_sma20', 0)
        prev_close = tech_data.get('prev_close', 0)
        
        # 計算與中軌的差距 % (Diff %)
        last_price = float(pos['Last'])
        diff_from_mid_pct = 0
        if mid_band > 0:
            diff_from_mid_pct = ((last_price - mid_band) / mid_band) * 100

        # 整合資料
        enriched_list.append({
            "Symbol": symbol,
            "LongShort": pos['LongShort'],
            "Quantity": pos['Quantity'],
            "AveragePrice": float(pos['AveragePrice']),
            "Last": last_price,
            "MarketValue": float(pos['MarketValue']),
            "UnrealizedProfitLoss": float(pos['UnrealizedProfitLoss']),
            "UnrealizedProfitLossPercent": float(pos['UnrealizedProfitLossPercent']),
            
            # (*** 新增的技術欄位 ***)
            "MidBand": mid_band,
            "PrevClose": prev_close,
            "DiffFromMidPct": diff_from_mid_pct
        })
        
    return enriched_list