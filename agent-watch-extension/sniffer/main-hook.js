(() => {
  // src/main/mp4.js
  var u32 = (b, o) => (b[o] << 24 | b[o + 1] << 16 | b[o + 2] << 8 | b[o + 3]) >>> 0;
  function setTfdt(b, off, ver, v) {
    if (ver === 1) {
      const hi = Math.floor(v / 2 ** 32);
      setU32(b, off, hi);
      setU32(b, off + 4, v - hi * 2 ** 32);
    } else setU32(b, off, v);
  }
  var setU32 = (b, o, v) => {
    b[o] = v >>> 24;
    b[o + 1] = v >>> 16 & 255;
    b[o + 2] = v >>> 8 & 255;
    b[o + 3] = v & 255;
  };
  var typ = (b, o) => String.fromCharCode(b[o], b[o + 1], b[o + 2], b[o + 3]);
  function* boxes(b, start = 0, end = b.length) {
    let o = start;
    while (o + 8 <= end) {
      let size = u32(b, o), hdr = 8;
      const type = typ(b, o + 4);
      if (size === 1) {
        size = u32(b, o + 8) * 2 ** 32 + u32(b, o + 12);
        hdr = 16;
      } else if (size === 0) size = end - o;
      if (size < hdr) return;
      if (o + size > end) size = end - o;
      yield { type, start: o, size, hdr, end: o + size };
      o += size;
    }
  }
  function parseMoof(b, bx) {
    const m = { start: bx.start, end: bx.end, seqOff: -1, trafs: [] };
    for (const c of boxes(b, bx.start + bx.hdr, bx.end)) {
      if (c.type === "mfhd") m.seqOff = c.start + c.hdr + 4;
      else if (c.type === "traf") {
        const t = { trackId: 0, trackIdOff: -1, tfdt: null };
        for (const d of boxes(b, c.start + c.hdr, c.end)) {
          if (d.type === "tfhd") {
            t.trackIdOff = d.start + d.hdr + 4;
            t.trackId = u32(b, t.trackIdOff);
          } else if (d.type === "tfdt") {
            const p = d.start + d.hdr;
            t.tfdtOff = p + 4;
            t.tfdtV = b[p];
            t.tfdt = b[p] === 1 ? u32(b, p + 4) * 2 ** 32 + u32(b, p + 8) : u32(b, p + 4);
          }
        }
        m.trafs.push(t);
      }
    }
    return m;
  }
  function analyze(u8) {
    let hasMoov = false, firstAny = -1, moofStart = -1;
    for (const bx of boxes(u8)) {
      if (bx.type === "moov") hasMoov = true;
      if (firstAny < 0 && (bx.type === "moof" || bx.type === "styp" || bx.type === "sidx" || bx.type === "mdat")) firstAny = bx.start;
      if (moofStart < 0 && bx.type === "moof") moofStart = bx.start;
    }
    const initEnd = firstAny < 0 ? u8.length : firstAny;
    const moofs = [];
    if (moofStart >= 0) {
      for (const bx of boxes(u8, moofStart)) if (bx.type === "moof") moofs.push(parseMoof(u8, bx));
    }
    return { init: hasMoov ? u8.slice(0, initEnd) : null, mediaStart: moofStart, moofs, hasMedia: moofs.length > 0 };
  }
  function initInfo(b) {
    const info = { tracks: [], ftyp: null, moov: null, mvhd: null, trex: [] };
    for (const bx of boxes(b)) {
      if (bx.type === "ftyp") info.ftyp = bx;
      else if (bx.type === "moov") {
        info.moov = bx;
        for (const c of boxes(b, bx.start + bx.hdr, bx.end)) {
          if (c.type === "mvhd") info.mvhd = c;
          else if (c.type === "mvex") {
            for (const t of boxes(b, c.start + c.hdr, c.end)) {
              if (t.type === "trex") info.trex.push({ ...t, id: u32(b, t.start + t.hdr + 4) });
            }
          } else if (c.type === "trak") {
            const tr = { box: c, id: 0, idOff: -1, timescale: 1, handler: "" };
            for (const d of boxes(b, c.start + c.hdr, c.end)) {
              if (d.type === "tkhd") {
                const p = d.start + d.hdr;
                tr.idOff = p + 4 + (b[p] === 1 ? 16 : 8);
                tr.id = u32(b, tr.idOff);
              } else if (d.type === "mdia") {
                for (const m of boxes(b, d.start + d.hdr, d.end)) {
                  if (m.type === "mdhd") {
                    const p = m.start + m.hdr;
                    tr.timescale = u32(b, p + 4 + (b[p] === 1 ? 16 : 8)) || 1;
                  } else if (m.type === "hdlr") tr.handler = typ(b, m.start + m.hdr + 8);
                }
              }
            }
            info.tracks.push(tr);
          }
        }
      }
    }
    return info;
  }
  var box = (type, parts) => {
    const total = parts.reduce((n, p) => n + p.length, 0);
    const out = new Uint8Array(8 + total);
    setU32(out, 0, out.length);
    for (let i = 0; i < 4; i++) out[4 + i] = type.charCodeAt(i);
    let o = 8;
    for (const p of parts) {
      out.set(p, o);
      o += p.length;
    }
    return out;
  };
  var concat = (parts) => {
    const out = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
    let o = 0;
    for (const p of parts) {
      out.set(p, o);
      o += p.length;
    }
    return out;
  };
  function mergeInits(vInit, aInit) {
    const vi = initInfo(vInit), ai = initInfo(aInit);
    const vt = vi.tracks.find((t) => t.handler === "vide") || vi.tracks[0];
    const at = ai.tracks.find((t) => t.handler === "soun") || ai.tracks[0];
    if (!vt || !at || !vi.mvhd) throw new Error("can't merge: a track is missing");
    const aNewId = at.id === vt.id ? Math.max(vt.id, at.id) + 1 : at.id;
    const trakV = vInit.slice(vt.box.start, vt.box.end);
    const trakA = aInit.slice(at.box.start, at.box.end);
    setU32(trakA, at.idOff - at.box.start, aNewId);
    const mvhd = vInit.slice(vi.mvhd.start, vi.mvhd.end);
    setU32(mvhd, vi.mvhd.hdr + (mvhd[vi.mvhd.hdr] === 1 ? 108 : 96), Math.max(vt.id, aNewId) + 1);
    const trexOf = (info, b, id, newId) => {
      const t = info.trex.find((x) => x.id === id);
      const out = t ? b.slice(t.start, t.end) : (() => {
        const d = new Uint8Array(24);
        setU32(d, 4, id);
        setU32(d, 8, 1);
        return box("trex", [d]);
      })();
      setU32(out, 12, newId);
      return out;
    };
    const mvex = box("mvex", [trexOf(vi, vInit, vt.id, vt.id), trexOf(ai, aInit, at.id, aNewId)]);
    const moov = box("moov", [mvhd, trakV, trakA, mvex]);
    const ascii = (t) => Uint8Array.from(t, (c) => c.charCodeAt(0));
    const ftyp = vi.ftyp ? vInit.slice(vi.ftyp.start, vi.ftyp.end) : box("ftyp", [ascii("isom"), new Uint8Array(4), ascii("isomiso6mp41")]);
    return { init: concat([ftyp, moov]), vId: vt.id, aId: at.id, aNewId, vScale: vt.timescale, aScale: at.timescale };
  }

  // src/main/recorder.js
  var same = (a, b) => a.length === b.length && a.every((v, i) => v === b[i]);
  var shift = (m, d) => ({
    ...m,
    start: m.start + d,
    end: m.end + d,
    seqOff: m.seqOff + d,
    trafs: m.trafs.map((t) => ({ ...t, trackIdOff: t.trackIdOff + d, tfdtOff: t.tfdtOff + d }))
  });
  var MAX_BYTES = 3 * 2 ** 30;
  var TrackRec = class {
    constructor(id, mime) {
      this.id = id;
      this.mime = mime || "";
      this.container = /webm|matroska/i.test(this.mime) ? "webm" : /mp4|iso|m4[av]/i.test(this.mime) ? "mp4" : "unknown";
      this.inits = [];
      this.frags = [];
      this.parts = [];
      this.bytes = 0;
      this.count = 0;
      this.pos = 0;
      this.capped = false;
    }
    append(u8) {
      if (this.capped) return;
      if (this.bytes + u8.length > MAX_BYTES) {
        this.capped = true;
        return;
      }
      this.count++;
      this.bytes += u8.length;
      if (this.container === "unknown") this.container = u8[0] === 26 && u8[1] === 69 ? "webm" : "mp4";
      if (this.container === "webm") {
        this.parts.push(new Blob([u8]));
        return;
      }
      const a = analyze(u8);
      if (a.init) {
        const last = this.inits.at(-1);
        if (!last || !same(last.bytes, a.init)) this.inits.push({ bytes: a.init, info: initInfo(a.init) });
      }
      if (a.hasMedia) {
        const media = a.mediaStart > 0 ? u8.subarray(a.mediaStart) : u8;
        const frag = {
          blob: new Blob([media]),
          size: media.length,
          seq: this.count,
          initIdx: this.inits.length - 1,
          moofs: a.moofs.map((m) => shift(m, -Math.max(a.mediaStart, 0)))
        };
        this.frags.push(frag);
        const info = this.inits.at(-1)?.info;
        for (const t of frag.moofs.flatMap((m) => m.trafs)) {
          const scale = info?.tracks.find((x) => x.id === t.trackId)?.timescale || 1;
          if (t.tfdt != null) this.pos = Math.max(this.pos, t.tfdt / scale);
        }
      }
    }
    get kind() {
      const hs = new Set(this.inits[0]?.info.tracks.map((t) => t.handler));
      if (hs.size) return hs.has("vide") && hs.has("soun") ? "av" : hs.has("vide") ? "video" : hs.has("soun") ? "audio" : "other";
      const v = /avc|hvc|hev|vp0?[89]|av01|dvh/i.test(this.mime), au = /mp4a|opus|vorbis|ac-3|ec-3|flac/i.test(this.mime);
      return v && au ? "av" : v ? "video" : au ? "audio" : "unknown";
    }
    // Chosen init + de-duplicated, time-sorted fragments.
    prepare() {
      if (!this.inits.length) throw new Error("the init segment was missed (reload the page so recording starts before the player does)");
      const bytesBy = /* @__PURE__ */ new Map();
      for (const f of this.frags) bytesBy.set(f.initIdx, (bytesBy.get(f.initIdx) || 0) + f.size);
      const idx = [...bytesBy.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? 0;
      const init = this.inits[Math.max(idx, 0)];
      const scale = (id) => init.info.tracks.find((t) => t.id === id)?.timescale || 1;
      const seen = /* @__PURE__ */ new Set(), out = [];
      for (const f of this.frags) {
        if (f.initIdx !== idx) continue;
        const t = f.moofs[0]?.trafs[0];
        const key = t && t.tfdt != null ? `${t.trackId}:${t.tfdt}` : null;
        if (key && seen.has(key)) continue;
        if (key) seen.add(key);
        out.push({ ...f, time: t && t.tfdt != null ? t.tfdt / scale(t.trackId) : 0 });
      }
      out.sort((a, b) => a.time - b.time || a.seq - b.seq);
      return { init, frags: out, otherInits: this.inits.length - 1 };
    }
  };
  function ext(track) {
    if (track.container === "webm") return track.kind === "audio" ? "weba" : "webm";
    return track.kind === "audio" ? "m4a" : "mp4";
  }
  function buildSingle(track) {
    if (track.container === "webm") return new Blob(track.parts, { type: "video/webm" });
    const p = track.prepare();
    return new Blob([p.init.bytes, ...p.frags.map((f) => f.blob)], { type: track.kind === "audio" ? "audio/mp4" : "video/mp4" });
  }
  async function buildMerged(video, audio) {
    const pv = video.prepare(), pa = audio.prepare();
    const m = mergeInits(pv.init.bytes, pa.init.bytes);
    const items = [...pv.frags.map((f) => ({ f, a: false })), ...pa.frags.map((f) => ({ f, a: true }))].sort((x, y) => x.f.time - y.f.time || (x.a ? 1 : 0) - (y.a ? 1 : 0));
    const parts = [m.init];
    let seq = 0;
    const start = Math.min(pv.frags[0]?.time ?? 0, pa.frags[0]?.time ?? 0);
    const scaleOf = (p) => (id) => p.init.info.tracks.find((t) => t.id === id)?.timescale || 1;
    const vScale = scaleOf(pv), aScale = scaleOf(pa);
    for (const { f, a } of items) {
      const end = Math.max(...f.moofs.map((x) => x.end));
      const head = new Uint8Array(await f.blob.slice(0, end).arrayBuffer());
      for (const mf of f.moofs) {
        setU32(head, mf.seqOff, ++seq);
        for (const t of mf.trafs) {
          if (start > 0.01 && t.tfdt != null) setTfdt(head, t.tfdtOff, t.tfdtV, Math.max(0, t.tfdt - Math.round(start * (a ? aScale : vScale)(t.trackId))));
          if (a && m.aNewId !== m.aId) setU32(head, t.trackIdOff, m.aNewId);
        }
      }
      parts.push(head, f.blob.slice(end));
    }
    return new Blob(parts, { type: "video/mp4" });
  }

  // src/main/hook.js
  (() => {
    const CH = "__mediasniffer__";
    if (window[CH]) return;
    try {
      Object.defineProperty(window, CH, { value: 1 });
    } catch {
      window[CH] = 1;
    }
    const send = (o) => {
      try {
        window.postMessage({ [CH]: 1, ...o }, "*");
      } catch {
      }
    };
    const createUrl = URL.createObjectURL.bind(URL);
    const sources = /* @__PURE__ */ new Map();
    const msIds = /* @__PURE__ */ new WeakMap();
    const sbMap = /* @__PURE__ */ new WeakMap();
    let nextMs = 1, nextSb = 1;
    const timers = /* @__PURE__ */ new Map();
    function notify(msId, now = false) {
      if (timers.has(msId) && !now) return;
      const fire = () => {
        timers.delete(msId);
        const src = sources.get(msId);
        if (!src) return;
        let duration = 0;
        try {
          duration = Number.isFinite(src.ms.duration) ? src.ms.duration : 0;
        } catch {
        }
        send({ type: "update", msId, duration, tracks: src.tracks.map((t) => ({
          id: t.id,
          mime: t.mime,
          kind: t.kind,
          container: t.container,
          bytes: t.bytes,
          chunks: t.count,
          inits: t.inits.length,
          pos: Math.round(t.pos),
          capped: t.capped
        })) });
      };
      if (now) fire();
      else timers.set(msId, setTimeout(fire, 700));
    }
    function hookProto(Proto, SBProto) {
      if (!Proto?.addSourceBuffer || !SBProto?.appendBuffer || Proto.addSourceBuffer.__ms) return;
      const origAdd = Proto.addSourceBuffer, origAppend = SBProto.appendBuffer;
      Proto.addSourceBuffer = function(mime) {
        const sb = origAdd.apply(this, arguments);
        try {
          let id = msIds.get(this);
          if (!id) {
            id = nextMs++;
            msIds.set(this, id);
            sources.set(id, { ms: this, tracks: [] });
          }
          const track = new TrackRec(nextSb++, String(mime || ""));
          sources.get(id).tracks.push(track);
          sbMap.set(sb, { id, track });
        } catch {
        }
        return sb;
      };
      SBProto.appendBuffer = function(data) {
        try {
          const rec = sbMap.get(this);
          if (rec && data) {
            const u8 = ArrayBuffer.isView(data) ? new Uint8Array(data.buffer, data.byteOffset, data.byteLength) : new Uint8Array(data);
            if (u8.length) {
              rec.track.append(u8);
              notify(rec.id);
            }
          }
        } catch {
        }
        return origAppend.apply(this, arguments);
      };
      Proto.addSourceBuffer.__ms = true;
    }
    hookProto(window.MediaSource?.prototype, window.SourceBuffer?.prototype);
    hookProto(window.ManagedMediaSource?.prototype, window.ManagedSourceBuffer?.prototype || window.SourceBuffer?.prototype);
    const blobUrl = (blob) => {
      const u = createUrl(blob);
      setTimeout(() => URL.revokeObjectURL(u), 30 * 60 * 1e3);
      return u;
    };
    const biggest = (list) => list.slice().sort((a, b) => b.bytes - a.bytes)[0];
    async function doExport(msId, mode) {
      const src = sources.get(msId);
      if (!src) throw new Error("Recording not found (was the page reloaded?)");
      const tracks = src.tracks.filter((t2) => t2.bytes > 0);
      const by = (k) => tracks.filter((t2) => t2.kind === k);
      const av = by("av"), vid = by("video"), aud = by("audio");
      const one = (t2, label) => {
        const b = buildSingle(t2);
        return { url: blobUrl(b), size: b.size, ext: ext(t2), label };
      };
      if (mode === "audio") {
        const a = biggest(aud);
        if (!a) throw new Error("No separate audio track was recorded (the audio is muxed with the video)");
        return { files: [one(a, "audio")], note: "" };
      }
      if (av.length) return { files: [one(biggest(av), "video")], note: "" };
      if (vid.length && aud.length) {
        const v = biggest(vid), a = biggest(aud);
        if (v.container === "mp4" && a.container === "mp4") {
          try {
            const b = await buildMerged(v, a);
            return { files: [{ url: blobUrl(b), size: b.size, ext: "mp4", label: "video" }], note: "video and audio were merged" };
          } catch (e) {
            return { files: [one(v, "video"), one(a, "audio")], note: `couldn't merge (${e.message}); saved video and audio separately` };
          }
        }
        return { files: [one(v, "video"), one(a, "audio")], note: "video and audio are separate tracks (WebM can't be merged here)" };
      }
      const t = biggest(vid.length ? vid : tracks);
      if (!t) throw new Error("Nothing recorded yet. Play the video first");
      return { files: [one(t, "video")], note: vid.length ? "no audio track was recorded" : "" };
    }
    window.addEventListener("message", async (e) => {
      const d = e.data;
      if (e.source !== window || !d || d[CH] !== 1 || !d.cmd) return;
      if (d.cmd === "resync") for (const id of sources.keys()) notify(id, true);
      else if (d.cmd === "revoke") {
        try {
          URL.revokeObjectURL(d.url);
        } catch {
        }
      } else if (d.cmd === "export") {
        try {
          send({ type: "exported", reqId: d.reqId, ok: true, ...await doExport(d.msId, d.mode) });
        } catch (err) {
          send({ type: "exported", reqId: d.reqId, ok: false, error: err?.message || String(err) });
        }
      }
    });
  })();
})();
