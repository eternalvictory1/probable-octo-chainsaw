// 详情页逻辑：个股概览、利好/利空指数快览、K 线 ↔ 交易明细互转与可折叠实时新闻

const pageParams = new URLSearchParams(location.search);
const symbol = pageParams.get("symbol");
const DEFAULT_NEWS_VISIBLE = 3;

const box = document.getElementById("detail");
const SENTIMENT_META = {
  positive: { text: "利好", cls: "up" },
  neutral: { text: "中性", cls: "flat" },
  negative: { text: "利空", cls: "down" },
};

const state = {
  days: Math.min(60, Math.max(10, Number(pageParams.get("days")) || 30)),
  view: "kline",          // "kline" | "table"
  selectedDate: "",
  history: [],
  stock: null,
  sentiment: null,
  newsFilter: "all",      // "all" | "positive" | "neutral" | "negative"
  newsExpanded: false,
  klineChart: null,
  detailVersion: 0,
  sentimentVersion: 0,
  trendVersion: 0,
  agentVersion: 0,
};

// 点击后才读取收盘快照。收起弹窗和切换 K 线周期都保留当前会话。
const agentDialog = document.getElementById("agent-dialog");
const agentPanel = document.getElementById("agent");
const agentLoading = document.getElementById("agent-loading");
const agentRetry = document.getElementById("retry-agent");

function resetAgent() {
  state.agentVersion++;
  window.reviewChat?.reset();
  agentPanel.hidden = true;
  if (agentDialog.open) openAgent();
}

async function openAgent() {
  if (!agentDialog.open) agentDialog.showModal();
  if (!agentPanel.hidden) {
    document.getElementById("question").focus();
    return;
  }
  const version = ++state.agentVersion;
  agentRetry.hidden = true;
  agentLoading.hidden = false;
  agentLoading.textContent = "正在核对最近收盘日和可用证据…";
  try {
    if (!window.reviewChat) throw new Error("问答组件未加载，请刷新页面。");
    const response = await fetch("/api/review/" + encodeURIComponent(symbol) + "?mode=latest", { cache: "no-store" });
    const data = await response.json();
    if (version !== state.agentVersion) return;
    if (!response.ok || data.symbol !== symbol) throw new Error(data.detail || "未取得这只股票的复盘数据。");
    window.reviewChat.open(data, "latest");
    agentPanel.hidden = false;
    agentLoading.hidden = true;
    if (agentDialog.open) document.getElementById("question").focus();
  } catch (err) {
    if (version !== state.agentVersion) return;
    agentLoading.textContent = err.message;
    agentRetry.hidden = false;
  }
}

document.getElementById("close-agent").onclick = () => agentDialog.close();
agentRetry.onclick = resetAgent;
document.getElementById("full-review").href = "/review/?symbol=" + encodeURIComponent(symbol);

function formatVolume(value) {
  return (value / 1000000).toFixed(2) + " 万手";
}

function summaryClass(summary) {
  if (summary === "偏多") return "up";
  if (summary === "偏空") return "down";
  return "flat";
}

function safeExternalUrl(url) {
  return typeof url === "string" && /^https?:\/\//i.test(url) ? url : "";
}

function destroyChart() {
  if (state.klineChart) {
    state.klineChart.destroy();
    state.klineChart = null;
  }
}

function computeRangeMetrics(history) {
  if (!history.length) return null;
  const maxHigh = Math.max(...history.map((h) => h.high));
  const minLow = Math.min(...history.map((h) => h.low));
  const firstOpen = history[0].open;
  const lastClose = history[history.length - 1].close;
  const periodPct = firstOpen > 0 ? ((lastClose - firstOpen) / firstOpen) * 100 : 0;
  const avgVol = history.reduce((sum, h) => sum + (h.volume || 0), 0) / history.length;
  return { maxHigh, minLow, periodPct, avgVol };
}

// ==================== 舆情指数快览 + 可折叠实时新闻 ====================

