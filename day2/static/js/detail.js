// 详情页逻辑：从网址里取 symbol → 请求详情 → 渲染基本信息和最近行情

//`location.search`：拿到 URL `?` 后面的查询串，例如 `?symbol=600000&days=20`，`new URLSearchParams(...)` 解析查询参数
const pageParams = new URLSearchParams(location.search);
//取出股票代码
const symbol = pageParams.get("symbol");
//读取 `days` 参数
const days = pageParams.get("days") || 30;   // 可选：?days=10 表示只看最近 10 个交易日

//提前拿到页面上 `<div id="detail">` 容器，后面用来放详情或者报错信息。
const box = document.getElementById("detail");

//成交量单位转换。原始单位一般是 “手”，除以一万，保留两位小数，展示成 `xx.xx 万手`
function formatVolume(value) {
  return (value / 10000).toFixed(2) + " 万手";
}

//异步函数，接收股票代码，负责请求后端详情接口并渲染页面。
async function loadDetail(stockCode) {
  const data = await request(`/api/stocks/${stockCode}`, { days });
  const s = data.stock;
  //遍历每一条历史行情记录 `h`，动态生成一行表格 `<tr>`
  //`h.ma5 === null ? "-" : ...`：均线刚开始计算时没有值（前几天 MA5、MA10 为空），显示横杠 `-`，而不是 `null`
  const rows = data.history.map((h) => `
    <tr>
      <td>${escapeHtml(h.trade_date)}</td>
      <td>${h.open.toFixed(2)}</td>
      <td>${h.high.toFixed(2)}</td>
      <td>${h.low.toFixed(2)}</td>
      <td>${h.close.toFixed(2)}</td>
      <td>${formatVolume(h.volume)}</td>
      <td class="${pctClass(h.change_pct)}">${formatPct(h.change_pct)}</td>
      <td>${h.ma5 === null ? "-" : h.ma5.toFixed(2)}</td>
      <td>${h.ma10 === null ? "-" : h.ma10.toFixed(2)}</td>
    </tr>
  `).join("");

  //把拼接好的整体 HTML 放进页面容器：
  // - `.detail-card` 是 style.css 定义的卡片样式，放个股基础信息：名称、代码、行业、最新价、涨跌幅
  // - 再输出小标题 + 历史行情表格，表头依次对应日期、开盘、最高、最低、收盘、成交量、涨跌幅、5 日均线、10 日均线
  box.innerHTML = `
    <div class="detail-card">
      <h2>${escapeHtml(s.name)} <small>${escapeHtml(s.symbol)}</small></h2>
      <p>行业：${escapeHtml(s.industry)}</p>
      <p>最新价：${s.close.toFixed(2)}</p>
      <p>涨跌幅：<span class="${pctClass(s.change_pct)}">${formatPct(s.change_pct)}</span></p>
    </div>

    <h3>最近 ${data.history.length} 个交易日</h3>
    <table>
      <thead>
        <tr>
          <th>日期</th>
          <th>开盘</th>
          <th>最高</th>
          <th>最低</th>
          <th>收盘</th>
          <th>成交量</th>
          <th>涨跌幅</th>
          <th>MA5</th>
          <th>MA10</th>
        </tr>
      </thead>
      <tbody>${rows}</tbody>
    </table>
  `;
}

//统一报错函数：接收错误文字，转义后以红色提示展示在详情容器里，避免重复写报错代码
function showError(message) {
  box.innerHTML = `<p class="error">${escapeHtml(message)}</p>`;
}

//入口判断：
// - 如果 `symbol` 为空（直接打开详情页、不带参数）：提示用户要从列表点击详情跳转进来
// - 有 `symbol`：调用加载详情；`.catch` 捕获网络、后端业务异常，交给 `showError` 展示错误
if (!symbol) {
  showError("网址缺少 symbol 参数，请从列表页进入。");
} else {
  loadDetail(symbol).catch((err) => showError(`详情加载失败：${err.message}`));
}

//作用：览器打开 `detail.html?symbol=xxx`
//
// 1. 解析 url 参数，拿到 `symbol`、`days`（默认 30）
// 2. 判断有没有股票代码，没有直接报错
// 3. 有代码 → 请求 `/api/stocks/{symbol}?days=30`
// 4. 拿到个股基础信息 + 历史行情数组
// 5. map 循环生成历史行情表格行
// 6. 把卡片信息 + 表格一起渲染到页面
// 7. 接口出错就显示错误提示