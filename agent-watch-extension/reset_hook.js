// Runs in the page's own world from the start. Passes on only limit reset times (field path + time), never chat text.
(() => {
  if (window.__agentWatchHook) return;
  window.__agentWatchHook = true;
  const KEY = /^resets?_?(at|after|after_?seconds|in_?seconds)$/i;
  const NOTICE = /(out of (free|extra)|usage returns at|limit (will )?resets?|(?:reached|hit|exceeded) (?:the )?[\w.-]+(?: [\w.-]+){0,2} limit|(?:your|the) .{0,40}limit (?:has been )?(?:reached|exceeded))/i;
  const SKIP = '[data-testid="user-message"], [data-message-author-role], .font-claude-response, .font-claude-message';
  const found = new Map();   // path -> time in ms

  const toMs = (k, v) => {
    if (/seconds/i.test(k)) return Date.now() + Number(v) * 1000;
    if (typeof v === "number") return v > 1e12 ? v : v > 1e9 ? v * 1000 : 0;
    return Date.parse(v) || 0;
  };

  function walk(o, path, seen, depth) {
    if (depth > 8 || o == null) return;
    if (typeof o === "string") {   // errors often carry JSON inside a string
      if (o[0] === "{" && /reset/i.test(o)) { try { walk(JSON.parse(o), path, seen, depth + 1); } catch {} }
      return;
    }
    if (typeof o !== "object" || seen.has(o) || o instanceof Node || o === window) return;
    seen.add(o);
    for (const k of Object.keys(o)) {
      if (k.startsWith("_") || k === "children") continue;
      let v;
      try { v = o[k]; } catch { continue; }
      const p = `${path}.${k}`;
      if (KEY.test(k) && (typeof v === "number" || typeof v === "string")) {
        const at = toMs(k, v);
        if (at > Date.now() && at < Date.now() + 8 * 864e5) found.set(p.slice(-120), at);
      } else walk(v, p, seen, depth + 1);
    }
  }

  function scan(text, source) {
    for (const line of text.split("\n")) {
      const s = line.replace(/^data:\s*/, "").trim();
      if ((s[0] === "{" || s[0] === "[") && /reset/i.test(s)) { try { walk(JSON.parse(s), source, new WeakSet(), 0); } catch {} }
    }
  }

  async function read(res, source) {
    const reader = res.body.getReader(), decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      const { done, value } = await reader.read();
      buffer += done ? "\n" : decoder.decode(value, { stream: true });
      const cut = buffer.lastIndexOf("\n");
      if (cut >= 0) { scan(buffer.slice(0, cut), source); buffer = buffer.slice(cut + 1); }
      if (done) return;
      if (buffer.length > 2e6) return reader.cancel();
    }
  }

  const realFetch = window.fetch;
  window.fetch = async function (...args) {
    const res = await realFetch.apply(this, args);
    try {
      const url = new URL(res.url, location.href);
      if (url.origin === location.origin && res.body && /json|event-stream/.test(res.headers.get("content-type") || ""))
        read(res.clone(), url.pathname.replace(/[0-9a-f-]{20,}/gi, ":id")).catch(() => {});
    } catch {}
    return res;
  };

  // A notice already on screen: look in the React data that drew it.
  function scanNotice() {
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      const el = n.parentElement;
      if (!el || !NOTICE.test(n.textContent) || el.closest(SKIP)) continue;
      const key = Object.keys(el).find(k => k.startsWith("__reactFiber$"));
      for (let f = key && el[key], i = 0; f && i < 25; f = f.return, i++) walk(f.memoizedProps, "screen", new WeakSet(), 0);
    }
  }

  setInterval(() => {
    try { if (document.body) scanNotice(); } catch {}
    for (const [path, at] of found) if (at <= Date.now()) found.delete(path);
    if (found.size) window.postMessage({ agentWatchHits: [...found].slice(-20) }, location.origin);
  }, 5000);
})();
