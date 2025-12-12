# screener_logic.py
# 這是您的「業務邏輯層」
# (*** 已更新：優先讀取 CSV，移除 Capital API 呼叫 ***)

import os
import json
import csv  # (*** 新增 import ***)
import pytz
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, time,timedelta
from storage_manager import load_json, save_json

# ----------------------------------------------------------------
# 1. 載入 "資料層" 和時間常數
# ----------------------------------------------------------------
try:
    from api_fetcher import (
        # fetch_capital_data, # (*** 已移除 ***)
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
# 2. 快取與檔案設定
# ----------------------------------------------------------------

CACHE_DIR = "cache"
STATIC_CACHE_FILE = os.path.join(CACHE_DIR, "daily_static_cache.json")
STAGE1_CACHE_FILE = os.path.join(CACHE_DIR, "stage1_locked_cache.json")

# 定義股票清單檔案路徑
DEFAULT_STOCK_LIST_TXT = 'stock_list.txt'
USER_STOCK_LIST_CSV = 'stock_list.csv'

# ----------------------------------------------------------------
# 3. 輔助函式：讀取股票清單 (CSV 或 TXT)
# ----------------------------------------------------------------

def load_stock_data():
    """
    嘗試讀取 stock_list.csv。
    如果存在，回傳 (list_of_symbols, dict_of_market_caps)。
    如果不存在，讀取 stock_list.txt，回傳 (list_of_symbols, 空dict)。
    """
    # 1. 優先嘗試 CSV
    if os.path.exists(USER_STOCK_LIST_CSV):
        try:
            symbols = []
            caps = {}
            with open(USER_STOCK_LIST_CSV, 'r', encoding='utf-8-sig') as f:
                reader = csv.DictReader(f)
                # 假設 CSV 欄位名稱為 "symbol" 和 "market_cap"
                # 如果您的 CSV 標題是大寫 (Symbol, Market Cap)，請相應修改這裡
                for row in reader:
                    # 清理欄位名稱 (去除可能的空格或 BOM)
                    clean_row = {k.strip(): v.strip() for k, v in row.items()}
                    
                    # 嘗試尋找 symbol 欄位 (相容大小寫)
                    sym = clean_row.get('symbol') or clean_row.get('Symbol')
                    
                    # 嘗試尋找 cap 欄位
                    cap_str = clean_row.get('market_cap') or clean_row.get('Market_Cap') or clean_row.get('Cap')
                    
                    if sym:
                        symbols.append(sym)
                        # 處理 cap 數值 (去除逗號等)
                        if cap_str:
                            try:
                                caps[sym] = float(cap_str.replace(',', ''))
                            except ValueError:
                                caps[sym] = 0
                        else:
                            caps[sym] = 0
                            
            print(f"日誌：已載入使用者上傳的 CSV 清單 ({len(symbols)} 支)。")
            return symbols, caps
            
        except Exception as e:
            print(f"警告：讀取 CSV 失敗 ({e})，將回退至 TXT。")

    # 2. 回退至 TXT
    if os.path.exists(DEFAULT_STOCK_LIST_TXT):
        try:
            with open(DEFAULT_STOCK_LIST_TXT, 'r') as f:
                stock_list = [line.strip() for line in f if line.strip()]
            print(f"日誌：已載入預設 TXT 清單 ({len(stock_list)} 支)。")
            return stock_list, {} # TXT 模式下沒有 cap 資料
        except Exception as e:
            print(f"錯誤：讀取 TXT 失敗 ({e})")
            return [], {}
            
    return [], {}

# ----------------------------------------------------------------
# 4. 快取管理函式 (*** 已大幅修改：移除 Capital API ***)
# ----------------------------------------------------------------

def get_static_cache(stock_list, market_caps_from_csv, now_et, allow_stale_cache=False):
    """
    (快取 1 - 修正版：過期即清空模式)
    """
    # 1. 計算目標日期 (自動跳過週末)
    target_date = now_et
    
    # 如果在開盤前，目標日期設為昨天
    if now_et.time() < MARKET_OPEN_TIME_ET:
        target_date = now_et - timedelta(days=1)

    # (*** 新增：迴溯到最近交易日 ***)
    while target_date.weekday() in [5, 6]: # 5=週六, 6=週日
        target_date -= timedelta(days=1)
        print(f"日誌：偵測到非交易日 ({target_date.strftime('%Y-%m-%d')} 為週末)，目標日期回溯至前一日。")
    today_str = target_date.strftime('%Y-%m-%d')
    
    # 2. 嘗試讀取現有快取
    current_cache_data = {}
    cache_file_content = load_json(STATIC_CACHE_FILE)
    
    if cache_file_content:
        cached_date = cache_file_content.get('date')
        
        # (*** 修改這裡：嚴格檢查日期 ***)
        if cached_date == today_str:
            # 日期吻合，載入資料
            current_cache_data = cache_file_content.get('data', {})
            print(f"日誌：載入現有快取 ({today_str})，包含 {len(current_cache_data)} 支股票。")
        else:
            # (*** 新增：日期不符，強制清空 ***)
            # 這代表快取是舊的 (例如昨天的)，我們不要合併，直接清空重抓
            print(f"日誌：快取過期 (檔案日期:{cached_date} vs 目標:{today_str})，已清空記憶體資料，準備重新完整抓取。")
            current_cache_data = {} 

    # 3. 找出 "缺少" 的股票
    # 因為上面可能被清空了，如果被清空，這裡 symbols_to_fetch 就會等於整個 stock_list
    symbols_to_fetch = [s for s in stock_list if s not in current_cache_data]

    if not symbols_to_fetch:
        print("日誌：所需股票皆在快取中，無需呼叫 API。")
        return {s: current_cache_data[s] for s in stock_list if s in current_cache_data}
    
    # 4. 針對缺少的股票進行抓取 (Incremental Fetch)
    print(f"日誌：發現 {len(symbols_to_fetch)} 支股票缺失，開始增量抓取...")
    
    # 如果是盤前測試且不允許更新 (例如沒 API 額度)，這裡就會回傳部分資料或空
    if allow_stale_cache and not symbols_to_fetch: 
         return {s: current_cache_data[s] for s in stock_list if s in current_cache_data}

    fetched_results = {}
    with ThreadPoolExecutor(max_workers=10) as executor:
        future_to_stock = {}
        for symbol in symbols_to_fetch:
            future_to_stock[executor.submit(fetch_daily_data, symbol)] = symbol

        for future in as_completed(future_to_stock):
            symbol = future_to_stock[future]
            try:
                fetched_results[symbol] = future.result()
            except Exception as e:
                print(f"[{symbol}] 抓取 Daily 失敗: {e}")

    # 5. 處理新抓到的資料並 "合併" 到 current_cache_data
    for symbol, daily_bars in fetched_results.items():
        try:
            if not daily_bars or len(daily_bars) < 20:
                print(f"警告: [{symbol}] 資料不足，跳過。")
                continue
            
            # --- 計算指標 (您的 EMA/ATR 邏輯) ---
            # 因為是日線倒序，daily_bars[-1] 是最新的 (TradeStation 預設排序通常是 舊->新，或是 新->舊需確認)
            # **注意**：您原本提供的代碼中 daily_bars[-1] 是 T-1，這代表您的 daily_bars 是 [舊...新]
            # 請確保這一點。如果是 [新...舊]，則要用 [0]
            
            # 假設順序是 [舊 date... 新 date] (通常 requests 抓回來是這樣)
            prev_close = float(daily_bars[-1]['Close']) 
            prev_close_2d = float(daily_bars[-2]['Close'])
            
            # EMA 計算 (需要反轉成 [舊...新] ? 不，如果原本就是舊到新，直接用即可)
            # 您原本代碼：closes = [float(b['Close']) for b in daily_bars]
            # 您原本這裡沒有 reverse，直接用，這代表您假設 daily_bars 是 [舊...新]
            closes = [float(b['Close']) for b in daily_bars] 
            
            # ... (您的 EMA 計算邏輯) ...
            period = 20
            k = 2 / (period + 1)
            if len(closes) < period:
                ema = sum(closes) / len(closes)
            else:
                ema = sum(closes[:period]) / period
                for price in closes[period:]:
                    ema = (price * k) + (ema * (1 - k))
            mid_band_ema20 = ema

            # ATR 計算 (使用最新的 10 根)
            # 注意索引範圍，如果是 [舊...新]，最新的在最後面
            # 使用負索引比較安全：最後 10 根是 [-10:]
            tr_list = []
            # 確保資料夠
            calc_len = len(daily_bars)
            start_idx = calc_len - 10 
            if start_idx < 1: start_idx = 1 # 保護

            for i in range(start_idx, calc_len):
                h = float(daily_bars[i]['High'])
                l = float(daily_bars[i]['Low'])
                pc = float(daily_bars[i-1]['Close'])
                tr = max(h - l, abs(h - pc), abs(l - pc))
                tr_list.append(tr)
            
            if tr_list:
                atr_10 = sum(tr_list) / len(tr_list)
            else:
                atr_10 = 0

            # 讀取市值
            market_cap = market_caps_from_csv.get(symbol, 0)

            # (*** 合併動作 ***) 更新字典
            current_cache_data[symbol] = {
                'market_cap': market_cap,
                'prev_close': prev_close,
                'prev_close_2d': prev_close_2d,
                'mid_band_ema20': mid_band_ema20,
                'atr_10': atr_10
            }
        except Exception as e:
            print(f"[{symbol}] 處理數據出錯: {e}")

    # 6. 存回檔案 (包含舊有的 + 新抓的)
    try:
        save_json(STATIC_CACHE_FILE, {"date": today_str, "data": current_cache_data})
        print(f"日誌：快取已更新 (共 {len(current_cache_data)} 支)。")
    except Exception as e:
        print(f"錯誤：寫入快取失敗: {e}")

    # 7. 回傳本次請求所需的資料 (Subset)
    # 這樣篩選器就能拿到它要的 400 支，持倉頁面能拿到它要的 2 支
    return {s: current_cache_data[s] for s in stock_list if s in current_cache_data}


def get_stage1_data(stock_list, now_et, allow_stale_cache=False):
    """
    (快取 2)
    取得 "第一階段" (成交量, 價格, 動能) 的資料。
    (此函式邏輯保持不變，僅降低 max_workers 以求穩定)
    """
    if now_et.time() < MARKET_OPEN_TIME_ET:
        target_date = now_et - timedelta(days=1)
    else:
        target_date = now_et
        
    today_str = target_date.strftime('%Y-%m-%d')
    stage1_data_pool = {}

    market_open_et = TZ_ET.localize(datetime.strptime(f"{today_str} {MARKET_OPEN_TIME_ET}", '%Y-%m-%d %H:%M:%S'))
    start_utc_str = market_open_et.astimezone(TZ_UTC).strftime('%Y-%m-%dT%H:%M:%SZ')
    end_utc_str = None 

    if now_et.time() > FILTER_LOCK_TIME_ET or allow_stale_cache:
        cache = load_json(STAGE1_CACHE_FILE)
        if cache:
            try:
                if cache.get('date') == today_str:
                    print("日誌：成功載入 '10:30 鎖定快取' (今日)。")
                    return cache.get('data', {})
                elif allow_stale_cache and cache.get('data'):
                    print(f"日誌：(測試模式) 成功載入 '10:30 鎖定快取' (舊資料 {cache.get('date')})。")
                    return cache.get('data', {}) 
            except Exception as e:
                print(f"警告：讀取 10:30 快取失敗: {e}")
        
        

        print("日誌：'10:30 鎖定快取' 失效，開始重建...")
        filter_lock_et = TZ_ET.localize(datetime.strptime(f"{today_str} {FILTER_LOCK_TIME_ET}", '%Y-%m-%d %H:%M:%S'))
        end_utc_str = filter_lock_et.astimezone(TZ_UTC).strftime('%Y-%m-%dT%H:%M:%SZ')
        
    else:
        print("日誌：在 10:30 AM 之前，抓取 '即時' Stage 1 資料。")

    with ThreadPoolExecutor(max_workers=10) as executor:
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

    if end_utc_str: 
        try:
            save_json(STAGE1_CACHE_FILE, {"date": today_str, "data": stage1_data_pool})
            print(f"日誌：'10:30 鎖定快取' ({today_str}) 重建完畢並已儲存。")
        except Exception as e:
            print(f"錯誤：寫入 10:30 快取失敗: {e}")

    return stage1_data_pool


def get_live_prices(stock_list, now_et):
    """(快取 3 - 即時) 此函式保持不變"""
    print(f"日誌：為 {len(stock_list)} 支股票抓取 '即時' Stage 2 價格...")
    live_price_pool = {}

    if now_et.time() < MARKET_OPEN_TIME_ET:
        target_date = now_et - timedelta(days=1)
    else:
        target_date = now_et
        
    today_str = target_date.strftime('%Y-%m-%d')
    market_open_et = TZ_ET.localize(datetime.strptime(f"{today_str} {MARKET_OPEN_TIME_ET}", '%Y-%m-%d %H:%M:%S'))
    start_utc_str = market_open_et.astimezone(TZ_UTC).strftime('%Y-%m-%dT%H:%M:%SZ')

    with ThreadPoolExecutor(max_workers=10) as executor:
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
# 5. 主協調器 (Main Orchestrator) (*** 已更新 ***)
# ----------------------------------------------------------------

def run_screener(filters_from_frontend):
    """(主協調器) 由 app.py 呼叫此函式。"""
    
    # 1. 讀取股票清單 (使用新函式，支援 CSV)
    stock_list, market_caps_dict = load_stock_data()
    
    if not stock_list:
        print("錯誤：找不到任何股票清單 (CSV 或 TXT)。")
        return (False, {"error": "找不到股票清單檔案 (stock_list.csv 或 stock_list.txt)"})
    
    # 2. 取得目前時間
    now_et = datetime.now(TZ_ET)
    
    # 3. 檢查開市狀態
    allow_stale_cache = False
    is_weekday = now_et.weekday() < 5
    
    if not is_weekday:
        return (False, {"error": "市場週末休市"})
        
    if now_et.time() < MARKET_OPEN_TIME_ET:
        print("日誌：市場尚未開盤。將嘗試載入 '舊快取' 供測試...")
        allow_stale_cache = True
    
    # --- 4. 載入資料 ---
    # (*** 修改：將 CSV 讀到的市值字典傳入 ***)
    static_data_pool = get_static_cache(stock_list, market_caps_dict, now_et, allow_stale_cache)
    stage1_data_pool = get_stage1_data(stock_list, now_et, allow_stale_cache)

    if (not static_data_pool or not stage1_data_pool):
        if allow_stale_cache:
            return (False, {"error": "市場尚未開盤，且找不到任何 '舊快取' 供測試。"})
        else:
            return (False, {"error": "盤中 API 資料抓取失敗，請檢查 Terminal。"})

    # 5. 執行第一階段篩選
    print("日誌：開始執行第一階段篩選...")
    passed_stage1 = []
    
    for symbol in stock_list:
        try:
            if symbol not in static_data_pool or symbol not in stage1_data_pool:
                continue

            static_data = static_data_pool[symbol]
            stage1_data = stage1_data_pool[symbol]

            stock = {
                'symbol': symbol,
                'market_cap': static_data['market_cap'],
                'volume': stage1_data['volume'],
                'price': stage1_data['price'],
                'open_price': stage1_data['open_price'],
                'momentum_pct': ((stage1_data['price'] - static_data['prev_close']) / static_data['prev_close']) * 100 if static_data['prev_close'] != 0 else 0,
                'prev_close': static_data['prev_close'],
                'prev_close_2d': static_data.get('prev_close_2d', 0),
                'atr_10': static_data.get('atr_10', 0),
                'mid_band_ema20': static_data['mid_band_ema20']
            }

            if filters_from_frontend.get('volume') and stock['volume'] < float(filters_from_frontend['volume']): continue
            if filters_from_frontend.get('cap') and stock['market_cap'] < float(filters_from_frontend['cap']): continue
            if filters_from_frontend.get('price') and stock['price'] < float(filters_from_frontend['price']): continue
            if filters_from_frontend.get('momentum'):
                threshold = float(filters_from_frontend.get('momentum_threshold', 1.0))
                if stock['momentum_pct'] < threshold: 
                    continue
            
            passed_stage1.append(stock)

        except KeyError:
            pass
        except Exception as e:
            print(f"[{symbol}] Stage 1 篩選時出錯: {e}")

    print(f"日誌：第一階段篩選完成。共 {len(passed_stage1)} 支股票通過。")

    # ----------------------------------------------------------------
    # 6. 執行第二階段篩選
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
                    if not (stock['prev_close'] < stock['mid_band_ema20']):
                        continue

                current_live_price = stock['price']
                if stock['symbol'] in live_prices:
                    current_live_price = live_prices[stock['symbol']]

                # 條件: 接近中軌
                if filters_from_frontend.get('stage2_near_mid'):
                    mid_band = stock['mid_band_ema20']
                    atr = stock['atr_10']
                    multiplier = float(filters_from_frontend.get('atr_multiplier', 0.5))
                    lower_band = mid_band - (multiplier * atr)
                    if not (current_live_price < mid_band): continue
                    if not (current_live_price > lower_band): continue

                # 條件 2: 當前價 > 兩日前收盤
                if filters_from_frontend.get('stage2_gt_2d'):
                    if stock['prev_close_2d'] == 0: continue 
                    if not (current_live_price > stock['prev_close_2d']): continue

                # 條件 3: 盤中突破
                if not (current_live_price > stock['mid_band_ema20']):
                    continue 
                
                # 通過！更新價格為即時價格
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
                    if not (stock['prev_close'] < stock['mid_band_ema20']):
                        continue
                
                check_price = stock['price'] 
                if stock['symbol'] in live_prices_for_display:
                    check_price = live_prices_for_display[stock['symbol']]
                
                # 條件: 接近中軌
                if filters_from_frontend.get('stage2_near_mid'):
                    mid_band = stock['mid_band_ema20']
                    atr = stock['atr_10']
                    multiplier = float(filters_from_frontend.get('atr_multiplier', 0.5))
                    lower_band = mid_band - (multiplier * atr)
                    if not (check_price < mid_band): continue
                    if not (check_price > lower_band): continue

                if filters_from_frontend.get('stage2_gt_2d'):
                    if stock['prev_close_2d'] == 0: continue
                    if not (check_price > stock['prev_close_2d']): continue

                stock['price'] = check_price
                final_passed_list.append(stock)

            except Exception as e:
                print(f"[{stock['symbol']}] Stage 2 篩選時出錯: {e}")

    # ----------------------------------------------------------------
    # 7. 格式化並排序
    # ----------------------------------------------------------------
    formatted_list = []
    for stock in final_passed_list:
        
        if stock['prev_close'] == 0:
            display_change_pct = 0.0
        else:
            display_change_pct = ((stock['price'] - stock['prev_close']) / stock['prev_close']) * 100

        formatted_list.append({
            "symbol": stock['symbol'],
            "price": f"{stock['price']:.2f}",
            "change": f"{display_change_pct:.2f}%",
            "volume": f"{stock['volume'] // 1000}k",
            "mid_band": f"{stock['mid_band_ema20']:.2f}"
        })

    sort_by = filters_from_frontend.get('sort_by', 'momentum_desc')
    if sort_by == 'momentum_desc':
        formatted_list.sort(key=lambda s: float(s['change'].replace('%', '')), reverse=True)
    elif sort_by == 'volume_desc':
         formatted_list.sort(key=lambda s: int(s['volume'].replace('k', '')), reverse=True)

    print(f"篩選完成。共 {len(formatted_list)} 支股票通過。")
    return (True, formatted_list)

def get_enriched_positions(now_et):
    # 這裡也需要修改，讓它也能讀取 CSV 的市值資料 (雖然這函式目前用不到市值)
    # 但為了保持 get_static_cache 的呼叫一致性，我們需要傳入 market_caps
    
    raw_positions = fetch_account_positions()
    if not raw_positions:
        return []

    held_symbols = [p['Symbol'] for p in raw_positions]
    
    # 載入 CSV 取得市值 (雖然這裡可能用不到，但為了符合 get_static_cache 介面)
    _, market_caps_dict = load_stock_data()
    
    # 呼叫修改後的 get_static_cache
    static_data = get_static_cache(held_symbols, market_caps_dict, now_et, allow_stale_cache=False)

    enriched_list = []
    for pos in raw_positions:
        symbol = pos['Symbol']
        tech_data = static_data.get(symbol, {})
        mid_band = tech_data.get('mid_band_ema20', 0)
        prev_close = tech_data.get('prev_close', 0)
        last_price = float(pos['Last'])
        diff_from_mid_pct = 0
        if mid_band > 0:
            diff_from_mid_pct = ((last_price - mid_band) / mid_band) * 100

        enriched_list.append({
            "Symbol": symbol,
            "LongShort": pos['LongShort'],
            "Quantity": pos['Quantity'],
            "AveragePrice": float(pos['AveragePrice']),
            "Last": last_price,
            "MarketValue": float(pos['MarketValue']),
            "UnrealizedProfitLoss": float(pos['UnrealizedProfitLoss']),
            "UnrealizedProfitLossPercent": float(pos['UnrealizedProfitLossPercent']),
            "MidBand": mid_band,
            "PrevClose": prev_close,
            "DiffFromMidPct": diff_from_mid_pct
        })
        
    return enriched_list