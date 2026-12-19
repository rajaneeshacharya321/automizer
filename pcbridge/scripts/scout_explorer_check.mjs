// Offline check of the Manga Scout explorer and the redirect handling around it. No Chrome, no network: it loads the REAL
// background.js + explorer.js with a fake `chrome`, a fake IndexedDB and a FAKE WEB (fetch + browser tabs), lets the extension
// explore three fake sites, and checks what it fetched, opened and recorded.
//
//   node scripts/scout_explorer_check.mjs [extension folder]      (default: ..\..\scout-extension)
//
// What it proves: a redirect inside the site (example.com -> www.example.com) is followed and the pages are read against the final
// address; a home page that redirects to ANOTHER domain stops the exploration after one request; a series page that ends on another
// domain is skipped while the others are still visited; the chapters used are the ones of the series that was opened (the fake
// series pages also list other series' chapters, as sidebars do); sort parameters are replaced, never appended twice; a search form
// that belongs to another site (a Google box) is not used; the manifest version equals the version pcbridge is told.
// What it does NOT prove: how a real Chrome or a real site behaves (reload the extension, run scout_explore, read SUMMARY.md),
// or that extract.js finds the right links in real HTML (scripts/scout_extract_check.py does that).
import { pathToFileURL, fileURLToPath } from "node:url";
import path from "node:path";
import fs from "node:fs";

const here = path.dirname(fileURLToPath(import.meta.url));
const dir = path.resolve(process.argv[2] || path.join(here, "..", "..", "scout-extension"));
const realSetTimeout = globalThis.setTimeout;
realSetTimeout(() => { console.log("FAIL the check timed out"); process.exit(2); }, 90000).unref();

let failed = 0;
const check = (name, ok, extra = "") => { console.log((ok ? "PASS " : "FAIL ") + name + (extra ? "   " + extra : "")); if (!ok) failed++; };
const eq = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// ---- 1. the pure helpers -------------------------------------------------------------------
const X = await import(pathToFileURL(path.join(dir, "explorer.js")).href);
const have = ["sameSite", "seriesOf", "scopeChapters", "archiveUrl"].filter((n) => typeof X[n] === "function");
check("explorer.js exports its helpers", have.length === 4, have.length === 4 ? "" : "missing: " + ["sameSite", "seriesOf", "scopeChapters", "archiveUrl"].filter((n) => !have.includes(n)).join(", "));
if (have.length === 4) {
  const { sameSite, seriesOf, scopeChapters, archiveUrl } = X;
  check("sameSite: www / subdomain / other host / look-alikes",
    sameSite("https://www.example.com/", "https://example.com/") && sameSite("https://m.example.com/x", "https://example.com") &&
    !sameSite("https://example.org/", "https://example.com/") && !sameSite("https://evilexample.com/", "https://example.com/") &&
    !sameSite("https://example.com.evil.test/", "https://example.com/") && !sameSite("not a url", "https://example.com/") && !sameSite("", ""));
  check("seriesOf: cuts a chapter tail, leaves everything else alone",
    seriesOf("https://s.com/series/foo/chapter-839/") === "https://s.com/series/foo/" && seriesOf("https://s.com/series/foo/ch-12-5/?x=1") === "https://s.com/series/foo/" &&
    seriesOf("https://s.com/series/foo/") === "https://s.com/series/foo/" && seriesOf("https://s.com/chapter-5/") === "https://s.com/chapter-5/");
  check("archiveUrl: replaces the sort, never appends a second one, keeps other parameters",
    archiveUrl("https://s.com/manga/?m_orderby=latest", "") === "https://s.com/manga/" &&
    archiveUrl("https://s.com/manga/?m_orderby=latest", "views") === "https://s.com/manga/?m_orderby=views" &&
    archiveUrl("https://s.com/manga/?genre=x&m_orderby=latest", "latest") === "https://s.com/manga/?genre=x&m_orderby=latest" &&
    archiveUrl("https://s.com/manga/", "latest") === "https://s.com/manga/?m_orderby=latest");
  const c = (h, n) => ({ href: h, text: "Chapter " + n, num: n });
  let r = scopeChapters("https://s.com/series/foo/", [c("https://s.com/series/foo/chapter-1/", 1), c("https://s.com/series/bar/chapter-9/", 9), c("https://s.com/series/foo/chapter-2/", 2)]);
  check("scopeChapters: /series/<slug>/chapter-N/ keeps only that series", r.scoped && eq(r.list.map((x) => x.num), [1, 2]));
  r = scopeChapters("https://s.com/manga/foo/", [c("https://s.com/foo-chapter-1/", 1), c("https://s.com/foo-bar-chapter-4/", 4), c("https://s.com/foo-chapter-2/", 2)]);
  check("scopeChapters: /<slug>-chapter-N/ keeps foo-chapter-N but not foo-bar-chapter-N", r.scoped && eq(r.list.map((x) => x.num), [1, 2]));
  r = scopeChapters("https://s.com/series/foo/chapter-3/", [c("https://s.com/series/foo/chapter-1/", 1), c("https://s.com/series/bar/chapter-1/", 1)]);
  check("scopeChapters: given a chapter URL it still finds the series", r.scoped && r.list.length === 1 && r.list[0].href.includes("/foo/"));
  r = scopeChapters("https://s.com/series/foo/", [c("https://s.com/chapter/123/", 1), c("https://s.com/chapter/456/", 2)]);
  check("scopeChapters: nothing matches -> all links, flagged as not scoped", !r.scoped && r.list.length === 2);
}

