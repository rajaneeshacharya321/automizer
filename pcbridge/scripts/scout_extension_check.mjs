// Offline check of the Manga Scout extension's auto-save rule. No Chrome needed: it loads the REAL background.js
// with a fake `chrome` and a fake IndexedDB and asks it what it would do.
//
//   node scripts/scout_extension_check.mjs [extension folder]      (default: ..\..\scout-extension)
//
// What it proves: the module loads, the popup's status reply says whether zips are saved to Downloads, the idle
// auto-export calls chrome.downloads.download only when that is on (it is OFF while a pcbridge token is set, because a
// Chrome that "asks where to save each file" opens a Save As dialog even with saveAs:false), and the popup's manual
// "Zip" export still downloads. What it does NOT prove: how a real Chrome behaves (reload the extension and watch).
import { pathToFileURL, fileURLToPath } from "node:url";
import path from "node:path";

const here = path.dirname(fileURLToPath(import.meta.url));
const dir = path.resolve(process.argv[2] || path.join(here, "..", "..", "scout-extension"));

// ---- fakes ---------------------------------------------------------------------
const store = {};            // chrome.storage.local
const downloads = [];        // every chrome.downloads.download call
const listeners = { message: [], alarm: [] };
const noop = () => {};
const evt = (list) => ({ addListener: (f) => { if (list) list.push(f); }, removeListener: noop });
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
    onMessage: evt(listeners.message),
    getContexts: async () => [{}],
    getPlatformInfo: noop,
    sendMessage: async (m) => (m && m.type === "build" ? { ok: true, url: "blob:fake", files: 1, size: 1 } : { ok: true }),
  },
  webRequest: { onBeforeRequest: evt(), onBeforeRedirect: evt(), onCompleted: evt() },
  downloads: {
    download: async (o) => { downloads.push(o); return downloads.length; },
    onChanged: { addListener: (f) => setTimeout(() => f({ id: downloads.length, state: { current: "complete" } }), 0), removeListener: noop },
    search: async ({ id }) => [{ id, state: "complete" }],
  },
  offscreen: { createDocument: async () => {} },
  action: { setBadgeBackgroundColor: async () => {}, setBadgeText: async () => {} },
  tabs: {},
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
      setTimeout(() => t.oncomplete && t.oncomplete(), 0);
      return t;
    },
    close: noop,
  };
}
globalThis.indexedDB = {
  open() {
    const r = {};
    setTimeout(() => {
      if (!dbInst) { dbInst = makeDb(); r.result = dbInst; if (r.onupgradeneeded) r.onupgradeneeded(); } else r.result = dbInst;
      if (r.onsuccess) r.onsuccess();
    }, 0);
    return r;
  },
};

// ---- load the real extension code -------------------------------------------------
await import(pathToFileURL(path.join(dir, "background.js")).href);
const db = await import(pathToFileURL(path.join(dir, "db.js")).href);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const send = (m) => new Promise((res) => { const keep = listeners.message[0](m, {}, res); if (keep !== true) res(undefined); });
const tick = async () => { for (const f of listeners.alarm) f({ name: "scout-tick" }); await sleep(200); };
const seed = () => db.put("domains", { domain: "example.com", pages: 3, reqs: 1, dirty: true, lastActivity: 0, lastSeen: 0, counts: {}, explore: null });

let failed = 0;
const check = (name, ok, extra = "") => { console.log((ok ? "PASS " : "FAIL ") + name + (extra ? "   " + extra : "")); if (!ok) failed++; };

async function scenario(label, { token, autoSave, expectSaved }) {
  store.pcbridgeToken = token ? "token" : "";
  await send({ type: "setCfg", patch: { autoSave: autoSave === undefined ? null : autoSave } });
  await seed();
  const before = downloads.length;
  const st = await send({ type: "status" });
  await tick();
  const saved = downloads.length - before;
  const dom = await db.get("domains", "example.com");
  check(`${label}: status says auto-save ${expectSaved ? "ON" : "OFF"}`, st && st.autoSave === expectSaved, `(got ${st && st.autoSave})`);
  check(`${label}: idle auto-export ${expectSaved ? "downloads once" : "does NOT download"}`, saved === (expectSaved ? 1 : 0), `(${saved} downloads)`);
  if (expectSaved) {
    const d = downloads[downloads.length - 1];
    check(`${label}: download is MangaScout/example.com.zip with saveAs:false`, d.filename === "MangaScout/example.com.zip" && d.saveAs === false);
  }
  check(`${label}: domain is ${expectSaved ? "marked saved" : "still pending"}`, dom && dom.dirty === !expectSaved);
}

await scenario("no token, default", { token: false, expectSaved: true });
await scenario("token set, default", { token: true, expectSaved: false });
await scenario("token set, user switched it ON", { token: true, autoSave: true, expectSaved: true });
await scenario("no token, user switched it OFF", { token: false, autoSave: false, expectSaved: false });

// the popup's own "Zip" button must keep working whatever the auto-save setting is
store.pcbridgeToken = "token";
await send({ type: "setCfg", patch: { autoSave: null } });
const n = downloads.length;
const r = await send({ type: "export", domain: "example.com" });
check("manual Zip button still downloads (token set, auto-save off)", r && r.ok === true && downloads.length === n + 1);

console.log(failed ? `\n${failed} check(s) FAILED` : "\nall checks passed");
process.exit(failed ? 1 : 0);
