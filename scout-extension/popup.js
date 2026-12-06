const $ = (id) => document.getElementById(id);
let cur = null;
const msg = (t) => ($("msg").textContent = t);
const send = (m) => chrome.runtime.sendMessage(m);
async function render() {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  try { cur = new URL(tab.url).hostname.replace(/^www\./, ""); } catch (e) { cur = null; }
  const s = await send({ type: "status" });
  $("state").textContent = s.cfg.paused ? "(paused)" : "(recording automatically)";
  $("pause").textContent = s.cfg.paused ? "Resume" : "Pause";
  $("auto").textContent = s.cfg.autoExplore === false ? "Auto-explore: OFF" : "Auto-explore: ON";
  $("autosave").textContent = s.autoSave ? "Auto-save zips: ON" : "Auto-save zips: OFF";
  $("list").innerHTML = "";
  for (const d of s.domains.sort((a, b) => b.lastSeen - a.lastSeen)) {
    const r = document.createElement("div"); r.className = "row";
    const saved = d.lastExportAt ? "saved " + new Date(d.lastExportAt).toLocaleTimeString() : "not saved yet";
    const ex = d.explore ? ({ queued: "exploring soon", running: "exploring now...", done: "explored", error: "explore failed" }[d.explore.status] || d.explore.status) : "";
    r.innerHTML = `<b>${d.domain}<br><span class="dim">${d.pages} pages, ${d.reqs} calls - ${d.dirty ? (s.autoSave ? "pending save" : "kept here, not saved to Downloads") : saved}${ex ? " - " + ex : ""}</span></b>`;
    const e = document.createElement("button"); e.textContent = "Explore"; e.title = "Visit page 2, load-more, search, chapters, genres automatically";
    e.onclick = async () => { await send({ type: "explore", domain: d.domain }); msg("Exploring " + d.domain + " in background tabs (about a minute)..."); setTimeout(render, 1500); };
    r.appendChild(e);
    const b = document.createElement("button"); b.textContent = "Zip"; b.onclick = async () => { msg("Saving..."); const x = await send({ type: "export", domain: d.domain }); msg(x.ok ? "Saved to Downloads/MangaScout/" + d.domain + ".zip" : "Failed: " + x.error); render(); };
    r.appendChild(b); $("list").appendChild(r);
  }
  if (!s.domains.length) $("list").innerHTML = '<div class="row dim">Nothing recorded yet. Just browse a manga site: home, a manga, a chapter, a search.</div>';
}
$("all").onclick = async () => { msg("Building zip..."); const x = await send({ type: "export" }); msg(x.ok ? "Saved Downloads/MangaScout/manga-scout-all.zip" : "Failed: " + x.error); render(); };
$("pause").onclick = async () => { const s = await send({ type: "status" }); await send({ type: "setCfg", patch: { paused: !s.cfg.paused } }); render(); };
$("auto").onclick = async () => { const s = await send({ type: "status" }); await send({ type: "setCfg", patch: { autoExplore: s.cfg.autoExplore === false } }); render(); };
$("autosave").onclick = async () => { const s = await send({ type: "status" }); await send({ type: "setCfg", patch: { autoSave: !s.autoSave } }); render(); };
$("force").onclick = async () => { if (cur) { await send({ type: "forceSite", domain: cur }); msg("Will record " + cur + " from the next page you open."); } };
$("ignore").onclick = async () => { if (cur && confirm("Erase recorded data for " + cur + " and never record it?")) { await send({ type: "ignoreSite", domain: cur }); render(); } };
$("clear").onclick = async () => { if (confirm("Erase ALL recorded data?")) { await send({ type: "clear" }); render(); } };
render();

async function linkState() { const x = await send({ type: "bridgeStatus" }); $("link").textContent = "pcbridge link: " + (x ? x.state + (x.error ? " - " + x.error : "") : "?"); }
chrome.storage.local.get({ pcbridgeToken: "" }).then((v) => { if (v.pcbridgeToken) $("tok").placeholder = "token saved (paste a new one to replace)"; });
$("save").onclick = async () => { const t = $("tok").value.trim(); if (t) { await chrome.storage.local.set({ pcbridgeToken: t }); $("tok").value = ""; } setTimeout(linkState, 1500); };
linkState();