function renderSentimentKpis(data) {
  const kpiBox = document.getElementById("sentiment-kpis");
  if (!kpiBox) return;
  const counts = data.counts || { positive: 0, neutral: 0, negative: 0 };
  const total = data.total || 0;
  const posPct = total ? Math.round((counts.positive / total) * 100) : 0;
  const negPct = total ? Math.round((counts.negative / total) * 100) : 0;
  const neuPct = total ? Math.max(0, 100 - posPct - negPct) : 100;

  kpiBox.innerHTML = `
    <div class="kpi-card kpi-positive">
      <div class="kpi-top">
        <span class="card-label">利好指数</span>
        <span class="badge up">利好 ${counts.positive} 条</span>
      </div>
      <div class="kpi-value up">${posPct}<small>%</small></div>
      <span class="muted-text">近 ${total} 条公开资讯中偏利好占比</span>
    </div>
    <div class="kpi-card kpi-negative">
      <div class="kpi-top">
        <span class="card-label">利空指数</span>
        <span class="badge down">利空 ${counts.negative} 条</span>
      </div>
      <div class="kpi-value down">${negPct}<small>%</small></div>
      <span class="muted-text">中性 ${counts.neutral} 条（${neuPct}%）</span>
    </div>
    <div class="kpi-card kpi-summary">
      <div class="kpi-top">
        <span class="card-label">综合情绪指数</span>
        <span class="badge ${summaryClass(data.summary)}">${escapeHtml(data.summary || "中性")}</span>
      </div>
      <div class="kpi-value ${summaryClass(data.summary)}">${Number(data.score).toFixed(1)}<small>/100</small></div>
      <div class="sentiment-bar" aria-label="利好中性利空占比">
        <span class="bar-pos" style="width:${posPct}%"></span>
        <span class="bar-neu" style="width:${neuPct}%"></span>
        <span class="bar-neg" style="width:${negPct}%"></span>
      </div>
    </div>
  `;
}

function renderNewsPanel(stockCode) {
  const panel = document.getElementById("news-panel");
  const data = state.sentiment;
  if (!panel || !data) return;

  const counts = data.counts || { positive: 0, neutral: 0, negative: 0 };
  const allNews = data.news || [];
  const filtered = state.newsFilter === "all"
    ? allNews
    : allNews.filter((item) => item.label === state.newsFilter);
  const visible = state.newsExpanded ? filtered : filtered.slice(0, DEFAULT_NEWS_VISIBLE);
  const remaining = Math.max(0, filtered.length - DEFAULT_NEWS_VISIBLE);

  const metaText = data.fetched_at
    ? `${data.cached ? "本地缓存" : "实时抓取"} · ${data.fetched_at}`
    : "暂未获取到最新资讯";

  const tabs = [
    ["all", `全部 (${allNews.length})`],
    ["positive", `利好 (${counts.positive})`],
    ["neutral", `中性 (${counts.neutral})`],
    ["negative", `利空 (${counts.negative})`],
  ].map(([key, label]) => `
    <button type="button" class="pill-btn ${state.newsFilter === key ? "active" : ""}" data-filter="${key}">
      ${label}
    </button>
  `).join("");

  const keywordsHtml = (data.keywords || []).slice(0, 6)
    .map((k) => `<span class="tag">${escapeHtml(k.word)} <em>${k.count}</em></span>`)
    .join("");

  const newsHtml = visible.length
    ? visible.map((item) => {
        const meta = SENTIMENT_META[item.label] || SENTIMENT_META.neutral;
        const href = safeExternalUrl(item.url);
        const titleNode = href
          ? `<a class="news-title" href="${escapeHtml(href)}" target="_blank" rel="noopener noreferrer">${escapeHtml(item.title)}</a>`
          : `<span class="news-title">${escapeHtml(item.title)}</span>`;
        const words = (item.matched_words || []).length
          ? `<span class="news-hits">${item.matched_words.map((w) => `<code>${escapeHtml(w)}</code>`).join("")}</span>`
          : "";
        return `
          <li class="news-item">
            <span class="badge ${meta.cls} news-badge">${meta.text}</span>
            <div class="news-main">${titleNode}${words}</div>
            <div class="news-meta">
              <span>${escapeHtml(item.source || "公开资讯")}</span>
              <span>${escapeHtml(item.pub_time || "-")}</span>
            </div>
          </li>
        `;
      }).join("")
    : '<li class="news-empty">当前筛选条件下暂无新闻</li>';

  const toggleHtml = remaining > 0
    ? `<div class="news-toggle-wrap">
         <button type="button" id="btn-toggle-news" class="news-toggle-btn">
           ${state.newsExpanded ? "收起新闻 ↑" : `显示更多新闻（还有 ${remaining} 条） ↓`}
         </button>
       </div>`
    : "";

  const noticeHtml = data.notice
    ? `<div class="sentiment-notice" role="status">${escapeHtml(data.notice)}</div>`
    : "";

  panel.innerHTML = `
    <div class="panel-header">
      <div class="sentiment-head-left">
        <h3>实时财经新闻</h3>
        <span class="panel-meta">${escapeHtml(metaText)}</span>
      </div>
      <button type="button" id="btn-refresh-news" class="action-link">刷新资讯</button>
    </div>
    <div class="sentiment-body">
      ${noticeHtml}
      <div class="news-toolbar">
        <div class="pill-group" role="tablist" aria-label="按情感筛选新闻">${tabs}</div>
        <div class="sentiment-keywords">${keywordsHtml}</div>
      </div>
      <ul class="news-list">${newsHtml}</ul>
      ${toggleHtml}
    </div>
  `;

  panel.querySelectorAll(".pill-btn").forEach((btn) => {
    btn.onclick = () => {
      state.newsFilter = btn.dataset.filter;
      state.newsExpanded = false;
      renderNewsPanel(stockCode);
    };
  });

  const toggleBtn = document.getElementById("btn-toggle-news");
  if (toggleBtn) {
    toggleBtn.onclick = () => {
      state.newsExpanded = !state.newsExpanded;
      renderNewsPanel(stockCode);
    };
  }

  const refreshBtn = document.getElementById("btn-refresh-news");
  if (refreshBtn) {
    refreshBtn.onclick = () => loadSentiment(stockCode, true);
  }
}

