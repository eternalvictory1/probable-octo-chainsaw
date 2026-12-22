// 所有页面共用的请求工具

//`API_BASE`：接口基础地址。
// - 空字符串：前端页面和 FastAPI 后端同源、同端口，直接用相对路径 `/api/xxx`。
// - 如果用 VSCode Live Server 打开 html（端口 5500），和 uvicorn 的 8000 不同源，就要填后端完整地址，不然请求跨域。
// 前后端在同一个地址时留空；如果页面跑在其他端口（如 Live Server 的 5500），改成 "http://127.0.0.1:8000"
const API_BASE = "";

// 统一的请求函数：拼接参数 → 发请求 → 检查状态 → 解析 JSON → 检查业务码
async function request(path, params = {}) {
  //- `URLSearchParams(params)`：把 JS 对象 `{keyword:"茅台", industry:"消费"}` 自动转成 `keyword=茅台&industry=消费` 这种查询字符串。
  // - 如果有参数，拼接 `?` 和参数；没有参数就直接用原路径。
  const query = new URLSearchParams(params).toString();
  const url = query ? `${API_BASE}${path}?${query}` : `${API_BASE}${path}`;

  //`fetch` 浏览器原生发起 GET 请求；`await` 等待服务器响应回来，结果放到 `res`
  const res = await fetch(url);

  //`fetch` 只有网络根本不通才会抛异常；404、500 这类返回依然会进到成功分支，所以手动判断 `res.ok`（200~299 才为 true）
  // HTTP 状态码不是 2xx 时，fetch 不会报错，需要自己检查 res.ok
  //`throw` 抛出错误，调用这个 `request()` 的地方用 `try-catch` 捕获
  if (!res.ok) {
    throw new Error(`请求失败：HTTP ${res.status}`);
  }

  //把后端返回的 JSON 字符串解析成 JS 对象
  const body = await res.json();

  // 后端统一格式：code 为 0 才是业务成功
  if (body.code !== 0) {
    throw new Error(body.message || "业务处理失败");
  }

  return body.data;
}

// 把特殊字符转义，防止页面把用户输入当成 HTML 执行
function escapeHtml(value) {
  //这是一张字符映射表：把危险的特殊符号，换成对应的 HTML 实体
  const map = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  //1. **`String(value)`**
  // 先把入参强制转为字符串。如果传数字、`null`、`undefined`，避免 `replace` 报错。
  // 2. **`/[&<>"']/g`**
  // 正则表达式：
  //    - `[&<>"']`：匹配括号里面任意一个字符
  //    - 末尾的 `g`：global 全局匹配，找到所有符合的字符，不只替换第一个。
  // 3. **`(ch) => map[ch]`**`replace` 的回调：每匹配到一个字符 `ch`，就去 `map` 对象里面找对应的替换值返回。
  return String(value).replace(/[&<>"']/g, (ch) => map[ch]);
}

// 涨跌幅显示：正数前面加 "+"，并保留两位小数
function formatPct(value) {
  const text = Number(value).toFixed(2);
  return value >= 0 ? `+${text}%` : `${text}%`;
}

// 涨跌幅样式：涨红跌绿（国内行情软件的习惯）
function pctClass(value) {
  if (value > 0) return "up";
  if (value < 0) return "down";
  return "flat";
}

//`api.js` 是公共底层：
//
// 1. 统一发 GET 请求，统一处理 HTTP 错误 + 后端业务码；
// 2. 提供转义函数，安全渲染用户输入；
// 3. 提供两个行情格式化函数，列表页、详情页都可以复用，代码不用重复写。