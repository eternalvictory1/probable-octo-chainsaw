// 详情页逻辑：从网址里取 symbol → 请求详情 → 渲染基本信息和最近行情

const pageParams = new URLSearchParams(location.search);
const symbol = pageParams.get("symbol");
const days = pageParams.get("days") || 30;   // 可选：?days=10 表示只看最近 10 个交易日

const box = document.getElementById("detail");

// 成交量原始单位为股（1 手 = 100 股），换算为万手需除以 1000000
function formatVolume(value) {
  return (value / 1000000).toFixed(2) + " 万手";
}

const SENTIMENT_META = {
  positive: { text: "利好", cls: "up" },
  neutral: { text: "中性", cls: "flat" },
  negative: { text: "利空", cls: "down" },
};

function summaryClass(summary) {
  if (summary === "偏多") return "up";
  if (summary === "偏空") return "down";
  return "flat";
}

function safeExternalUrl(url) {
  return typeof url === "string" && /^https?:\/\//i.test(url) ? url : "";
}

function renderSentiment(stockCode, data) {
  const panel = document.getElementById("sentiment-panel");
  if (!panel) return;
  const counts = data.counts || { positive: 0, neutral: 0, negative: 0 };
  const total = data.total || 0;
  const posPct = total ? Math.round((counts.positive / total) * 100) : 0;
  const negPct = total ? Math.round((counts.negative / total) * 100) : 0;
  const neuPct = total ? Math.max(0, 100 - posPct - negPct) : 100;
  const metaText = data.fetched_at
    ? `${data.cached ? "本地缓存" : "实时抓取"} · 更新于 ${data.fetched_at}`
    : "暂未获取到最新资讯";

  const keywordsHtml = (data.keywords || []).length
    ? data.keywords.map((k) => `<span class="tag">${escapeHtml(k.word)} <em>${k.count}</em></span>`).join("")
    : '<span class="muted-text">暂无高频热词</span>';

  const newsHtml = (data.news || []).length
    ? data.news.map((item) => {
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
    : '<li class="news-empty">暂未拉取到该股公开财经新闻</li>';

  const noticeHtml = data.notice
    ? `<div class="sentiment-notice" role="status">${escapeHtml(data.notice)}</div>`
    : "";

  panel.innerHTML = `
    <div class="panel-header">
      <div class="sentiment-head-left">
        <h3>实时财经新闻与情感分析</h3>
        <span class="panel-meta">${escapeHtml(metaText)}</span>
      </div>
      <button type="button" id="btn-refresh-news" class="action-link">刷新资讯</button>
    </div>
    <div class="sentiment-body">
      ${noticeHtml}
      <div class="sentiment-overview">
        <div class="sentiment-score-box">
          <span class="card-label">新闻情绪指数（0–100）</span>
          <div class="sentiment-score-row">
            <strong class="sentiment-score ${summaryClass(data.summary)}">${Number(data.score).toFixed(1)}</strong>
            <span class="badge ${summaryClass(data.summary)}">${escapeHtml(data.summary || "中性")}</span>
          </div>
          <span class="muted-text">共分析 ${total} 条实时新闻 · 词典规则引擎</span>
        </div>
        <div class="sentiment-breakdown">
          <div class="sentiment-bar" aria-label="利好中性利空占比">
            <span class="bar-pos" style="width:${posPct}%"></span>
            <span class="bar-neu" style="width:${neuPct}%"></span>
            <span class="bar-neg" style="width:${negPct}%"></span>
          </div>
          <div class="sentiment-counts">
            <span class="up">利好 ${counts.positive} 条（${posPct}%）</span>
            <span class="flat">中性 ${counts.neutral} 条（${neuPct}%）</span>
            <span class="down">利空 ${counts.negative} 条（${negPct}%）</span>
          </div>
          <div class="sentiment-keywords">${keywordsHtml}</div>
        </div>
      </div>
      <ul class="news-list">${newsHtml}</ul>
    </div>
  `;

  const btn = document.getElementById("btn-refresh-news");
  if (btn) {
    btn.onclick = () => loadSentiment(stockCode, true);
  }
}

async function loadSentiment(stockCode, refresh = false) {
  const panel = document.getElementById("sentiment-panel");
  if (!panel) return;
  const btn = document.getElementById("btn-refresh-news");
  if (btn) {
    btn.disabled = true;
    btn.textContent = "刷新中…";
  }
  try {
    const data = await request(`/api/stocks/${encodeURIComponent(stockCode)}/sentiment`, { refresh });
    renderSentiment(stockCode, data);
  } catch (err) {
    panel.innerHTML = `
      <div class="panel-header">
        <h3>实时财经新闻与情感分析</h3>
        <button type="button" id="btn-refresh-news" class="action-link">重试</button>
      </div>
      <p class="error">新闻情绪加载失败：${escapeHtml(err.message)}</p>
    `;
    const retryBtn = document.getElementById("btn-refresh-news");
    if (retryBtn) retryBtn.onclick = () => loadSentiment(stockCode, true);
  }
}

async function loadDetail(stockCode) {
  const data = await request(`/api/stocks/${encodeURIComponent(stockCode)}`, { days });
  const s = data.stock;
  const rows = (data.history || []).map((h) => `
    <tr>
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
  `).join("");

  const tableBody = rows || '<tr><td colspan="9" class="empty">暂无历史行情数据</td></tr>';

  box.innerHTML = `
    <section class="detail-card">
      <div class="detail-title-group">
        <h2>${escapeHtml(s.name)} <small>${escapeHtml(s.symbol)}</small></h2>
        <div class="detail-meta">
          <span class="tag">${escapeHtml(s.industry)}</span>
          <span>当前展示最近 ${(data.history || []).length} 个交易日</span>
          <button type="button" id="toggle-watchlist" class="action-link detail-watch-btn"
            aria-pressed="${Boolean(s.is_default)}">${s.is_default ? "★ 已在自选" : "☆ 加入自选"}</button>
          <button type="button" id="sync-daily" class="action-link">刷新最新日线</button>
        </div>
        <div id="sync-notice" role="status"></div>
      </div>
      <div class="detail-price-group">
        <span class="detail-price-label">最新收盘价</span>
        <div class="detail-price ${pctClass(s.change_pct)}">${s.close.toFixed(2)}</div>
        <span class="badge ${pctClass(s.change_pct)}">${formatPct(s.change_pct)}</span>
      </div>
    </section>

    <section class="panel sentiment-panel" id="sentiment-panel">
      <div class="panel-header">
        <h3>实时财经新闻与情感分析</h3>
        <span class="panel-meta">正在拉取公开财经资讯并计算情绪指数…</span>
      </div>
      <p class="empty">新闻加载中…</p>
    </section>

    <section class="panel">
      <div class="panel-header">
        <h3>最近 ${(data.history || []).length} 个交易日行情明细</h3>
        <span class="panel-meta">单位：元 / 万手（历史不足 5/10 日均线显示 -）</span>
      </div>
      <div class="table-wrap">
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
          <tbody>${tableBody}</tbody>
        </table>
      </div>
    </section>
  `;
  const notice = document.getElementById("sync-notice");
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
      await loadDetail(stockCode);
    } catch (err) {
      notice.textContent = `刷新失败：${err.message}`;
      refresh.disabled = false;
      refresh.textContent = "刷新最新日线";
    }
  };
  loadSentiment(stockCode, false);
}

function showError(message) {
  box.innerHTML = `<div class="panel"><p class="error">${escapeHtml(message)}</p></div>`;
}

if (!symbol) {
  showError("网址缺少 symbol 参数，请从列表页进入。");
} else {
  loadDetail(symbol).catch((err) => showError(`详情加载失败：${err.message}`));
}