async function loadSentiment(stockCode, refresh = false) {
  const version = ++state.sentimentVersion;
  const refreshBtn = document.getElementById("btn-refresh-news");
  if (refreshBtn) {
    refreshBtn.disabled = true;
    refreshBtn.textContent = "刷新中…";
  }
  try {
    const data = await request(`/api/stocks/${encodeURIComponent(stockCode)}/sentiment`, { refresh });
    if (version !== state.sentimentVersion) return;
    state.sentiment = data;
    if (refresh) resetAgent();
    renderSentimentKpis(data);
    renderNewsPanel(stockCode);
  } catch (err) {
    if (version !== state.sentimentVersion) return;
    const kpiBox = document.getElementById("sentiment-kpis");
    if (kpiBox) {
      kpiBox.innerHTML = `<div class="kpi-card kpi-error">舆情指数加载失败：${escapeHtml(err.message)}</div>`;
    }
    const panel = document.getElementById("news-panel");
    if (panel) {
      panel.innerHTML = `
        <div class="panel-header">
          <h3>实时财经新闻</h3>
          <button type="button" id="btn-refresh-news" class="action-link">重试</button>
        </div>
        <p class="error">新闻加载失败：${escapeHtml(err.message)}</p>
      `;
      const retryBtn = document.getElementById("btn-refresh-news");
      if (retryBtn) retryBtn.onclick = () => loadSentiment(stockCode, true);
    }
  }
}

// ==================== K 线图 ↔ 交易明细 互转面板 ====================

