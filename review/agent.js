"use strict";
window.reviewChat = (() => {
  const byId = id => document.getElementById(id);
  byId("agent").innerHTML = `<div class="line"><h3>复盘问答 <small>本地 Qwen2.5 · 3B</small></h3>
      <button type="button" class="ghost" id="clearChat">新对话</button>
    </div>
    <small id="chatScope"></small>
    <div id="conversation" role="log" aria-label="复盘对话"></div>
    <div class="tags" id="agent-suggestions">
      <button class="ghost">生成完整复盘报告</button>
      <button class="ghost" id="ask-technical">技术面和消息面一致吗？</button>
      <button class="ghost" id="ask-events">有哪些重要事件？</button>
      <button class="ghost">历史胜率可靠吗？</button>
    </div>
    <form id="ask">
      <textarea id="question" rows="2" maxlength="400" aria-label="复盘问题" placeholder="针对所选股票追问，例如「这条新闻是什么时候发布的？」"></textarea>
      <button id="send">发送</button>
    </form>
    <small id="chatStatus" role="status"></small>`;
  function add(parent, tag, text, cls = "") {
    const node = document.createElement(tag);
    node.textContent = text;
    node.className = cls;
    parent.append(node);
    return node;
  }
  const log = byId("conversation"), box = byId("question"), status = byId("chatStatus");
  const quick = byId("agent-suggestions");
  const intro = byId("chat-intro");
  let shortcuts;
  if (intro) {
    const start = document.createElement("div");
    start.className = "chat-start";
    log.after(start);
    start.append(intro.content.cloneNode(true), quick);
    byId("agent").querySelector("h3").textContent = "本地 Qwen2.5 · 3B";
    box.placeholder = "输入问题，Enter 发送，Shift + Enter 换行";
    shortcuts = add(byId("ask"), "button", "常用提问", "shortcuts");
    shortcuts.type = "button";
    shortcuts.setAttribute("aria-controls", quick.id);
    shortcuts.onclick = () => {
      const expanded = shortcuts.getAttribute("aria-expanded") !== "true";
      shortcuts.setAttribute("aria-expanded", String(expanded));
      shortcuts.textContent = expanded ? "返回对话" : "常用提问";
    };
  }
  const tools = {quote:"行情", indicators:"技术指标", trend:"技术预测", sentiment:"新闻情绪",
    events:"新闻原文", backtest:"历史回测", compare:"交叉分析"};
  let scope, session, turn, active;
  function busy(value) {
    byId("send").disabled = value;
    if (shortcuts) {
      shortcuts.disabled = value;
      shortcuts.setAttribute("aria-expanded", "false");
      shortcuts.textContent = "常用提问";
    }
    for (const button of quick.children) button.disabled = value;
    log.setAttribute("aria-busy", String(value));
  }
  function reset() {
    active?.abort();
    active = null;
    session = null;
    turn = 0;
    log.replaceChildren();
    status.textContent = "";
    box.value = "";
    busy(false);
  }
  function open(data, mode) {
    reset();
    scope = {mode, symbol:data.symbol, as_of:data.as_of};
    const live = mode === "latest";
    const news = live ? "资讯截至 " + data.analysis_at.slice(0,16).replace("T"," ") + "，可含盘后新闻" : "仅收盘前新闻";
    byId("chatScope").textContent = (live ? "最新分析" : "历史复盘") + " · " + data.name + " · " +
      data.as_of + " 收盘 · " + (data.sentiment.total ? news : "暂无符合时间要求的新闻");
    if (intro) box.setAttribute("aria-label", "向复盘助手提问 · " + data.name);
    const indicators = data.market?.rsi_6 != null;
    byId("ask-technical").textContent = indicators && (!data.technical.available || !data.sentiment.total) ?
      "均线和 RSI 怎么看？" : "技术面和消息面一致吗？";
    byId("ask-events").textContent = !data.sentiment.total && indicators ?
      "近 5 日累计涨跌幅是多少？" : "有哪些重要事件？";
  }
  function download(data) {
    const links = data.evidence.filter(row => row.url).map(row => row.text.split(" · ")[0] + " " + row.url);
    const file = new Blob(["\uFEFF", data.answer, "\n\n", links.join("\n")], {type:"text/plain;charset=utf-8"});
    const anchor = document.createElement("a");
    anchor.href = URL.createObjectURL(file);
    anchor.download = data.symbol + "_" + data.as_of + "_复盘_" + data.turn + ".txt";
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(anchor.href), 1000);
  }
  function renderAnswer(data) {
    const row = add(log, "div", "", "response");
    if (!data.evidence.length) {
      add(row, "p", data.answer);
      return;
    }
    add(row, "small", "第 " + data.turn + " 轮 · 已调用 " + data.tools.map(k => tools[k]).join(" / "));
    for (const entry of data.evidence) {
      const p = add(row, "p", "");
      add(p, "span", entry.source, "tag");
      p.append(document.createTextNode(entry.text));
      if (entry.url && /^https?:\/\//i.test(entry.url)) {
        const link = add(p, "a", " 原文 ↗");
        link.href = entry.url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
      }
    }
    const tail = add(row, "div", "", "line");
    add(tail, "small", data.disclaimer);
    add(tail, "button", "下载本轮答复", "ghost").onclick = () => download(data);
  }
  async function ask(text) {
    const question = text.trim();
    if (!question || active || !scope) return;
    const controller = new AbortController();
    active = controller;
    busy(true);
    box.value = "";
    const prompt = add(log, "div", question, "question");
    log.scrollTop = log.scrollHeight;
    status.textContent = "正在调用本地工具并核对证据，首次加载模型需要一些时间…";
    try {
      const res = await fetch("/api/review/" + scope.symbol + "/chat", {
        method:"POST", headers:{"Content-Type":"application/json"}, signal:controller.signal,
        body:JSON.stringify({mode:scope.mode, as_of:scope.as_of, question, session_id:session, turn})
      });
      const data = await res.json();
      if (active !== controller) return;
      if (res.status === 409 && byId("retry-agent")) byId("retry-agent").hidden = false;
      if (!res.ok) throw new Error(typeof data.detail === "string" ? data.detail : "无法复盘，请核对输入。");
      if (data.symbol !== scope.symbol || data.as_of !== scope.as_of || data.turn !== turn + 1) {
        throw new Error("复盘范围已改变，请开始新对话。");
      }
      session = data.session_id;
      turn = data.turn;
      renderAnswer(data);
      status.textContent = "可继续追问。仅保留最近 4 轮上下文，闲置 30 分钟后过期。";
      log.scrollTop = prompt.getBoundingClientRect().top - log.getBoundingClientRect().top + log.scrollTop;
    } catch (error) {
      if (active !== controller) return;
      prompt.remove();
      if (!box.value) box.value = question;
      status.textContent = error.message;
    } finally {
      if (active === controller) { active = null; busy(false); }
    }
  }
  byId("clearChat").onclick = reset;
  byId("ask").onsubmit = event => { event.preventDefault(); ask(box.value); };
  box.onkeydown = event => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      ask(box.value);
    }
  };
  for (const btn of quick.children) btn.onclick = () => ask(btn.textContent);
  return {open, reset};
})();
