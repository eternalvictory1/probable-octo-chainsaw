// 轻量原生高分屏 K 线图组件（含 MA5 / MA10 均线、成交量柱状图、十字准星与双主题自适应）

function createKlineChart(container, history, options = {}) {
  if (!container || !history || !history.length) {
    if (container) container.innerHTML = '<p class="empty">暂无足够的日线数据绘制 K 线图</p>';
    return { destroy() {}, setSelectedDate() {} };
  }

  container.innerHTML = `
    <div class="kline-stage">
      <div class="kline-legend" id="kline-legend"></div>
      <canvas class="kline-canvas" aria-label="个股 K 线与成交量走势图"></canvas>
      <div class="kline-tooltip" hidden></div>
    </div>
  `;

  const stage = container.querySelector(".kline-stage");
  const legendEl = container.querySelector("#kline-legend");
  const canvas = container.querySelector(".kline-canvas");
  const tooltip = container.querySelector(".kline-tooltip");
  const ctx = canvas.getContext("2d");

  let hoverIndex = -1;
  let selectedDate = options.selectedDate || "";
  let layout = null;

  const fmtVol = (v) => `${(v / 1000000).toFixed(2)} 万手`;
  const fmtMa = (v) => (v === null || v === undefined ? "-" : Number(v).toFixed(2));

  function readColors() {
    const cs = getComputedStyle(document.documentElement);
    const get = (name, fallback) => cs.getPropertyValue(name).trim() || fallback;
    return {
      up: get("--up", "#d93025"),
      down: get("--down", "#129654"),
      flat: get("--flat", "#64748b"),
      text: get("--text", "#0f172a"),
      muted: get("--text-muted", "#64748b"),
      border: get("--border", "#e2e8f0"),
      accent: get("--accent", "#2563eb"),
      accentSoft: get("--accent-soft", "rgba(37,99,235,0.12)"),
      ma5: "#f59e0b",
      ma10: "#3b82f6",
    };
  }

  function updateLegend(idx) {
    const item = history[idx >= 0 ? idx : history.length - 1];
    const pctText = `${item.change_pct >= 0 ? "+" : ""}${item.change_pct.toFixed(2)}%`;
    const cls = item.change_pct > 0 ? "up" : item.change_pct < 0 ? "down" : "flat";
    legendEl.innerHTML = `
      <span class="kline-legend-group">
        <span class="legend-dot up-dot"></span>涨
        <span class="legend-dot down-dot"></span>跌
        <span class="legend-line ma5-line"></span>MA5: <strong>${fmtMa(item.ma5)}</strong>
        <span class="legend-line ma10-line"></span>MA10: <strong>${fmtMa(item.ma10)}</strong>
      </span>
      <span class="kline-legend-ohlc">
        <span>${escapeHtml(item.trade_date)}</span>
        <span>开 <b>${item.open.toFixed(2)}</b></span>
        <span>高 <b>${item.high.toFixed(2)}</b></span>
        <span>低 <b>${item.low.toFixed(2)}</b></span>
        <span>收 <b class="${cls}">${item.close.toFixed(2)} (${pctText})</b></span>
      </span>
    `;
  }

  function draw() {
    const rect = stage.getBoundingClientRect();
    const width = Math.max(220, Math.floor(rect.width));
    const height = width < 560 ? 310 : Math.max(345, Math.min(620, window.innerHeight - 405));
    const dpr = Math.min(window.devicePixelRatio || 1, 2);

    canvas.width = width * dpr;
    canvas.height = height * dpr;
    canvas.style.width = `${width}px`;
    canvas.style.height = `${height}px`;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, width, height);

    const colors = readColors();
    const pad = { left: 56, right: 16, top: 14, bottom: 26 };
    const plotW = width - pad.left - pad.right;
    const plotH = height - pad.top - pad.bottom;
    const priceH = Math.floor(plotH * 0.68);
    const gapH = 18;
    const volTop = pad.top + priceH + gapH;
    const volH = Math.max(36, plotH - priceH - gapH);

    // 价格范围（囊括高低价与均线，上下各留 6% 呼吸空间）
    let minP = Infinity;
    let maxP = -Infinity;
    let maxVol = 0;
    for (const h of history) {
      minP = Math.min(minP, h.low, h.ma5 ?? h.low, h.ma10 ?? h.low);
      maxP = Math.max(maxP, h.high, h.ma5 ?? h.high, h.ma10 ?? h.high);
      maxVol = Math.max(maxVol, h.volume || 0);
    }
    const spanP = Math.max(maxP - minP, minP * 0.02, 0.1);
    minP -= spanP * 0.06;
    maxP += spanP * 0.06;
    maxVol = Math.max(maxVol, 1);

    const n = history.length;
    const stepX = plotW / n;
    const candleW = Math.max(2, Math.min(14, stepX * 0.62));
    const xOf = (i) => pad.left + stepX * (i + 0.5);
    const yOfPrice = (p) => pad.top + ((maxP - p) / (maxP - minP)) * priceH;
    const yOfVol = (v) => volTop + volH - (v / maxVol) * volH;

    layout = { pad, plotW, priceH, volTop, volH, stepX, xOf, yOfPrice, width, height };

    // 1. 背景网格与价格刻度
    ctx.font = '11px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace';
    ctx.textBaseline = "middle";
    const gridRows = 4;
    for (let g = 0; g <= gridRows; g++) {
      const y = Math.round(pad.top + (priceH * g) / gridRows) + 0.5;
      const val = maxP - ((maxP - minP) * g) / gridRows;
      ctx.strokeStyle = colors.border;
      ctx.lineWidth = 1;
      ctx.setLineDash(g === gridRows ? [] : [3, 3]);
      ctx.beginPath();
      ctx.moveTo(pad.left, y);
      ctx.lineTo(width - pad.right, y);
      ctx.stroke();

      ctx.fillStyle = colors.muted;
      ctx.textAlign = "right";
      ctx.fillText(val.toFixed(2), pad.left - 8, y);
    }
    ctx.setLineDash([]);

    // 成交量区顶部分隔线与标签
    ctx.strokeStyle = colors.border;
    ctx.beginPath();
    ctx.moveTo(pad.left, volTop - 4.5);
    ctx.lineTo(width - pad.right, volTop - 4.5);
    ctx.stroke();
    ctx.fillStyle = colors.muted;
    ctx.textAlign = "left";
    ctx.fillText("成交量", pad.left, volTop + 6);
    ctx.textAlign = "right";
    ctx.fillText(`${(maxVol / 1000000).toFixed(1)}万`, pad.left - 8, volTop + 6);

    // 2. 选中/悬停列高亮背景
    const activeIdx = hoverIndex >= 0
      ? hoverIndex
      : history.findIndex((item) => item.trade_date === selectedDate);
    if (activeIdx >= 0) {
      const ax = xOf(activeIdx);
      ctx.fillStyle = colors.accentSoft;
      ctx.fillRect(ax - stepX * 0.45, pad.top, stepX * 0.9, volTop + volH - pad.top);
    }

    // 3. 逐日绘制 K 线蜡烛与成交量柱
    for (let i = 0; i < n; i++) {
      const h = history[i];
      const cx = xOf(i);
      const isUp = h.close >= h.open;
      const color = h.close === h.open && h.change_pct < 0 ? colors.down : isUp ? colors.up : colors.down;

      // 影线
      ctx.strokeStyle = color;
      ctx.lineWidth = 1.2;
      ctx.beginPath();
      ctx.moveTo(cx, yOfPrice(h.high));
      ctx.lineTo(cx, yOfPrice(h.low));
      ctx.stroke();

      // 实体
      const yOpen = yOfPrice(h.open);
      const yClose = yOfPrice(h.close);
      const bodyTop = Math.min(yOpen, yClose);
      const bodyH = Math.max(1.5, Math.abs(yClose - yOpen));
      ctx.fillStyle = color;
      ctx.fillRect(cx - candleW / 2, bodyTop, candleW, bodyH);

      // 成交量柱
      const vy = yOfVol(h.volume || 0);
      ctx.globalAlpha = i === activeIdx ? 0.95 : 0.58;
      ctx.fillRect(cx - candleW / 2, vy, candleW, Math.max(1, volTop + volH - vy));
      ctx.globalAlpha = 1;
    }

    // 4. 绘制 MA5 / MA10 均线
    function drawMA(key, strokeColor) {
      ctx.strokeStyle = strokeColor;
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      let started = false;
      for (let i = 0; i < n; i++) {
        const val = history[i][key];
        if (val === null || val === undefined) {
          started = false;
          continue;
        }
        const x = xOf(i);
        const y = yOfPrice(val);
        if (!started) {
          ctx.moveTo(x, y);
          started = true;
        } else {
          ctx.lineTo(x, y);
        }
      }
      ctx.stroke();
    }
    drawMA("ma5", colors.ma5);
    drawMA("ma10", colors.ma10);

    // 5. 底部均匀稀疏日期刻度
    const tickCount = Math.min(n, width < 560 ? 4 : 6);
    ctx.fillStyle = colors.muted;
    ctx.textAlign = "center";
    ctx.textBaseline = "top";
    for (let t = 0; t < tickCount; t++) {
      const idx = tickCount === 1 ? 0 : Math.round((t * (n - 1)) / (tickCount - 1));
      const label = history[idx].trade_date.slice(5);
      const x = Math.min(width - pad.right - 18, Math.max(pad.left + 18, xOf(idx)));
      ctx.fillText(label, x, volTop + volH + 7);
    }

    // 6. 悬停十字准星
    if (hoverIndex >= 0 && hoverIndex < n) {
      const item = history[hoverIndex];
      const cx = xOf(hoverIndex);
      const cy = yOfPrice(item.close);
      ctx.strokeStyle = colors.muted;
      ctx.lineWidth = 1;
      ctx.setLineDash([4, 4]);
      ctx.beginPath();
      ctx.moveTo(cx, pad.top);
      ctx.lineTo(cx, volTop + volH);
      ctx.moveTo(pad.left, cy);
      ctx.lineTo(width - pad.right, cy);
      ctx.stroke();
      ctx.setLineDash([]);
    }

    updateLegend(activeIdx);
  }

  function showTooltip(idx) {
    const item = history[idx];
    if (!item || !layout) return;
    const pctText = `${item.change_pct >= 0 ? "+" : ""}${item.change_pct.toFixed(2)}%`;
    const cls = item.change_pct > 0 ? "up" : item.change_pct < 0 ? "down" : "flat";
    tooltip.innerHTML = `
      <div class="kline-tip-date">${escapeHtml(item.trade_date)} <span class="${cls}">${pctText}</span></div>
      <div class="kline-tip-grid">
        <span>开盘</span><b>${item.open.toFixed(2)}</b>
        <span>最高</span><b>${item.high.toFixed(2)}</b>
        <span>最低</span><b>${item.low.toFixed(2)}</b>
        <span>收盘</span><b class="${cls}">${item.close.toFixed(2)}</b>
        <span>成交量</span><b>${fmtVol(item.volume)}</b>
        <span>MA5 / 10</span><b>${fmtMa(item.ma5)} / ${fmtMa(item.ma10)}</b>
      </div>
      <div class="kline-tip-hint">点击该 K 线可切换至明细并定位当日</div>
    `;
    tooltip.hidden = false;

    const cx = layout.xOf(idx);
    const tipW = tooltip.offsetWidth || 180;
    const placeLeft = cx + tipW + 24 > layout.width;
    const left = placeLeft ? Math.max(8, cx - tipW - 14) : Math.min(layout.width - tipW - 8, cx + 14);
    tooltip.style.left = `${left}px`;
    tooltip.style.top = `${Math.max(38, layout.pad.top + 32)}px`;
  }

  function indexFromClientX(clientX) {
    if (!layout) return -1;
    const rect = canvas.getBoundingClientRect();
    const x = clientX - rect.left;
    if (x < layout.pad.left || x > layout.width - layout.pad.right) return -1;
    const idx = Math.floor((x - layout.pad.left) / layout.stepX);
    return Math.max(0, Math.min(history.length - 1, idx));
  }

  function handlePointerMove(e) {
    const idx = indexFromClientX(e.clientX);
    if (idx !== hoverIndex) {
      hoverIndex = idx;
      draw();
    }
    if (idx >= 0) showTooltip(idx);
    else tooltip.hidden = true;
  }

  function handlePointerLeave() {
    hoverIndex = -1;
    tooltip.hidden = true;
    draw();
  }

  function handleClick(e) {
    const idx = indexFromClientX(e.clientX);
    if (idx >= 0 && typeof options.onSelectDate === "function") {
      selectedDate = history[idx].trade_date;
      options.onSelectDate(selectedDate);
    }
  }

  canvas.addEventListener("pointermove", handlePointerMove);
  canvas.addEventListener("pointerleave", handlePointerLeave);
  canvas.addEventListener("click", handleClick);

  const resizeObserver = new ResizeObserver(() => draw());
  resizeObserver.observe(stage);
  window.addEventListener("resize", draw);

  const themeObserver = new MutationObserver(() => draw());
  themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

  draw();

  return {
    setSelectedDate(dateStr) {
      selectedDate = dateStr || "";
      draw();
    },
    destroy() {
      canvas.removeEventListener("pointermove", handlePointerMove);
      canvas.removeEventListener("pointerleave", handlePointerLeave);
      canvas.removeEventListener("click", handleClick);
      resizeObserver.disconnect();
      window.removeEventListener("resize", draw);
      themeObserver.disconnect();
    },
  };
}