function renderMarketPanel(stockCode) {
  const panel = document.getElementById("market-panel");
  if (!panel) return;
  destroyChart();

  const history = state.history || [];
  const metrics = computeRangeMetrics(history);
  const metricsHtml = metrics
    ? `
      <div class="range-metrics">
        <div class="metric-item"><span>区间最高</span><strong class="up">${metrics.maxHigh.toFixed(2)}</strong></div>
        <div class="metric-item"><span>区间最低</span><strong class="down">${metrics.minLow.toFixed(2)}</strong></div>
        <div class="metric-item"><span>区间涨跌</span><strong class="${pctClass(metrics.periodPct)}">${formatPct(metrics.periodPct)}</strong></div>
        <div class="metric-item"><span>日均成交量</span><strong>${formatVolume(metrics.avgVol)}</strong></div>
      </div>
    `
    : "";

  const dayTabs = [10, 30, 60].map((d) => `
    <button type="button" class="pill-btn ${state.days === d ? "active" : ""}" data-days="${d}">${d}日</button>
  `).join("");

  // 交易明细按最新日期在最上方展示，点击任意一行可直接跳转回 K 线定位该交易日
  const rows = [...history].reverse().map((h) => `
    <tr class="clickable-row ${state.selectedDate === h.trade_date ? "row-active" : ""}"
        data-date="${escapeHtml(h.trade_date)}" title="点击定位到 K 线图中的这一天">
      <td class="code-cell">${escapeHtml(h.trade_date)}</td>
      <td class="num">${h.open.toFixed(2)}</td>
      <td class="num">${h.high.toFixed(2)}</td>
      <td class="num">${h.low.toFixed(2)}</td>
      <td class="num stock-name">${h.close.toFixed(2)}</td>
      <td class="num">${formatVolume(h.volume)}</td>
      <td class="num"><span class="badge ${pctClass(h.change_pct)}">${formatPct(h.change_pct)}</span></td>
      <td class="num">${h.ma5 === null ? "-" : h.ma5.toFixed(2)}</td>
      <td class="num">${h.ma10 === null ? "-" : h.ma10.toFixed(2)}</td>
    </tr>
  `).join("") || '<tr><td colspan="9" class="empty">暂无历史行情数据</td></tr>';

  panel.innerHTML = `
    <div class="panel-header market-header">
      <div class="market-title-group">
        <h3>走势分析（最近 ${history.length} 个交易日）</h3>
        <div class="pill-group" role="group" aria-label="选择展示周期">${dayTabs}</div>
      </div>
      <div class="segmented" role="tablist" aria-label="切换 K 线图与交易明细">
        <button type="button" class="seg-btn ${state.view === "kline" ? "active" : ""}"
          data-view="kline" role="tab" aria-selected="${state.view === "kline"}">K 线图</button>
        <button type="button" class="seg-btn ${state.view === "table" ? "active" : ""}"
          data-view="table" role="tab" aria-selected="${state.view === "table"}">交易明细</button>
      </div>
    </div>
    ${metricsHtml}
    <div id="view-kline" class="kline-wrap" ${state.view === "kline" ? "" : "hidden"}></div>
    <div id="view-table" class="table-wrap" ${state.view === "table" ? "" : "hidden"}>
      <table>
        <thead>
          <tr>
            <th>日期</th>
            <th class="num">开盘</th>
            <th class="num">最高</th>
            <th class="num">最低</th>
            <th class="num">收盘</th>
            <th class="num">成交量</th>
            <th class="num">涨跌幅</th>
            <th class="num">MA5</th>
            <th class="num">MA10</th>
          </tr>
        </thead>
        <tbody id="detail-tbody">${rows}</tbody>
      </table>
    </div>
    <div class="market-footnote">
      <span>${state.view === "kline"
        ? "悬停查看十字准星行情 · 点击任意 K 线可直接切换到交易明细并定位当日"
        : "最新交易日排在最前 · 点击任意明细行可直接切回 K 线图并高亮该日"}</span>
      <span>单位：元 / 万手</span>
    </div>
  `;

  // 周期切换（10 / 30 / 60 日，只重拉日线不重拉新闻）
  panel.querySelectorAll("[data-days]").forEach((btn) => {
    btn.onclick = () => {
      const nextDays = Number(btn.dataset.days);
      if (nextDays === state.days) return;
      state.days = nextDays;
      loadDetail(stockCode, { reloadSentiment: false });
    };
  });

  // K 线图 ↔ 交易明细 互转
  panel.querySelectorAll(".seg-btn").forEach((btn) => {
    btn.onclick = () => {
      const nextView = btn.dataset.view;
      if (nextView === state.view) return;
      state.view = nextView;
      renderMarketPanel(stockCode);
    };
  });

  if (state.view === "kline") {
    const klineBox = document.getElementById("view-kline");
    state.klineChart = createKlineChart(klineBox, history, {
      selectedDate: state.selectedDate,
      onSelectDate(tradeDate) {
        state.selectedDate = tradeDate;
        state.view = "table";
        renderMarketPanel(stockCode);
        const targetRow = panel.querySelector(`tr[data-date="${CSS.escape(tradeDate)}"]`);
        if (targetRow) targetRow.scrollIntoView({ behavior: "smooth", block: "center" });
      },
    });
  } else {
    const tbody = document.getElementById("detail-tbody");
    if (tbody) {
      tbody.onclick = (event) => {
        const row = event.target.closest("tr[data-date]");
        if (!row) return;
        state.selectedDate = row.dataset.date;
        state.view = "kline";
        renderMarketPanel(stockCode);
      };
    }
  }
}

// ==================== 主加载入口 ====================

