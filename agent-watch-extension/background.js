// Agent control lives in hands.js (the tests run this file alone, without importScripts).
if (typeof importScripts === "function") importScripts("hands.js", "sniffer/background.js");
// Passes reports from the chat tabs to Automizer (local websocket only).
let ws = null, ready = false, connecting = false;
const latest = new Map();   // tab id -> last report, re-sent after a reconnect
const removed = new Set();  // tab-close tombstones, retried after a websocket reconnect
// Which Chrome profile this copy runs in: Automizer matches the e-mail to the agents bound to that profile.
const profile = chrome.identity.getProfileUserInfo({ accountStatus: "ANY" }).then(u => u.email || "", () => "");

async function connect() {
  if (connecting || (ws && ws.readyState <= 1)) return;
  connecting = true;
  try {
    // token.txt is written into this folder by Automizer, so no profile needs any setup
    const [token, port = "8767"] = (await (await fetch(chrome.runtime.getURL("token.txt"))).text()).trim().split(/\s+/);
    ws = new WebSocket(`ws://127.0.0.1:${port}/watch`);
    ws.onopen = () => ws.send(JSON.stringify({ type: "hello", token, version: chrome.runtime.getManifest().version }));
    ws.onmessage = e => {
      const msg = JSON.parse(e.data);
      // Newer files on disk than the copy running: load them, so updates need no manual reload.
      if (msg.version && msg.version !== chrome.runtime.getManifest().version) return chrome.runtime.reload();
      if (msg.type === "ready") {
        ready = true;
        latest.forEach(post);
        removed.forEach(postRemoval);
      }
    };
    ws.onclose = () => { ready = false; };
  } catch (e) {
    console.warn("Agent Watch: not linked yet", e);
  } finally {
    connecting = false;
  }
}

const post = async report => {
  // If not ready now, the ready handler will replay latest. Capture the socket so
  // a reconnect during the identity lookup cannot race that replay and duplicate it.
  const target = ws;
  if (!ready || !target || target.readyState !== 1) return;
  const email = await profile;
  if (ready && ws === target && target.readyState === 1)
    target.send(JSON.stringify({ type: "report", ...report, email }));
};

const postRemoval = async tabId => {
  const target = ws;
  if (!ready || !target || target.readyState !== 1) return;
  const email = await profile;
  if (ready && ws === target && target.readyState === 1) {
    target.send(JSON.stringify({ type: "remove", email, tab_id: tabId }));
    removed.delete(tabId);
  }
};

chrome.runtime.onMessage.addListener((msg, sender) => {
  const tabId = sender.tab?.id;
  if (!msg.report || !Number.isSafeInteger(tabId) || tabId < 0) return;
  if (!latest.has(tabId)) chrome.tabs.update(tabId, { autoDiscardable: false }).catch(() => {});
  const report = { ...msg.report, tab_id: tabId }; // never trust an ID supplied by a content script
  latest.set(tabId, report);
  removed.delete(tabId);
  connect();
  post(report);
});
// Tabs already open when the extension loads or reloads have no working copy of the scripts: give them one.
chrome.runtime.onInstalled.addListener(async () => {
  for (const tab of await chrome.tabs.query({ url: chrome.runtime.getManifest().content_scripts[0].matches })) {
    for (const s of chrome.runtime.getManifest().content_scripts.filter(c => c.matches?.[0] !== "<all_urls>"))
      chrome.scripting.executeScript({ target: { tabId: tab.id }, files: s.js, world: s.world || "ISOLATED" }).catch(() => {});
  }
});
chrome.tabs.onRemoved.addListener(id => {
  if (!latest.has(id)) return;
  latest.delete(id);
  removed.add(id);
  connect();
  postRemoval(id);
});

setInterval(() => ready && ws.readyState === 1 && ws.send('{"type":"ping"}'), 20000);   // keeps the worker awake
chrome.alarms.create("link", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(connect);
connect();
