document.addEventListener('DOMContentLoaded', () => {

    // --- 1. 取得所有 DOM 元素 ---
    const filterForm = document.getElementById('filter-form');
    const resultsBody = document.getElementById('results-body');
    const loadingIndicator = document.getElementById('loading-indicator');
    
    const chartPlaceholder = document.getElementById('chart-placeholder');
    const multiChartContainer = document.getElementById('multi-chart-container');
    
    const orderForm = document.getElementById('order-form');
    const orderSymbolDisplay = document.getElementById('order-symbol-display');
    const orderSymbolInput = document.getElementById('order-symbol-input');
    const orderPriceInput = document.getElementById('order-price-input');
    const orderStatusMessage = document.getElementById('order-status-message');

    // (*** 1. 新增：取得 "數量" 和 "預估金額" 欄位 ***)
    const orderQuantityInput = document.getElementById('order-quantity');
    const orderEstimatedAmount = document.getElementById('order-estimated-amount');

    // --- 2. 全域變數 ---
    let currentChartWidgets = [];
    let priceUpdateTimer = null; 

    // --- (*** 2. 新增：計算金額的核心函式 ***) ---
    function updateEstimatedAmount() {
        const price = parseFloat(orderPriceInput.value);
        const quantity = parseInt(orderQuantityInput.value);

        // 檢查價格和數量是否都是有效的正數
        if (!isNaN(price) && !isNaN(quantity) && price > 0 && quantity > 0) {
            const amount = price * quantity;
            // 格式化為貨幣 (例如: $ 10,000.00)
            orderEstimatedAmount.textContent = `${amount.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
        } else {
            // 如果輸入無效 (例如空白)，則顯示預設值
            orderEstimatedAmount.textContent = '--';
        }
    }

    // --- (*** 3. 新增：綁定事件監聽器 ***) ---
    // 當使用者 "手動" 輸入價格或数量時，立即重新計算
    orderPriceInput.addEventListener('input', updateEstimatedAmount);
    orderQuantityInput.addEventListener('input', updateEstimatedAmount);

    // --- 4. 提交 "篩選" 表單的事件 ---
    filterForm.addEventListener('submit', (event) => {
        // ... (此函式不變) ...
        event.preventDefault(); 
        if (priceUpdateTimer) {
            clearInterval(priceUpdateTimer);
            priceUpdateTimer = null;
        }
        const formData = new FormData(filterForm);
        const filters = {};
        for (const [key, value] of formData.entries()) {
            if (value !== '') {
                filters[key] = value;
            }
        }
        console.log("正在發送篩選條件到後端:", filters);
        resultsBody.innerHTML = '';
        loadingIndicator.style.display = 'block';
        if (currentChartWidgets.length > 0) {
            currentChartWidgets.forEach(widget => {
                if (widget) widget.remove();
            });
            currentChartWidgets = [];
        }
        multiChartContainer.style.display = 'none';
        chartPlaceholder.style.display = 'block';
        fetch('/api/screen', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(filters),
        })
        .then(response => {
            if (!response.ok) {
                 return response.json().then(err => { 
                     throw new Error(err.error || `HTTP 錯誤 ${response.status}`);
                 });
            }
            return response.json();
        })
        .then(data => {
            loadingIndicator.style.display = 'none';
            renderResults(data); 
        })
        .catch(error => {
            console.error('Fetch error:', error);
            loadingIndicator.style.display = 'none';
            resultsBody.innerHTML = `<tr><td colspan="4">錯誤：${error.message}</td></tr>`;
        });
    });

    // --- 5. 提交 "下單" 表單的事件 ---
    orderForm.addEventListener('submit', (event) => {
        // ... (此函式不變) ...
        event.preventDefault(); 
        orderStatusMessage.textContent = '正在送出訂單...';
        orderStatusMessage.className = '';
        orderStatusMessage.classList.add('success');
        const orderData = {
            symbol: orderSymbolInput.value,
            quantity: orderQuantityInput.value, // (*** 修正：從新變數取得 ***)
            type: document.querySelector('input[name="type"]:checked').value,
            price: orderPriceInput.value
        };
        if (!orderData.symbol) {
            orderStatusMessage.textContent = '錯誤：請先選擇一支股票';
            orderStatusMessage.className = 'error';
            return;
        }
        console.log("正在送出委託:", orderData);
        fetch('/api/place_order', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(orderData)
        })
        .then(response => response.json())
        .then(data => {
            if (data.status === 'success') {
                orderStatusMessage.textContent = data.message;
                orderStatusMessage.className = 'success';
            } else {
                orderStatusMessage.textContent = `錯誤：${data.message}`;
                orderStatusMessage.className = 'error';
            }
        })
        .catch(error => {
            console.error('下單失敗:', error);
            orderStatusMessage.textContent = '錯誤：無法連接到伺服器';
            orderStatusMessage.className = 'error';
        });
    });


    /**
     * [功能] 渲染表格 (*** 不變 ***)
     */
    function renderResults(stocks) {
        // ... (此函式不變) ...
        resultsBody.innerHTML = '';
        if (stocks.length === 0) {
            resultsBody.innerHTML = '<tr><td colspan="4">找不到符合條件的股票。</td></tr>';
            return;
        }
        const currentOrderSymbol = orderSymbolInput.value;
        let isOrderPanelPopulated = false;
        stocks.forEach(stock => {
            const row = document.createElement('tr');
            row.id = `row-${stock.symbol}`;
            row.innerHTML = `
                <td>${stock.symbol}</td>
                <td id="price-${stock.symbol}">${stock.price}</td>
                <td id="change-${stock.symbol}">${stock.change}</td>
                <td id="volume-${stock.symbol}">${stock.volume}</td>
            `;
            row.addEventListener('click', () => {
                showTradingViewChart(stock.symbol);
                populateOrderPanel(stock.symbol, stock.price);
            });
            resultsBody.appendChild(row);
            if (stock.symbol === currentOrderSymbol) {
                isOrderPanelPopulated = true;
            }
        });
        if (!isOrderPanelPopulated) {
            populateOrderPanel(null, null);
        }
        const symbolsInTable = stocks.map(s => s.symbol);
        if (priceUpdateTimer) clearInterval(priceUpdateTimer);
        updatePrices(symbolsInTable);
        priceUpdateTimer = setInterval(() => {
            updatePrices(symbolsInTable);
        }, 5000); 
    }

    /**
     * [功能] 填充下單面板 (*** 4. 更新：加入 updateEstimatedAmount() ***)
     */
    function populateOrderPanel(symbol, price) {
        if (symbol) {
            orderSymbolDisplay.textContent = symbol;
            orderSymbolInput.value = symbol;
            
            if (document.activeElement !== orderPriceInput) {
                orderPriceInput.value = parseFloat(price).toFixed(2);
            }
        } else {
            // 清空面板
            orderSymbolDisplay.textContent = '--';
            orderSymbolInput.value = '';
            orderPriceInput.value = '';
            orderPriceInput.placeholder = '--';
        }
        
        // (*** 新增 ***)
        // 不論是填充還是清空，都觸發一次金額計算
        updateEstimatedAmount();
    }


    /**
     * [功能] 輪詢以更新價格 (*** 5. 更新：加入 updateEstimatedAmount() ***)
     */
    async function updatePrices(symbols) {
        if (symbols.length === 0) return;
        
        try {
            const response = await fetch('/api/get_quotes', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ symbols: symbols }),
            });
            
            if (!response.ok) return;
            const quotes = await response.json();
            const currentOrderSymbol = orderSymbolInput.value;

            quotes.forEach(quote => {
                const symbol = quote.Symbol;
                const newPrice = parseFloat(quote.Last);
                const newChangePct = parseFloat(quote.NetChangePct) * 100;

                const priceCell = document.getElementById(`price-${symbol}`);
                const changeCell = document.getElementById(`change-${symbol}`);

                if (priceCell && changeCell) {
                    const oldPrice = parseFloat(priceCell.textContent);
                    priceCell.textContent = newPrice.toFixed(2);
                    changeCell.textContent = `${newChangePct.toFixed(2)}%`;
                    
                    if (symbol === currentOrderSymbol) {
                        if (document.activeElement !== orderPriceInput) {
                            orderPriceInput.value = newPrice.toFixed(2);
                            // (*** 新增 ***)
                            // 只有在 "自動" 更新價格時才觸發計算
                            updateEstimatedAmount();
                        }
                    }

                    // 閃爍效果 (不變)
                    priceCell.classList.remove('flash-green', 'flash-red');
                    changeCell.classList.remove('flash-green', 'flash-red');
                    void priceCell.offsetWidth; 
                    if (newPrice > oldPrice) {
                        priceCell.classList.add('flash-green');
                        changeCell.classList.add('flash-green');
                    } else if (newPrice < oldPrice) {
                        priceCell.classList.add('flash-red');
                        changeCell.classList.add('flash-red');
                    }
                }
            });
        } catch (error) {
            console.error("價格輪詢失敗:", error);
        }
    }

    /**
     * [功能] 顯示 TradingView 圖表 (*** 不變 ***)
     */
    function showTradingViewChart(symbol) {
        // ... (此函式不變) ...
        console.log(`正在顯示 4 張圖表: ${symbol}`);
        chartPlaceholder.style.display = 'none';
        multiChartContainer.style.display = 'grid';
        currentChartWidgets.forEach(widget => {
            if (widget) {
                widget.remove();
            }
        });
        currentChartWidgets = [];
        const getExchangeSymbol = (symbol) => {
            if (['AAPL', 'MSFT', 'GOOGL', 'NVDA', 'TSLA', 'AMD', 'AMZN', 'ELI'].includes(symbol)) {
                return `NASDAQ:${symbol}`;
            }
            if (['JPM', 'V'].includes(symbol)) {
                return `NYSE:${symbol}`;
            }
            return symbol; 
        }
        const tradingViewSymbol = getExchangeSymbol(symbol);
        const chartConfigs = [
            { id: 'tv-chart-1m', interval: '1' },
            { id: 'tv-chart-30m', interval: '30' },
            { id: 'tv-chart-1h', interval: '60' },
            { id: 'tv-chart-1d', interval: 'D' }
        ];
        chartConfigs.forEach(config => {
            const widget = new TradingView.widget({
                "container_id": config.id,
                "symbol": tradingViewSymbol,
                "interval": config.interval,
                "width": "100%",
                "height": "100%",
                "timezone": "Etc/UTC",
                "theme": "light",
                "style": "1",
                "locale": "zh_TW",
                "hide_top_toolbar": true,
                "hide_side_toolbar": true,
                "withdateranges": false,
                "enable_publishing": false,
                "allow_symbol_change": false,
                "save_image": false,
                "autosize": true
            });
            currentChartWidgets.push(widget);
        });
    }
});