async function loadTrend(stockCode) {
  const panel = document.getElementById("trend-panel");
  if (!panel) return;
  const version = ++state.trendVersion;
  panel.setAttribute("aria-busy", "true");
  const retry = panel.querySelector("button");
  if (retry) retry.disabled = true;
  try {
    const data = await request(`/api/stocks/${encodeURIComponent(stockCode)}/trend`);
    if (version !== state.trendVersion) return;
    if (!data.available) throw new Error(data.message || "趋势暂不可用");
    const meta = data.model_meta;
    const signalStats = meta.signal_accuracy != null && meta.signal_samples > 0
      ? `<strong>明确信号胜率 ${escapeHtml((meta.signal_accuracy * 100).toFixed(1))}%（${escapeHtml(meta.signal_samples)}/${escapeHtml(meta.test_samples)} 条）</strong> · `
      : "";
    const tone = data.signal === "偏强" ? "up" : data.signal === "偏弱" ? "down" : "flat";
    const probability = escapeHtml(Number(data.up_probability).toFixed(1));
    const factors = data.factors.map(({ label, value, stance }) => {
      const color = ["up", "down"].includes(stance) ? stance : "flat";
      return `<span class="badge ${color}">${escapeHtml(label)} ${escapeHtml(value)}</span>`;
    }).join("");
    panel.innerHTML = `
      <div class="trend-summary">
        <h3>技术趋势参考 <span class="badge ${tone}">${escapeHtml(data.signal)}</span></h3>
        <div class="trend-chance">${data.reference_only ? "当前模型评分" : "次日偏强概率"} <strong>${probability}%</strong></div>
        <progress class="${tone}" max="100" value="${probability}" aria-label="${data.reference_only ? "当前模型评分" : "次日偏强概率"}"></progress>
      </div>
      <div class="trend-factors">${factors}</div>
        <p>${data.reference_only ? "行情较旧或模型时点不符，评分不能用作当日预测。 " : ""}${escapeHtml(meta.model_name)}　选模评估　${signalStats}全量准确率 ${escapeHtml((meta.accuracy * 100).toFixed(1))}%
          · AUC ${escapeHtml(Number(meta.roc_auc).toFixed(3))}
       　数据截至 ${escapeHtml(data.as_of_date)}　${escapeHtml(data.disclaimer)}</p>`;
  } catch (err) {
    if (version !== state.trendVersion) return;
    panel.innerHTML = `<h3>技术趋势参考</h3><div class="trend-factors">
      ${escapeHtml(err.message)} <button type="button" class="action-link">重试</button></div>`;
    panel.querySelector("button").onclick = () => loadTrend(stockCode);
  } finally {
    if (version === state.trendVersion) panel.setAttribute("aria-busy", "false");
  }
}

