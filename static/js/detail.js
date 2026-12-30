// 详情页逻辑：从网址里取 symbol → 请求详情 → 渲染基本信息和最近行情

const pageParams = new URLSearchParams(location.search);
const symbol = pageParams.get("symbol");
const days = pageParams.get("days") || 30;   // 可选：?days=10 表示只看最近 10 个交易日

const box = document.getElementById("detail");

// 成交量原始单位为股（1 手 = 100 股），换算为万手需除以 1000000
function formatVolume(value) {
  return (value / 1000000).toFixed(2) + " 万手";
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
}

function showError(message) {
  box.innerHTML = `<div class="panel"><p class="error">${escapeHtml(message)}</p></div>`;
}

if (!symbol) {
  showError("网址缺少 symbol 参数，请从列表页进入。");
} else {
  loadDetail(symbol).catch((err) => showError(`详情加载失败：${err.message}`));
}
