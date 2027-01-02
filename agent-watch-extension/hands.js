// Agent control (web_* tools). Wrapped so its names do not clash with the Agent Watch part.
(() => {
// Web Hands: runs the commands pcbridge sends, through the DevTools protocol (chrome.debugger).
const NET_LIMIT = 1500;
const MEDIA = /\.(mp4|webm|m4v|mkv|mp3|m4a|aac|ogg|opus|wav|flac|m3u8|mpd|vtt|srt|ass)(\?|$)/i;
const attached = new Set();
const requests = new Map();   // tabId -> Map(requestId -> row)
let sock = null;

const cdp = (tabId, method, params = {}) => chrome.debugger.sendCommand({ tabId }, method, params);

function allowed(url, blocked) {
  if (!/^(https?:|about:blank)/.test(url)) throw new Error("only web pages can be used");
  if (url === "about:blank") return;
  const host = new URL(url).hostname;
  for (const entry of blocked || []) {
    const b = entry.replace(/^\*\./, "").toLowerCase();
    if (host === b || host.endsWith("." + b)) throw new Error(host + " is off limits");
  }
}

async function use(tabId, blocked) {
  const tab = await chrome.tabs.get(tabId);
  allowed(tab.url || tab.pendingUrl || "", blocked);
  if (!attached.has(tabId)) {
    await chrome.debugger.attach({ tabId }, "1.3");
    attached.add(tabId);
    requests.set(tabId, new Map());
    await cdp(tabId, "Network.enable");
    await cdp(tabId, "Page.enable");
  }
  return tab;
}

chrome.debugger.onDetach.addListener(({ tabId }) => { attached.delete(tabId); requests.delete(tabId); });

chrome.debugger.onEvent.addListener(({ tabId }, method, p) => {
  const log = requests.get(tabId);
  if (!log) return;
  if (method === "Network.requestWillBeSent") {
    log.set(p.requestId, { request_id: p.requestId, method: p.request.method, url: p.request.url, type: p.type });
    if (log.size > NET_LIMIT) log.delete(log.keys().next().value);
  } else if (method === "Network.responseReceived" && log.has(p.requestId)) {
    Object.assign(log.get(p.requestId), { status: p.response.status, mime: p.response.mimeType });
  }
});

const commands = {
  async tabs({ action, url, tab, blocked }) {
    if (action === "list") {
      return (await chrome.tabs.query({})).map(t => ({ tab: t.id, title: t.title, url: t.url, active: t.active }));
    }
    if (action === "open") { allowed(url, blocked); return { tab: (await chrome.tabs.create({ url })).id }; }
    await use(tab, blocked);
    if (action === "go") { allowed(url, blocked); await chrome.tabs.update(tab, { url }); }
    else if (action === "activate") await chrome.tabs.update(tab, { active: true });
    else if (action === "close") await chrome.tabs.remove(tab);
    else throw new Error("unknown action");
    return "ok";
  },
  async eval({ tab, js, blocked }) {
    await use(tab, blocked);
    const check = x => {
      if (x.exceptionDetails) throw new Error(x.exceptionDetails.exception?.description || x.exceptionDetails.text);
      return x;
    };
    // REPL mode (for top-level await) returns a final promise unsettled, so wait for it in a second step.
    let r = check(await cdp(tab, "Runtime.evaluate", { expression: js, replMode: true, userGesture: true }));
    if (r.result.subtype === "promise") {
      r = check(await cdp(tab, "Runtime.awaitPromise", { promiseObjectId: r.result.objectId, returnByValue: true }));
    } else if (r.result.objectId) {
      r = check(await cdp(tab, "Runtime.callFunctionOn", { objectId: r.result.objectId, functionDeclaration: "function () { return this; }", returnByValue: true }));
    }
    return r.result.value ?? r.result.description ?? null;
  },
  async cdp({ tab, method, params, blocked }) {
    await use(tab, blocked);
    if (/cookie|^Storage\.|^Target\.|^Browser\./i.test(method) && !(await chrome.storage.local.get("cookies")).cookies) {
      throw new Error("that method needs 'Cookie access' switched on in the popup");
    }
    if (method === "Page.navigate") allowed(params.url, blocked);
    return await cdp(tab, method, params);
  },
  async network({ tab, match, media, blocked }) {
    await use(tab, blocked);
    return [...requests.get(tab).values()].filter(r => (!match || r.url.includes(match)) &&
      (!media || MEDIA.test(r.url) || /^(video|audio)\/|mpegurl|dash\+xml|vtt/.test(r.mime || ""))).slice(-300);
  },
  async resources({ tab, blocked }) {
    const info = await use(tab, blocked);
    const files = [];
    const walk = node => {
      for (const r of node.resources) if (/^https?:/.test(r.url)) files.push({ frame: node.frame.id, url: r.url });
      (node.childFrames || []).forEach(walk);
    };
    walk((await cdp(tab, "Page.getResourceTree")).frameTree);
    const html = await cdp(tab, "Runtime.evaluate", { expression: "document.documentElement.outerHTML", returnByValue: true });
    return { url: info.url, html: html.result.value, files };
  },
  async resource({ tab, frame, url, blocked }) {
    await use(tab, blocked);
    return await cdp(tab, "Page.getResourceContent", { frameId: frame, url });
  },
  async cookies({ tab, action, name, value, blocked }) {
    const info = await use(tab, blocked);
    if (!(await chrome.storage.local.get("cookies")).cookies) throw new Error("'Cookie access' is off in the extension's popup");
    if (action === "list") return (await cdp(tab, "Network.getCookies", { urls: [info.url] })).cookies;
    if (!name) throw new Error("give a cookie name");
    if (action === "set") return await cdp(tab, "Network.setCookie", { name, value, url: info.url });
    if (action === "delete") { await cdp(tab, "Network.deleteCookies", { name, url: info.url }); return "deleted"; }
    throw new Error("unknown action");
  },
};

async function detachAll() {
  for (const tabId of [...attached]) await chrome.debugger.detach({ tabId }).catch(() => {});
}

// Off until switched on in this profile's popup: Automizer talks to one browser at a time.
async function connect() {
  if (sock && sock.readyState <= 1) return;
  if (!(await chrome.storage.local.get("handsOn")).handsOn) return;
  let token, port;
  try {
    // hands_token.txt is written into this folder by Automizer, so there is nothing to paste
    [token, port = "8767"] = (await (await fetch(chrome.runtime.getURL("hands_token.txt"))).text()).trim().split(/\s+/);
  } catch {
    return;
  }
  if (sock && sock.readyState <= 1) return;
  const ws = new WebSocket(`ws://127.0.0.1:${port}/web`);
  sock = ws;
  ws.onopen = () => ws.send(JSON.stringify({ type: "hello", token, version: chrome.runtime.getManifest().version }));
  ws.onclose = e => {
    if (sock !== ws) return;
    // 1012: another profile switched agent control on. Step aside instead of taking it back.
    chrome.storage.local.set(e.code === 1012 ? { linked: false, handsOn: false } : { linked: false });
  };
  ws.onmessage = async e => {
    const m = JSON.parse(e.data);
    if (m.type === "ready") return chrome.storage.local.set({ linked: true });
    try {
      if (!(await chrome.storage.local.get("handsOn")).handsOn) throw new Error("agent control is switched off in this browser");
      if (!Object.hasOwn(commands, m.cmd)) throw new Error("unknown command");
      ws.send(JSON.stringify({ id: m.id, ok: true, result: await commands[m.cmd](m) }));
    } catch (err) {
      ws.send(JSON.stringify({ id: m.id, ok: false, error: String(err.message || err) }));
    }
  };
}

chrome.storage.onChanged.addListener(c => {
  if (!c.handsOn) return;
  if (c.handsOn.newValue) return connect();
  sock?.close(); sock = null;
  chrome.storage.local.set({ linked: false });
  detachAll();
});
setInterval(() => { if (sock?.readyState === 1) sock.send('{"type":"ping"}'); }, 20000);
chrome.alarms.create("hands", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(connect);
connect();
})();
