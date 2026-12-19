import * as db from "./db.js";
import { explore, sameSite } from "./explorer.js";

const MAX_TYPE = { home: 3, listing: 4, manga: 5, chapter: 5, search: 8, other: 2 };
const MAX_REQS = 250, MAX_HTML = 3000000;
const SKIP_PATH = /(login|log-in|signin|sign-in|register|signup|account|profile|wp-admin|wp-login|checkout|password|logout|dashboard|settings)/i;
const mem = { cfg: null, pending: new Map(), nav: new Map() };

// ---- helpers --------------------------------------------------------------
const hostOf = (u) => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch (e) { return null; } };
const fnv = (s) => { let h = 2166136261; for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } return (h >>> 0).toString(36); };
let queue = Promise.resolve();                       // all state changes run one at a time
const serial = (fn) => (queue = queue.then(fn, fn).catch((e) => console.warn("scout:", e)));

async function cfg() {
  if (!mem.cfg) mem.cfg = await chrome.storage.local.get({ paused: false, ignore: [], force: [], idleSeconds: 60, autoExplore: true, autoSave: null });
  return mem.cfg;
}
const saveCfg = () => chrome.storage.local.set(mem.cfg);
const newDomain = (domain) => ({ domain, firstSeen: Date.now(), lastSeen: 0, lastActivity: 0, dirty: false, lastExportAt: 0, pages: 0, reqs: 0, counts: {} });

