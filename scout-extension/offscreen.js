import * as db from "./db.js";
import { makeZip } from "./zip.js";
import { buildProfile, summary } from "./profile.js";

const pad = (n, w = 3) => String(n).padStart(w, "0");
const safe = (s) => String(s).replace(/[^a-z0-9._-]+/gi, "_").slice(0, 40);

async function build(domains) {
  const allDomains = await db.getAll("domains"), allPages = await db.getAll("pages"), allReqs = await db.getAll("reqs");
  const files = [], index = [];
  files.push({ name: "README.txt", data: "Manga Scout export.\nOne folder per site: profile.json (machine summary), SUMMARY.md (readable), pages/ (raw HTML as a plain HTTP client sees it, plus page metadata), requests/ (ajax/fetch calls with response bodies).\n" });
  for (const d of allDomains) {
    if (domains && !domains.includes(d.domain)) continue;
    const pages = allPages.filter((p) => p.domain === d.domain), reqs = allReqs.filter((r) => r.domain === d.domain);
    const profile = buildProfile(d, pages, reqs);
    const root = d.domain + "/";
    files.push({ name: root + "profile.json", data: JSON.stringify(profile, null, 2) }, { name: root + "SUMMARY.md", data: summary(profile) });
    pages.forEach((p, i) => {
      const stem = root + "pages/" + pad(i + 1) + "-" + p.type;
      const { html, renderedHtml, ...meta } = p;
      files.push({ name: stem + ".json", data: JSON.stringify(meta, null, 2) });
      if (html) files.push({ name: stem + ".raw.html", data: html });
      if (renderedHtml) files.push({ name: stem + ".rendered.html", data: renderedHtml });
    });
    reqs.forEach((r, i) => {
      const stem = root + "requests/" + pad(i + 1) + "-" + r.method + "-" + safe(new URL(r.url).pathname.split("/").filter(Boolean).pop() || "root");
      const { body, ...meta } = r;
      files.push({ name: stem + ".json", data: JSON.stringify(meta, null, 2) });
      if (body) files.push({ name: stem + ".response.txt", data: body });
    });
    index.push({ domain: d.domain, pages: pages.length, requests: reqs.length, engineGuess: profile.engineGuess });
  }
  files.push({ name: "INDEX.json", data: JSON.stringify(index, null, 2) });
  const blob = await makeZip(files);
  return { url: URL.createObjectURL(blob), size: blob.size, files: files.length };
}

chrome.runtime.onMessage.addListener((m, s, reply) => {
  if (!m || m.target !== "offscreen") return;
  if (m.type === "parse") { try { const doc = new DOMParser().parseFromString(m.html || "", "text/html"); reply({ ok: true, result: globalThis.ScoutExtract.analyze(doc, m.base) }); } catch (e) { reply({ ok: false, error: String(e) }); } return; }
  if (m.type === "build") build(m.domains).then((r) => reply({ ok: true, ...r })).catch((e) => reply({ ok: false, error: String(e && e.stack || e) }));
  else if (m.type === "revoke") { try { URL.revokeObjectURL(m.url); } catch (e) {} reply({ ok: true }); return; }
  return true;
});
