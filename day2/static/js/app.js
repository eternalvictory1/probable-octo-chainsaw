// 列表页逻辑：加载统计、加载列表、渲染、筛选||股票首页的业务逻辑：加载统计卡片、加载股票列表、渲染表格、查询筛选、错误处理

async function loadStats() {
  //`await` 只能出现在 `async function` 里面，作用是 “等这个异步任务完成，拿到结果再往下走”**
  const data = await request("/api/stats");
  //拿到后端返回的统计 data，拼接 HTML，渲染到 id="stats" 的标签里
  //`.innerHTML = `...``把反引号里面的字符串当成 HTML，替换这个容器里面的内容。 `${变量}` 是模板字符串插值，把 JS 变量的值填进去。
  document.getElementById("stats").innerHTML = `
    <div class="card"><span>股票总数</span><strong>${data.total}</strong></div>
    <div class="card"><span>上涨 / 下跌</span>
      <strong><span class="up">${data.up_count}</span> / <span class="down">${data.down_count}</span></strong>
    </div>
    <div class="card"><span>平均涨跌幅</span>
      <strong class="${pctClass(data.avg_change_pct)}">${formatPct(data.avg_change_pct)}</strong>
    </div>
  `;
}

async function loadStocks() {
  // 获取两个筛选框的值，去掉关键词前后空格
  const keyword = document.getElementById("filter-keyword").value.trim();
  const industry = document.getElementById("filter-industry").value;

  // 默认参数：第 1 页，每页 10 条
  // 判断：关键词不为空，才加到参数里；行业不为空，才加到参数里,空字符串的参数不传，避免后端把它当成有效条件
  const params = { page: 1, page_size: 10 };
  if (keyword) params.keyword = keyword;
  if (industry) params.industry = industry;

  // 带着参数请求 /api/stocks 接口
  const data = await request("/api/stocks", params);
  // 渲染列表；如果 data.items 是 undefined/null，就用空数组 []，防止报错
  renderList(data.items || []);   // items 不存在时按空数组处理
}

//纯渲染函数，接收股票数组 `items`，把数组转成表格行，不发请求
function renderList(items) {
  const tbody = document.getElementById("stock-list");

  // 空数据：给出友好提示，而不是留一张空表
  if (items.length === 0) {
    tbody.innerHTML = '<tr><td colspan="6" class="empty">暂无数据</td></tr>';
    return;
  }

  //`escapeHtml()`：代码、名称、行业做转义，防止 XSS
  //`encodeURIComponent(s.symbol)`：重点！如果股票代码有特殊字符（比如 `600.A`），自动编码，保证 URL 参数不会乱掉
  //`.join("")`：`map` 返回的是数组，拼接成一整串 HTML，一次性赋值给 `innerHTML`
  tbody.innerHTML = items.map((s) => `
    <tr>
      <td>${escapeHtml(s.symbol)}</td>
      <td>${escapeHtml(s.name)}</td>
      <td>${escapeHtml(s.industry)}</td>
      <td>${s.close.toFixed(2)}</td>
      <td class="${pctClass(s.change_pct)}">${formatPct(s.change_pct)}</td>
      <td><a href="/detail.html?symbol=${encodeURIComponent(s.symbol)}">详情</a></td>
    </tr>
  `).join("");
}

// 页面加载完成后执行
//给【查询】按钮绑定点击事件：点击就执行 `loadStocks()`，按当前输入的条件重新拉列表
document.getElementById("btn-search").addEventListener("click", loadStocks);

//`loadStats()` 是异步函数，如果里面抛出错误（网络失败、后端业务报错），进到 `.catch`。
// - `textContent`：纯文本写入，不会解析 HTML，安全
// - 展示错误信息给用户
loadStats().catch((err) => {
  document.getElementById("stats").textContent = `统计加载失败：${err.message}`;
});

//列表加载失败捕获：在表格里输出红色报错行，错误消息使用 `escapeHtml` 转义。`.error` 对应 css 红色文字。
loadStocks().catch((err) => {
  document.getElementById("stock-list").innerHTML =
    `<tr><td colspan="6" class="error">列表加载失败：${escapeHtml(err.message)}</td></tr>`;
});

//作用：页面打开 → 绑定查询按钮点击事件 → 自动调用 `loadStats` 加载统计卡片 + `loadStocks` 加载第一页列表 → `loadStocks` 调用 `renderList` 渲染表格。
// 用户填关键词、选行业、点查询 → 再次运行 `loadStocks`，带上新参数刷新表格。
// 任意一步接口出错，都会 catch 住，显示友好错误提示，页面不会直接卡死。