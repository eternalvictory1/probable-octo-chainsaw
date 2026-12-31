// 列表页逻辑：全市场联想、已收录行情与自选刷新

const keywordInput = document.getElementById("filter-keyword");
const industrySelect = document.getElementById("filter-industry");
const scopeSelect = document.getElementById("filter-scope");
const suggestions = document.getElementById("suggestions");
const noticeBar = document.getElementById("search-notice");
const pagination = document.querySelector(".pagination");
let currentPage = 1;
let searchVersion = 0;
let searchTimer;

let sortOrder = "desc"; // 默认按涨跌幅从高到低
let statsVersion = 0;
let listVersion = 0;
let statusVersion = 0;
let refreshBusy = false;
let indicesVersion = 0;

// ==================== 大盘指数（上证 / 深证成指 / 创业板指 / 沪深300） ====================
function renderIndices(data) {
  const grid = document.getElementById("indices-grid");
  const meta = document.getElementById("indices-meta");
  if (!grid || !meta) return;
  const indices = data.indices || [];
  if (!indices.length) {
    grid.innerHTML = `
      <div class="index-card">
        <span class="index-name">大盘指数</span>
        <p class="error">${escapeHtml(data.notice || "暂无指数行情")}</p>
      </div>`;
    meta.textContent = "";
    return;
  }
  grid.innerHTML = indices.map((item) => {
    const cls = pctClass(item.change_pct);
    const change = Number(item.change) || 0;
    const pct = Number(item.change_pct) || 0;
    const changeText = `${change > 0 ? "+" : ""}${change.toFixed(2)} ${pct > 0 ? "+" : ""}${pct.toFixed(2)}%`;
    return `
      <div class="index-card is-${cls}">
        <span class="index-name">${escapeHtml(item.name)}</span>
        <strong class="index-value ${cls}">${Number(item.price).toFixed(2)}</strong>
        <span class="index-change ${cls}">${changeText}</span>
      </div>`;
  }).join("");
  const source = data.cached ? "缓存数据" : "实时行情";
  meta.textContent = `${source}${data.fetched_at ? ` · 更新于 ${data.fetched_at}` : ""}${data.notice ? ` · ${data.notice}` : ""}`;
}

async function loadIndices({ rethrow = false, refresh = false } = {}) {
  const version = ++indicesVersion;
  try {
    const data = await request("/api/market/indices", refresh ? { refresh: true } : {});
    if (version !== indicesVersion) return;
    renderIndices(data);
  } catch (err) {
    if (version === indicesVersion) {
      document.getElementById("indices-grid").innerHTML = `
        <div class="index-card">
          <span class="index-name">大盘指数</span>
          <p class="error">加载失败：${escapeHtml(err.message)}</p>
        </div>`;
      document.getElementById("indices-meta").textContent = "";
    }
    if (rethrow) throw err;
  }
}