// ---- 2. a fake browser + a fake web --------------------------------------------------------------
const store = {}, listeners = { message: [], alarm: [] };
const noop = () => {};
const evt = (list) => ({ addListener: (f) => { if (list) list.push(f); }, removeListener: noop });
const fetched = [], opened = [], parses = [];       // every fetch (requested -> final), every tab opened, every offscreen parse (marker page, base used)
const web = { redirect: (u) => u };                  // per scenario: where a URL really ends up

const card = (o, i) => ({ href: `${o}/series/s${i}/`, title: i === 1 ? "Rise Again" : "Series " + i, img: {}, path: "div" });
const chap = (o, s, n) => ({ href: `${o}/series/${s}/chapter-${n}/`, text: "Chapter " + n, num: n });
const EMPTY = { title: "fake", cards: [], chapters: [], genres: [], archives: [], forms: [], next: null, loadMore: null, readerImgs: [], counts: { imgs: 0, anchors: 0 } };
function analysisFor(finalUrl) {                     // what extract.js would report for each kind of fake page
  const u = new URL(finalUrl), o = u.origin, p = u.pathname;
  const cards = (n, from = 0) => Array.from({ length: n }, (_, i) => card(o, from + i));
  if (p === "/" && u.searchParams.has("s")) return { ...EMPTY, cards: cards(3) };
  if (p === "/") return { ...EMPTY, cards: cards(10), genres: [{ href: o + "/comic-genre/action/", text: "Action" }, { href: o + "/comic-genre/drama/", text: "Drama" }],
    archives: [{ href: o + "/manga/?m_orderby=latest", text: "MORE" }],
    forms: [{ action: "https://www.google.com/search", method: "get", qName: "q", hidden: {}, names: ["q:text"] },
            { action: o + "/", method: "get", qName: "s", hidden: {}, names: ["s:text"] },          // Madara's first form is the BLOG search: it finds no series
            { action: o + "/", method: "get", qName: "s", hidden: { post_type: "wp-manga" }, names: ["s:text", "post_type:hidden"] }] };
  if (p === "/page/2/") return { ...EMPTY, cards: cards(10, 10) };
  if (/-genre\/[^/]+\/$/.test(p)) return { ...EMPTY, cards: cards(5, 4) };
  if (p === "/manga/") return { ...EMPTY, cards: cards(18) };
  return EMPTY;
}
function parseFake(html, base) {                     // the offscreen page: like extract.js, links that are not on base's origin are not "same site"
  const m = /SCOUT:(\S+?)-->/.exec(html || "");
  if (!m) return null;
  parses.push({ marker: m[1], base });
  const a = analysisFor(m[1]), origin = new URL(base).origin, ours = (x) => x.href.startsWith(origin);
  return { ...a, cards: a.cards.filter(ours), chapters: a.chapters.filter(ours), genres: a.genres.filter(ours), archives: a.archives.filter(ours) };
}
function serve(url) {
  const finalUrl = web.redirect(url), u = new URL(finalUrl);
  const missing = /\/page\/2\/$/.test(u.pathname) && (u.search !== "" || /-genre\//.test(u.pathname));
  return { finalUrl, status: missing ? 404 : 200 };
}
function linksFor(u) {                               // what content.js "getLinks" sees in a tab; a series page also lists OTHER series' chapters
  const o = u.origin, s = (/^\/series\/([^/]+)\/$/.exec(u.pathname) || [])[1], L = { cards: [], chapters: [], genres: [], archives: [], forms: [], next: null, loadMore: null };
  if (s) {
    for (let n = 30; n >= 1; n--) L.chapters.push(chap(o, s, n));
    L.chapters.push(chap(o, "s99", 999), chap(o, "s98", 1), chap(o, "s98", 2), chap(o, "zz-popular", 500));
    L.genres = [{ href: o + "/comic-genre/action/", text: "Action" }];
  }
  return L;
}
const tabs = new Map();
let nextTab = 1;
globalThis.fetch = async (url) => {
  const hit = serve(String(url)), bytes = new TextEncoder().encode(`<html><body><!--SCOUT:${hit.finalUrl}--></body></html>`);
  fetched.push({ url: String(url), finalUrl: hit.finalUrl });
  return { ok: hit.status < 400, status: hit.status, url: hit.finalUrl, redirected: hit.finalUrl !== String(url), headers: { get: () => "" }, arrayBuffer: async () => bytes.buffer.slice(0) };
};
globalThis.chrome = {
  storage: {
    local: {
      get: async (d) => Object.fromEntries(Object.entries(d).map(([k, v]) => [k, k in store ? store[k] : v])),
      set: async (o) => { Object.assign(store, JSON.parse(JSON.stringify(o))); },
    },
    onChanged: evt(),
  },
  alarms: { create: noop, onAlarm: evt(listeners.alarm) },
  runtime: {
    onMessage: evt(listeners.message), getContexts: async () => [{}], getPlatformInfo: noop,
    sendMessage: async (m) => (m && m.target === "offscreen" && m.type === "parse" ? { ok: true, result: parseFake(m.html, m.base) } : { ok: true }),
  },
  webRequest: { onBeforeRequest: evt(), onBeforeRedirect: evt(), onCompleted: evt() },
  downloads: { download: async () => 1, onChanged: evt(), search: async () => [] },
  offscreen: { createDocument: async () => {} },
  action: { setBadgeBackgroundColor: async () => {}, setBadgeText: async () => {} },
  tabs: {
    create: async ({ url }) => { const t = { id: nextTab++, url: serve(url).finalUrl, title: "Fake page", status: "complete" }; tabs.set(t.id, t); opened.push({ url, finalUrl: t.url }); return { ...t }; },
    get: async (id) => { const t = tabs.get(id); if (!t) throw new Error("no such tab"); return { ...t }; },
    remove: async (id) => { tabs.delete(id); },
    onUpdated: evt(),
    sendMessage: async (id, msg) => {
      const t = tabs.get(id); if (!t) throw new Error("no such tab");
      if (msg.type === "getRendered") return { html: `<html><body><!--SCOUT:${t.url}--></body></html>` };
      if (msg.type !== "exploreAction") return null;
      if (msg.action === "getLinks") return linksFor(new URL(t.url));
      if (msg.action === "clickLoadMore") return { found: false };
      if (msg.action === "scrollBottom") return { height: 1000 };
      if (msg.action === "typeSearch") return { found: true, name: "s", id: "", typed: msg.text };
      return null;
    },
  },
};
globalThis.WebSocket = class { constructor() { throw new Error("no sockets in this check"); } };

const stores = {};
let dbInst = null;
function makeDb() {
  return {
    createObjectStore(name, { keyPath }) { stores[name] = { keyPath, rows: new Map() }; },
    transaction(name) {
      const s = stores[name], t = {};
      const req = (fn) => { const r = {}; try { r.result = fn(); } catch (e) { r.error = e; } return r; };
      t.objectStore = () => ({
        get: (k) => req(() => structuredClone(s.rows.get(k))),
        getAll: () => req(() => [...s.rows.values()].map((v) => structuredClone(v))),
        put: (v) => req(() => { s.rows.set(v[s.keyPath], structuredClone(v)); }),
        delete: (k) => req(() => { s.rows.delete(k); }),
        clear: () => req(() => { s.rows.clear(); }),
      });
      realSetTimeout(() => t.oncomplete && t.oncomplete(), 0);
      return t;
    },
    close: noop,
  };
}
globalThis.indexedDB = {
  open() {
    const r = {};
    realSetTimeout(() => {
      if (!dbInst) { dbInst = makeDb(); r.result = dbInst; if (r.onupgradeneeded) r.onupgradeneeded(); } else r.result = dbInst;
      if (r.onsuccess) r.onsuccess();
    }, 0);
    return r;
  },
};

await import(pathToFileURL(path.join(dir, "background.js")).href);
const db = await import(pathToFileURL(path.join(dir, "db.js")).href);
globalThis.setTimeout = (fn, ms, ...a) => realSetTimeout(fn, 0, ...a);          // the explorer's polite pauses (seconds) collapse to nothing

const send = (m) => new Promise((res) => { const keep = listeners.message[0](m, {}, res); if (keep !== true) res(undefined); });
async function exploreSite(domain, redirect) {
  web.redirect = redirect;
  const f0 = fetched.length, t0 = opened.length;
  await db.put("domains", { domain, pages: 0, reqs: 0, dirty: false, firstSeen: Date.now(), lastSeen: 0, lastActivity: 0, counts: {}, explore: null });
  const ack = await send({ type: "explore", domain });
  if (!ack || !ack.ok) throw new Error("explore refused: " + JSON.stringify(ack));
  for (let i = 0; i < 20000; i++) {
    const d = await db.get("domains", domain);
    if (d.explore && (d.explore.status === "done" || d.explore.status === "error")) break;
    await new Promise((res) => setImmediate(res));
  }
  const d = await db.get("domains", domain);
  return { status: d.explore && d.explore.status, error: d.explore && d.explore.error, log: (d.explore && d.explore.log) || [],
    pages: (await db.getAll("pages")).filter((p) => p.domain === domain), fetches: fetched.slice(f0), tabsOpened: opened.slice(t0) };
}
const step = (R, name) => R.log.find((s) => s.step === name);
const roleUrls = (R, role) => R.pages.filter((p) => p.role === role).map((p) => p.url);
const slugOf = (u) => new URL(u).pathname.split("/")[2];
const short = (x) => JSON.stringify(x).slice(0, 170);

// ---- A. the site redirects example.com -> www.example.com (everything else is normal) ----------------------------------
const A = await exploreSite("example.com", (u) => u.replace("://example.com/", "://www.example.com/"));
const home = step(A, "home");
check("A: exploration finishes", A.status === "done", A.error || "");
check("A: the redirect inside the site is followed, the home page is read", !!home && home.ok && home.detail.url === "https://www.example.com/" && home.detail.cards === 10, short(home && home.detail));
check("A: the home page was parsed against its FINAL address", parses.some((p) => p.marker === "https://www.example.com/" && p.base === "https://www.example.com/"),
  short(parses.filter((p) => p.marker === "https://www.example.com/")));
check("A: every later page is on the final host", A.pages.filter((p) => p.role !== "home").every((p) => new URL(p.url).host === "www.example.com") && A.pages.length > 10, A.pages.length + " pages");
check("A: no recorded URL carries two '?'", A.pages.every((p) => (p.url.match(/\?/g) || []).length <= 1), short(A.pages.map((p) => p.url).filter((u) => (u.match(/\?/g) || []).length > 1)));
check("A: archive + sort variants are clean URLs", eq(roleUrls(A, "archive"), ["https://www.example.com/manga/"]) && eq(roleUrls(A, "archive-latest"), ["https://www.example.com/manga/?m_orderby=latest"]) &&
  eq(roleUrls(A, "archive-views"), ["https://www.example.com/manga/?m_orderby=views"]), short(A.pages.filter((p) => /^archive/.test(p.role)).map((p) => p.url)));
check("A: the site's own MANGA search form is used (post_type=wp-manga), not the Google box and not the blog search", eq(roleUrls(A, "search-results"), ["https://www.example.com/?post_type=wp-manga&s=rise"]), short(roleUrls(A, "search-results")));
check("A: manga-detail pages are series pages", roleUrls(A, "manga-detail").length === 3 && roleUrls(A, "manga-detail").every((u) => /\/series\/s\d+\/$/.test(u)), short(roleUrls(A, "manga-detail")));
const chapters = step(A, "chapters"), first = roleUrls(A, "chapter-first")[0], mid = roleUrls(A, "chapter-mid")[0], last = roleUrls(A, "chapter-last")[0], other = roleUrls(A, "chapter-other")[0];
check("A: first / middle / last chapter all belong to the series that was opened", !!(first && mid && last) && slugOf(first) === "s0" && slugOf(mid) === "s0" && slugOf(last) === "s0", short([first, mid, last]));
check("A: first is chapter 1 and last is chapter 30, not the 'popular' sidebar's chapter 999", !!first && !!last && first.endsWith("/s0/chapter-1/") && last.endsWith("/s0/chapter-30/"), short([first, last]));
check("A: the chapter of another manga is another real series", !!other && /^s\d$/.test(slugOf(other)) && slugOf(other) !== "s0", other || "none");
check("A: the log says the chapters were limited to the series", !!chapters && chapters.ok && chapters.detail.chapterCount === 30 && chapters.detail.ofThisSeriesOnly === true, short(chapters && chapters.detail));
const genres = step(A, "genres");
check("A: genre pages are visited", !!genres && genres.ok && roleUrls(A, "genre").length === 2, short(genres && genres.detail));

// ---- B. the home page redirects to ANOTHER domain ----------------------------------------------------------------
const B = await exploreSite("moved.test", () => "https://newhome.net/");
check("B: exploration stops at the home page with a clear message", B.log.length === 1 && !B.log[0].ok && /another domain \(newhome\.net\)/.test(B.log[0].detail.error), short(B.log[0] && B.log[0].detail));
check("B: one request only, no browser tab opened", B.fetches.length === 1 && B.tabsOpened.length === 0, `${B.fetches.length} fetch(es), ${B.tabsOpened.length} tab(s)`);
check("B: the foreign page is not kept", B.pages.length === 1 && B.pages[0].html === null && B.pages[0].renderedHtml === null && B.pages[0].offSite === true && B.pages[0].finalUrl === "https://newhome.net/", short(B.pages.map((p) => ({ url: p.url, finalUrl: p.finalUrl, offSite: p.offSite, html: p.html }))));

// ---- C. one series page ends on another domain; the others must still be explored ----------------------------------------
const C = await exploreSite("drift.test", (u) => (u.includes("/series/s3/") ? "https://elsewhere.test/s3/" : u));
const mp = step(C, "manga-pages");
check("C: exploration finishes", C.status === "done", C.error || "");
check("C: the drifting series page is skipped with a reason, the others are read", !!mp && mp.ok && Array.isArray(mp.detail) && mp.detail.some((d) => /another domain/.test(d.skipped || "")) && mp.detail.filter((d) => d.chapters).length === 2, short(mp && mp.detail));
check("C: nothing from the other domain is recorded", C.pages.every((p) => !/elsewhere\.test/.test(p.url + " " + (p.finalUrl || ""))) && roleUrls(C, "manga-detail").length === 2, short(roleUrls(C, "manga-detail")));
check("C: the later steps still run on the series that were read", !!step(C, "chapters") && step(C, "chapters").ok && !!step(C, "archive") && step(C, "archive").ok, short(C.log.map((s) => s.step + ":" + (s.ok ? "ok" : "FAIL"))));

// ---- D. the version the extension reports to pcbridge is the manifest's --------------------------------------------------------
const manifest = JSON.parse(fs.readFileSync(path.join(dir, "manifest.json"), "utf8"));
const reported = (/const BRIDGE_VERSION = "([^"]+)"/.exec(fs.readFileSync(path.join(dir, "background.js"), "utf8")) || [])[1];
check("D: BRIDGE_VERSION in background.js equals the manifest version", reported === manifest.version, `${reported} vs ${manifest.version}`);

console.log(failed ? `\n${failed} check(s) FAILED` : "\nall checks passed");
process.exit(failed ? 1 : 0);
