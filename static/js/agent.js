// 做法一前端组件：详情页「✨ AI 智能诊股」摘要卡 + 全站右下角「右侧滑出 AI 抽屉」（含内置智谱/Gemini API 绑定）
// 依赖 api.js 提供的 request() 与 escapeHtml()

(function () {
  const STORAGE_KEY = "stock_agent_llm_config_v1";

  let serverConfig = null;
  let serverConfigPromise = null;

  // 当前抽屉上下文（首页为 null；详情页通过 setAiDrawerStock 注入当前股票）
  const drawerState = {
    mounted: false,
    open: false,
    view: "chat",          // "chat" | "settings"
    stock: null,           // { symbol, name, industry, close, change_pct } | null
    history: [],
    busy: false,
    reqVersion: 0,
    settingsMode: "default",
    settingsProvider: "zhipu",
  };

  function loadUserConfig() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (!parsed || typeof parsed !== "object" || parsed.mode !== "custom") return null;
      return {
        mode: "custom",
        provider: String(parsed.provider || "zhipu"),
        api_key: String(parsed.api_key || ""),
        base_url: String(parsed.base_url || ""),
        model: String(parsed.model || ""),
      };
    } catch (_) {
      return null;
    }
  }

  function saveUserConfig(cfg) {
    if (!cfg || cfg.mode !== "custom") {
      localStorage.removeItem(STORAGE_KEY);
    } else {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(cfg));
    }
    window.dispatchEvent(new CustomEvent("stock-llm-config-changed"));
  }

  async function fetchServerConfig() {
    if (serverConfig) return serverConfig;
    if (!serverConfigPromise) {
      serverConfigPromise = request("/api/agent/config")
        .then((data) => {
          serverConfig = data;
          return data;
        })
        .catch(() => ({
          default_provider: "zhipu",
          default_configured: false,
          providers: [
            {
              id: "zhipu",
              name: "智谱 AI（BigModel）",
              default_model: "glm-4-flash-250414",
              models: ["glm-4-flash-250414", "glm-4-flash", "glm-4-air"],
              server_configured: false,
              needs_base_url: false,
              doc_url: "https://open.bigmodel.cn/",
              note: "国内直连，Flash 系列免充值不限量，默认推荐",
            },
            {
              id: "gemini",
              name: "Google Gemini",
              default_model: "gemini-2.5-flash",
              models: ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-2.5-pro"],
              server_configured: false,
              needs_base_url: false,
              doc_url: "https://aistudio.google.com/apikey",
              note: "Google 官方免费额度高（需当前网络可访问 Google）",
            },
            {
              id: "custom",
              name: "自定义（OpenAI 兼容）",
              default_model: "",
              models: [],
              server_configured: false,
              needs_base_url: true,
              doc_url: "",
              note: "兼容阿里云百炼、魔搭 ModelScope、DeepSeek、硅基流动等 OpenAI 格式接口",
            },
          ],
        }));
    }
    return serverConfigPromise;
  }

  function findProviderSpec(cfg, id) {
    const list = (cfg && cfg.providers) || [];
    return list.find((p) => p.id === id) || list[0] || {
      id: "zhipu", name: "智谱 AI", default_model: "glm-4-flash-250414", models: [], needs_base_url: false,
    };
  }

  function getActiveSummary(cfg) {
    const user = loadUserConfig();
    if (user && user.api_key) {
      const spec = findProviderSpec(cfg, user.provider);
      const model = user.model || spec.default_model || "自定义模型";
      return {
        ready: true,
        custom: true,
        label: `已绑定 · ${spec.name.split("（")[0]} · ${model}`,
      };
    }
    const defId = (cfg && cfg.default_provider) || "zhipu";
    const spec = findProviderSpec(cfg, defId);
    const ready = Boolean(cfg && cfg.default_configured);
    return {
      ready,
      custom: false,
      label: ready
        ? `默认 · ${spec.name.split("（")[0]} · ${spec.default_model}`
        : "未配置密钥 · 点 ⚙️ 绑定智谱或 Gemini",
    };
  }

  function getRequestLlmPayload() {
    const user = loadUserConfig();
    if (!user || !user.api_key) return null;
    const payload = { provider: user.provider, api_key: user.api_key };
    if (user.model) payload.model = user.model;
    if (user.provider === "custom" && user.base_url) payload.base_url = user.base_url;
    return payload;
  }

  // 安全轻量 Markdown 渲染：先全量 escapeHtml 防 XSS，再做白名单结构转换
  function renderSafeMarkdown(rawText) {
    const escaped = escapeHtml(rawText || "");
    const lines = escaped.replace(/\r\n/g, "\n").split("\n");
    const out = [];
    let inUl = false;
    let inOl = false;

    function closeLists() {
      if (inUl) { out.push("</ul>"); inUl = false; }
      if (inOl) { out.push("</ol>"); inOl = false; }
    }

    function inlineFormat(line) {
      return line
        .replace(/`([^`]+)`/g, "<code>$1</code>")
        .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    }

    for (const rawLine of lines) {
      const line = rawLine.trim();
      if (!line) { closeLists(); continue; }
      const heading = line.match(/^#{1,4}\s+(.+)$/);
      if (heading) {
        closeLists();
        out.push(`<h4 class="ai-md-h">${inlineFormat(heading[1])}</h4>`);
        continue;
      }
      const ulMatch = line.match(/^[-*•]\s+(.+)$/);
      if (ulMatch) {
        if (inOl) { out.push("</ol>"); inOl = false; }
        if (!inUl) { out.push('<ul class="ai-md-list">'); inUl = true; }
        out.push(`<li>${inlineFormat(ulMatch[1])}</li>`);
        continue;
      }
      const olMatch = line.match(/^\d+[.、]\s+(.+)$/);
      if (olMatch) {
        if (inUl) { out.push("</ul>"); inUl = false; }
        if (!inOl) { out.push('<ol class="ai-md-list">'); inOl = true; }
        out.push(`<li>${inlineFormat(olMatch[1])}</li>`);
        continue;
      }
      closeLists();
      out.push(`<p class="ai-md-p">${inlineFormat(line)}</p>`);
    }
    closeLists();
    return out.join("") || '<p class="ai-md-p">（无内容）</p>';
  }

  function stanceClass(stance) {
    if (stance === "偏多") return "up";
    if (stance === "偏空") return "down";
    return "flat";
  }

  // ==================== 1. 详情页紧凑「✨ AI 智能诊股」摘要卡 ====================

  function initStockDiagnosis(stock) {
    const panel = document.getElementById("diagnosis-panel");
    if (!panel || !stock) return;

    let diagVersion = 0;

    function renderIdle() {
      panel.innerHTML = `
        <div class="diag-bar">
          <div class="diag-bar-left">
            <span class="diag-spark" aria-hidden="true">✨</span>
            <div>
              <h3>AI 智能诊股摘要</h3>
              <p class="diag-sub">一键综合 ${escapeHtml(stock.name)} 近期日线、11 项量价趋势、实时新闻与大盘环境，生成 30 秒速览结论</p>
            </div>
          </div>
          <div class="diag-bar-actions">
            <button type="button" id="btn-run-diag" class="diag-run-btn">生成诊股摘要</button>
            <button type="button" id="btn-diag-drawer" class="action-link">侧边栏追问 →</button>
          </div>
        </div>`;
      document.getElementById("btn-run-diag").onclick = runDiagnosis;
      document.getElementById("btn-diag-drawer").onclick = () => openAiDrawer({ view: "chat" });
    }

    async function runDiagnosis() {
      const version = ++diagVersion;
      panel.innerHTML = `
        <div class="diag-bar">
          <div class="diag-bar-left">
            <span class="ai-dots" aria-hidden="true"><span></span><span></span><span></span></span>
            <div>
              <h3>正在为 ${escapeHtml(stock.name)} 生成智能诊股…</h3>
              <p class="diag-sub">正在读取日线均线、趋势模型、实时新闻情绪与大盘指数</p>
            </div>
          </div>
        </div>`;

      const customLlm = getRequestLlmPayload();
      try {
        const data = await request(
          `/api/stocks/${encodeURIComponent(stock.symbol)}/agent/diagnosis`,
          {},
          { method: "POST", body: customLlm ? { llm: customLlm } : {}, retry: false },
        );
        if (version !== diagVersion) return;

        const tone = stanceClass(data.stance);
        const tools = (data.used_tools || [])
          .map((t) => `<span class="ai-tool-chip" title="${escapeHtml(t.detail || "")}">${escapeHtml(t.name)}</span>`)
          .join("");
        const modelInfo = `${data.provider_name ? data.provider_name.split("（")[0] : data.provider} · ${data.model}`;

        panel.innerHTML = `
          <div class="diag-result">
            <div class="diag-head">
              <div class="diag-headline-group">
                <span class="badge ${tone}">${escapeHtml(data.stance)}</span>
                <strong class="diag-headline">${escapeHtml(data.headline)}</strong>
              </div>
              <div class="diag-head-tools">
                ${tools}
              </div>
            </div>
            <div class="diag-cards">
              <div class="diag-item">
                <span class="diag-item-label">📈 技术面</span>
                <p>${escapeHtml(data.technical)}</p>
              </div>
              <div class="diag-item">
                <span class="diag-item-label">📰 消息面</span>
                <p>${escapeHtml(data.sentiment)}</p>
              </div>
              <div class="diag-item">
                <span class="diag-item-label">⚠️ 风险提示</span>
                <p>${escapeHtml(data.risk)}</p>
              </div>
            </div>
            <div class="diag-foot">
              <span class="diag-meta">${escapeHtml(modelInfo)} · ${escapeHtml(data.generated_at || "")} · ${escapeHtml(data.disclaimer || "")}</span>
              <div class="diag-foot-actions">
                <button type="button" id="btn-rerun-diag" class="action-link">重新生成</button>
                <button type="button" id="btn-diag-ask" class="action-link">打开侧边栏继续追问 →</button>
              </div>
            </div>
          </div>`;
        document.getElementById("btn-rerun-diag").onclick = runDiagnosis;
        document.getElementById("btn-diag-ask").onclick = () => openAiDrawer({ view: "chat" });
      } catch (err) {
        if (version !== diagVersion) return;
        const needKey = /API Key|密钥|未配置|401/i.test(err.message || "");
        panel.innerHTML = `
          <div class="diag-bar is-error">
            <div class="diag-bar-left">
              <span class="diag-spark" aria-hidden="true">✨</span>
              <div>
                <h3>AI 智能诊股暂未生成</h3>
                <p class="diag-sub diag-err-text">${escapeHtml(err.message || "生成失败，请稍后重试")}</p>
              </div>
            </div>
            <div class="diag-bar-actions">
              ${needKey ? '<button type="button" id="btn-diag-bind" class="diag-run-btn">⚙️ 绑定智谱 / Gemini</button>' : ""}
              <button type="button" id="btn-diag-retry" class="action-link">重试</button>
            </div>
          </div>`;
        const bindBtn = document.getElementById("btn-diag-bind");
        if (bindBtn) bindBtn.onclick = () => openAiDrawer({ view: "settings" });
        document.getElementById("btn-diag-retry").onclick = runDiagnosis;
      }
    }

    renderIdle();
  }

  // ==================== 2. 全站通用右下角悬浮按钮 + 右侧滑出抽屉 ====================

  function getDrawerQuickPrompts() {
    if (drawerState.stock) {
      const s = drawerState.stock;
      return [
        { label: "综合复盘", prompt: `请综合 ${s.name}（${s.symbol}）的近期日线、11 项技术趋势、实时新闻和大盘环境做一次简明复盘。` },
        { label: "均线与 RSI", prompt: `解读 ${s.name} 当前的 MA5/MA10 均线位置、成交量与 RSI(6) 信号。` },
        { label: "对比同行", prompt: `把 ${s.name} 和同行业已收录股票以及今天的大盘表现做个对比。` },
      ];
    }
    return [
      { label: "自选股速览", prompt: "帮我总结今天大盘指数和我的自选股整体表现，哪只最强、哪只偏弱？" },
      { label: "强弱对比", prompt: "从当前已收录的股票里，按涨跌幅和行业帮我梳理今天的强弱分化。" },
      { label: "查贵州茅台", prompt: "帮我查一下贵州茅台最近的走势、技术趋势信号和最新新闻情绪。" },
    ];
  }

  function mountDrawer() {
    if (drawerState.mounted) return;
    drawerState.mounted = true;

    const fab = document.createElement("button");
    fab.type = "button";
    fab.id = "ai-fab";
    fab.className = "ai-fab";
    fab.setAttribute("aria-label", "打开 AI 投研助手");
    fab.setAttribute("aria-expanded", "false");
    fab.innerHTML = '<span class="ai-fab-icon" aria-hidden="true">✨</span><span>AI 助手</span>';

    const drawer = document.createElement("aside");
    drawer.id = "ai-drawer";
    drawer.className = "ai-drawer";
    drawer.setAttribute("aria-label", "AI 股票助手侧边栏");
    drawer.setAttribute("aria-hidden", "true");
    drawer.innerHTML = `
      <div class="ai-drawer-head">
        <div class="ai-drawer-title">
          <h3>✨ AI 股票助手</h3>
          <span class="ai-drawer-context" id="ai-drawer-context">大盘与自选看板</span>
        </div>
        <div class="ai-drawer-head-btns">
          <button type="button" class="ai-icon-btn" id="ai-btn-settings" title="配置智谱 AI / Google Gemini 接口">⚙️</button>
          <button type="button" class="ai-icon-btn" id="ai-btn-clear" title="清空当前对话">🗑</button>
          <button type="button" class="ai-icon-btn" id="ai-btn-close" title="收起侧边栏（Esc）">✕</button>
        </div>
      </div>

      <div class="ai-drawer-status-bar">
        <span class="ai-engine-badge" id="ai-engine-badge">读取模型配置…</span>
      </div>

      <!-- 视图 A：对话区 -->
      <div class="ai-drawer-chat-view" id="ai-chat-view">
        <div class="ai-drawer-messages" id="ai-drawer-messages" role="log" aria-live="polite"></div>
        <div class="ai-drawer-quick" id="ai-drawer-quick"></div>
        <form class="ai-drawer-form" id="ai-drawer-form">
          <textarea id="ai-drawer-input" rows="2" maxlength="500"
            placeholder="针对当前页面提问…（Enter 发送，Shift+Enter 换行）"
            aria-label="输入问题"></textarea>
          <button type="submit" id="ai-drawer-send" class="ai-drawer-send">发送</button>
        </form>
        <div class="ai-drawer-disclaimer">数据来自本系统公开行情与资讯，仅供学习参考，不构成投资建议。</div>
      </div>

      <!-- 视图 B：抽屉内平滑切换的「智谱 / Gemini / 自定义」API 设置页 -->
      <div class="ai-drawer-settings-view" id="ai-settings-view" hidden>
        <div class="ai-settings-scroll">
          <div class="ai-mode-tabs" role="tablist">
            <button type="button" class="ai-mode-btn" data-mode="default">系统默认（智谱）</button>
            <button type="button" class="ai-mode-btn" data-mode="custom">绑定我的 API</button>
          </div>

          <div id="ai-default-info" class="ai-settings-card"></div>

          <div id="ai-custom-fields" hidden>
            <div class="ai-field">
              <label>模型服务商</label>
              <div class="ai-provider-row" id="ai-provider-row"></div>
            </div>
            <div class="ai-field" id="ai-baseurl-wrap" hidden>
              <label for="ai-baseurl">Base URL（仅限 https://）</label>
              <input id="ai-baseurl" type="url" placeholder="https://dashscope.aliyuncs.com/compatible-mode/v1">
            </div>
            <div class="ai-field">
              <div class="ai-field-row">
                <label for="ai-apikey">API Key</label>
                <a id="ai-doc-link" href="#" target="_blank" rel="noopener noreferrer" hidden>免费申请 Key ↗</a>
              </div>
              <div class="ai-key-wrap">
                <input id="ai-apikey" type="password" autocomplete="off" placeholder="粘贴 API Key（仅存本机浏览器）">
                <button type="button" id="ai-key-eye" class="ai-small-btn">显示</button>
              </div>
            </div>
            <div class="ai-field">
              <label for="ai-model">模型名称</label>
              <input id="ai-model" type="text" placeholder="输入或点选下方推荐模型">
              <div class="ai-model-chips" id="ai-model-chips"></div>
              <p class="ai-field-note" id="ai-provider-note"></p>
            </div>
          </div>

          <div id="ai-settings-msg" class="ai-settings-msg" role="status" aria-live="polite"></div>
        </div>

        <div class="ai-settings-foot">
          <button type="button" id="ai-set-reset" class="ai-small-btn">恢复默认</button>
          <div class="ai-settings-foot-right">
            <button type="button" id="ai-set-test" class="action-link">测试连接</button>
            <button type="button" id="ai-set-save" class="diag-run-btn">保存并启用</button>
          </div>
        </div>
      </div>
    `;

    document.body.appendChild(fab);
    document.body.appendChild(drawer);

    fab.onclick = () => {
      if (drawerState.open) closeAiDrawer();
      else openAiDrawer({ view: "chat" });
    };
    document.getElementById("ai-btn-close").onclick = closeAiDrawer;
    document.getElementById("ai-btn-clear").onclick = resetDrawerConversation;
    document.getElementById("ai-btn-settings").onclick = () => {
      switchDrawerView(drawerState.view === "settings" ? "chat" : "settings");
    };
    document.getElementById("ai-engine-badge").onclick = () => switchDrawerView("settings");

    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && drawerState.open) closeAiDrawer();
    });

    // 对话区交互
    const form = document.getElementById("ai-drawer-form");
    const input = document.getElementById("ai-drawer-input");
    form.addEventListener("submit", (e) => {
      e.preventDefault();
      sendDrawerMessage(input.value);
    });
    input.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
        e.preventDefault();
        sendDrawerMessage(input.value);
      }
    });

    document.getElementById("ai-drawer-quick").addEventListener("click", (e) => {
      const btn = e.target.closest("[data-qidx]");
      if (!btn || drawerState.busy) return;
      const list = getDrawerQuickPrompts();
      const item = list[Number(btn.dataset.qidx)];
      if (item) sendDrawerMessage(item.prompt);
    });

    // 设置页交互
    drawer.querySelectorAll(".ai-mode-btn").forEach((btn) => {
      btn.onclick = () => {
        drawerState.settingsMode = btn.dataset.mode;
        renderSettingsView();
      };
    });

    document.getElementById("ai-key-eye").onclick = () => {
      const el = document.getElementById("ai-apikey");
      const eye = document.getElementById("ai-key-eye");
      const show = el.type === "password";
      el.type = show ? "text" : "password";
      eye.textContent = show ? "隐藏" : "显示";
    };

    document.getElementById("ai-set-reset").onclick = () => {
      saveUserConfig(null);
      drawerState.settingsMode = "default";
      renderSettingsView();
      setSettingsMsg("已清除本地自定义密钥，恢复使用系统默认智谱配置。", "ok");
    };

    document.getElementById("ai-set-test").onclick = async () => {
      const btn = document.getElementById("ai-set-test");
      const payload = readSettingsPayload();
      if (drawerState.settingsMode === "custom" && !payload.api_key) {
        setSettingsMsg("请先粘贴您的 API Key 再测试连接。", "err");
        return;
      }
      btn.disabled = true;
      btn.textContent = "测试中…";
      setSettingsMsg("正在测试连接…", "info");
      try {
        const res = await request("/api/agent/test", {}, {
          method: "POST",
          body: drawerState.settingsMode === "custom" ? payload : {},
          retry: false,
        });
        setSettingsMsg(res.message || "连接成功！", "ok");
      } catch (err) {
        setSettingsMsg(`连接失败：${err.message}`, "err");
      } finally {
        btn.disabled = false;
        btn.textContent = "测试连接";
      }
    };

    document.getElementById("ai-set-save").onclick = () => {
      if (drawerState.settingsMode === "default") {
        saveUserConfig(null);
        setSettingsMsg("已切换为系统默认配置。", "ok");
        setTimeout(() => switchDrawerView("chat"), 400);
        return;
      }
      const payload = readSettingsPayload();
      if (!payload.api_key) {
        setSettingsMsg("请先填写 API Key，或切回「系统默认（智谱）」。", "err");
        return;
      }
      if (payload.provider === "custom" && (!payload.base_url || !payload.model)) {
        setSettingsMsg("自定义接口需填写 Base URL 和模型名称。", "err");
        return;
      }
      saveUserConfig({ mode: "custom", ...payload });
      setSettingsMsg("已保存（仅存当前浏览器本地），立即生效！", "ok");
      setTimeout(() => switchDrawerView("chat"), 400);
    };

    window.addEventListener("stock-llm-config-changed", refreshEngineBadge);
    renderDrawerContext();
    resetDrawerConversation();
    refreshEngineBadge();
  }

  async function refreshEngineBadge() {
    const badge = document.getElementById("ai-engine-badge");
    if (!badge) return;
    const cfg = await fetchServerConfig();
    const summary = getActiveSummary(cfg);
    badge.textContent = summary.label;
    badge.className = `ai-engine-badge ${summary.ready ? "is-ready" : "is-warn"}`;
    badge.title = "点击切换智谱 AI / Google Gemini 或绑定个人密钥";
  }

  function renderDrawerContext() {
    const ctxEl = document.getElementById("ai-drawer-context");
    const quickEl = document.getElementById("ai-drawer-quick");
    const inputEl = document.getElementById("ai-drawer-input");
    if (!ctxEl || !quickEl) return;

    if (drawerState.stock) {
      const s = drawerState.stock;
      ctxEl.textContent = `当前聚焦：${s.name}（${s.symbol}）`;
      if (inputEl) inputEl.placeholder = `追问 ${s.name} 的走势、指标、新闻或同行对比…`;
    } else {
      ctxEl.textContent = "首页模式：大盘指数与自选看板";
      if (inputEl) inputEl.placeholder = "问大盘、问自选股表现，或直接问某只已收录股票…";
    }

    const prompts = getDrawerQuickPrompts();
    quickEl.innerHTML = prompts.map((item, idx) => `
      <button type="button" class="pill-btn" data-qidx="${idx}">${escapeHtml(item.label)}</button>
    `).join("");
  }

  function resetDrawerConversation() {
    drawerState.reqVersion++;
    drawerState.history = [];
    setDrawerBusy(false);
    const list = document.getElementById("ai-drawer-messages");
    if (!list) return;
    const title = drawerState.stock
      ? `可以一边看 ${escapeHtml(drawerState.stock.name)} 的 K 线，一边在这里追问`
      : "可以一边看大盘和自选列表，一边在这里提问";
    list.innerHTML = `
      <div class="ai-welcome" id="ai-drawer-welcome">
        <p class="ai-welcome-title">${title}</p>
        <p class="ai-welcome-sub">点下方快捷问题立即体验；点击右上角 <strong>⚙️</strong> 可切换智谱 AI / Google Gemini 或绑定自己的 API Key。</p>
      </div>`;
  }

  function setDrawerBusy(busy) {
    drawerState.busy = busy;
    const sendBtn = document.getElementById("ai-drawer-send");
    if (sendBtn) {
      sendBtn.disabled = busy;
      sendBtn.textContent = busy ? "思考中" : "发送";
    }
    const quick = document.getElementById("ai-drawer-quick");
    if (quick) quick.querySelectorAll("button").forEach((b) => { b.disabled = busy; });
  }

  function setSettingsMsg(text, tone = "info") {
    const el = document.getElementById("ai-settings-msg");
    if (!el) return;
    el.textContent = text || "";
    el.className = `ai-settings-msg ${text ? `is-${tone}` : ""}`;
  }

  function readSettingsPayload() {
    return {
      provider: drawerState.settingsProvider,
      api_key: (document.getElementById("ai-apikey")?.value || "").trim(),
      base_url: (document.getElementById("ai-baseurl")?.value || "").trim(),
      model: (document.getElementById("ai-model")?.value || "").trim(),
    };
  }

  function renderProviderOptions(preserveInputs = false) {
    const spec = findProviderSpec(serverConfig, drawerState.settingsProvider);
    const row = document.getElementById("ai-provider-row");
    const baseWrap = document.getElementById("ai-baseurl-wrap");
    const docLink = document.getElementById("ai-doc-link");
    const modelInput = document.getElementById("ai-model");
    const chips = document.getElementById("ai-model-chips");
    const note = document.getElementById("ai-provider-note");

    row.innerHTML = ((serverConfig && serverConfig.providers) || []).map((p) => `
      <button type="button" class="ai-prov-btn ${p.id === drawerState.settingsProvider ? "active" : ""}" data-pid="${escapeHtml(p.id)}">
        <strong>${escapeHtml(p.name.split("（")[0])}</strong>
        <span>${p.id === "zhipu" ? "免费直连" : p.id === "gemini" ? "Google" : "自定义"}</span>
      </button>
    `).join("");

    row.querySelectorAll("[data-pid]").forEach((btn) => {
      btn.onclick = () => {
        if (btn.dataset.pid === drawerState.settingsProvider) return;
        drawerState.settingsProvider = btn.dataset.pid;
        renderProviderOptions(false);
        setSettingsMsg("");
      };
    });

    baseWrap.hidden = !spec.needs_base_url;
    if (spec.doc_url) {
      docLink.href = spec.doc_url;
      docLink.hidden = false;
    } else {
      docLink.hidden = true;
    }

    if (!preserveInputs) {
      modelInput.value = spec.default_model || "";
    }

    chips.innerHTML = (spec.models || []).map((m) => `
      <button type="button" class="pill-btn ${modelInput.value === m ? "active" : ""}" data-m="${escapeHtml(m)}">${escapeHtml(m)}</button>
    `).join("");
    chips.querySelectorAll("[data-m]").forEach((btn) => {
      btn.onclick = () => {
        modelInput.value = btn.dataset.m;
        chips.querySelectorAll("[data-m]").forEach((b) => b.classList.toggle("active", b === btn));
      };
    });

    note.textContent = spec.note || "";
  }

  function renderSettingsView() {
    const drawer = document.getElementById("ai-drawer");
    if (!drawer) return;
    drawer.querySelectorAll(".ai-mode-btn").forEach((b) => {
      b.classList.toggle("active", b.dataset.mode === drawerState.settingsMode);
    });
    const defBox = document.getElementById("ai-default-info");
    const customBox = document.getElementById("ai-custom-fields");
    defBox.hidden = drawerState.settingsMode !== "default";
    customBox.hidden = drawerState.settingsMode !== "custom";

    const defId = (serverConfig && serverConfig.default_provider) || "zhipu";
    const defSpec = findProviderSpec(serverConfig, defId);
    const ready = Boolean(serverConfig && serverConfig.default_configured);
    defBox.innerHTML = ready
      ? `<span class="ai-engine-badge is-ready">● 系统默认已就绪</span>
         <p>当前默认使用 <strong>${escapeHtml(defSpec.name)}</strong>（<code>${escapeHtml(defSpec.default_model)}</code>），免配置可直接使用。</p>
         <p class="ai-field-note">如需切换 Google Gemini 或使用个人额度，点上方「绑定我的 API」即可。</p>`
      : `<span class="ai-engine-badge is-warn">● 服务端尚未配置默认 Key</span>
         <p>可在服务端 <code>.env</code> 中填入 <code>ZHIPU_API_KEY</code>，或直接切到上方「绑定我的 API」粘贴自己的智谱 / Google Gemini Key 立即使用。</p>`;

    if (drawerState.settingsMode === "custom") {
      renderProviderOptions(true);
    }
  }

  async function switchDrawerView(view) {
    drawerState.view = view;
    const chatView = document.getElementById("ai-chat-view");
    const setView = document.getElementById("ai-settings-view");
    const gearBtn = document.getElementById("ai-btn-settings");
    if (!chatView || !setView) return;

    chatView.hidden = view !== "chat";
    setView.hidden = view !== "settings";
    if (gearBtn) gearBtn.classList.toggle("is-active", view === "settings");

    if (view === "settings") {
      await fetchServerConfig();
      const saved = loadUserConfig();
      if (saved && saved.api_key) {
        drawerState.settingsMode = "custom";
        drawerState.settingsProvider = saved.provider || "zhipu";
        document.getElementById("ai-apikey").value = saved.api_key;
        document.getElementById("ai-baseurl").value = saved.base_url || "";
        document.getElementById("ai-model").value = saved.model || "";
      } else {
        drawerState.settingsMode = serverConfig && serverConfig.default_configured ? "default" : "custom";
        drawerState.settingsProvider = "zhipu";
        document.getElementById("ai-apikey").value = "";
        document.getElementById("ai-baseurl").value = "";
        document.getElementById("ai-model").value = "";
      }
      setSettingsMsg("");
      renderSettingsView();
      if (drawerState.settingsMode === "custom" && !document.getElementById("ai-model").value) {
        renderProviderOptions(false);
      }
    }
  }

  async function sendDrawerMessage(rawText, { isRetry = false } = {}) {
    const text = (rawText || "").trim();
    if (!text || drawerState.busy) return;
    const list = document.getElementById("ai-drawer-messages");
    const input = document.getElementById("ai-drawer-input");
    const version = ++drawerState.reqVersion;

    setDrawerBusy(true);
    if (!isRetry && input) input.value = "";
    const welcome = document.getElementById("ai-drawer-welcome");
    if (welcome) welcome.remove();

    const userRow = document.createElement("div");
    userRow.className = "ai-msg-row is-user";
    userRow.innerHTML = `<div class="ai-msg-bubble is-user">${escapeHtml(text).replace(/\n/g, "<br>")}</div>`;
    list.appendChild(userRow);

    const aiRow = document.createElement("div");
    aiRow.className = "ai-msg-row is-ai";
    aiRow.innerHTML = `
      <div class="ai-msg-bubble is-ai is-loading">
        <span class="ai-dots" aria-hidden="true"><span></span><span></span><span></span></span>
        <span>正在调用真实行情与资讯工具分析…</span>
      </div>`;
    list.appendChild(aiRow);
    list.scrollTop = list.scrollHeight;

    const body = {
      message: text,
      history: drawerState.history.slice(-12),
    };
    if (drawerState.stock) body.symbol = drawerState.stock.symbol;
    const customLlm = getRequestLlmPayload();
    if (customLlm) body.llm = customLlm;

    try {
      const data = await request("/api/agent/chat", {}, { method: "POST", body, retry: false });
      if (version !== drawerState.reqVersion) return;

      drawerState.history.push({ role: "user", content: text });
      drawerState.history.push({ role: "assistant", content: data.reply });
      if (drawerState.history.length > 12) drawerState.history = drawerState.history.slice(-12);

      const tools = (data.used_tools || [])
        .map((t) => `<span class="ai-tool-chip" title="${escapeHtml(t.detail || "")}">${escapeHtml(t.name)}</span>`)
        .join("");
      const metaText = `${data.provider_name ? data.provider_name.split("（")[0] : data.provider} · ${data.model}`;
      aiRow.innerHTML = `
        <div class="ai-msg-bubble is-ai">
          ${tools ? `<div class="ai-msg-tools"><span class="ai-tools-cap">已查数据</span>${tools}</div>` : ""}
          <div class="ai-msg-md">${renderSafeMarkdown(data.reply)}</div>
          <div class="ai-msg-foot">
            <span>${escapeHtml(metaText)}</span>
            <button type="button" class="ai-copy-btn">复制</button>
          </div>
        </div>`;
      const copyBtn = aiRow.querySelector(".ai-copy-btn");
      if (copyBtn) {
        copyBtn.onclick = async () => {
          try {
            await navigator.clipboard.writeText(data.reply || "");
            copyBtn.textContent = "已复制";
            setTimeout(() => { copyBtn.textContent = "复制"; }, 1600);
          } catch (_) {
            copyBtn.textContent = "失败";
          }
        };
      }
      list.scrollTop = list.scrollHeight;
    } catch (err) {
      if (version !== drawerState.reqVersion) return;
      const needKey = /API Key|密钥|未配置|401/i.test(err.message || "");
      aiRow.innerHTML = `
        <div class="ai-msg-bubble is-error">
          <p>${escapeHtml(err.message || "请求失败，请稍后重试")}</p>
          <div class="ai-err-actions">
            ${needKey ? '<button type="button" class="action-link" data-act="settings">⚙️ 绑定智谱 / Gemini</button>' : ""}
            <button type="button" class="action-link" data-act="retry">重试</button>
          </div>
        </div>`;
      const setBtn = aiRow.querySelector('[data-act="settings"]');
      if (setBtn) setBtn.onclick = () => switchDrawerView("settings");
      const retryBtn = aiRow.querySelector('[data-act="retry"]');
      if (retryBtn) retryBtn.onclick = () => { if (!drawerState.busy) sendDrawerMessage(text, { isRetry: true }); };
      list.scrollTop = list.scrollHeight;
    } finally {
      if (version === drawerState.reqVersion) setDrawerBusy(false);
    }
  }

  function openAiDrawer({ view = "chat" } = {}) {
    mountDrawer();
    drawerState.open = true;
    const drawer = document.getElementById("ai-drawer");
    const fab = document.getElementById("ai-fab");
    drawer.classList.add("is-open");
    drawer.setAttribute("aria-hidden", "false");
    fab.setAttribute("aria-expanded", "true");
    switchDrawerView(view);
    if (view === "chat") {
      setTimeout(() => document.getElementById("ai-drawer-input")?.focus(), 180);
    }
  }

  function closeAiDrawer() {
    drawerState.open = false;
    const drawer = document.getElementById("ai-drawer");
    const fab = document.getElementById("ai-fab");
    if (drawer) {
      drawer.classList.remove("is-open");
      drawer.setAttribute("aria-hidden", "true");
    }
    if (fab) fab.setAttribute("aria-expanded", "false");
  }

  function setAiDrawerStock(stock) {
    mountDrawer();
    const changed = (drawerState.stock && drawerState.stock.symbol) !== (stock && stock.symbol);
    drawerState.stock = stock || null;
    renderDrawerContext();
    if (changed) resetDrawerConversation();
  }

  window.initStockDiagnosis = initStockDiagnosis;
  window.setAiDrawerStock = setAiDrawerStock;
  window.openAiDrawer = openAiDrawer;

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", mountDrawer);
  } else {
    mountDrawer();
  }
})();
