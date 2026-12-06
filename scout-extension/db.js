// Tiny IndexedDB wrapper shared by the background worker and the offscreen (zip builder) page.
const NAME = "scout", VER = 1;
export function open() {
  return new Promise((res, rej) => {
    const r = indexedDB.open(NAME, VER);
    r.onupgradeneeded = () => {
      const db = r.result;
      for (const s of ["pages", "reqs"]) db.createObjectStore(s, { keyPath: "id" });
      db.createObjectStore("domains", { keyPath: "domain" });
    };
    r.onsuccess = () => res(r.result);
    r.onerror = () => rej(r.error);
  });
}
async function run(store, mode, fn) {
  const db = await open();
  return new Promise((res, rej) => {
    const t = db.transaction(store, mode);
    let req;
    try { req = fn(t.objectStore(store)); } catch (e) { db.close(); rej(e); return; }
    t.oncomplete = () => { db.close(); res(req && "result" in req ? req.result : undefined); };
    t.onerror = t.onabort = () => { db.close(); rej(t.error); };
  });
}
export const get = (s, k) => run(s, "readonly", (o) => o.get(k));
export const getAll = (s) => run(s, "readonly", (o) => o.getAll());
export const put = (s, v) => run(s, "readwrite", (o) => o.put(v));
export const del = (s, k) => run(s, "readwrite", (o) => o.delete(k));
export const clear = (s) => run(s, "readwrite", (o) => o.clear());
