document.addEventListener('DOMContentLoaded', () => {

    // ============================================================
    // 1. 全域變數與初始化
    // ============================================================
    
    // 用於儲存 TradingView Widgets (避免重複建立導致記憶體洩漏)
    let screenerChartWidgets = [];
    let positionsChartWidgets = [];
    
    // 用於儲存篩選器的輪詢計時器
    let screenerPollTimer = null;

    // 用於暫存持倉資料 (供前端篩選排序用)
    let cachedPositionsData = [];

    let watchlistChartWidgets = [];
    let watchlistPollTimer = null;

    // 綁定 Tab 切換
    const navLinks = document.querySelectorAll('.nav-link');
    const views = document.querySelectorAll('.view-section');

    const codeInput = document.getElementById('ts-code-input');
    const exchangeBtn = document.getElementById('btn-exchange-code');

    if (exchangeBtn && codeInput) {
        exchangeBtn.addEventListener('click', () => {
            const codeVal = codeInput.value.trim();
            if (!codeVal) {
                alert("請輸入 Code");
                return;
            }

            const originalText = exchangeBtn.textContent;
            exchangeBtn.textContent = "處理中...";
            exchangeBtn.disabled = true;

            fetch('/api/manual_exchange', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ code: codeVal })
            })
            .then(r => r.json())
            .then(data => {
                if (data.status === 'success') {
                    alert("成功！Token 已更新並啟動自動刷新機制。");
                    codeInput.value = ""; // 清空
                } else {
                    alert("失敗: " + data.message);
                }
            })
            .catch(err => {
                alert("連線錯誤");
                console.error(err);
            })
            .finally(() => {
                exchangeBtn.textContent = originalText;
                exchangeBtn.disabled = false;
            });
        });
    }

    navLinks.forEach(link => {
        link.addEventListener('click', (e) => {
            e.preventDefault();
            const targetId = link.getAttribute('data-target');
            if (!targetId) return;

            // UI 切換
            navLinks.forEach(n => n.classList.remove('active'));
            link.classList.add('active');
            
            views.forEach(v => {
                v.classList.remove('active');
                v.style.display = 'none'; // 確保隱藏
            });
            
            const targetView = document.getElementById(targetId);
            if (targetView) {
                targetView.classList.add('active');
                targetView.style.display = 'block';
            }

            // 如果切換到持倉頁，自動載入資料
            if (targetId === 'view-positions') {
                loadAndRenderPositions();
            }
            if (targetId === 'view-watchlist') {
            loadAndRenderWatchlist();
        }
        });
    });

    // ============================================================
    // 2. 共用功能模組 (下單、圖表、觀察清單)
    // ============================================================

    /**
     * [功能] 綁定所有下單表單的事件 (金額計算、送出、加入觀察清單)
     * 使用 class 選擇器，因為我們現在有兩個下單面板
     */
    const orderForms = document.querySelectorAll('.common-order-form');
    
    orderForms.forEach(form => {
        const symbolDisplay = form.querySelector('.order-symbol-display');
        const symbolInput = form.querySelector('.order-symbol-input');
        const priceInput = form.querySelector('.order-price-input');
        const qtyInput = form.querySelector('.order-quantity');
        const amountDisplay = form.querySelector('.estimated-amount');
        const statusDiv = form.nextElementSibling; // .order-status-message
        const addWatchlistBtn = form.parentElement.querySelector('.add-watchlist-btn'); // 假設按鈕在 form 外面或裡面

        // A. 自動計算金額
        const calcAmount = () => {
            const p = parseFloat(priceInput.value);
            const q = parseInt(qtyInput.value);
            if (!isNaN(p) && !isNaN(q) && p > 0 && q > 0) {
                amountDisplay.textContent = `$ ${(p * q).toLocaleString('en-US', { minimumFractionDigits: 2 })}`;
            } else {
                amountDisplay.textContent = '$--';
            }
        };
        priceInput.addEventListener('input', calcAmount);
        qtyInput.addEventListener('input', calcAmount);

        // B. 送出訂單
        form.addEventListener('submit', (e) => {
            e.preventDefault();
            statusDiv.textContent = '送出中...';
            statusDiv.className = '';
            const priceTypeInput = form.querySelector('input[name="price_type"]:checked');
            const priceType = priceTypeInput ? priceTypeInput.value : 'market'; // 預設 market
            const orderData = {
                symbol: symbolInput.value,
                price: priceInput.value,
                quantity: qtyInput.value,
                type: form.querySelector('input[name="type"]:checked').value, // Buy/Sell
                order_type: priceType // (*** 新增：傳送 'market' 或 'limit' ***)
            };

            if (!orderData.symbol) {
                statusDiv.textContent = '錯誤：請先選擇股票';
                statusDiv.className = 'error';
                return;
            }

            fetch('/api/place_order', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(orderData)
            })
            .then(r => r.json())
            .then(res => {
                statusDiv.textContent = res.message;
                statusDiv.className = res.status === 'success' ? 'success' : 'error';
            })
            .catch(err => {
                statusDiv.textContent = '連線失敗';
                statusDiv.className = 'error';
            });
        });

        // C. 加入觀察清單 (如果按鈕存在)
        if (addWatchlistBtn) {
            addWatchlistBtn.addEventListener('click', () => {
                const sym = symbolInput.value;
                const prc = priceInput.value;
                // 這裡簡化處理，只傳基本資料，若需完整資料需擴充邏輯
                if (!sym) return alert("請先選擇股票");
                
                fetch('/api/add_watchlist', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ symbol: sym, price: prc })
                })
                .then(r => r.json())
                .then(res => alert(res.message));
            });
        }
    });

    /**
     * [功能] 填充 "當前活動頁面" 的下單面板
     */
    function populateActiveOrderPanel(symbol, price) {
        // 找出目前顯示的 View
        const activeView = document.querySelector('.view-section.active');
        if (!activeView) return;

        // 找到該 View 裡面的下單表單
        const form = activeView.querySelector('.common-order-form');
        if (!form) return;

        const symbolDisplay = form.querySelector('.order-symbol-display');
        const symbolInput = form.querySelector('.order-symbol-input');
        const priceInput = form.querySelector('.order-price-input');

        if (symbol) {
            symbolDisplay.textContent = symbol;
            symbolInput.value = symbol;
            // 只有當使用者沒在打字時才更新價格
            if (document.activeElement !== priceInput) {
                priceInput.value = parseFloat(price).toFixed(2);
                // 觸發 input 事件以重算金額
                priceInput.dispatchEvent(new Event('input'));
            }
        } else {
            symbolDisplay.textContent = '--';
            symbolInput.value = '';
            priceInput.value = '';
            priceInput.placeholder = '--';
        }
    }

    /**
     * [功能] 顯示圖表 (支援指定容器)
     * @param {string} symbol 股票代號
     * @param {string} containerId 容器 ID (例如 'multi-chart-container-screener')
     * @param {Array} widgetStore 用來存 widget 的陣列變數
     */
    function showChart(symbol, containerId, widgetStore) {
        const container = document.getElementById(containerId);
        if (!container) return;

        // 顯示容器
        // 假設 placeholder 是該 container 的前一個兄弟元素 (簡單處理)
        // 或者直接隱藏所有 placeholder class
        document.querySelectorAll('.chart-placeholder').forEach(el => el.style.display = 'none');
        container.style.display = 'grid';

        // 清除舊 Widgets
        while(widgetStore.length > 0) {
            const w = widgetStore.pop();
            if(w) w.remove();
        }
        
        // 清空並重建 DOM 結構 (確保乾淨)
        container.innerHTML = ''; 
        
        // 交易所判斷
        const getExchangeSymbol = (s) => {
            if (['AAPL', 'MSFT', 'GOOGL', 'NVDA', 'TSLA', 'AMD', 'AMZN', 'ELI'].includes(s)) return `NASDAQ:${s}`;
            if (['JPM', 'V'].includes(s)) return `NYSE:${s}`;
            return s; 
        }
        const tvSymbol = getExchangeSymbol(symbol);

        // 定義 4 個圖表設定
        const charts = [
            { label: '15 分', interval: '15' },
            { label: '日線', interval: 'D' },
            { label: '週線', interval: 'W' },
            { label: '月線', interval: 'M' }
        ];

        charts.forEach((cfg, index) => {
            // 建立外層 Cell
            const cell = document.createElement('div');
            cell.className = 'chart-cell';
            
            // 建立 Label
            const label = document.createElement('div');
            label.className = 'chart-label';
            label.textContent = cfg.label;
            cell.appendChild(label);

            // 建立 TradingView 容器 ID
            const divId = `${containerId}-tv-${index}`;
            const tvDiv = document.createElement('div');
            tvDiv.id = divId;
            cell.appendChild(tvDiv);

            container.appendChild(cell);

            // 建立 Widget
            const widget = new TradingView.widget({
                "container_id": divId,
                "symbol": tvSymbol,
                "interval": cfg.interval,
                "width": "100%", "height": "100%",
                "timezone": "Asia/Taipei",
                "theme": "light", "style": "1", "locale": "zh_TW",
                "details": true,
                "studies": ["MASimple@tv-basicstudies"],
                "hide_top_toolbar": true, "hide_side_toolbar": true,
                "withdateranges": false, "enable_publishing": false,
                "allow_symbol_change": false, "save_image": false, "autosize": true
            });
            widgetStore.push(widget);
        });
    }


    // ============================================================
    // 3. VIEW 1: 篩選器邏輯 (Screener Logic)
    // ============================================================

    const screenerForm = document.getElementById('filter-form');
    const screenerBody = document.getElementById('results-body');
    const screenerLoading = document.getElementById('loading-indicator');
    // ============================================================
    // (*** 新增：測試按鈕邏輯 ***)
    // ============================================================
    const debugBtn = document.getElementById('debug-test-btn');
    if (debugBtn) {
        debugBtn.addEventListener('click', () => {
            console.log("啟動測試模式：發送空篩選條件...");
            
            // 1. 清除舊結果 & 顯示 Loading
            screenerBody.innerHTML = '';
            screenerLoading.style.display = 'block';
            document.getElementById('multi-chart-container-screener').style.display = 'none';

            // 2. 發送 "空" 的篩選條件 (這樣後端所有 if 判斷都會跳過)
            fetch('/api/screen', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({}), // <--- 關鍵：傳送空物件
            })
            .then(r => r.ok ? r.json() : r.json().then(e => { throw new Error(e.error) }))
            .then(data => {
                screenerLoading.style.display = 'none';
                
                // 顯示結果
                if (data.length === 0) {
                    alert("測試結果：依然沒有股票！\n這代表問題出在 API 抓取 (資料為空或失敗)，而不是篩選邏輯。");
                } else {
                    // 為了讓您知道這是測試結果，可以跳個通知
                    console.log(`測試成功：共抓到 ${data.length} 支股票`);
                }
                renderScreenerTable(data);
            })
            .catch(err => {
                screenerLoading.style.display = 'none';
                screenerBody.innerHTML = `<tr><td colspan="5">錯誤：${err.message}</td></tr>`;
            });
        });
    }
    screenerForm.addEventListener('submit', (event) => {
        event.preventDefault();
        
        // 清除輪詢
        if (screenerPollTimer) {
            clearInterval(screenerPollTimer);
            screenerPollTimer = null;
        }

        // 收集表單
        const formData = new FormData(screenerForm);
        const filters = {};
        for (const [key, value] of formData.entries()) {
            if (value !== '') filters[key] = value;
        }

        screenerBody.innerHTML = '';
        screenerLoading.style.display = 'block';

        // 隱藏圖表
        document.getElementById('multi-chart-container-screener').style.display = 'none';

        fetch('/api/screen', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(filters),
        })
        .then(r => r.ok ? r.json() : r.json().then(e => { throw new Error(e.error) }))
        .then(data => {
            screenerLoading.style.display = 'none';
            renderScreenerTable(data);
        })
        .catch(err => {
            screenerLoading.style.display = 'none';
            screenerBody.innerHTML = `<tr><td colspan="5">錯誤：${err.message}</td></tr>`;
        });
    });

    function renderScreenerTable(stocks) {
        screenerBody.innerHTML = '';
        if (stocks.length === 0) {
            screenerBody.innerHTML = '<tr><td colspan="5">無符合結果</td></tr>';
            return;
        }

        stocks.forEach(stock => {
            const row = document.createElement('tr');
            row.id = `screener-row-${stock.symbol}`; // 唯一 ID
            row.innerHTML = `
                <td>${stock.symbol}</td>
                <td class="price-cell">${stock.price}</td>
                <td class="change-cell">${stock.change}</td>
                <td>${stock.volume}</td>
                <td>${stock.mid_band}</td>
            `;
            
            row.addEventListener('click', () => {
                // 呼叫共用函式
                showChart(stock.symbol, 'multi-chart-container-screener', screenerChartWidgets);
                populateActiveOrderPanel(stock.symbol, stock.price);
            });
            screenerBody.appendChild(row);
        });

        // 啟動輪詢 (僅針對 Screener)
        const symbols = stocks.map(s => s.symbol);
        updateScreenerPrices(symbols);
        screenerPollTimer = setInterval(() => updateScreenerPrices(symbols), 5000);
    }

    // 篩選器專用的價格更新 (包含閃爍特效)
    async function updateScreenerPrices(symbols) {
        if (!symbols.length) return;
        try {
            const res = await fetch('/api/get_quotes', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({symbols})
            });
            if (!res.ok) return;
            const quotes = await res.json();

            quotes.forEach(q => {
                const row = document.getElementById(`screener-row-${q.Symbol}`);
                if (row) {
                    const pCell = row.querySelector('.price-cell');
                    const cCell = row.querySelector('.change-cell');
                    const newP = parseFloat(q.Last);
                    
                    if (pCell) {
                        const oldP = parseFloat(pCell.textContent);
                        pCell.textContent = newP.toFixed(2);
                        cCell.textContent = `${(parseFloat(q.NetChangePct)).toFixed(2)}%`;
                        
                        // 閃爍
                        pCell.className = 'price-cell'; // reset
                        void pCell.offsetWidth;
                        if (newP > oldP) pCell.classList.add('flash-green');
                        else if (newP < oldP) pCell.classList.add('flash-red');
                        
                        // 如果該行是被選中的，順便更新下單面板
                        // (這裡可以加邏輯判斷是否選中，目前簡化略過)
                    }
                }
            });
        } catch (e) { console.error(e); }
    }


    // ============================================================
    // 4. VIEW 2: 持倉邏輯 (Positions Logic)
    // ============================================================

    const posFilterForm = document.getElementById('positions-filter-form');
    const posTableBody = document.getElementById('positions-body');
    const refreshPosBtn = document.getElementById('refresh-positions-btn');

    // 載入並處理
    function loadAndRenderPositions() {
        posTableBody.innerHTML = '<tr><td colspan="8">載入中...</td></tr>';
        
        fetch('/api/positions')
            .then(r => r.json())
            .then(data => {
                cachedPositionsData = data; // 存入快取
                applyPositionsFilterAndRender(); // 執行前端篩選渲染
            })
            .catch(e => {
                posTableBody.innerHTML = `<tr><td colspan="8">載入失敗</td></tr>`;
            });
    }

    // 綁定篩選/排序事件
    posFilterForm.addEventListener('submit', (e) => {
        e.preventDefault();
        applyPositionsFilterAndRender();
    });
    
    if(refreshPosBtn) {
        refreshPosBtn.addEventListener('click', (e) => {
            e.preventDefault();
            loadAndRenderPositions();
        });
    }

    // 核心：持倉的前端篩選與排序
    function applyPositionsFilterAndRender() {
        if (!cachedPositionsData.length) {
            posTableBody.innerHTML = '<tr><td colspan="8">無持倉資料</td></tr>';
            return;
        }

        let data = [...cachedPositionsData];

        // 1. 執行篩選 (Client-side Filtering)
        const filterPrev = document.getElementById('pos_filter_prev_below_mid')?.checked;
        const filterCurr = document.getElementById('pos_filter_curr_below_mid')?.checked;

        if (filterPrev) {
            // 昨日收盤 < 中軌 (PrevClose < MidBand)
            data = data.filter(p => p.PrevClose > 0 && p.MidBand > 0 && p.PrevClose < p.MidBand);
        }
        if (filterCurr) {
            // 當前價格 < 中軌 (Last < MidBand)
            data = data.filter(p => p.Last > 0 && p.MidBand > 0 && p.Last < p.MidBand);
        }

        // 2. 執行排序 (Client-side Sorting)
        const sortVal = document.getElementById('pos-sort-by').value;
        data.sort((a, b) => {
            if (sortVal === 'pnl_pct_desc') return b.UnrealizedProfitLossPercent - a.UnrealizedProfitLossPercent;
            if (sortVal === 'pnl_pct_asc') return a.UnrealizedProfitLossPercent - b.UnrealizedProfitLossPercent;
            if (sortVal === 'diff_mid_asc') return Math.abs(a.DiffFromMidPct) - Math.abs(b.DiffFromMidPct); // 絕對值越小越接近
            return 0;
        });

        // 3. 渲染
        posTableBody.innerHTML = '';
        if (data.length === 0) {
            posTableBody.innerHTML = '<tr><td colspan="8">無符合條件的持倉</td></tr>';
            return;
        }

        data.forEach(pos => {
            const row = document.createElement('tr');
            const pnlClass = pos.UnrealizedProfitLoss >= 0 ? 'green-text' : 'red-text'; // 需在CSS定義顏色
            
            row.innerHTML = `
                <td>${pos.Symbol}</td>
                <td>${pos.LongShort}</td>
                <td>${pos.Quantity}</td>
                <td>${pos.AveragePrice.toFixed(2)}</td>
                <td>${pos.Last.toFixed(2)}</td>
                <td style="font-weight:bold; color:${pos.UnrealizedProfitLoss>=0?'#28a745':'#dc3545'}">
                    ${pos.UnrealizedProfitLossPercent.toFixed(2)}%
                </td>
                <td>${pos.MidBand ? pos.MidBand.toFixed(2) : '--'}</td>
                <td>${pos.DiffFromMidPct ? pos.DiffFromMidPct.toFixed(2) : '--'}%</td>
            `;

            // 點擊事件
            row.addEventListener('click', () => {
                populateActiveOrderPanel(pos.Symbol, pos.Last);
                showChart(pos.Symbol, 'multi-chart-container-positions', positionsChartWidgets);
            });

            posTableBody.appendChild(row);
        });
    }

    // ============================================================
    // 5. VIEW 3: 觀察清單邏輯 (Watchlist Logic)
    // ============================================================

    const watchlistBody = document.getElementById('watchlist-body');
    const refreshWatchlistBtn = document.getElementById('refresh-watchlist-btn');
    
    // Modal 元素
    const modal = document.getElementById('info-modal');
    const closeModalSpan = document.querySelector('.close-modal');
    
    // 關閉 Modal 事件
    if (closeModalSpan) {
        closeModalSpan.onclick = function() { modal.style.display = "none"; }
    }
    window.onclick = function(event) {
        if (event.target == modal) { modal.style.display = "none"; }
    }

    if (refreshWatchlistBtn) {
        refreshWatchlistBtn.addEventListener('click', loadAndRenderWatchlist);
    }

    function loadAndRenderWatchlist() {
        watchlistBody.innerHTML = '<tr><td colspan="5">載入中...</td></tr>';
        
        fetch('/api/get_watchlist')
            .then(r => r.json())
            .then(data => {
                renderWatchlistTable(data);
            })
            .catch(e => {
                watchlistBody.innerHTML = '<tr><td colspan="5">載入失敗</td></tr>';
            });
    }

    function renderWatchlistTable(stocks) {
        watchlistBody.innerHTML = '';
        if (!stocks || stocks.length === 0) {
            watchlistBody.innerHTML = '<tr><td colspan="5">清單為空</td></tr>';
            return;
        }

        stocks.forEach(stock => {
            const row = document.createElement('tr');
            row.id = `watchlist-row-${stock.symbol}`;
            
            // (*** 修改這裡：表格顯示 "最新" 中軌 ***)
            // 使用我們剛在後端新增的 latest_mid_band 欄位
            const latestMidDisplay = stock.latest_mid_band ? parseFloat(stock.latest_mid_band).toFixed(2) : '--';

            row.innerHTML = `
                <td>${stock.symbol}</td>
                <td class="wl-price">${stock.price}</td>
                <td class="wl-change">${stock.change}</td>
                <td class="wl-volume">--</td>
                <td>${latestMidDisplay}</td>  `;

            row.addEventListener('click', () => {
                const currentPrice = row.querySelector('.wl-price').textContent;
                populateActiveOrderPanel(stock.symbol, currentPrice);
                showChart(stock.symbol, 'multi-chart-container-watchlist', watchlistChartWidgets);

                // (*** 這裡不需要改 ***)
                // showSavedDataModal 會讀取 stock.mid_band (這是 json 裡的舊資料)
                showSavedDataModal(stock);
            });

            watchlistBody.appendChild(row);
        });

        // 啟動輪詢 (更新 Watchlist 的現價)
        const symbols = stocks.map(s => s.symbol);
        if (watchlistPollTimer) clearInterval(watchlistPollTimer);
        updateWatchlistPrices(symbols); // 立即執行一次
        watchlistPollTimer = setInterval(() => updateWatchlistPrices(symbols), 5000);
    }

    // 顯示 Modal
    function showSavedDataModal(stock) {
        document.getElementById('modal-symbol').textContent = stock.symbol;
        document.getElementById('modal-time').textContent = stock.timestamp || '--';
        
        document.getElementById('modal-saved-price').textContent = stock.price;
        document.getElementById('modal-saved-change').textContent = stock.change;
        document.getElementById('modal-saved-mid').textContent = stock.mid_band;
        
        modal.style.display = "block";
    }

    // Watchlist 專用的價格輪詢
    async function updateWatchlistPrices(symbols) {
        if (!symbols.length) return;
        try {
            const res = await fetch('/api/get_quotes', {
                method: 'POST',
                headers: {'Content-Type': 'application/json'},
                body: JSON.stringify({symbols})
            });
            if (!res.ok) return;
            const quotes = await res.json();

            quotes.forEach(q => {
                const row = document.getElementById(`watchlist-row-${q.Symbol}`);
                if (row) {
                    const pCell = row.querySelector('.wl-price');
                    const cCell = row.querySelector('.wl-change');
                    const vCell = row.querySelector('.wl-volume');
                    const newP = parseFloat(q.Last);

                    if (pCell) {
                        const oldP = parseFloat(pCell.textContent);
                        pCell.textContent = newP.toFixed(2);
                        cCell.textContent = `${(parseFloat(q.NetChangePct)).toFixed(2)}%`;
                        
                        // 格式化成交量 (例如 12000 -> 12k)
                        const vol = parseInt(q.Volume);
                        vCell.textContent = vol > 1000 ? `${Math.floor(vol/1000)}k` : vol;

                        // 閃爍特效
                        pCell.className = 'wl-price'; // reset
                        void pCell.offsetWidth;
                        if (newP > oldP) pCell.classList.add('flash-green');
                        else if (newP < oldP) pCell.classList.add('flash-red');
                    }
                }
            });
        } catch (e) { console.error(e); }
    }

});