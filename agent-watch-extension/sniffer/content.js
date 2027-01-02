(() => {
  // src/content.js
  (() => {
    const CH = "__mediasniffer__";
    const reported = /* @__PURE__ */ new Set();
    const MAX = 15e5;
    const safeSend = (m) => {
      try {
        return chrome.runtime.sendMessage(m).catch(() => {
        });
      } catch {
      }
    };
    const exports = /* @__PURE__ */ new Map();
    window.addEventListener("message", (e) => {
      const d = e.data;
      if (e.source !== window || !d || d[CH] !== 1 || !d.type) return;
      if (d.type === "update") safeSend({ type: "rec-update", msId: d.msId, duration: d.duration, tracks: d.tracks });
      else if (d.type === "exported") {
        const r = exports.get(d.reqId);
        if (r) {
          exports.delete(d.reqId);
          r(d.ok ? { files: d.files, note: d.note } : { error: d.error });
        }
      }
    });
    window.postMessage({ [CH]: 1, cmd: "resync" }, "*");
    async function report(t) {
      if (!/^(subtitles|captions)?$/i.test(t.kind || "")) return;
      const src = t.src;
      if (!src || reported.has(src)) return;
      reported.add(src);
      const info = { type: "track", label: t.label || "", lang: t.srclang || "" };
      try {
        if (/^https?:/i.test(src)) safeSend({ ...info, url: src });
        else if (/^(blob|data):/i.test(src)) {
          const text = await (await fetch(src)).text();
          if (text && text.length < MAX) safeSend({ ...info, text });
        }
      } catch {
      }
    }
    let timer = 0;
    const scan = () => {
      clearTimeout(timer);
      timer = setTimeout(() => document.querySelectorAll("track").forEach(report), 300);
    };
    if (true) {
      scan();
      new MutationObserver(scan).observe(document.documentElement || document, { childList: true, subtree: true, attributes: true, attributeFilter: ["src"] });
    }
    const ts = (s) => {
      const ms = Math.round(s * 1e3), p = (n, w = 2) => String(n).padStart(w, "0");
      return `${p(Math.floor(ms / 36e5))}:${p(Math.floor(ms / 6e4) % 60)}:${p(Math.floor(ms / 1e3) % 60)}.${p(ms % 1e3, 3)}`;
    };
    async function grab() {
      const tracks = [];
      for (const v of document.querySelectorAll("video")) {
        for (const t of v.textTracks) {
          if (!/^(subtitles|captions)$/.test(t.kind)) continue;
          const wasDisabled = t.mode === "disabled";
          if (wasDisabled) t.mode = "hidden";
          tracks.push({ t, wasDisabled });
        }
      }
      if (tracks.some(({ t }) => !t.cues || !t.cues.length)) await new Promise((r) => setTimeout(r, 1200));
      const out = [];
      for (const { t, wasDisabled } of tracks) {
        const cues = [...t.cues || []].filter((c) => typeof c.text === "string");
        if (cues.length) out.push({
          label: t.label,
          lang: t.language,
          text: "WEBVTT\n\n" + cues.map((c) => `${ts(c.startTime)} --> ${ts(c.endTime)}
${c.text}
`).join("\n")
        });
        if (wasDisabled) t.mode = "disabled";
      }
      return out;
    }
    function episodeHint() {
      const sel = [
        ".active[data-num]",
        ".active[data-number]",
        ".active[data-episode]",
        ".active[data-ep]",
        '[class*="episode" i] .active',
        '[class^="ep" i] .active',
        '[class*=" ep" i] .active',
        '[class*="episode" i].active',
        '[class^="ep" i].active',
        '[class*=" ep" i].active'
      ].join(",");
      for (const el of document.querySelectorAll(sel)) {
        for (const a of ["data-num", "data-number", "data-episode", "data-ep"]) {
          const v = el.getAttribute(a);
          if (v && /^\d{1,4}$/.test(v.trim())) return v.trim();
        }
        const m = (el.textContent || "").trim().match(/^(?:ep(?:isode)?\.?\s*)?0*(\d{1,4})\b/i);
        if (m) return m[1];
      }
      return null;
    }
    chrome.runtime.onMessage.addListener((msg, _sender, respond) => {
      switch (msg?.type) {
        case "grab-texttracks":
          if (false) return;
          grab().then(respond).catch(() => respond([]));
          return true;
        case "page-info":
          respond({ h1: (document.querySelector("h1")?.textContent || "").trim().slice(0, 200), episode: episodeHint() });
          return;
        case "rec-export": {
          const reqId = Math.random().toString(36).slice(2);
          exports.set(reqId, respond);
          window.postMessage({ [CH]: 1, cmd: "export", reqId, msId: msg.msId, mode: msg.mode }, "*");
          setTimeout(() => {
            if (exports.delete(reqId)) respond({ error: "Timed out assembling the recording" });
          }, 10 * 60 * 1e3);
          return true;
        }
        case "rec-rate":
          for (const v of document.querySelectorAll("video, audio")) {
            try {
              if (msg.rate > 1) {
                if (v.dataset.msWasMuted == null) v.dataset.msWasMuted = v.muted ? "1" : "0";
                v.muted = true;
                v.playbackRate = msg.rate;
                if (v.paused) v.play().catch(() => {
                });
              } else {
                v.playbackRate = 1;
                if (v.dataset.msWasMuted === "0") v.muted = false;
                delete v.dataset.msWasMuted;
              }
            } catch {
            }
          }
          respond({ ok: true });
          return;
        case "rec-anchor": {
          const a = document.createElement("a");
          a.href = msg.url;
          a.download = msg.filename;
          a.style.display = "none";
          document.documentElement.append(a);
          a.click();
          a.remove();
          respond({ ok: true });
          return;
        }
      }
    });
  })();
})();
