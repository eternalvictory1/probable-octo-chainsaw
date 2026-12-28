// 列表页逻辑：市场统计、动态行业筛选、股票列表、排序与全库行情刷新

let sortOrder = "desc"; // 默认按涨跌幅从高到低
let statsVersion = 0;
let listVersion = 0;
let statusVersion = 0;
let refreshBusy = false;

function syncIndustryOptions(byIndustry) {
  const select = document.getElementById("filter-industry");
  if (!select || !byIndustry.length) return;
  const current = select.value;
  const industries = [...new Set(byIndustry.map((item) => item.industry).filter(Boolean))];
  select.innerHTML =
    '<option value="">全部行业</option>' +
    industries.map((ind) => `<option value="${escapeHtml(ind)}">${escapeHtml(ind)}</option>`).join("");
  if (industries.includes(current)) select.value = current;
}

async function loadStats({ rethrow = false } = {}) {
  const version = ++statsVersion;
  try {
    const data = await request("/api/stats");
    if (version !== statsVersion) return;
    syncIndustryOptions(data.by_industry || []);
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

  const version = ++listVersion;
  try {
    const data = await request("/api/stocks", params);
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
  if (!items.length) {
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

function toggleChangePctSort() {
  sortOrder = sortOrder === "desc" ? "asc" : "desc";
  const arrow = document.getElementById("sort-arrow");
  const label = document.getElementById("sort-label");
  if (arrow) arrow.textContent = sortOrder === "desc" ? "↓" : "↑";
  if (label) {
    label.textContent = `按涨跌幅${sortOrder === "desc" ? "从高到低" : "从低到高"}排序（点击「涨跌幅」表头可切换）`;
  }
  loadStocks();
}

// ==================== 全库行情刷新 ====================

function setRefreshUI(btnText, disabled, infoText) {
  const btn = document.getElementById("btn-refresh");
  if (btn) {
    btn.textContent = btnText;
    btn.disabled = disabled;
  }
  const info = document.getElementById("refresh-info");
  if (info && infoText !== undefined) info.textContent = infoText;
}

async function loadRefreshStatus(notice) {
  if (refreshBusy) return setRefreshUI("更新中…", true, notice);
  const version = ++statusVersion;
  try {
    const s = await request("/api/stocks/refresh/status");
    if (version !== statusVersion) return;
    const dateText = s.data_latest_date ? `当前数据截至 ${s.data_latest_date}` : "暂无行情数据";
    if (s.running) {
      setRefreshUI("更新中…", true, notice || `${dateText} · 正在更新中，请稍候…`);
    } else if (s.last_updated_today) {
      setRefreshUI("今日已更新", true, notice || `${dateText} · 上次更新：${s.last_updated_at}`);
    } else {
      const tail = s.last ? `上次更新：${s.last.refreshed_at}` : "今日尚未更新数据";
      setRefreshUI("更新数据", false, notice || `${dateText} · ${tail}`);
    }
  } catch (err) {
    if (version === statusVersion) {
      setRefreshUI("更新数据", false, notice || `更新状态加载失败：${err.message}`);
    }
  }
}

async function handleRefreshClick() {
  if (refreshBusy) return;
  ++statusVersion;
  refreshBusy = true;
  setRefreshUI("更新中…", true, "正在逐只拉取最新日线（约 20~30 秒），请勿关闭页面…");

  let notice;
  try {
    const data = await request("/api/stocks/refresh", {}, { method: "POST" });
    const failures = (data.results || [])
      .filter((item) => !item.ok)
      .map((item) => `${item.symbol} ${item.name || ""}：${item.error}`);
    notice = `更新完成：成功 ${data.success} 只，失败 ${data.failed} 只` +
      (data.latest_date ? `，数据截至 ${data.latest_date}` : "") +
      (failures.length ? `（${failures.join("；")}）` : "");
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

document.getElementById("btn-search").addEventListener("click", () => loadStocks());
document.getElementById("filter-industry").addEventListener("change", () => loadStocks());
document.getElementById("filter-keyword").addEventListener("keydown", (e) => {
  if (e.key === "Enter") loadStocks();
});
document.getElementById("sort-change-pct").addEventListener("click", toggleChangePctSort);
document.getElementById("btn-refresh").addEventListener("click", handleRefreshClick);

loadStats();
loadStocks();
loadRefreshStatus();