async function loadDetail(stockCode, { reloadSentiment = true } = {}) {
  const version = ++state.detailVersion;
  const data = await request(`/api/stocks/${encodeURIComponent(stockCode)}`, { days: state.days });
  if (version !== state.detailVersion) return;

  state.stock = data.stock;
  state.history = data.history || [];
  const s = data.stock;
  document.title = `${s.name} (${s.symbol}) · 个股详情`;

  // 若骨架已渲染且仅切换周期或刷新日线，只局部刷新头卡片价格与走势面板，避免新闻闪烁
  if (!reloadSentiment && document.getElementById("market-panel")) {
    const latestEl = document.getElementById("detail-latest-date");
    const priceEl = document.getElementById("detail-price");
    const pctEl = document.getElementById("detail-pct");
    if (latestEl) latestEl.textContent = `数据更新至 ${state.history.length ? state.history[state.history.length - 1].trade_date : "-"}`;
    if (priceEl) {
      priceEl.className = `detail-price ${pctClass(s.change_pct)}`;
      priceEl.textContent = s.close.toFixed(2);
    }
    if (pctEl) {
      pctEl.className = `badge ${pctClass(s.change_pct)}`;
      pctEl.textContent = formatPct(s.change_pct);
    }
    renderMarketPanel(stockCode);
    return;
  }

  destroyChart();
  box.innerHTML = `
    <section class="detail-card">
      <div class="detail-title-group">
        <h2>${escapeHtml(s.name)} <small>${escapeHtml(s.symbol)}</small></h2>
        <div class="detail-meta">
          <span class="tag">${escapeHtml(s.industry)}</span>
          <span id="detail-latest-date">数据更新至 ${escapeHtml(state.history.length ? state.history[state.history.length - 1].trade_date : "-")}</span>
          <button type="button" id="toggle-watchlist" class="action-link detail-watch-btn"
            aria-pressed="${Boolean(s.is_default)}">${s.is_default ? "★ 已在自选" : "☆ 加入自选"}</button>
          <button type="button" id="sync-daily" class="action-link">刷新最新日线</button>
          <button type="button" id="open-agent" class="action-link" aria-haspopup="dialog"
            aria-controls="agent-dialog">AI 复盘</button>
        </div>
        <div id="sync-notice" role="status"></div>
      </div>
      <div class="detail-price-group">
        <span class="detail-price-label">最新收盘价</span>
        <div id="detail-price" class="detail-price ${pctClass(s.change_pct)}">${s.close.toFixed(2)}</div>
        <span id="detail-pct" class="badge ${pctClass(s.change_pct)}">${formatPct(s.change_pct)}</span>
      </div>
    </section>

    <section class="sentiment-kpi-grid" id="sentiment-kpis" aria-label="利好与利空情绪指数">
      <div class="kpi-card"><span class="card-label">利好指数</span><strong class="muted-text">计算中…</strong></div>
      <div class="kpi-card"><span class="card-label">利空指数</span><strong class="muted-text">计算中…</strong></div>
      <div class="kpi-card"><span class="card-label">综合情绪指数</span><strong class="muted-text">读取实时资讯中…</strong></div>
    </section>

    <section class="panel trend-panel" id="trend-panel" aria-live="polite">
      <h3>技术趋势参考</h3><div class="trend-factors">正在计算量价信号…</div>
    </section>
    <section class="panel market-panel" id="market-panel"></section>

    <section class="panel news-panel" id="news-panel">
      <div class="panel-header">
        <h3>实时财经新闻</h3>
        <span class="panel-meta">正在拉取公开财经资讯…</span>
      </div>
      <p class="empty">新闻加载中…</p>
    </section>
  `;

  const notice = document.getElementById("sync-notice");
  document.getElementById("open-agent").onclick = openAgent;
  const watchBtn = document.getElementById("toggle-watchlist");
  watchBtn.onclick = async () => {
    const next = watchBtn.getAttribute("aria-pressed") !== "true";
    watchBtn.disabled = true;
    try {
      const updated = await request(`/api/stocks/${encodeURIComponent(stockCode)}/watchlist`, {}, {
        method: "PATCH", body: { is_default: next },
      });
      const active = Boolean(updated.is_default);
      watchBtn.setAttribute("aria-pressed", String(active));
      watchBtn.textContent = active ? "★ 已在自选" : "☆ 加入自选";
      notice.textContent = active ? "已加入自选（常驻保留，不参与缓存淘汰）" : "已取消自选";
    } catch (err) {
      notice.textContent = `自选更新失败：${err.message}`;
    } finally {
      watchBtn.disabled = false;
    }
  };

  const refresh = document.getElementById("sync-daily");
  refresh.onclick = async () => {
    refresh.disabled = true;
    refresh.textContent = "刷新中…";
    try {
      await request(`/api/stocks/${encodeURIComponent(stockCode)}/sync`, { force: true }, { method: "POST" });
      resetAgent();
      loadTrend(stockCode);
      await loadDetail(stockCode, { reloadSentiment: false });
      notice.textContent = "已刷新至最新交易日行情";
      refresh.disabled = false;
      refresh.textContent = "刷新最新日线";
    } catch (err) {
      notice.textContent = `刷新失败：${err.message}`;
      refresh.disabled = false;
      refresh.textContent = "刷新最新日线";
    }
  };

  renderMarketPanel(stockCode);
  loadTrend(stockCode);
  if (reloadSentiment) {
    loadSentiment(stockCode, false);
  } else if (state.sentiment) {
    renderSentimentKpis(state.sentiment);
    renderNewsPanel(stockCode);
  }
}

function showError(message) {
  box.innerHTML = `<div class="panel"><p class="error">${escapeHtml(message)}</p></div>`;
}

if (!symbol) {
  showError("网址缺少 symbol 参数，请从列表页进入。");
} else {
  loadDetail(symbol).catch((err) => showError(`详情加载失败：${err.message}`));
}
