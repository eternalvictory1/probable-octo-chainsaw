// 列表页逻辑：加载统计、加载列表、渲染、筛选、排序与全库行情刷新

let sortOrder = "desc"; // 默认按涨跌幅从高到低
let statsVersion = 0;
let listVersion = 0;

async function loadStats({ rethrow = false } = {}) {
  const version = ++statsVersion;
  try {
    const data = await request("/api/stats", {}, { retry: true });
    if (version !== statsVersion) return;
    document.getElementById("stats").innerHTML = `
      <div class="card">
        <span class="card-label">收录股票总数</span>
        <strong>${data.total}</strong>
        <span class="card-sub">覆盖 ${(data.by_industry || []).length} 个行业板块</span>
      </div>
      <div class="card">
        <span class="card-label">上涨 / 下跌家数</span>
        <strong><span class="up">${data.up_count}</span> <span class="flat">/</span> <span class="down">${data.down_count}</span></strong>
        <span class="card-sub">平盘 ${data.flat_count ?? 0} 家（涨红跌绿）</span>
      </div>
      <div class="card">
        <span class="card-label">市场平均涨跌幅</span>
        <strong class="${pctClass(data.avg_change_pct)}">${formatPct(data.avg_change_pct)}</strong>
        <span class="card-sub">最高 ${formatPct(data.max_change_pct ?? 0)} ｜ 最低 ${formatPct(data.min_change_pct ?? 0)}</span>
      </div>
    `;
  } catch (err) {
    if (version === statsVersion) {
      document.getElementById("stats").innerHTML =
        `<div class="card"><span class="card-label">市场统计</span><p class="error">统计加载失败：${escapeHtml(err.message)}</p></div>`;
    }
    if (rethrow) throw err;
  }
}

async function loadStocks({ rethrow = false } = {}) {
  const keyword = document.getElementById("filter-keyword").value.trim();
  const industry = document.getElementById("filter-industry").value;

  const params = { page: 1, page_size: 10, order: sortOrder };
  if (keyword) params.keyword = keyword;
  if (industry) params.industry = industry;

  // 首次加载或重试期间用户可能切换了筛选条件，仅渲染最后一次查询结果
  const version = ++listVersion;
  try {
    const data = await request("/api/stocks", params, { retry: true });
    if (version === listVersion) renderList(data.items || []);
  } catch (err) {
    if (version === listVersion) {
      document.getElementById("stock-list").innerHTML =
        `<tr><td colspan="6" class="error">列表加载失败：${escapeHtml(err.message)}</td></tr>`;
    }
    if (rethrow) throw err;
  }
}

function renderList(items) {
  const tbody = document.getElementById("stock-list");

  // 空数据：给出友好提示，而不是留一张空表
  if (items.length === 0) {
    tbody.innerHTML = '<tr><td colspan="6" class="empty">暂无符合条件的股票数据</td></tr>';
    return;
  }

  tbody.innerHTML = items.map((s) => `
    <tr>
      <td class="code-cell">${escapeHtml(s.symbol)}</td>
      <td class="stock-name">${escapeHtml(s.name)}</td>
      <td><span class="tag">${escapeHtml(s.industry)}</span></td>
      <td class="num">${s.close.toFixed(2)}</td>
      <td class="num"><span class="badge ${pctClass(s.change_pct)}">${formatPct(s.change_pct)}</span></td>
      <td><a class="action-link" href="/detail.html?symbol=${encodeURIComponent(s.symbol)}">查看详情 →</a></td>
    </tr>
  `).join("");
}

// 点击「涨跌幅」表头切换升序 / 降序
function toggleChangePctSort() {
  sortOrder = sortOrder === "desc" ? "asc" : "desc";
  const arrow = document.getElementById("sort-arrow");
  const label = document.getElementById("sort-label");
  if (arrow) {
    arrow.textContent = sortOrder === "desc" ? "↓" : "↑";
  }
  if (label) {
    label.textContent =
      sortOrder === "desc"
        ? "按涨跌幅从高到低排序（点击「涨跌幅」表头可切换）"
        : "按涨跌幅从低到高排序（点击「涨跌幅」表头可切换）";
  }
  loadStocks();
}

