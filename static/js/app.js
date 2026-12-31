// 列表页逻辑：全市场快捷直达搜索、自选/热门/全部 Tab 分栏、行业快捷胶囊与自选行情刷新

const VALID_SCOPES = new Set(["watchlist", "featured", "recent"]);
const savedScope = localStorage.getItem("stock_home_scope");

const keywordInput = document.getElementById("filter-keyword");
const suggestions = document.getElementById("suggestions");
const noticeBar = document.getElementById("search-notice");
const pagination = document.querySelector(".pagination");
const scopeTabsEl = document.getElementById("scope-tabs");
const industryPillsEl = document.getElementById("industry-pills");

let activeScope = VALID_SCOPES.has(savedScope) ? savedScope : "watchlist";
let activeIndustry = "";
let allIndustries = [];
let currentPage = 1;
let sortBy = activeScope === "recent" ? "recent" : "change_pct";
let sortOrder = "desc";

let searchVersion = 0;
let searchTimer;
let suggestItems = [];
let suggestIndex = -1;
let noticeTimer;

let statsVersion = 0;
let listVersion = 0;
let statusVersion = 0;
let refreshBusy = false;
let indicesVersion = 0;

function showNotice(text, { autoHide = false } = {}) {
  clearTimeout(noticeTimer);
  noticeBar.textContent = text || "";
  if (text && autoHide) {
    noticeTimer = setTimeout(() => {
      if (noticeBar.textContent === text) noticeBar.textContent = "";
    }, 4500);
  }
}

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

// ==================== 分组 Tab、行业胶囊与概览条 ====================

function syncScopeTabsUI() {
  scopeTabsEl.querySelectorAll(".scope-tab").forEach((btn) => {
    const active = btn.dataset.scope === activeScope;
    btn.classList.toggle("active", active);
    btn.setAttribute("aria-selected", String(active));
  });
}

function syncSortUI() {
  const arrow = document.getElementById("sort-arrow");
  const label = document.getElementById("sort-label");
  if (sortBy === "recent") {
    if (arrow) arrow.textContent = "↕";
    if (label) label.textContent = "按最近浏览排序 · 点击「涨跌幅」可切换排序";
  } else {
    if (arrow) arrow.textContent = sortOrder === "desc" ? "↓" : "↑";
    if (label) label.textContent = `按涨跌幅${sortOrder === "desc" ? "从高到低" : "从低到高"} · 点击整行查看详情`;
  }
}

function renderIndustryPills() {
  const list = activeIndustry && !allIndustries.includes(activeIndustry)
    ? [activeIndustry, ...allIndustries]
    : allIndustries;
  const items = ["", ...list];
  industryPillsEl.innerHTML = items.map((ind) => {
    const active = activeIndustry === ind;
    const text = ind || "全部行业";
    return `<button type="button" class="pill-btn ${active ? "active" : ""}" data-industry="${escapeHtml(ind)}" aria-pressed="${active}">${escapeHtml(text)}</button>`;
  }).join("");
}

function switchScope(nextScope) {
  if (!VALID_SCOPES.has(nextScope)) return;
  activeScope = nextScope;
  localStorage.setItem("stock_home_scope", activeScope);
  activeIndustry = "";
  currentPage = 1;
  sortBy = activeScope === "recent" ? "recent" : "change_pct";
  syncScopeTabsUI();
  syncSortUI();
  renderIndustryPills();
  loadStocks();
}

async function loadStats({ rethrow = false } = {}) {
  const version = ++statsVersion;
  try {
    const data = await request("/api/stats");
    if (version !== statsVersion) return;

    allIndustries = [...new Set((data.by_industry || []).map((item) => item.industry).filter(Boolean))];
    if (activeIndustry && !allIndustries.includes(activeIndustry)) {
      activeIndustry = "";
    }
    renderIndustryPills();

    const wEl = document.getElementById("count-watchlist");
    const fEl = document.getElementById("count-featured");
    const aEl = document.getElementById("count-all");
    if (wEl) wEl.textContent = data.watchlist_count ?? "-";
    if (fEl) fEl.textContent = data.featured_count ?? "-";
    if (aEl) aEl.textContent = data.total ?? "-";

    const extremes = `最高 ${formatPct(data.max_change_pct ?? 0)} ｜ 最低 ${formatPct(data.min_change_pct ?? 0)}`;
    document.getElementById("stats").innerHTML = `
      <span class="stat-chip">涨 <strong class="up">${data.up_count}</strong> / 跌 <strong class="down">${data.down_count}</strong> / 平 ${data.flat_count ?? 0}</span>
      <span class="stat-chip" title="${escapeHtml(extremes)}">均涨 <strong class="${pctClass(data.avg_change_pct)}">${formatPct(data.avg_change_pct)}</strong></span>
    `;
  } catch (err) {
    if (version === statsVersion) {
      document.getElementById("stats").innerHTML =
        `<span class="stat-chip error">概览加载失败</span>`;
    }
    if (rethrow) throw err;
  }
}

