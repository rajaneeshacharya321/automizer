// Media sniffer: notes the video, audio and subtitle links each tab loads. Automizer (ffmpeg on this PC) downloads them.
(() => {
const SUB = /\.(vtt|srt|ass)(\?|#|$)/i;
const STREAM = /\.(m3u8|mpd)(\?|#|$)/i;
const DIRECT = /\.(mp4|webm|mkv|mov|flv|mp3|m4a|aac|ogg|opus|wav|flac)(\?|#|$)/i;
const MAX_ITEMS = 60;
let queue = Promise.resolve();   // one storage update at a time, so none is lost

const key = tabId => "media:" + tabId;
const read = async k => (await chrome.storage.session.get(k))[k];
const update = (k, change) => (queue = queue.then(async () => {
  const next = change(await read(k));
  if (next === undefined) await chrome.storage.session.remove(k);
  else await chrome.storage.session.set({ [k]: next });
}).catch(e => console.warn("sniffer", e)));

function classify(url, mime, size) {
  if (SUB.test(url) || /text\/vtt|subrip/.test(mime)) return "sub";
  if (STREAM.test(url) || /mpegurl|dash\+xml/.test(mime)) return "stream";
  if (/\.(ts|m4s)(\?|#|$)/i.test(url) || mime === "video/mp2t") return null;       // stream pieces
  if (DIRECT.test(url) || /^(video|audio)\//.test(mime)) {
    if (size && size < 200_000) return null;                                       // probes and beeps
    return /^audio\//.test(mime) || /\.(mp3|m4a|aac|ogg|opus|wav|flac)(\?|#|$)/i.test(url) ? "audio" : "video";
  }
  return null;
}

// A playlist may be the master (all qualities), a subtitle list, or one single track.
async function inspect(url) {
  try {
    const text = await (await fetch(url, { credentials: "include" })).text();
    if (text.includes("#EXT-X-STREAM-INF") || text.includes("<MPD")) return "master";
    if (/\.(vtt|webvtt)\b/i.test(text)) return "sub";
  } catch { /* unknown: keep it as a plain stream */ }
  return "stream";
}

const badge = (tabId, n) => chrome.action.setBadgeText({ tabId, text: n ? String(n) : "" }).catch(() => {});

chrome.webRequest.onBeforeRequest.addListener(
  d => { if (d.tabId >= 0) { update(key(d.tabId), () => undefined); badge(d.tabId, 0); } },
  { urls: ["<all_urls>"], types: ["main_frame"] });

chrome.webRequest.onHeadersReceived.addListener(async d => {
  if (d.tabId < 0 || d.statusCode >= 400 || d.type === "main_frame" || !/^https?:/.test(d.url)) return;
  const header = name => d.responseHeaders?.find(h => h.name.toLowerCase() === name)?.value || "";
  const mime = header("content-type").split(";")[0].trim().toLowerCase();
  const size = Number(header("content-range").split("/")[1] || header("content-length")) || 0;
  let type = classify(d.url, mime, size);
  if (!type) return;
  if ((await read(key(d.tabId)))?.some(i => i.url === d.url)) return;
  if (type === "stream") type = await inspect(d.url);
  const item = { url: d.url, type, size, referer: d.initiator && d.initiator !== "null" ? d.initiator + "/" : "" };
  update(key(d.tabId), list => {
    list = list || [];
    if (!list.some(i => i.url === item.url) && list.length < MAX_ITEMS) list.push(item);
    badge(d.tabId, list.filter(i => i.type !== "sub").length);
    return list;
  });
}, { urls: ["<all_urls>"] }, ["responseHeaders"]);

chrome.tabs.onRemoved.addListener(id => update(key(id), () => undefined));

const RANK = { master: 0, video: 1, stream: 2, audio: 3 };
const best = list => list.filter(i => i.type !== "sub").sort((a, b) => RANK[a.type] - RANK[b.type] || b.size - a.size)[0];
const setJob = (id, job) => update("jobs", jobs => ({ ...jobs, [id]: job }));

async function download(tabId, kind, url) {
  const tab = await chrome.tabs.get(tabId);
  const list = (await read(key(tabId))) || [];
  const item = url ? list.find(i => i.url === url) : best(list);
  if (!item) return;
  const id = crypto.randomUUID();
  const name = (tab.title || "media").slice(0, 90);
  const subs = kind === "video" ? list.filter(i => i.type === "sub").map((i, n) => ({ url: i.url, label: String(n + 1) })) : [];
  const message = { type: "download", id, kind, url: item.url, name, subs, referer: item.referer || tab.url, ua: navigator.userAgent };
  await setJob(id, { name, kind, state: "Downloading..." });

  let done = false;
  const finish = text => { done = true; return setJob(id, { name, kind, state: text }); };
  try {
    const [token, port = "8767"] = (await (await fetch(chrome.runtime.getURL("token.txt"))).text()).trim().split(/\s+/);
    const ws = new WebSocket(`ws://127.0.0.1:${port}/watch`);
    const ping = setInterval(() => ws.readyState === 1 && ws.send('{"type":"ping"}'), 20000);   // keeps the worker awake
    // An Automizer that has not been restarted ignores the request: say so instead of waiting for ever.
    const noAnswer = setTimeout(() => { finish("No answer: restart Automizer and try again"); ws.close(); }, 15000);
    ws.onopen = () => ws.send(JSON.stringify({ type: "hello", token, version: chrome.runtime.getManifest().version }));
    ws.onmessage = e => {
      const m = JSON.parse(e.data);
      if (m.type === "ready") return ws.send(JSON.stringify(message));
      if (m.id !== id) return;
      clearTimeout(noAnswer);
      if (m.type === "download_done") { finish((m.ok ? "" : "Failed: ") + m.message); ws.close(); }
    };
    ws.onclose = () => { clearInterval(ping); clearTimeout(noAnswer); if (!done) finish("Lost the connection to Automizer"); };
  } catch {
    finish("Automizer is not running");
  }
}

chrome.runtime.onMessage.addListener((m, sender, reply) => {
  if (!m?.media || sender.tab) return;   // only the popup may ask
  if (m.media === "download") download(m.tabId, m.kind, m.url);
  if (m.media === "all") chrome.tabs.query({}).then(async tabs => {
    for (const t of tabs) if ((await read(key(t.id)))?.some(i => i.type !== "sub")) await download(t.id, m.kind);
  });
  reply(true);
});
})();