// ---- raw-HTML fingerprint (what a plain HTTP client would see) ------------
const SIGS = {
  madara: [/wp-manga/i, /madara/i, /manga-chapters-holder/i, /c-tabs-item/i, /page-item-detail/i, /chapter-protector-data/i],
  mangareader: [/ts_reader/i, /listupd/i, /id=["']chapterlist/i, /readerarea/i, /themesia/i, /mangareader/i],
  madtheme: [/madtheme/i, /book-detail/i, /chapter-list/i],
  wpcomics: [/wpcomics|items-chapter|comicsbook/i],
  foolslide: [/foolslide/i, /class=["']gbutton/i],
  nextjs: [/__NEXT_DATA__/], nuxt: [/__NUXT__/],
};
function fpRaw(html) {
  if (!html) return null;
  const engines = {};
  for (const [k, list] of Object.entries(SIGS)) { const n = list.filter((r) => r.test(html)).length; if (n) engines[k] = n; }
  const plugins = [...new Set([...html.matchAll(/wp-content\/plugins\/([^\/"'?]+)/g)].map((m) => m[1]))].slice(0, 20);
  return {
    engines, plugins,
    theme: (html.match(/wp-content\/themes\/([^\/"'?]+)/) || [])[1] || "",
    generator: (html.match(/<meta[^>]+name=["']generator["'][^>]+content=["']([^"']+)/i) || [])[1] || "",
    markers: {
      chapterProtector: /chapter-protector-data/.test(html), adminAjax: /admin-ajax\.php/.test(html),
      madaraLoadMore: /madara_load_more/.test(html), tsReader: /ts_reader\.run/.test(html),
      dataSrcImgs: (html.match(/\sdata-src=/g) || []).length, dataLazySrcImgs: (html.match(/\sdata-lazy-src=/g) || []).length,
      dataSrcsetImgs: (html.match(/\sdata-srcset=/g) || []).length,
    },
    cloudflareChallenge: /Just a moment\.\.\.|__cf_chl|cf-challenge-running|Attention Required! \| Cloudflare|id="challenge-error-text"/i.test(html),
    cloudflareJsd: /challenge-platform\/scripts\/jsd/.test(html),
  };
}

async function fetchRaw(url) {
  try {
    const r = await fetch(url, { credentials: "include", cache: "no-store", redirect: "follow" });
    const buf = await r.arrayBuffer();
    const text = new TextDecoder("utf-8").decode(buf.byteLength > MAX_HTML ? buf.slice(0, MAX_HTML) : buf);
    return { ok: r.ok, status: r.status, finalUrl: r.url, redirected: r.redirected, ct: r.headers.get("content-type") || "",
      server: r.headers.get("server") || "", cfMitigated: r.headers.get("cf-mitigated") || "", text, truncated: buf.byteLength > MAX_HTML };
  } catch (e) { return { ok: false, error: String(e) }; }
}
async function getRendered(tabId) {
  try { const r = await chrome.tabs.sendMessage(tabId, { type: "getRendered" }); return r && r.html; } catch (e) { return null; }
}

// ---- recording --------------------------------------------------------------
async function activeDomain(domain, force, mangaLike) {
  let dom = await db.get("domains", domain);
  if (!dom) { if (!mangaLike && !force) return null; dom = newDomain(domain); await db.put("domains", dom); await flushPending(domain, dom); dom = await db.get("domains", domain); }
  return dom;
}

async function onPage(m, tabId) {
  const c = await cfg(); if (c.paused) return;
  const url = m.features.url, domain = hostOf(url);
  if (!domain || c.ignore.includes(domain)) return;
  const dom = await activeDomain(domain, c.force.includes(domain), m.mangaLike);
  if (!dom) return;
  const type = m.pageType;
  if (SKIP_PATH.test(new URL(url).pathname) && type !== "search") return;

  const id = domain + "|" + fnv(url);
  const prev = await db.get("pages", id);
  if (prev) {                                          // same page seen again (lazy images / ajax filled in): keep the richer snapshot
    const a = m.features.counts, b = prev.features.counts;
    if (a.bigImgs > b.bigImgs || a.chapterLinks > b.chapterLinks || a.cards > b.cards) {
      prev.features = m.features; prev.type = type; await db.put("pages", prev); await touch(domain);
    }
    return;
  }
  if ((dom.counts[type] || 0) >= (MAX_TYPE[type] || 2)) return;

  const nav = mem.nav.get(tabId);
  const navSummary = nav && (nav.final === url || nav.start === url) ? { start: nav.start, final: nav.final, method: nav.method, status: nav.status, chain: nav.chain, headers: nav.headers } : null;
  let raw = null;
  if (!(navSummary && navSummary.method === "POST")) raw = await fetchRaw(url);
  let rendered = null;
  const rawLen = raw && raw.text ? raw.text.length : 0;
  if (!raw || !raw.ok || rawLen < 0.7 * (m.features.renderedLen || 0)) rendered = await getRendered(tabId);

  const rec = {
    id, domain, url, finalUrl: raw && raw.finalUrl || url, type, t: Date.now(), features: m.features, nav: navSummary,
    http: raw ? { ok: raw.ok, status: raw.status, ct: raw.ct, server: raw.server, cfMitigated: raw.cfMitigated, redirected: raw.redirected, truncated: raw.truncated, error: raw.error } : { skipped: "POST navigation" },
    html: raw && raw.text && !blocked(raw) ? raw.text : null, renderedHtml: rendered,
    fp: fpRaw((raw && raw.text) || rendered),
  };
  await db.put("pages", rec);
  const d2 = await db.get("domains", domain);
  d2.pages++; d2.counts[type] = (d2.counts[type] || 0) + 1; await db.put("domains", d2);
  await touch(domain);
  if (c.autoExplore !== false) {
    const d3 = await db.get("domains", domain);
    if (!d3.explore) { d3.explore = { status: "queued", queuedAt: Date.now(), homeUrl: type === "home" ? url : new URL(url).origin + "/" }; await db.put("domains", d3); }
    else if (d3.explore.status === "queued" && type === "home") { d3.explore.homeUrl = url; await db.put("domains", d3); }
  }
  chrome.action.setBadgeBackgroundColor({ color: "#2e8b57", tabId }).catch(() => {});
  chrome.action.setBadgeText({ text: String(d2.pages), tabId }).catch(() => {});
}

async function touch(domain) {
  const d = await db.get("domains", domain); if (!d) return;
  d.lastSeen = d.lastActivity = Date.now(); d.dirty = true; await db.put("domains", d);
}

async function storeReq(domain, r) {
  const d = await db.get("domains", domain); if (!d || d.reqs >= MAX_REQS) return;
  const key = (r.method || "GET") + "|" + r.url + "|" + (r.reqBody || "");
  const id = domain + "|r|" + fnv(key);
  if (await db.get("reqs", id)) return;
  await db.put("reqs", { id, domain, ...r });
  d.reqs++; await db.put("domains", d); await touch(domain);
}
async function onReq(r) {
  const c = await cfg(); if (c.paused) return;
  const domain = hostOf(r.pageUrl); if (!domain || c.ignore.includes(domain)) return;
  const dom = await db.get("domains", domain);
  if (dom) return storeReq(domain, r);
  const list = mem.pending.get(domain) || []; list.push(r); if (list.length > 60) list.shift(); mem.pending.set(domain, list);
}
async function flushPending(domain) {
  const list = mem.pending.get(domain) || []; mem.pending.delete(domain);
  for (const r of list) await storeReq(domain, r);
}

// ---- navigation info (redirects, status, server headers) --------------------
const NF = { urls: ["<all_urls>"], types: ["main_frame"] };
chrome.webRequest.onBeforeRequest.addListener((d) => { mem.nav.set(d.tabId, { start: d.url, method: d.method, chain: [] }); }, NF);
chrome.webRequest.onBeforeRedirect.addListener((d) => { const n = mem.nav.get(d.tabId); if (n) n.chain.push({ from: d.url, to: d.redirectUrl, status: d.statusCode }); }, NF);
chrome.webRequest.onCompleted.addListener((d) => {
  const n = mem.nav.get(d.tabId); if (!n) return;
  n.final = d.url; n.status = d.statusCode;
  n.headers = Object.fromEntries((d.responseHeaders || []).filter((h) => /^(server|cf-ray|cf-mitigated|cf-cache-status|content-type|x-powered-by|via)$/i.test(h.name)).map((h) => [h.name.toLowerCase(), h.value]));
}, NF, ["responseHeaders", "extraHeaders"]);

// ---- zip export (built in the offscreen page, saved by chrome.downloads) ----
async function ensureOffscreen() {
  const ctx = await chrome.runtime.getContexts({ contextTypes: ["OFFSCREEN_DOCUMENT"] });
  if (!ctx.length) await chrome.offscreen.createDocument({ url: "offscreen.html", reasons: ["BLOBS"], justification: "Build the zip of recorded site data" });
}
function waitDone(id) {
  return new Promise((res) => {
    const h = (d) => { if (d.id === id && d.state && d.state.current !== "in_progress") { chrome.downloads.onChanged.removeListener(h); res(d.state.current); } };
    chrome.downloads.onChanged.addListener(h);
    chrome.downloads.search({ id }).then(([x]) => { if (x && x.state !== "in_progress") { chrome.downloads.onChanged.removeListener(h); res(x.state); } });
  });
}
async function exportZip(domains, name) {
  await ensureOffscreen();
  const r = await chrome.runtime.sendMessage({ target: "offscreen", type: "build", domains });
  if (!r || !r.ok) throw new Error((r && r.error) || "zip build failed");
  const id = await chrome.downloads.download({ url: r.url, filename: `MangaScout/${name}.zip`, conflictAction: "overwrite", saveAs: false });
  const state = await waitDone(id);
  chrome.runtime.sendMessage({ target: "offscreen", type: "revoke", url: r.url }).catch(() => {});
  return { state, files: r.files, size: r.size };
}
// Auto-save of zips into Downloads/MangaScout. Default: OFF while a pcbridge token is set (pcbridge fetches the zip over the link, and a Chrome that
// "asks where to save each file" opens a Save As dialog for chrome.downloads even with saveAs:false, which then waits for a click); ON without a token (original behaviour).
async function autoSaveOn() {
  const c = await cfg();
  if (typeof c.autoSave === "boolean") return c.autoSave;          // the user's own choice (popup button)
  return !(await bridgeCfg()).pcbridgeToken;
}
async function autoExport() {
  if (!(await autoSaveOn())) return;
  const c = await cfg(), now = Date.now();
  for (const d of await db.getAll("domains")) {
    if (!d.dirty || now - d.lastActivity < c.idleSeconds * 1000) continue;
    try { await exportZip([d.domain], d.domain); const f = await db.get("domains", d.domain); f.dirty = false; f.lastExportAt = Date.now(); await db.put("domains", f); }
    catch (e) { console.warn("scout: auto export failed", e); }
  }
}
chrome.alarms.create("scout-tick", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener((a) => { if (a.name === "scout-tick") { serial(autoExport); exploreTick(); } });


// ---- tabs, parsing, and "record a page I fetched myself" (used by the explorer) -----------
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const sendTab = (tabId, msg) => chrome.tabs.sendMessage(tabId, msg).catch(() => null);
const ROLE_TYPE = { home: "home", "home-page-2": "listing", "search-results": "search", "search-page-2": "search", "manga-detail": "manga",
  "chapter-first": "chapter", "chapter-mid": "chapter", "chapter-last": "chapter", "chapter-other": "chapter",
  genre: "listing", "genre-page-2": "listing", archive: "listing", "archive-latest": "listing", "archive-views": "listing" };
const blocked = (raw) => !raw || raw.error || (!raw.ok && [401, 403, 429, 503].includes(raw.status)) ||
  (raw.text && /Just a moment\.\.\.|__cf_chl|Attention Required! \| Cloudflare/.test(raw.text.slice(0, 30000)));

function waitTabComplete(id, max) {
  return new Promise((res) => {
    let done = false;
    const fin = () => { if (done) return; done = true; chrome.tabs.onUpdated.removeListener(h); clearTimeout(t); res(); };
    const h = (tid, info) => { if (tid === id && info.status === "complete") fin(); };
    chrome.tabs.onUpdated.addListener(h);
    const t = setTimeout(fin, max);
    chrome.tabs.get(id).then((x) => { if (x.status === "complete") fin(); }).catch(fin);
  });
}
const tabUrl = async (tabId) => { try { return (await chrome.tabs.get(tabId)).url || null; } catch (e) { return null; } };
const CHECK_TITLE = /just a moment|attention required/i;
const CHECK_WAIT_S = 180;                                 // how long a person gets to solve a check before the page is given up on
async function setBadge(text) { try { await chrome.action.setBadgeText({ text }); if (text) await chrome.action.setBadgeBackgroundColor({ color: "#d93025" }); } catch (e) {} }
// Where the person was before Scout started opening tabs: remembered once per job, put back when the job ends.
async function captureOrigin() {
  if (mem.origin) return false;
  try {
    const w = await chrome.windows.getLastFocused();
    const [t] = await chrome.tabs.query({ active: true, windowId: w.id });
    mem.origin = { windowId: w.id, tabId: t && t.id, focused: !!w.focused };
  } catch (e) { mem.origin = { windowId: null, tabId: null, focused: false }; }
  return true;
}
// Only restores when Chrome itself was the focused app: if the person was in another app (e.g. the Claude desktop app) Automizer puts that one back.
async function restoreOrigin() {
  const o = mem.origin; mem.origin = null;
  if (!o || !o.focused || o.windowId == null) return;
  try { if (o.tabId != null) await chrome.tabs.update(o.tabId, { active: true }); await chrome.windows.update(o.windowId, { focused: true }); } catch (e) {}
}
async function bringToFront(tab) {
  try { await chrome.tabs.update(tab.id, { active: true }); await chrome.windows.update(tab.windowId, { focused: true, drawAttention: true }); } catch (e) {}
}
async function withTab(url, fn) {
  const ownsOrigin = await captureOrigin();
  const tab = await chrome.tabs.create({ url, active: true });   // always in front: the person sees the page being worked on and can solve a check at once
  await bringToFront(tab);
  let badged = false;
  try {
    await waitTabComplete(tab.id, 25000);
    await sleep(2000);
    for (let i = 0; i < 6; i++) {                         // wait out a Cloudflare "checking your browser" page that clears by itself
      const t = await chrome.tabs.get(tab.id);
      if (!CHECK_TITLE.test(t.title || "")) break;
      await sleep(2500);
    }
    let cur = await chrome.tabs.get(tab.id);
    if (CHECK_TITLE.test(cur.title || "")) {              // it did not clear: a person has to solve it, so put the tab in front of them
      try { await chrome.tabs.update(tab.id, { active: true }); await chrome.windows.update(cur.windowId, { focused: true, drawAttention: true }); } catch (e) {}
      await setBadge("!"); badged = true;
      let solved = false;
      for (let i = 0; i < CHECK_WAIT_S && !solved; i++) {
        await sleep(1000);
        try { cur = await chrome.tabs.get(tab.id); } catch (e) { throw new Error("the tab was closed before the check was solved: " + url); }
        solved = !CHECK_TITLE.test(cur.title || "");
      }
      if (!solved) throw new Error("the Cloudflare check was not solved in " + CHECK_WAIT_S + " s: " + url);
      await sleep(2500);                                  // let the real page render after the check clears
    }
    const at = await tabUrl(tab.id);                      // a redirect inside the site is fine, one to ANOTHER domain is not followed
    if (at && /^chrome-error:/i.test(at)) throw new Error("the page could not be loaded in a tab: " + url);
    if (at && !sameSite(at, url)) throw new Error("the page redirected to another domain (" + hostOf(at) + "): not followed");
    return await fn(tab.id);
  } finally { if (badged) await setBadge(""); try { await chrome.tabs.remove(tab.id); } catch (e) {} if (ownsOrigin && !mem.exploring) await restoreOrigin(); }
}
async function parseHtml(html, base) {
  if (!html) return null;
  await ensureOffscreen();
  const r = await chrome.runtime.sendMessage({ target: "offscreen", type: "parse", html, base });
  return r && r.ok ? r.result : null;
}
function featuresFrom(p, url, len) {
  p = p || { cards: [], chapters: [], readerImgs: [], forms: [], counts: { imgs: 0, anchors: 0 }, title: "" };
  return { url, title: p.title, lang: "", generator: "", bodyClass: "", fromParse: true, renderedLen: len, dom: {},
    counts: { imgs: p.counts.imgs, bigImgs: p.readerImgs.length, anchors: p.counts.anchors, chapterLinks: p.chapters.length, cards: p.cards.length },
    forms: p.forms.map((f) => ({ action: f.action, method: f.method, inputs: f.names })),
    cardSamples: p.cards.slice(0, 4).map((c) => ({ href: c.href, text: c.title, img: c.img, path: c.path })),
    readerSamples: p.readerImgs.slice(0, 6), chapterSamples: p.chapters.slice(0, 5), searchInputs: p.forms.length };
}
async function recordFetched(domain, url, role, opts = {}) {
  const id = domain + "|" + fnv(url);
  const prev = await db.get("pages", id);
  if (prev) {
    if (!prev.role) await serial(async () => { const p = await db.get("pages", id); if (p && !p.role) { p.role = role; await db.put("pages", p); } });
    return { rec: prev, parsed: null, existed: true };
  }
  let rendered = opts.rendered || null, viaTab = false, tabFinal = opts.finalUrl || null;
  const raw = await fetchRaw(url);
  if (!rendered && blocked(raw)) {
    const t = await withTab(url, async (tabId) => ({ html: await getRendered(tabId), url: await tabUrl(tabId) }));
    rendered = t.html; tabFinal = t.url || tabFinal; viaTab = !!rendered;
  }
  // Read every page against the address it was REALLY served from (after redirects): parsed against the requested URL, a www-redirect would make
  // every absolute link look external. A page that ended up on ANOTHER domain is not this site: its address is noted, its content is neither kept nor parsed.
  const rawFinal = (raw && raw.finalUrl) || url;
  const rawForeign = !sameSite(rawFinal, url), tabForeign = !!tabFinal && !sameSite(tabFinal, url);
  if (tabForeign) rendered = null;
  const rawOk = raw && raw.ok && raw.text && !blocked(raw) && !rawForeign;
  const forParse = rendered || (rawOk ? raw.text : null);
  const base = (u) => (u && sameSite(u, url) ? u : url);
  const parsed = await parseHtml(forParse, base(rendered ? tabFinal || rawFinal : rawFinal));
  const rec = {
    id, domain, url, finalUrl: (raw && raw.finalUrl) || tabFinal || url, offSite: rawForeign || tabForeign || undefined, type: ROLE_TYPE[role] || "other", role, t: Date.now(), explored: true,
    features: featuresFrom(parsed, url, (forParse || "").length), nav: null,
    http: raw ? { ok: raw.ok, status: raw.status, ct: raw.ct, server: raw.server, cfMitigated: raw.cfMitigated, redirected: raw.redirected, truncated: raw.truncated, error: raw.error } : {},
    html: rawOk ? raw.text : null, renderedHtml: rendered, viaTab, fp: fpRaw(forParse),
  };
  await serial(async () => {
    const existed = await db.get("pages", id);          // a tab visit may have recorded this URL meanwhile
    await db.put("pages", rec);
    const d = await db.get("domains", domain);
    if (d) { if (!existed) d.pages++; d.counts[role] = (d.counts[role] || 0) + 1; d.dirty = true; d.lastSeen = d.lastActivity = Date.now(); await db.put("domains", d); }
  });
  return { rec, parsed };
}

// ---- exploration queue -------------------------------------------------------------------
const EXPLORER_DEPS = {
  sleep, parse: parseHtml, recordFetched, withTab, send: sendTab, rendered: getRendered, tabUrl,
  reqCount: async (d) => ((await db.get("domains", d)) || {}).reqs || 0,
  getDomain: (d) => db.get("domains", d),
  persistLog: (d, log) => serial(async () => { const x = await db.get("domains", d); if (x) { x.explore = { ...x.explore, log: JSON.parse(JSON.stringify(log)) }; await db.put("domains", x); } }),
};
async function setExplore(domain, patch) {
  await serial(async () => { const d = await db.get("domains", domain); if (d) { d.explore = { ...(d.explore || {}), ...patch }; if (patch.status === "done" || patch.status === "error") { d.dirty = true; d.lastActivity = Date.now(); } await db.put("domains", d); } });
}
async function runExplore(domain) {
  if (mem.exploring) return;
  mem.exploring = domain;
  await captureOrigin();
  const ka = setInterval(() => chrome.runtime.getPlatformInfo(), 20000);   // keeps the worker alive while exploring
  try {
    await setExplore(domain, { status: "running", startedAt: Date.now() });
    const log = await explore(domain, EXPLORER_DEPS);
    await setExplore(domain, { status: "done", finishedAt: Date.now(), log });
  } catch (e) { await setExplore(domain, { status: "error", error: String(e && e.stack || e) }); }
  finally { clearInterval(ka); mem.exploring = null; await restoreOrigin(); }
}
async function exploreTick() {
  if (mem.exploring) return;
  const c = await cfg(); if (c.paused || c.autoExplore === false) return;
  const d = (await db.getAll("domains")).find((x) => x.explore && x.explore.status === "queued" && Date.now() - x.lastActivity > 15000);
  if (d) runExplore(d.domain);
}

// ---- messages ----------------------------------------------------------------
chrome.runtime.onMessage.addListener((m, sender, reply) => {
  if (!m || m.target === "offscreen") return;
  const tabId = sender.tab && sender.tab.id;
  if (m.type === "page") { serial(() => onPage(m, tabId)); return; }
  if (m.type === "req") { serial(() => onReq(m.req)); return; }
  (async () => {
    const c = await cfg();
    if (m.type === "status") {
      const domains = (await db.getAll("domains")).map(({ domain, pages, reqs, dirty, lastExportAt, lastSeen, counts, explore }) => ({ domain, pages, reqs, dirty, lastExportAt, lastSeen, counts, explore: explore ? { status: explore.status, steps: (explore.log || []).length } : null }));
      reply({ cfg: c, domains, autoSave: await autoSaveOn() });
    } else if (m.type === "export") {
      const all = !m.domain;
      try { reply({ ok: true, ...(await exportZip(all ? null : [m.domain], all ? "manga-scout-all" : m.domain)) }); } catch (e) { reply({ ok: false, error: String(e) }); }
    } else if (m.type === "setCfg") {
      Object.assign(c, m.patch || {}); await saveCfg(); reply({ ok: true });
    } else if (m.type === "forceSite") {
      const d = m.domain; c.ignore = c.ignore.filter((x) => x !== d); if (!c.force.includes(d)) c.force.push(d); await saveCfg(); reply({ ok: true });
    } else if (m.type === "ignoreSite") {
      const d = m.domain; c.force = c.force.filter((x) => x !== d); if (!c.ignore.includes(d)) c.ignore.push(d);
      await serial(async () => { for (const p of await db.getAll("pages")) if (p.domain === d) await db.del("pages", p.id); for (const q of await db.getAll("reqs")) if (q.domain === d) await db.del("reqs", q.id); await db.del("domains", d); });
      await saveCfg(); reply({ ok: true });
    } else if (m.type === "explore") {
      const d = await db.get("domains", m.domain);
      if (!d) { reply({ ok: false, error: "site not recorded yet" }); return; }
      await setExplore(m.domain, { status: "queued", queuedAt: Date.now(), homeUrl: (d.explore && d.explore.homeUrl) || m.homeUrl || "https://" + m.domain + "/", log: [] });
      runExplore(m.domain); reply({ ok: true });
    } else if (m.type === "clear") {
      await serial(async () => { await db.clear("pages"); await db.clear("reqs"); await db.clear("domains"); }); reply({ ok: true });
    }
  })();
  return true;
});

// ---- pcbridge link (Automizer): this extension connects OUT to ws://127.0.0.1:<port>/scout; pcbridge sends status / explore / export ----
const BRIDGE_VERSION = "1.2.4";
const bridge = { ws: null, state: "off", error: "" };
async function bridgeCfg() { return chrome.storage.local.get({ pcbridgeToken: "", pcbridgePort: 8767 }); }
function bridgeSend(o) { try { bridge.ws && bridge.ws.readyState === 1 && bridge.ws.send(JSON.stringify(o)); } catch (e) {} }
async function exportBytes(domain) {
  await ensureOffscreen();
  const r = await chrome.runtime.sendMessage({ target: "offscreen", type: "build", domains: [domain] });
  if (!r || !r.ok) throw new Error((r && r.error) || "zip build failed");
  try { return new Uint8Array(await (await fetch(r.url)).arrayBuffer()); }
  finally { chrome.runtime.sendMessage({ target: "offscreen", type: "revoke", url: r.url }).catch(() => {}); }
}
async function bridgeCommand(m) {
  const reply = (o) => bridgeSend({ id: m.id, ...o });
  try {
    if (m.cmd === "status") {
      const domains = (await db.getAll("domains")).map(({ domain, pages, reqs, explore }) => ({ domain, pages, reqs, explore: explore ? { status: explore.status, steps: (explore.log || []).length } : null }));
      reply({ ok: true, domains, version: BRIDGE_VERSION });
    } else if (m.cmd === "explore") {
      const domain = String(m.domain || "");
      if (!/^[a-z0-9.-]+$/i.test(domain)) return reply({ ok: false, error: "bad domain" });
      const c = await cfg();
      c.ignore = c.ignore.filter((x) => x !== domain); if (!c.force.includes(domain)) c.force.push(domain); await saveCfg();
      const home = "https://" + domain + "/";
      await serial(async () => {                      // a site pcbridge asks for may not be recorded yet: create its record, as visiting it would
        if (!(await db.get("domains", domain))) await db.put("domains", { domain, pages: 0, reqs: 0, dirty: false, firstSeen: Date.now(), lastSeen: Date.now(), lastActivity: Date.now(), counts: {}, explore: null });
      });
      await setExplore(domain, { status: "queued", queuedAt: Date.now(), homeUrl: home, log: [] });
      runExplore(domain); reply({ ok: true });
    } else if (m.cmd === "export") {
      const bytes = await exportBytes(String(m.domain || ""));
      reply({ ok: true, binary: true, size: bytes.length });
      bridge.ws.send(bytes);
    } else reply({ ok: false, error: "unknown command" });
  } catch (e) { reply({ ok: false, error: String((e && e.message) || e) }); }
}
async function bridgeConnect() {
  if (bridge.ws && bridge.ws.readyState <= 1) return;
  const { pcbridgeToken, pcbridgePort } = await bridgeCfg();
  if (!pcbridgeToken) { bridge.state = "no token"; return; }
  bridge.state = "connecting";
  let ws; try { ws = new WebSocket("ws://127.0.0.1:" + pcbridgePort + "/scout"); } catch (e) { bridge.state = "error"; bridge.error = String(e); return; }
  bridge.ws = ws; ws.binaryType = "arraybuffer";
  ws.onopen = () => ws.send(JSON.stringify({ type: "hello", token: pcbridgeToken, version: BRIDGE_VERSION }));
  ws.onmessage = (ev) => {
    if (typeof ev.data !== "string") return;
    let m; try { m = JSON.parse(ev.data); } catch (e) { return; }
    if (m.type === "ready") { bridge.state = "connected"; bridge.error = ""; }
    else if (m.cmd) bridgeCommand(m);
  };
  ws.onclose = () => { if (bridge.ws === ws) { bridge.ws = null; if (bridge.state !== "no token") bridge.state = "disconnected"; } };
  ws.onerror = () => { bridge.error = "cannot reach pcbridge (is it running with [scout] enabled?)"; };
}
setInterval(() => bridgeSend({ type: "ping" }), 20000);          // traffic every 20 s keeps the service worker alive while linked
chrome.alarms.create("pcbridge-link", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener((a) => { if (a.name === "pcbridge-link") bridgeConnect(); });
chrome.storage.onChanged.addListener((ch) => { if (ch.pcbridgeToken || ch.pcbridgePort) { try { bridge.ws && bridge.ws.close(); } catch (e) {} bridge.ws = null; bridgeConnect(); } });
chrome.runtime.onMessage.addListener((m, s, reply) => { if (m && m.type === "bridgeStatus") { reply({ state: bridge.state, error: bridge.error }); } });
bridgeConnect();
