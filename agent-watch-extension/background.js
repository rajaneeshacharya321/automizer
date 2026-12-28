// Passes reports from the chat tabs to Automizer (local websocket only).
let ws = null, ready = false, connecting = false;
const latest = new Map();   // tab id -> last report, re-sent after a reconnect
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
  const email = await profile;
  if (ready && ws.readyState === 1) ws.send(JSON.stringify({ type: "report", ...report, email }));
};

chrome.runtime.onMessage.addListener((msg, sender) => {
  if (!msg.report || !sender.tab) return;
  if (!latest.has(sender.tab.id)) chrome.tabs.update(sender.tab.id, { autoDiscardable: false }).catch(() => {});
  latest.set(sender.tab.id, msg.report);
  connect();
  post(msg.report);
});
// Tabs already open when the extension loads or reloads have no working copy of the scripts: give them one.
chrome.runtime.onInstalled.addListener(async () => {
  for (const tab of await chrome.tabs.query({ url: chrome.runtime.getManifest().host_permissions })) {
    for (const s of chrome.runtime.getManifest().content_scripts)
      chrome.scripting.executeScript({ target: { tabId: tab.id }, files: s.js, world: s.world || "ISOLATED" }).catch(() => {});
  }
});
chrome.tabs.onRemoved.addListener(id => latest.delete(id));

setInterval(() => ready && ws.readyState === 1 && ws.send('{"type":"ping"}'), 20000);   // keeps the worker awake
chrome.alarms.create("link", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(connect);
connect();