// ==================== 股票列表 ====================

async function loadStocks({ rethrow = false } = {}) {
  const params = {
    page: currentPage,
    page_size: 10,
    scope: activeScope,
    sort: sortBy,
    order: sortOrder,
  };
  if (activeIndustry) params.industry = activeIndustry;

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
    pagination.hidden = pages <= 1;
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

function renderEmptyRow() {
  if (activeIndustry) {
    return `
      <tr><td colspan="6" class="empty empty-guided">
        <p>当前分组下暂无「${escapeHtml(activeIndustry)}」行业股票</p>
        <button type="button" class="action-link" data-action="clear-industry">查看全部行业</button>
      </td></tr>`;
  }
  if (activeScope === "watchlist") {
    return `
      <tr><td colspan="6" class="empty empty-guided">
        <p>还没有自选股，可在「热门精选」点 ☆ 收藏，或在顶部搜索全市场 A 股</p>
        <button type="button" class="action-link" data-action="go-featured">前往热门精选 →</button>
      </td></tr>`;
  }
  return '<tr><td colspan="6" class="empty">暂无已收录的股票数据</td></tr>';
}

function renderList(items) {
  const tbody = document.getElementById("stock-list");
  if (!items.length) {
    tbody.innerHTML = renderEmptyRow();
    return;
  }
  tbody.innerHTML = items.map((s) => {
    const isActive = activeIndustry === s.industry;
    return `
    <tr class="stock-row" data-symbol="${escapeHtml(s.symbol)}">
      <td class="code-cell">${escapeHtml(s.symbol)}</td>
      <td class="stock-name">${escapeHtml(s.name)}</td>
      <td>
        <button type="button" class="tag tag-filter" data-industry="${escapeHtml(s.industry)}"
          aria-pressed="${isActive}"
          title="${isActive ? `已按「${escapeHtml(s.industry)}」筛选，再次点击取消` : `点击按「${escapeHtml(s.industry)}」筛选`}">${escapeHtml(s.industry)}</button>
      </td>
      <td class="num">${s.close.toFixed(2)}</td>
      <td class="num"><span class="badge ${pctClass(s.change_pct)}">${formatPct(s.change_pct)}</span></td>
      <td class="ops-col">
        <button type="button" class="watch-star" data-symbol="${escapeHtml(s.symbol)}" data-name="${escapeHtml(s.name)}"
          aria-pressed="${s.is_default}" aria-label="${s.is_default ? "取消自选" : "加入自选"} ${escapeHtml(s.name)}"
          title="${s.is_default ? "移出自选" : "加入自选"}">${s.is_default ? "★" : "☆"}</button>
        <a class="action-link" href="/detail.html?symbol=${encodeURIComponent(s.symbol)}">详情 →</a>
      </td>
    </tr>`;
  }).join("");
}

function toggleChangePctSort() {
  if (sortBy !== "change_pct") {
    sortBy = "change_pct";
    sortOrder = "desc";
  } else {
    sortOrder = sortOrder === "desc" ? "asc" : "desc";
  }
  syncSortUI();
  currentPage = 1;
  loadStocks();
}

// ==================== 全市场快捷搜索（直达详情 + 快捷加自选） ====================

function closeSuggestions() {
  clearTimeout(searchTimer);
  searchTimer = null;
  suggestItems = [];
  suggestIndex = -1;
  suggestions.hidden = true;
  keywordInput.setAttribute("aria-expanded", "false");
  return ++searchVersion;
}

function highlightSuggestion(index) {
  const rows = suggestions.querySelectorAll(".suggest-row");
  rows.forEach((row, i) => {
    const active = i === index;
    row.classList.toggle("is-active", active);
    if (active) row.scrollIntoView({ block: "nearest" });
  });
}

function showSuggestions(items) {
  suggestItems = items;
  suggestIndex = -1;
  suggestions.innerHTML = items.map((s, idx) => {
    const statusText = s.is_default ? "自选" : s.in_db ? "已收录" : "在线拉取";
    return `
      <div class="suggest-row" role="option" data-index="${idx}">
        <button type="button" class="suggest-main" data-index="${idx}">
          <span class="code-cell">${escapeHtml(s.symbol)}</span>
          <strong>${escapeHtml(s.name)}</strong>
          <span class="suggest-ind">${escapeHtml(s.industry)}</span>
          <span class="tag">${statusText}</span>
        </button>
        <button type="button" class="watch-star suggest-star" data-index="${idx}"
          aria-pressed="${Boolean(s.is_default)}"
          title="${s.is_default ? "移出自选" : "加入自选"}">${s.is_default ? "★" : "☆"}</button>
      </div>`;
  }).join("");
  suggestions.hidden = !items.length;
  keywordInput.setAttribute("aria-expanded", String(!suggestions.hidden));
}

async function openStockFromSearch(item) {
  const version = closeSuggestions();
  showNotice(item.in_db
    ? `正在打开 ${item.name}（${item.symbol}）详情…`
    : `正在从公开接口获取 ${item.name}（${item.symbol}）近 120 日行情并打开详情…`);
  try {
    const { stock } = await request(`/api/stocks/${encodeURIComponent(item.symbol)}/sync`, {}, { method: "POST" });
    if (version !== searchVersion) return;
    location.href = `/detail.html?symbol=${encodeURIComponent(stock.symbol)}`;
  } catch (err) {
    if (version === searchVersion) showNotice(`获取失败：${err.message}`);
  }
}

async function quickToggleStarFromSearch(item, starBtn) {
  starBtn.disabled = true;
  const next = !item.is_default;
  try {
    if (!item.in_db) {
      showNotice(`正在拉取 ${item.name}（${item.symbol}）行情并加入自选…`);
      await request(`/api/stocks/${encodeURIComponent(item.symbol)}/sync`, {}, { method: "POST" });
      item.in_db = true;
    }
    await request(`/api/stocks/${encodeURIComponent(item.symbol)}/watchlist`, {}, {
      method: "PATCH", body: { is_default: next },
    });
    item.is_default = next;
    starBtn.setAttribute("aria-pressed", String(next));
    starBtn.textContent = next ? "★" : "☆";
    starBtn.title = next ? "移出自选" : "加入自选";
    const row = starBtn.closest(".suggest-row");
    const statusTag = row && row.querySelector(".tag");
    if (statusTag) statusTag.textContent = next ? "自选" : "已收录";
    showNotice(next ? `已将 ${item.name}（${item.symbol}）加入自选` : `已将 ${item.name}（${item.symbol}）移出自选`, { autoHide: true });
    await Promise.all([loadStats(), loadStocks()]);
  } catch (err) {
    showNotice(`自选操作失败：${err.message}`);
  } finally {
    starBtn.disabled = false;
  }
}

async function handleSearchSubmit() {
  if (suggestIndex >= 0 && suggestItems[suggestIndex]) {
    return openStockFromSearch(suggestItems[suggestIndex]);
  }
  const q = keywordInput.value.trim();
  if (!q) {
    keywordInput.focus();
    showNotice("请输入股票代码或简称，如 600519、茅台、比亚迪", { autoHide: true });
    return;
  }
  const version = ++searchVersion;
  try {
    const items = await request("/api/catalog/search", { q, limit: 8 });
    if (version !== searchVersion) return;
    if (!items.length) {
      closeSuggestions();
      showNotice("本地全市场名录中未找到匹配的股票", { autoHide: true });
      return;
    }
    const exact = items.length === 1
      ? items[0]
      : items.find((s) => s.symbol === q || s.name.toLowerCase() === q.toLowerCase());
    if (exact) {
      await openStockFromSearch(exact);
    } else {
      showSuggestions(items);
      showNotice(`找到 ${items.length} 只相关股票，请点击下方联想项直达详情`, { autoHide: true });
    }
  } catch (err) {
    if (version === searchVersion) showNotice(`名录查询失败：${err.message}`);
  }
}

// ==================== 事件绑定 ====================

keywordInput.addEventListener("input", () => {
  const version = closeSuggestions();
  const q = keywordInput.value.trim();
  if (!q) {
    showNotice("");
    return;
  }
  searchTimer = setTimeout(async () => {
    try {
      const items = await request("/api/catalog/search", { q, limit: 8 });
      if (version === searchVersion) showSuggestions(items);
    } catch (err) {
      if (version === searchVersion) showNotice(`名录查询失败：${err.message}`);
    }
  }, 180);
});

keywordInput.addEventListener("keydown", (e) => {
  if (e.isComposing) return;
  if (e.key === "ArrowDown" && !suggestions.hidden && suggestItems.length) {
    e.preventDefault();
    suggestIndex = (suggestIndex + 1) % suggestItems.length;
    highlightSuggestion(suggestIndex);
  } else if (e.key === "ArrowUp" && !suggestions.hidden && suggestItems.length) {
    e.preventDefault();
    suggestIndex = (suggestIndex - 1 + suggestItems.length) % suggestItems.length;
    highlightSuggestion(suggestIndex);
  } else if (e.key === "Enter") {
    e.preventDefault();
    handleSearchSubmit();
  }
});

suggestions.addEventListener("click", (event) => {
  const starBtn = event.target.closest(".suggest-star");
  if (starBtn) {
    const item = suggestItems[Number(starBtn.dataset.index)];
    if (item) quickToggleStarFromSearch(item, starBtn);
    return;
  }
  const mainBtn = event.target.closest(".suggest-main");
  if (mainBtn) {
    const item = suggestItems[Number(mainBtn.dataset.index)];
    if (item) openStockFromSearch(item);
  }
});

scopeTabsEl.addEventListener("click", (event) => {
  const tab = event.target.closest(".scope-tab");
  if (tab && tab.dataset.scope !== activeScope) {
    switchScope(tab.dataset.scope);
  }
});

industryPillsEl.addEventListener("click", (event) => {
  const pill = event.target.closest(".pill-btn");
  if (!pill) return;
  const industry = pill.dataset.industry || "";
  activeIndustry = (industry && activeIndustry === industry) ? "" : industry;
  currentPage = 1;
  renderIndustryPills();
  loadStocks();
});

document.getElementById("stock-list").addEventListener("click", async (event) => {
  const emptyAction = event.target.closest("[data-action]");
  if (emptyAction) {
    if (emptyAction.dataset.action === "go-featured") switchScope("featured");
    else if (emptyAction.dataset.action === "clear-industry") {
      activeIndustry = "";
      currentPage = 1;
      renderIndustryPills();
      loadStocks();
    }
    return;
  }

  const industryBtn = event.target.closest(".tag-filter");
  if (industryBtn) {
    const industry = industryBtn.dataset.industry || "";
    activeIndustry = activeIndustry === industry ? "" : industry;
    currentPage = 1;
    renderIndustryPills();
    loadStocks();
    return;
  }

  const starBtn = event.target.closest(".watch-star");
  if (starBtn) {
    starBtn.disabled = true;
    const next = starBtn.getAttribute("aria-pressed") !== "true";
    const sym = starBtn.dataset.symbol;
    const name = starBtn.dataset.name || sym;
    try {
      await request(`/api/stocks/${encodeURIComponent(sym)}/watchlist`, {}, {
        method: "PATCH", body: { is_default: next },
      });
      const tip = next
        ? `已将 ${name}（${sym}）加入「我的自选」`
        : `已将 ${name}（${sym}）移出自选，可在「热门精选」或「全部已收录」中找回`;
      showNotice(tip, { autoHide: true });
      await Promise.all([loadStats(), loadStocks()]);
    } catch (err) {
      starBtn.disabled = false;
      showNotice(`自选更新失败：${err.message}`);
    }
    return;
  }

  if (event.target.closest("a, button")) return;
  const row = event.target.closest("tr.stock-row");
  if (row && row.dataset.symbol) {
    location.href = `/detail.html?symbol=${encodeURIComponent(row.dataset.symbol)}`;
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
  setRefreshUI("更新中…", true, "正在逐只拉取全部已收录股票最新日线，请勿关闭页面…");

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

document.getElementById("btn-search").addEventListener("click", handleSearchSubmit);
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && (!suggestions.hidden || searchTimer)) {
    e.preventDefault();
    closeSuggestions();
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

syncScopeTabsUI();
syncSortUI();
loadStats();
loadStocks();
loadRefreshStatus();
loadIndices();
