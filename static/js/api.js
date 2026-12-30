// 所有页面共用的请求工具、格式化函数与主题切换

// 前后端在同一个地址时留空；如果页面跑在其他端口（如 Live Server 的 5500），改成 "http://127.0.0.1:8000"
const API_BASE = "";

// 仅对 GET 请求在临时断连或服务端 5xx 时短暂退避重试，写请求绝不重放
async function fetchWithRetry(url, init, retry) {
  const delays = retry && init.method === "GET" ? [300, 800, 1600] : [];
  for (let attempt = 0; ; attempt++) {
    try {
      const response = await fetch(url, init);
      if (attempt >= delays.length || ![500, 502, 503, 504].includes(response.status)) {
        return response;
      }
      console.warn(url, response.status, "即将重试");
    } catch (error) {
      if (attempt >= delays.length || error.name !== "TypeError") throw error;
      console.warn(url, error, "即将重试");
    }
    await new Promise((resolve) => setTimeout(resolve, delays[attempt]));
  }
}

// 统一的请求函数：拼接参数 → 发请求 → 检查状态 → 解析 JSON → 检查业务码
// options 可选：{ method: "POST", body: {...}, retry: false }（GET 默认开启短暂重试）
async function request(path, params = {}, options = {}) {
  const query = new URLSearchParams(params).toString();
  const url = query ? `${API_BASE}${path}?${query}` : `${API_BASE}${path}`;

  const method = (options.method || "GET").toUpperCase();
  const init = { method };
  if (options.body !== undefined) {
    init.headers = { "Content-Type": "application/json" };
    init.body = JSON.stringify(options.body);
  }

  const shouldRetry = options.retry ?? (method === "GET");
  const res = await fetchWithRetry(url, init, shouldRetry);

  // HTTP 状态码不是 2xx 时，fetch 不会报错，需要自己检查 res.ok
  if (!res.ok) {
    // 后端错误统一返回 {"detail": "..."}，优先把这句话原样显示给用户
    let message = `请求失败：HTTP ${res.status}`;
    try {
      const errorBody = await res.json();
      if (typeof errorBody.detail === "string" && errorBody.detail) message = errorBody.detail;
    } catch (_) {
      // 响应不是 JSON 时保留默认提示
    }
    throw new Error(message);
  }

  const body = await res.json();

  // 后端统一格式：code 为 0 才是业务成功
  if (body.code !== 0) {
    throw new Error(body.message || "业务处理失败");
  }

  return body.data;
}

// 把特殊字符转义，防止页面把用户输入当成 HTML 执行（防 XSS）
function escapeHtml(value) {
  const map = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
  return String(value).replace(/[&<>"']/g, (ch) => map[ch]);
}

// 涨跌幅显示：正数前面加 "+"，并保留两位小数
function formatPct(value) {
  const num = Number(value);
  const text = num.toFixed(2);
  return num >= 0 ? `+${text}%` : `${text}%`;
}

// 涨跌幅样式：涨红跌绿（国内行情软件的习惯）
function pctClass(value) {
  const num = Number(value);
  if (num > 0) return "up";
  if (num < 0) return "down";
  return "flat";
}

// 明暗主题切换（默认浅色，使用 localStorage 跨页面记住用户选择）
function initThemeToggle() {
  const btn = document.getElementById("btn-theme");
  if (!btn) return;

  function syncButton(theme) {
    btn.textContent = theme === "dark" ? "☀️ 浅色模式" : "🌙 暗夜看盘";
  }

  const current = document.documentElement.getAttribute("data-theme") === "dark" ? "dark" : "light";
  document.documentElement.setAttribute("data-theme", current);
  syncButton(current);

  btn.addEventListener("click", () => {
    const root = document.documentElement;
    const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    root.classList.add("theme-switching");
    root.setAttribute("data-theme", next);
    localStorage.setItem("stock_theme", next);
    syncButton(next);
    // 强制重排确保新主题颜色立即生效，再恢复平时的 hover 过渡效果
    void root.offsetWidth;
    root.classList.remove("theme-switching");
  });
}

initThemeToggle();