// 绑定筛选与排序交互（点击查询、切换行业、按回车、点表头排序）
document.getElementById("btn-search").addEventListener("click", () => loadStocks());
document.getElementById("filter-industry").addEventListener("change", () => loadStocks());
document.getElementById("filter-keyword").addEventListener("keydown", (e) => {
  if (e.key === "Enter") loadStocks();
});
document.getElementById("sort-change-pct").addEventListener("click", toggleChangePctSort);

// ==================== 「更新数据」按钮（全库行情刷新） ====================

let statusVersion = 0;
let refreshBusy = false; // 请求进行中，防止重复提交

function setRefreshInfo(text) {
  const info = document.getElementById("refresh-info");
  if (info) info.textContent = text;
}

function setRefreshButton(text, disabled) {
  const btn = document.getElementById("btn-refresh");
  if (!btn) return;
  btn.textContent = text;
  btn.disabled = disabled;
}

function refreshDataText(status) {
  return status.data_latest_date
    ? `当前数据截至 ${status.data_latest_date}`
    : "暂无行情数据";
}

function refreshStatusText(status) {
  const dataText = refreshDataText(status);
  if (status.last_updated_today) return `${dataText} · 上次更新：${status.last_updated_at}`;
  if (status.last) return `${dataText} · 上次更新：${status.last.refreshed_at}`;
  return `${dataText} · 今日尚未更新数据`;
}

async function loadRefreshStatus(notice) {
  if (refreshBusy) {
    setRefreshButton("更新中…", true);
    if (notice) setRefreshInfo(notice);
    return;
  }
  const version = ++statusVersion;
  try {
    const status = await request("/api/stocks/refresh/status", {}, { retry: true });
    if (version !== statusVersion) return;
    if (status.running) {
      setRefreshButton("更新中…", true);
      setRefreshInfo(notice || `${refreshDataText(status)} · 正在更新中，请稍候…`);
    } else if (status.last_updated_today) {
      setRefreshButton("今日已更新", true);
      setRefreshInfo(notice || refreshStatusText(status));
    } else {
      setRefreshButton("更新数据", false);
      setRefreshInfo(notice || refreshStatusText(status));
    }
  } catch (err) {
    if (version !== statusVersion) return;
    setRefreshButton("更新数据", false);
    setRefreshInfo(notice || `更新状态加载失败：${err.message}`);
  }
}

async function handleRefreshClick() {
  if (refreshBusy) return;
  ++statusVersion;
  refreshBusy = true;
  setRefreshButton("更新中…", true);
  setRefreshInfo("正在逐只拉取最新日线（约 20~30 秒），请勿关闭页面…");

  let notice;
  try {
    const data = await request("/api/stocks/refresh", {}, { method: "POST" });
    const failures = (data.results || [])
      .filter((item) => !item.ok)
      .map((item) => `${item.symbol} ${item.name || ""}：${item.error}`);
    notice = `更新完成：成功 ${data.success} 只，失败 ${data.failed} 只` +
      (data.latest_date ? `，数据截至 ${data.latest_date}` : "");
    if (failures.length) notice += `（${failures.join("；")}）`;
    try {
      await Promise.all([loadStats({ rethrow: true }), loadStocks({ rethrow: true })]);
    } catch (reloadErr) {
      notice += `；但页面数据重载失败：${reloadErr.message}`;
    }
  } catch (err) {
    notice = `更新失败：${err.message}`;
  } finally {
    refreshBusy = false;
  }
  await loadRefreshStatus(notice);
}

document.getElementById("btn-refresh").addEventListener("click", handleRefreshClick);
loadStats();
loadStocks();
loadRefreshStatus();
