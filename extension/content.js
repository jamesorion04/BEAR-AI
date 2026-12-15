(() => {
  "use strict";

  const config = window.TASKPILOT_CONFIG || {};
  const server = config.server || "http://127.0.0.1:17653";
  const token = config.token || "";
  let handledId = "";
  let busy = false;
  let lastWarnAt = 0;

  const PROVIDER_DOMAINS = {
    chatgpt: ["chatgpt.com", "chat.openai.com"],
    claude: ["claude.ai"],
    gemini: ["gemini.google.com"],
    deepseek: ["chat.deepseek.com"],
    kimi: ["kimi.com", "kimi.moonshot.cn"],
    doubao: ["doubao.com"],
    qwen: ["qwen.ai", "tongyi.aliyun.com"],
    copilot: ["copilot.microsoft.com"],
    perplexity: ["perplexity.ai"],
    yuanbao: ["yuanbao.tencent.com"]
  };

  function hostMatches(domain) {
    const host = window.location.hostname.toLowerCase();
    return host === domain || host.endsWith(`.${domain}`) || host.includes(domain);
  }

  function providerMatches(provider) {
    if (!provider) return true;
    const domains = PROVIDER_DOMAINS[provider];
    if (!domains || !domains.length) return true;
    return domains.some(hostMatches);
  }

  function showBadge(text, ok = true) {
    let badge = document.getElementById("taskpilot-bridge-badge");
    if (!badge) {
      badge = document.createElement("div");
      badge.id = "taskpilot-bridge-badge";
      badge.style.cssText = [
        "position:fixed",
        "right:18px",
        "bottom:18px",
        "z-index:2147483647",
        "padding:10px 14px",
        "border-radius:12px",
        "font:13px/1.5 Microsoft YaHei UI,Arial,sans-serif",
        "color:#fff",
        "box-shadow:0 10px 30px rgba(0,0,0,.22)",
        "transition:opacity .2s"
      ].join(";");
      document.documentElement.appendChild(badge);
    }
    badge.style.background = ok ? "#16a34a" : "#dc2626";
    badge.textContent = text;
    badge.style.opacity = "1";
    clearTimeout(badge._timer);
    badge._timer = setTimeout(() => { badge.style.opacity = "0"; }, 4200);
  }

  function isVisible(element) {
    if (!element) return false;
    const rect = element.getBoundingClientRect();
    const style = window.getComputedStyle(element);
    return rect.width > 40 && rect.height > 20 &&
      style.visibility !== "hidden" && style.display !== "none" && style.opacity !== "0";
  }

  function findEditor() {
    const selectors = [
      "#prompt-textarea",
      'textarea[data-testid="prompt-textarea"]',
      'div[role="textbox"][contenteditable="true"]',
      'div[contenteditable="true"]',
      "textarea"
    ];

    const candidates = [];
    for (const selector of selectors) {
      document.querySelectorAll(selector).forEach((el) => {
        if (isVisible(el)) candidates.push(el);
      });
    }

    if (!candidates.length) return null;

    // Chat pages can contain hidden search boxes; prefer the largest visible editor.
    return candidates.sort((a, b) => {
      const ra = a.getBoundingClientRect();
      const rb = b.getBoundingClientRect();
      return (rb.width * rb.height) - (ra.width * ra.height);
    })[0];
  }

  function setNativeTextareaValue(element, text) {
    const prototype = window.HTMLTextAreaElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(prototype, "value")?.set;
    element.focus();
    if (setter) setter.call(element, text);
    else element.value = text;
    element.dispatchEvent(new InputEvent("input", {
      bubbles: true,
      inputType: "insertText",
      data: text
    }));
    element.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function appendToContentEditable(element, text) {
    element.focus();
    const existing = (element.innerText || element.textContent || "").trim();
    const insertText = existing ? `\n\n${text}` : text;

    const selection = window.getSelection();
    const range = document.createRange();
    range.selectNodeContents(element);
    range.collapse(false);
    selection.removeAllRanges();
    selection.addRange(range);

    let inserted = false;
    try {
      inserted = document.execCommand("insertText", false, insertText);
    } catch (_) {
      inserted = false;
    }

    if (!inserted) {
      element.textContent = existing ? `${existing}\n\n${text}` : text;
      element.dispatchEvent(new InputEvent("input", {
        bubbles: true,
        inputType: "insertText",
        data: insertText
      }));
    }
    element.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function fillPrompt(prompt) {
    const editor = findEditor();
    if (!editor) {
      const now = Date.now();
      if (now - lastWarnAt > 5000) {
        showBadge("TaskPilot：未找到当前网页的输入框，请手动粘贴", false);
        lastWarnAt = now;
      }
      return false;
    }

    if (editor.tagName === "TEXTAREA") {
      const current = (editor.value || "").trim();
      setNativeTextareaValue(editor, current ? `${current}\n\n${prompt}` : prompt);
    } else {
      appendToContentEditable(editor, prompt);
    }

    editor.focus();
    showBadge("TaskPilot 已填入提示词，请检查后手动发送");
    return true;
  }

  async function ack(id) {
    try {
      await fetch(`${server}/api/bridge/ack?token=${encodeURIComponent(token)}&id=${encodeURIComponent(id)}`);
    } catch (_) {}
  }

  async function poll() {
    if (busy || !token) return;
    busy = true;
    try {
      const resp = await fetch(`${server}/api/bridge/pending?token=${encodeURIComponent(token)}`, {
        cache: "no-store"
      });
      if (!resp.ok) return;
      const data = await resp.json();
      if (!data || !data.id || !data.prompt || data.id === handledId) return;

      if (!providerMatches(data.provider)) return;

      const ok = fillPrompt(data.prompt);
      if (ok) {
        handledId = data.id;
        await ack(data.id);
      }
    } catch (_) {
      // TaskPilot 未启动时静默等待下一轮。
    } finally {
      busy = false;
    }
  }

  setInterval(poll, 1500);
  setTimeout(poll, 700);
})();
