(() => {
  // src/background/naming.js
  var LANGS = {
    en: "en eng english",
    es: "es spa spanish",
    fr: "fr fre fra french",
    de: "de ger deu german",
    pt: "pt por portuguese",
    ru: "ru rus russian",
    ja: "ja jpn japanese",
    ko: "ko kor korean",
    zh: "zh chi zho chinese",
    ar: "ar ara arabic",
    hi: "hi hin hindi",
    tr: "tr tur turkish",
    vi: "vi vie vietnamese",
    th: "th tha thai",
    it: "it ita italian",
    nl: "nl dut nld dutch",
    pl: "pl pol polish",
    sv: "sv swe swedish",
    id: "id ind indonesian"
  };
  var LANG_LOOKUP = new Map(Object.entries(LANGS).flatMap(([code, names]) => names.split(" ").map((n) => [n, code])));
  function normalizeLang(raw = "") {
    const tokens = String(raw).toLowerCase().split(/[^a-z]+/).filter(Boolean);
    for (const t of tokens) if (LANG_LOOKUP.has(t)) return LANG_LOOKUP.get(t);
    return "";
  }
  var subtitleSuffix = (c) => normalizeLang(c.lang) || normalizeLang(c.label) || "";
  var parseLangs = (text) => [...new Set(String(text || "").toLowerCase().split(/[,\s]+/).filter(Boolean).map((t) => normalizeLang(t) || t))];
  var matchesLangs = (c, langs) => !langs?.length || langs.includes(subtitleSuffix(c));

  // src/popup/popup.js
  var $ = (id) => document.getElementById(id);
  var tabId = null;
  var view = "video";
  var lastKey = "";
  var items = [];
  var jobs = [];
  var reqs = [];
  var cards = /* @__PURE__ */ new Map();
  var windowId = null;
  var scan = [];
  var unchecked = /* @__PURE__ */ new Set();
  var batch = null;
  var allKey = "";
  var picks = /* @__PURE__ */ new Map();
  var send = (msg) => chrome.runtime.sendMessage({ ...msg, tabId });
  var status = (t, err = false) => {
    $("status").textContent = t || "";
    $("status").className = err ? "err" : "";
  };
  var options = () => ({
    container: $("container").value,
    folder: $("folder").value.trim(),
    saveAs: true ? $("saveas").checked : false,
    strip: true ? $("strip").checked : true,
    format: true ? $("fmt").value : "original",
    subLangs: true ? parseLangs($("sublangs").value) : []
  });
  function el(tag, props = {}, ...kids) {
    const e = Object.assign(document.createElement(tag), props);
    e.append(...kids);
    return e;
  }
  var shorten = (s, n = 72) => s.length > n ? s.slice(0, n / 2) + "\u2026" + s.slice(-n / 2) : s;
  var fmtDur = (s) => {
    const h = Math.floor(s / 3600), m = Math.floor(s / 60) % 60, x = s % 60;
    return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(x).padStart(2, "0");
  };
  var fmtSize = (b) => b >= 1e9 ? (b / 1e9).toFixed(2) + " GB" : b >= 1e6 ? Math.round(b / 1e6) + " MB" : Math.round(b / 1e3) + " KB";
  function mseCard(it) {
    const tr = it.tracks || [];
    const meta = [fmtSize(it.bytes), tr.map((t) => `${t.kind === "av" ? "video+audio" : t.kind} ${fmtSize(t.bytes)}`).join(" + ")];
    if (it.pos) meta.push(`at ${fmtDur(Math.round(it.pos))}` + (it.duration ? ` of ${fmtDur(Math.round(it.duration))}` : ""));
    if (it.switches) meta.push(`quality changed ${it.switches}x: pick a fixed quality in the player`);
    if (it.capped) meta.push("size cap reached");
    const save = async (mode, withSubs = false) => {
      status("Assembling the recording\u2026");
      const r = await send({ type: "saveRec", id: it.id, mode, withSubs, options: options() });
      if (r?.error) return status(r.error, true);
      status("Saved: " + (r.files || []).join(", ") + (r.note ? " (" + r.note + ")" : ""));
    };
    const rate = async (x) => {
      await send({ type: "setRate", rate: x });
      status(x > 1 ? `Playing at ${x}x (muted) so the player loads everything faster` : "Normal speed");
    };
    const actions = el("div", { className: "actions" });
    actions.append(el("button", { className: "primary", textContent: "Save", title: "Assemble what has been recorded so far", onclick: () => save("video") }));
    const subCount = items.filter((i) => i.type === "subtitle" && matchesLangs(i, options().subLangs)).length;
    if (true) actions.append(el("button", { textContent: subCount ? `Save + subs (${subCount})` : "Save + subs", onclick: () => save("video", true) }));
    if (tr.some((t) => t.kind === "audio")) actions.append(el("button", { textContent: "Audio (M4A)", onclick: () => save("audio") }));
    actions.append(
      el("button", { textContent: "Record faster (16x)", title: "Plays the video muted at 16x so the player loads it all quicker", onclick: () => rate(16) }),
      el("button", { textContent: "Normal speed", onclick: () => rate(1) })
    );
    const card = el(
      "div",
      { className: "item" },
      el("div", { className: "row" }, el("span", { className: "badge hls", textContent: "REC" }), el("span", { className: "name", textContent: it.fileName })),
      el("div", { className: "meta", textContent: meta.filter(Boolean).join(" \xB7 ") }),
      el("div", { className: "meta", textContent: "Records what the page's player loads. Play the video through (or use 16x), then Save. Reload the page first if you installed or updated the extension after it loaded." }),
      el("div", { style: "height:6px" }),
      actions
    );
    cards.set(it.id, { job: el("div", { hidden: true }) });
    return card;
  }
  function videoCard(it) {
    if (it.kind === "mse") return mseCard(it);
    const badge = el("span", {
      className: "badge " + (it.kind === "hls" ? "hls" : it.kind === "dash" ? "dash" : it.media === "audio" ? "audio" : ""),
      textContent: it.kind === "hls" ? "HLS" : it.kind === "dash" ? "DASH" : it.format || "file"
    });
    const meta = [];
    if (it.duration) meta.push(fmtDur(it.duration));
    if (it.size) meta.push(fmtSize(it.size));
    if (it.segments) meta.push(it.segments + " segments");
    if (it.variants?.length) meta.push(it.variants.length + " quality option" + (it.variants.length > 1 ? "s" : ""));
    if (it.enc) meta.push(it.enc);
    if (it.live) meta.push("live stream");
    let quality = null;
    if (it.variants?.length) {
      quality = el("select", { title: "Quality" });
      it.variants.forEach((v, i) => quality.append(el("option", { value: String(i), textContent: v.label + (v.separateAudio ? " \xB7 audio merged in" : "") })));
    }
    const unsupported = it.kind === "dash" ? "DASH stream: copy the URL and use yt-dlp" : it.live ? "Live streams aren't supported" : "";
    const queue = async (mode, withSubs = false) => {
      status("Queued\u2026");
      const r = await send({ type: "queue", id: it.id, mode, withSubs, variantIndex: quality ? +quality.value : -1, options: options() });
      if (r?.error) status(r.error, true);
      else status("");
      refresh();
    };
    const btn = (text, fn, cls = "", title = "") => el("button", { textContent: text, className: cls, title, onclick: fn, disabled: !!unsupported && text !== "Copy URL" });
    const actions = el("div", { className: "actions" });
    actions.append(btn("Download", () => queue("video"), "primary"));
    const subCount = items.filter((i) => i.type === "subtitle" && matchesLangs(i, options().subLangs)).length;
    if (it.media !== "audio") actions.append(btn(subCount ? `Download + subs (${subCount})` : "Download + subs", () => queue("video", true), "", "Video plus every detected subtitle, same base name so VLC pairs them"));
    if (it.kind === "hls") {
      actions.append(btn("MP3", () => queue("mp3"), "", "Extract the audio and encode to MP3"), btn("AAC", () => queue("aac"), "", "Extract the original audio without re-encoding"));
    } else if (it.kind === "file") {
      actions.append(btn("MP3", () => queue("mp3"), "", "Extract the audio as MP3 (files up to ~400 MB)"));
    }
    actions.append(el("button", { textContent: "Copy URL", onclick: () => navigator.clipboard.writeText(it.variants?.[quality ? +quality.value : 0]?.url || it.url).then(() => status("URL copied")) }));
    const job = el("div", { className: "job", hidden: true });
    const card = el(
      "div",
      { className: "item" },
      el("div", { className: "row" }, badge, el("span", { className: "name", textContent: it.fileName || "Video", title: it.url })),
      el("div", { className: "meta", textContent: unsupported || meta.join(" \xB7 ") }),
      el("div", { className: "url", title: it.url, textContent: shorten(it.url) }),
      ...quality ? [el("div", { className: "row" }, quality)] : [],
      el("div", { style: "height:6px" }),
      actions,
      job
    );
    cards.set(it.id, { job });
    return card;
  }
  function subtitleCard(it) {
    const title = it.label || it.lang || (it.url ? decodeURIComponent(it.url.split("?")[0].split("/").pop() || "") : "") || "Subtitle";
    const pre = el("pre", { hidden: true });
    const dl = el("button", { className: "primary", textContent: "Download", onclick: async () => {
      status("Downloading\u2026");
      const r = await send({ type: "download", id: it.id, options: options() });
      r?.error ? status(r.error, true) : status("Saved");
    } });
    const pv = el("button", { textContent: "Preview", onclick: async () => {
      if (!pre.hidden) {
        pre.hidden = true;
        return;
      }
      pre.textContent = "Loading\u2026";
      pre.hidden = false;
      const r = await send({ type: "preview", id: it.id });
      pre.textContent = typeof r === "string" ? r : r?.error || "Failed";
    } });
    const cp = el("button", { textContent: "Copy URL", hidden: !it.url, onclick: () => navigator.clipboard.writeText(it.url).then(() => status("URL copied")) });
    return el(
      "div",
      { className: "item" },
      el(
        "div",
        { className: "row" },
        el("span", { className: "badge " + (it.kind === "hls" ? "hls" : it.kind === "inline" ? "player" : ""), textContent: it.kind === "hls" ? "hls" : it.format || "?" }),
        el("span", { className: "name", textContent: title })
      ),
      el("div", { className: "url", title: it.url, textContent: it.url ? shorten(it.url) : "from player memory" }),
      el("div", { className: "actions" }, dl, pv, cp),
      pre
    );
  }
  function requestCard(r) {
    const add = el("button", { className: "primary", textContent: "Add as stream", onclick: async () => {
      status("Checking\u2026");
      const x = await send({ type: "addManual", url: r.url });
      if (x?.error) return status(x.error, true);
      status(x.added === "hls" ? "Added as HLS stream: see Videos" : x.added === "subtitle" ? "Added as subtitle" : "Added as file: see Videos");
      refresh();
    } });
    const cp = el("button", { textContent: "Copy URL", onclick: () => navigator.clipboard.writeText(r.url).then(() => status("URL copied")) });
    const tag = [r.type, r.ct.split(";")[0] || "no type", r.size ? fmtSize(r.size) : ""].filter(Boolean).join(" \xB7 ");
    return el(
      "div",
      { className: "item req" },
      el("div", { className: "row" }, el("span", { className: "tag", textContent: tag }), el("span", { style: "flex:1" }), add, cp),
      el("div", { className: "url", title: r.url, textContent: r.url })
    );
  }
  function renderAll() {
    const mode = $("bmode").value;
    const ready = (v) => !v.skip && !(mode === "mp3" && v.kind === "mse");
    const withVideos = scan.filter((t) => t.videos.length);
    const rows = withVideos.map((t) => ({ t, opts: t.videos.filter(ready) }));
    const key = mode + JSON.stringify(rows.map(({ t, opts }) => [t.tabId, t.title, t.subs, t.videos.length, opts.map((v) => v.id + v.label)]));
    const updateGo = () => {
      const picked = rows.filter(({ t, opts }) => opts.length && !unchecked.has(t.tabId));
      $("allgo").disabled = !picked.length;
      $("allgo").textContent = picked.length ? `Download ${picked.length} video${picked.length > 1 ? "s" : ""} (one per tab)` : "Nothing selected";
    };
    if (key !== allKey) {
      allKey = key;
      const list = $("list");
      list.replaceChildren();
      if (!rows.length) {
        list.append(el("div", { className: "empty", textContent: "No videos detected in these tabs yet. The extension only sees media a tab has loaded, so press play in each tab (or reload it and play) first." }));
      } else {
        for (const { t, opts } of rows) {
          const cb = el("input", { type: "checkbox", checked: opts.length > 0 && !unchecked.has(t.tabId), disabled: !opts.length });
          cb.onchange = () => {
            cb.checked ? unchecked.delete(t.tabId) : unchecked.add(t.tabId);
            updateGo();
          };
          const body = el("div", { className: "body" }, el("div", { className: "name", textContent: t.title || t.url, title: t.url }));
          if (!opts.length) {
            body.append(el("div", { className: "meta", textContent: "Nothing downloadable: " + [...new Set(t.videos.map((v) => v.skip || "can't convert"))].join(", ") }));
          } else {
            const best = picks.has(t.tabId) && opts.some((v) => v.id === picks.get(t.tabId)) ? picks.get(t.tabId) : opts[0].id;
            if (opts.length > 1) {
              const sel = el("select", { className: "pick", title: "Which version to download from this tab. The first is the best quality and is chosen by default." });
              for (const v of opts) sel.append(el("option", { value: v.id, textContent: v.label }));
              sel.value = best;
              sel.onchange = () => picks.set(t.tabId, sel.value);
              body.append(sel);
            } else body.append(el("div", { className: "meta", textContent: opts[0].label }));
            const bits = [];
            if (mode === "videosubs" && t.subs) bits.push(`${t.subs} subtitle${t.subs === 1 ? "" : "s"} will be saved too`);
            if (opts.length > 1) bits.push(`${opts.length} versions found, downloading 1`);
            if (bits.length) body.append(el("div", { className: "meta", textContent: bits.join(" \xB7 ") }));
          }
          list.append(el("div", { className: "item tabcard" }, el("label", { className: "trow" }, cb, body)));
        }
      }
      const empty = scan.length - withVideos.length;
      if (empty > 0 && rows.length) list.append(el("div", { className: "meta", textContent: `${empty} other tab${empty > 1 ? "s" : ""} had nothing detected.` }));
    }
    $("allsel").onclick = () => {
      const anyOff = rows.some(({ t, opts }) => opts.length && unchecked.has(t.tabId));
      for (const { t } of rows) anyOff ? unchecked.delete(t.tabId) : unchecked.add(t.tabId);
      allKey = "";
      renderAll();
    };
    $("allgo").onclick = async () => {
      const ids = rows.filter(({ t, opts }) => opts.length && !unchecked.has(t.tabId)).map(({ t }) => t.tabId);
      if (!ids.length) return;
      status("Queueing\u2026");
      const r = await send({ type: "queueTabs", tabIds: ids, mode: $("bmode").value, picks: Object.fromEntries(picks), options: options() });
      if (r?.error) status(r.error, true);
      else status(r.queued ? `Queued ${r.queued} download${r.queued > 1 ? "s" : ""}. They run one after another, even if you close this popup.` : "Nothing downloadable in the selected tabs", !r.queued);
      refresh();
    };
    updateGo();
    paintBatch();
  }
  function paintBatch() {
    const box = $("batchbox"), b = batch;
    if (!b) {
      box.hidden = true;
      return;
    }
    box.hidden = false;
    const finished = b.done + b.failed + b.canceled;
    const busy = b.queued + b.active > 0;
    const head = el("div", { className: "row" }, el("span", { className: "name", textContent: `Last batch: ${finished}/${b.total} finished` + (b.failed ? `, ${b.failed} failed` : "") + (b.canceled ? `, ${b.canceled} canceled` : "") }));
    if (busy) head.append(el("button", { textContent: "Cancel batch", onclick: async () => {
      await send({ type: "cancelBatch", batchId: b.id });
      refresh();
    } }));
    const kids = [head];
    if (b.current) {
      const c = b.current;
      kids.push(el("div", { className: "meta", textContent: `Now: ${c.label}` + (c.state === "running" && c.total ? ` (${Math.round(100 * c.done / c.total)}%)` : c.state === "planning" ? " (reading playlist\u2026)" : "") }));
      if (c.state === "running" && c.total) kids.push(el("progress", { max: c.total, value: c.done }));
    }
    kids.push(el("progress", { max: b.total, value: finished }));
    for (const e of b.errors.slice(0, 6)) kids.push(el("div", { className: "meta err", textContent: `${e.label}: ${e.msg || "failed"}` }));
    if (b.skipped?.length) kids.push(el("div", { className: "meta", textContent: "Skipped: " + b.skipped.slice(0, 4).join("; ") + (b.skipped.length > 4 ? ` (+${b.skipped.length - 4} more)` : "") }));
    box.replaceChildren(...kids);
  }
  async function paintLoc() {
    const st = await chrome.storage.local.get({ lastDir: "", pickedDir: "", outside: false, folder: "Media" });
    const box = $("loc");
    box.replaceChildren();
    if (st.lastDir) box.append("Last saved to: " + st.lastDir);
    if (st.outside && st.pickedDir) box.append(el("div", { className: "warn", textContent: `You picked ${st.pickedDir}, which is outside Chrome's download folder. Extensions can only save inside it, so automatic saves go to Downloads/${st.folder}. To save there automatically, set that folder as Chrome's download location (chrome://settings/downloads).` }));
  }
  function render() {
    $("reqbar").hidden = view !== "req";
    $("allbar").hidden = view !== "all";
    if (view === "all") return renderAll();
    if (view === "req") {
      const f = $("reqfilter").value.trim().toLowerCase();
      const rows = reqs.filter((r) => !f || (r.url + " " + r.ct + " " + r.type).toLowerCase().includes(f)).slice(0, 100);
      const rkey = "req" + f + JSON.stringify(rows.map((r) => r.url));
      if (rkey !== lastKey) {
        lastKey = rkey;
        cards.clear();
        const list = $("list");
        list.replaceChildren();
        if (!rows.length) list.append(el("div", { className: "empty", textContent: "No matching requests yet. Reload the page and press play, then check back." }));
        else rows.forEach((r) => list.append(requestCard(r)));
      }
      return;
    }
    const shown = items.filter((i) => view === "sub" ? i.type === "subtitle" : i.type === "video");
    const key = view + JSON.stringify(shown.map((i) => i.id));
    if (key !== lastKey) {
      lastKey = key;
      cards.clear();
      const list = $("list");
      list.replaceChildren();
      if (!shown.length) {
        list.append(el("div", { className: "empty", textContent: view === "sub" ? 'No subtitles yet. Play the video / switch the subtitle track so the page loads them, or try "Grab from player".' : "No videos detected yet. Press play on the page, then check back. (Streams played through blob/MSE players can't be seen.)" }));
      } else for (const it of shown) list.append(it.type === "video" ? videoCard(it) : subtitleCard(it));
    }
    if (true) {
      $("tab-video").textContent = `Videos (${items.filter((i) => i.type === "video").length})`;
      $("tab-sub").textContent = `Subtitles (${items.filter((i) => i.type === "subtitle").length})`;
    }
    paintJobs();
  }
  function paintJobs() {
    for (const [id, c] of cards) {
      const j = [...jobs].reverse().find((x) => x.itemId === id);
      if (!j) {
        c.job.hidden = true;
        continue;
      }
      c.job.hidden = false;
      const active = ["queued", "planning", "running", "saving"].includes(j.state);
      const label = { queued: "Queued", planning: "Reading playlist\u2026", saving: "Saving\u2026", canceled: "Canceled" }[j.state];
      const what = { video: "Downloading", aac: "Extracting audio", mp3: "Extracting MP3" }[j.mode] || "Working";
      const text = j.state === "running" ? `${what} ${j.done}/${j.total || "?"}` + (j.total ? ` (${Math.round(100 * j.done / j.total)}%)` : "") : j.state === "done" ? `Saved: ${j.filename || ""}` : j.state === "error" ? `Failed: ${j.msg || "unknown error"}` : label;
      c.job.className = "job " + j.state;
      c.job.replaceChildren(el(
        "div",
        { className: "row" },
        el("span", { className: "name", textContent: text }),
        ...active ? [el("button", { textContent: "Cancel", onclick: () => send({ type: "cancel", jobId: j.id }) })] : []
      ));
      if (j.note) c.job.append(el("div", { className: "meta", textContent: j.note }));
      if (["running", "saving"].includes(j.state) && j.total) c.job.append(el("progress", { max: j.total, value: j.state === "saving" ? j.total : j.done }));
    }
  }
  async function refresh() {
    const r = await send({ type: "list" });
    if (r && !r.error) {
      items = r.items;
      jobs = r.jobs;
    }
    if (view === "req") {
      const q = await send({ type: "requests" });
      if (Array.isArray(q)) reqs = q;
    }
    if (view === "all") {
      const [sc, b] = await Promise.all([send({ type: "scanTabs", windowId, scope: $("scope").value }), send({ type: "batchStatus" })]);
      if (Array.isArray(sc)) scan = sc;
      batch = b && !b.error ? b : null;
    }
    render();
  }
  function setView(v) {
    view = v;
    lastKey = "";
    allKey = "";
    for (const [id, name] of [["tab-video", "video"], ["tab-sub", "sub"], ["tab-all", "all"], ["tab-req", "req"]]) $(id)?.classList.toggle("on", name === v);
    refresh();
  }
  (async () => {
    [{ id: tabId, windowId }] = await chrome.tabs.query({ active: true, currentWindow: true });
    if (false) {
      document.querySelectorAll(".subs-only").forEach((e) => e.remove());
      $("title").textContent = "Video Sniffer";
    }
    const saved = await chrome.storage.local.get({ container: "ts", folder: "Media", fmt: "original", strip: true, saveas: false, sublangs: "", scope: "window", bmode: "video" });
    $("container").value = saved.container;
    $("folder").value = saved.folder;
    const persist = () => chrome.storage.local.set({ container: $("container").value, folder: $("folder").value.trim() || "Media" });
    $("container").onchange = persist;
    $("folder").onchange = persist;
    $("folder").oninput = persist;
    $("scope").value = saved.scope;
    $("bmode").value = saved.bmode;
    $("scope").onchange = () => {
      chrome.storage.local.set({ scope: $("scope").value });
      allKey = "";
      refresh();
    };
    $("bmode").onchange = () => {
      chrome.storage.local.set({ bmode: $("bmode").value });
      allKey = "";
      render();
    };
    $("tab-all").onclick = () => setView("all");
    chrome.storage.onChanged.addListener((ch, area) => {
      if (area !== "local") return;
      if (ch.folder && ch.folder.newValue && document.activeElement !== $("folder")) $("folder").value = ch.folder.newValue;
      if (ch.lastDir || ch.pickedDir || ch.outside || ch.folder) paintLoc();
    });
    paintLoc();
    $("tab-video").onclick = () => setView("video");
    $("tab-req").onclick = () => setView("req");
    $("reqfilter").oninput = () => {
      lastKey = "";
      render();
    };
    $("clear").onclick = async () => {
      await send({ type: "clear" });
      lastKey = "";
      refresh();
    };
    if (true) {
      $("fmt").value = saved.fmt;
      $("strip").checked = saved.strip;
      $("saveas").checked = saved.saveas;
      $("sublangs").value = saved.sublangs;
      $("sublangs").onchange = () => {
        chrome.storage.local.set({ sublangs: $("sublangs").value.trim() });
        lastKey = "";
        render();
      };
      $("fmt").onchange = () => chrome.storage.local.set({ fmt: $("fmt").value });
      $("strip").onchange = () => chrome.storage.local.set({ strip: $("strip").checked });
      $("saveas").onchange = () => chrome.storage.local.set({ saveas: $("saveas").checked });
      $("tab-sub").onclick = () => setView("sub");
      $("grab").onclick = async () => {
        status("Reading player\u2026");
        const r = await send({ type: "grab" });
        status(r?.error || (r.added ? `Found ${r.added} track(s)` : "No in-memory tracks found"), !!r?.error);
        refresh();
      };
      $("allsubs").onclick = async () => {
        status("Downloading all subtitles\u2026");
        const r = await send({ type: "downloadAllSubs", options: options() });
        status(`Saved ${r.done}${r.failed ? `, ${r.failed} failed` : ""}`, !!r.failed);
      };
    }
    await refresh();
    setInterval(refresh, 1e3);
  })();
})();