function syncIndustryOptions(byIndustry) {
  const current = industrySelect.value;
  const industries = [...new Set(byIndustry.map((item) => item.industry).filter(Boolean))];
  industrySelect.innerHTML =
    '<option value="">全部行业</option>' +
    industries.map((ind) => `<option value="${escapeHtml(ind)}">${escapeHtml(ind)}</option>`).join("");
  if (industries.includes(current)) industrySelect.value = current;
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
  const keyword = keywordInput.value.trim();
  const industry = industrySelect.value;
  const params = { page: currentPage, page_size: 10, order: sortOrder, only_default: scopeSelect.value === "default" };
  if (keyword) params.keyword = keyword;
  if (industry) params.industry = industry;

  const version = ++listVersion;
  try {
    const data = await request("/api/stocks", params);
    if (version !== listVersion) return;
    const pages = Math.max(1, Math.ceil(data.total / data.page_size));
    if (data.page > pages) {
      currentPage = pages;
      return loadStocks({ rethrow });
    }
    renderList(data.items);
    pagination.hidden = !data.total;
    document.getElementById("page-info").textContent = `第 ${data.page}/${pages} 页（共 ${data.total} 只）`;
    document.getElementById("prev-page").disabled = data.page <= 1;
    document.getElementById("next-page").disabled = data.page >= pages;
    return data;
  } catch (err) {
    if (version === listVersion) {
      pagination.hidden = true;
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
  const activeIndustry = industrySelect.value;
  tbody.innerHTML = items.map((s) => {
    const isActive = activeIndustry === s.industry;
    return `
    <tr>
      <td class="code-cell">${escapeHtml(s.symbol)}</td>
      <td class="stock-name">${escapeHtml(s.name)}</td>
      <td>
        <button type="button" class="tag tag-filter" data-industry="${escapeHtml(s.industry)}"
          aria-pressed="${isActive}"
          title="${isActive ? `已按「${escapeHtml(s.industry)}」筛选，再次点击查看全部` : `点击按「${escapeHtml(s.industry)}」筛选`}">${escapeHtml(s.industry)}</button>
      </td>
      <td class="num">${s.close.toFixed(2)}</td>
      <td class="num"><span class="badge ${pctClass(s.change_pct)}">${formatPct(s.change_pct)}</span></td>
      <td>
        <button type="button" class="watch-star" data-symbol="${escapeHtml(s.symbol)}"
          aria-pressed="${s.is_default}" aria-label="${s.is_default ? "取消自选" : "加入自选"} ${escapeHtml(s.name)}"
          title="${s.is_default ? "取消自选" : "加入自选"}">${s.is_default ? "★" : "☆"}</button>
        <a class="action-link" href="/detail.html?symbol=${encodeURIComponent(s.symbol)}">查看详情 →</a>
      </td>
    </tr>
  `;
  }).join("");
}

function toggleChangePctSort() {
  sortOrder = sortOrder === "desc" ? "asc" : "desc";
  const arrow = document.getElementById("sort-arrow");
  const label = document.getElementById("sort-label");
  if (arrow) arrow.textContent = sortOrder === "desc" ? "↓" : "↑";
  if (label) {
    label.textContent = `按涨跌幅${sortOrder === "desc" ? "从高到低" : "从低到高"}排序（点击「涨跌幅」表头可切换）`;
  }
  firstPage();
}

function closeSuggestions() {
  clearTimeout(searchTimer);
  searchTimer = null;
  suggestions.hidden = true;
  keywordInput.setAttribute("aria-expanded", "false");
  return ++searchVersion;
}

function firstPage() {
  closeSuggestions();
  noticeBar.textContent = "";
  currentPage = 1;
  return loadStocks();
}

function showSuggestions(items) {
  suggestions.innerHTML = items.map((s) => `
    <button type="button">
      <span class="code-cell">${escapeHtml(s.symbol)}</span>
      <strong>${escapeHtml(s.name)}</strong>
      <span>${escapeHtml(s.industry)}</span>
      <span class="tag">${s.is_default ? "自选" : s.in_db ? "已缓存" : "点击获取"}</span>
    </button>`).join("");
  suggestions.hidden = !items.length;
  keywordInput.setAttribute("aria-expanded", String(!suggestions.hidden));
  Array.from(suggestions.children).forEach((button, i) => {
    button.onclick = () => selectStock(items[i]);
  });
}

async function selectStock(item) {
  const version = closeSuggestions();
  noticeBar.textContent = item.in_db ? "" :
    `正在从公开接口获取 ${item.name}（${item.symbol}）近 120 日行情并入库…`;
  try {
    // 已缓存的股票也通过 sync 更新访问时间，命中时只访问本地库。
    const { stock, synced } = await request(`/api/stocks/${encodeURIComponent(item.symbol)}/sync`, {}, { method: "POST" });
    if (synced) loadRefreshStatus();
    if (version !== searchVersion) return;
    keywordInput.value = stock.symbol;
    industrySelect.value = "";
    if (!stock.is_default) scopeSelect.value = "all";
    await Promise.all([loadStats(), firstPage()]);
  } catch (err) {
    if (version === searchVersion) noticeBar.textContent = `获取失败：${err.message}`;
  }
}

async function searchStocks() {
  const q = keywordInput.value.trim();
  const pending = firstPage();
  const version = searchVersion;
  const data = await pending;
  if (!q || !data || version !== searchVersion) return;
  if (data.total) {
    const item = data.items[0];
    if (data.total === 1 && (q === item.symbol || q === item.name) && /^[603849]\d{5}$/.test(item.symbol)) {
      await selectStock({ ...item, in_db: true });
    }
    return;
  }
  try {
    const items = await request("/api/catalog/search", { q, limit: 8 });
    if (version !== searchVersion) return;
    const match = items.length === 1 ? items[0] : items.find((s) => s.symbol === q);
    if (match) await selectStock(match);
    else if (items.length) showSuggestions(items);
    else noticeBar.textContent = "本地名录中未找到匹配的股票";
  } catch (err) {
    if (version === searchVersion) noticeBar.textContent = `名录查询失败：${err.message}`;
  }
}

keywordInput.addEventListener("input", () => {
  const version = closeSuggestions();
  const q = keywordInput.value.trim();
  noticeBar.textContent = "";
  if (!q) return firstPage();
  searchTimer = setTimeout(async () => {
    try {
      const items = await request("/api/catalog/search", { q, limit: 8 });
      if (version === searchVersion) showSuggestions(items);
    } catch (err) {
      if (version === searchVersion) noticeBar.textContent = `名录查询失败：${err.message}`;
    }
  }, 200);
});

document.getElementById("stock-list").addEventListener("click", async (event) => {
  const industryBtn = event.target.closest(".tag-filter");
  if (industryBtn) {
    const industry = industryBtn.dataset.industry || "";
    const next = industrySelect.value === industry ? "" : industry;
    if (next && ![...industrySelect.options].some((opt) => opt.value === next)) {
      industrySelect.add(new Option(next, next));
    }
    industrySelect.value = next;
    keywordInput.value = "";
    firstPage();
    return;
  }

  const button = event.target.closest(".watch-star");
  if (!button) return;
  button.disabled = true;
  try {
    await request(`/api/stocks/${encodeURIComponent(button.dataset.symbol)}/watchlist`, {}, {
      method: "PATCH", body: { is_default: button.getAttribute("aria-pressed") !== "true" },
    });
    await Promise.all([loadStats(), loadStocks()]);
  } catch (err) {
    button.disabled = false;
    noticeBar.textContent = `自选更新失败：${err.message}`;
  }
});

// ==================== 自选行情刷新 ====================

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
  setRefreshUI("更新中…", true, "正在逐只拉取自选股最新日线，请勿关闭页面…");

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
      await Promise.all([loadStats({ rethrow: true }), loadStocks({ rethrow: true }), loadIndices({ refresh: true })]);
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

document.getElementById("btn-search").addEventListener("click", searchStocks);
industrySelect.addEventListener("change", firstPage);
scopeSelect.addEventListener("change", firstPage);
keywordInput.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.isComposing) searchStocks();
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && (!suggestions.hidden || searchTimer)) {
    e.preventDefault();
    closeSuggestions();
    noticeBar.textContent = "";
  }
});
document.addEventListener("pointerdown", (e) => {
  if (!e.target.closest(".stock-search") && (!suggestions.hidden || searchTimer)) closeSuggestions();
});
document.getElementById("prev-page").addEventListener("click", () => {
  currentPage = Math.max(1, currentPage - 1);
  loadStocks();
});
document.getElementById("next-page").addEventListener("click", () => {
  currentPage++;
  loadStocks();
});
document.getElementById("sort-change-pct").addEventListener("click", toggleChangePctSort);
document.getElementById("btn-refresh").addEventListener("click", handleRefreshClick);

loadStats();
loadStocks();
loadRefreshStatus();
loadIndices();
