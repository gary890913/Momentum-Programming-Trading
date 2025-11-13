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
                
            static_data_pool[symbol] = {
                'market_cap': float(data['cap']['market_cap']),
                'prev_close': float(daily_bars[0]['Close']),
                'mid_band_sma20': sum(float(b['Close']) for b in daily_bars) / 20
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
                'momentum_pct': ((stage1_data['price'] - stage1_data['open_price']) / stage1_data['open_price']) * 100 if stage1_data['open_price'] != 0 else 0,
                'prev_close': static_data['prev_close'],
                'mid_band_sma20': static_data['mid_band_sma20']
            }

            if filters_from_frontend.get('volume') and stock['volume'] < float(filters_from_frontend['volume']): continue
            if filters_from_frontend.get('cap') and stock['market_cap'] < float(filters_from_frontend['cap']): continue
            if filters_from_frontend.get('momentum') and stock['momentum_pct'] < float(filters_from_frontend['momentum']): continue
            if filters_from_frontend.get('price') and stock['price'] < float(filters_from_frontend['price']): continue

            passed_stage1.append(stock)

        except KeyError:
            pass
        except Exception as e:
            print(f"[{symbol}] Stage 1 篩選時出錯: {e}")

    print(f"日誌：第一階段篩選完成。共 {len(passed_stage1)} 支股票通過。")

    # 6. 執行第二階段篩選
    final_passed_list = []
    
    if filters_from_frontend.get('stage2_breakout'):
        
        live_prices = {}
        if allow_stale_cache:
            # *** 新增：盤前測試模式 ***
            print("日誌：(測試模式) Stage 2 盤中突破被勾選。將使用 'Stage 1 (舊快取)' 價格進行模擬篩選。")
            live_prices = {s['symbol']: s['price'] for s in passed_stage1} # 使用舊的 Stage 1 價格
        else:
            # ** 正常即時模式 **
            live_prices = get_live_prices([s['symbol'] for s in passed_stage1], now_et)
        
        for stock in passed_stage1:
            try:
                if filters_from_frontend.get('stage2_prev_close'):
                    if not (stock['prev_close'] < stock['mid_band_sma20']):
                        continue
                
                current_live_price = live_prices.get(stock['symbol'])
                if not current_live_price:
                    continue
                if not (current_live_price > stock['mid_band_sma20']):
                    continue
                
                stock['price'] = current_live_price 
                final_passed_list.append(stock)

            except Exception as e:
                print(f"[{stock['symbol']}] Stage 2 篩選時出錯: {e}")
    else:
        for stock in passed_stage1:
            try:
                if filters_from_frontend.get('stage2_prev_close'):
                    if not (stock['prev_close'] < stock['mid_band_sma20']):
                        continue
                final_passed_list.append(stock)
            except Exception as e:
                print(f"[{stock['symbol']}] Stage 2 篩選時出錯: {e}")

    # 7. 格式化並排序
    formatted_list = []
    for stock in final_passed_list:
        # 計算最終的即時漲幅%
        display_momentum = ((stock['price'] - stock['open_price']) / stock['open_price']) * 100 if stock['open_price'] != 0 else 0
        
        formatted_list.append({
            "symbol": stock['symbol'],
            "price": f"{stock['price']:.2f}", # 顯示即時價格
            "change": f"{display_momentum:.2f}%", # 顯示即時漲幅
            "volume": f"{stock['volume'] // 1000}k"  # 成交量 仍使用 10:30 的
        })

    sort_by = filters_from_frontend.get('sort_by', 'momentum_desc')
    if sort_by == 'momentum_desc':
        formatted_list.sort(key=lambda s: float(s['change'].replace('%', '')), reverse=True)
    elif sort_by == 'volume_desc':
         formatted_list.sort(key=lambda s: int(s['volume'].replace('k', '')), reverse=True)

    print(f"篩選完成。共 {len(formatted_list)} 支股票通過。")
    return (True, formatted_list)