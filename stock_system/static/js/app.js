// 列表页逻辑：加载统计、加载列表、渲染、筛选与排序

let sortOrder = "desc"; // 默认按涨跌幅从高到低

async function loadStats() {
  const data = await request("/api/stats");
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
}

async function loadStocks() {
  const keyword = document.getElementById("filter-keyword").value.trim();
  const industry = document.getElementById("filter-industry").value;

  const params = { page: 1, page_size: 10, order: sortOrder };
  if (keyword) params.keyword = keyword;
  if (industry) params.industry = industry;

  const data = await request("/api/stocks", params);
  renderList(data.items || []);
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
  loadStocks().catch((err) => {
    document.getElementById("stock-list").innerHTML =
      `<tr><td colspan="6" class="error">列表加载失败：${escapeHtml(err.message)}</td></tr>`;
  });
}

// 绑定筛选与排序交互（点击查询、切换行业、按回车、点表头排序）
document.getElementById("btn-search").addEventListener("click", loadStocks);
document.getElementById("filter-industry").addEventListener("change", loadStocks);
document.getElementById("filter-keyword").addEventListener("keydown", (e) => {
  if (e.key === "Enter") loadStocks();
});
document.getElementById("sort-change-pct").addEventListener("click", toggleChangePctSort);

loadStats().catch((err) => {
  document.getElementById("stats").innerHTML =
    `<div class="card"><span class="card-label">市场统计</span><p class="error">统计加载失败：${escapeHtml(err.message)}</p></div>`;
});

loadStocks().catch((err) => {
  document.getElementById("stock-list").innerHTML =
    `<tr><td colspan="6" class="error">列表加载失败：${escapeHtml(err.message)}</td></tr>`;
});
