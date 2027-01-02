// The Media Sniffer's own worker, wrapped so its names don't collide with Automizer's.
(() => {
// src/background/formats.js
var FORMATS = {
  vtt: { ext: "vtt", mime: "text/vtt" },
  srt: { ext: "srt", mime: "application/x-subrip" },
  ass: { ext: "ass", mime: "text/x-ssa" },
  ttml: { ext: "ttml", mime: "application/ttml+xml" },
  sbv: { ext: "sbv", mime: "text/plain" },
  smi: { ext: "smi", mime: "text/plain" },
  sub: { ext: "sub", mime: "text/plain" },
  lrc: { ext: "lrc", mime: "text/plain" },
  scc: { ext: "scc", mime: "text/plain" }
};
var EXT_TO_FORMAT = {
  vtt: "vtt",
  webvtt: "vtt",
  srt: "srt",
  ass: "ass",
  ssa: "ass",
  ttml: "ttml",
  dfxp: "ttml",
  sbv: "sbv",
  smi: "smi",
  sami: "smi",
  sub: "sub",
  lrc: "lrc",
  scc: "scc"
};
var CT_TO_FORMAT = [
  [/text\/vtt|webvtt/i, "vtt"],
  [/subrip|\/srt|-srt/i, "srt"],
  [/x-ssa|x-ass|\/ass/i, "ass"],
  [/ttml|dfxp|ttaf/i, "ttml"]
];
function formatFromUrl(url) {
  try {
    const m = new URL(url).pathname.match(/\.([a-z0-9]+)$/i);
    return m ? EXT_TO_FORMAT[m[1].toLowerCase()] || null : null;
  } catch {
    return null;
  }
}
function formatFromContentType(ct = "") {
  for (const [re, f] of CT_TO_FORMAT) if (re.test(ct)) return f;
  return null;
}
function sniffFormat(text) {
  const t = text.replace(/^\uFEFF/, "").trimStart();
  const head = t.slice(0, 3e3);
  if (/^WEBVTT/.test(t)) return "vtt";
  if (/^\[Script Info\]/i.test(t) || /^\[V4\+? Styles\]/i.test(t)) return "ass";
  if (/<tt[\s>]/.test(head) && /<p[\s>]/.test(t)) return "ttml";
  if (/<sami[\s>]/i.test(head)) return "smi";
  if (/^\d+:\d{2}:\d{2}\.\d{3},\d+:\d{2}:\d{2}\.\d{3}/.test(t)) return "sbv";
  if (/\d{1,2}:\d{2}:\d{2},\d{1,3}\s*-->\s*\d{1,2}:\d{2}:\d{2},\d{1,3}/.test(head)) return "srt";
  if (/^\[\d{2}:\d{2}[.:]\d{2,3}\]/.test(t)) return "lrc";
  if (/^Scenarist_SCC/i.test(t)) return "scc";
  return null;
}
function decodeBuffer(buf) {
  const b = new Uint8Array(buf);
  if (b[0] === 255 && b[1] === 254) return new TextDecoder("utf-16le").decode(b);
  if (b[0] === 254 && b[1] === 255) return new TextDecoder("utf-16be").decode(b);
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(b);
  } catch {
    return new TextDecoder("windows-1252").decode(b);
  }
}
function fracToMs(frac) {
  return frac ? Number((frac + "00").slice(0, 3)) : 0;
}
function parseClock(s) {
  const m = String(s).trim().match(/^(?:(\d+):)?(\d{1,2}):(\d{1,2})(?:[.,](\d+))?$/);
  if (!m) return null;
  return (+(m[1] || 0) * 3600 + +m[2] * 60 + +m[3]) * 1e3 + fracToMs(m[4]);
}
function fmtTime(ms, sep) {
  ms = Math.max(0, Math.round(ms));
  const h = Math.floor(ms / 36e5), m = Math.floor(ms / 6e4) % 60, s = Math.floor(ms / 1e3) % 60, r = ms % 1e3;
  const p = (n, w = 2) => String(n).padStart(w, "0");
  return `${p(h)}:${p(m)}:${p(s)}${sep}${p(r, 3)}`;
}
var decodeEntities = (t) => t.replace(/&lt;/g, "<").replace(/&gt;/g, ">").replace(/&nbsp;/g, " ").replace(/&lrm;|&rlm;/g, "").replace(/&quot;/g, '"').replace(/&apos;|&#39;/g, "'").replace(/&#(\d+);/g, (_, n) => String.fromCodePoint(+n)).replace(/&amp;/g, "&");
function parseSrtLike(text, isVtt) {
  const blocks = text.replace(/^\uFEFF/, "").replace(/\r\n?/g, "\n").split(/\n{2,}/);
  const cues = [];
  for (const block of blocks) {
    const lines = block.split("\n");
    const i = lines.findIndex((l) => l.includes("-->"));
    if (i < 0) continue;
    const m = lines[i].match(/^\s*(\S+)\s*-->\s*(\S+)/);
    if (!m) continue;
    const start = parseClock(m[1]), end = parseClock(m[2]);
    if (start == null || end == null) continue;
    let body = lines.slice(i + 1).join("\n").trim();
    if (isVtt) {
      body = body.replace(/<\/?(?:c|v|lang|ruby|rt)(?:[.\s][^>]*)?>/g, "").replace(/<\d{1,2}:\d{2}(?::\d{2})?[.,]\d{3}>/g, "");
      body = decodeEntities(body);
    }
    if (body) cues.push({ start, end, text: body });
  }
  return cues;
}
function parseAss(text) {
  const cues = [];
  let inEvents = false, cols = null;
  for (const raw of text.replace(/^\uFEFF/, "").split(/\r?\n/)) {
    const line = raw.trim();
    if (/^\[.*\]$/.test(line)) {
      inEvents = /^\[events\]$/i.test(line);
      continue;
    }
    if (!inEvents) continue;
    if (/^format:/i.test(line)) {
      cols = line.slice(7).split(",").map((c) => c.trim().toLowerCase());
      continue;
    }
    if (!/^dialogue:/i.test(line) || !cols) continue;
    const parts = line.slice(9).trim().split(",");
    const textIdx = cols.indexOf("text");
    const start = parseClock(parts[cols.indexOf("start")]);
    const end = parseClock(parts[cols.indexOf("end")]);
    if (start == null || end == null) continue;
    const body = parts.slice(textIdx).join(",").replace(/\{[^}]*\}/g, "").replace(/\\N/gi, "\n").replace(/\\h/g, " ").trim();
    if (body) cues.push({ start, end, text: body });
  }
  return cues.sort((a, b) => a.start - b.start);
}
function parseTtml(text) {
  const tick = +(text.match(/ttp:tickRate="(\d+)"/)?.[1] || 1e7);
  const fps = +(text.match(/ttp:frameRate="(\d+)"/)?.[1] || 30);
  const time = (s) => {
    if (s == null) return null;
    s = s.trim();
    let m = s.match(/^(\d+):(\d{2}):(\d{2})(?:([.:])(\d+))?$/);
    if (m) {
      const base = (+m[1] * 3600 + +m[2] * 60 + +m[3]) * 1e3;
      if (!m[5]) return base;
      return base + (m[4] === ":" ? +m[5] / fps * 1e3 : fracToMs(m[5]));
    }
    m = s.match(/^(\d+(?:\.\d+)?)(h|ms|m|s|t|f)$/);
    if (!m) return null;
    const v = +m[1];
    return { h: v * 36e5, m: v * 6e4, s: v * 1e3, ms: v, t: v / tick * 1e3, f: v / fps * 1e3 }[m[2]];
  };
  const cues = [];
  for (const m of text.matchAll(/<p\b([^>]*)>([\s\S]*?)<\/p>/g)) {
    const attr = (n) => m[1].match(new RegExp(`\\b${n}="([^"]*)"`))?.[1];
    const start = time(attr("begin"));
    let end = time(attr("end"));
    if (end == null && start != null && attr("dur")) end = start + time(attr("dur"));
    if (start == null || end == null) continue;
    const body = decodeEntities(
      m[2].replace(/<br\s*\/?>/gi, "\n").replace(/<[^>]+>/g, "")
    ).split("\n").map((l) => l.trim()).join("\n").trim();
    if (body) cues.push({ start, end, text: body });
  }
  return cues.sort((a, b) => a.start - b.start);
}
var PARSERS = {
  srt: (t) => parseSrtLike(t, false),
  vtt: (t) => parseSrtLike(t, true),
  ass: parseAss,
  ttml: parseTtml
};
var srtText = (t) => t.replace(/<(?!\/?[ibu]>)[^>]+>/g, "");
var SERIALIZERS = {
  srt: (cues) => cues.map((c, i) => `${i + 1}
${fmtTime(c.start, ",")} --> ${fmtTime(c.end, ",")}
${srtText(c.text)}
`).join("\n"),
  vtt: (cues) => "WEBVTT\n\n" + cues.map((c) => `${fmtTime(c.start, ".")} --> ${fmtTime(c.end, ".")}
${c.text}
`).join("\n")
};
var CONVERTIBLE_FROM = Object.keys(PARSERS);
var CONVERTIBLE_TO = Object.keys(SERIALIZERS);
function convert(text, from, to) {
  if (from === to) return text;
  if (!PARSERS[from]) throw new Error(`Can't convert from ${from} (download as Original instead)`);
  if (!SERIALIZERS[to]) throw new Error(`Can't convert to ${to}`);
  const cues = PARSERS[from](text);
  if (!cues.length) throw new Error("No cues found while converting");
  return SERIALIZERS[to](cues);
}
function stripFormatting(text, fmt) {
  if (fmt === "vtt" || fmt === "srt") {
    return text.replace(/<\/?(?:b|i|u|s|em|strong|font|c|v|lang|ruby|rt)(?:[.\s][^>]*)?>/gi, "");
  }
  if (fmt === "ass") return text.replace(/\{\\[^}]*\}/g, "");
  return text;
}

// src/background/detectors.js
var NOT_SUBTITLE_NAME = /(thumb|sprite|storyboard|seek|preview|poster)/i;
var fileName = (url) => {
  try {
    return new URL(url).pathname.split("/").pop();
  } catch {
    return "";
  }
};
var byExtension = ({ url }) => {
  const format = formatFromUrl(url);
  if (!format) return null;
  return { format, verified: format !== "sub", source: "extension" };
};
var byContentType = ({ contentType }) => {
  const format = formatFromContentType(contentType);
  return format ? { format, verified: true, source: "content-type" } : null;
};
var HINT = /(subtitle|subtitles|caption|captions|subs|\/cc\/|[?&](?:lang|language|subtitle|caption)=)/i;
var AMBIGUOUS_CT = /text\/plain|octet-stream|\/xml|text\/xml|^$/i;
var byHint = ({ url, contentType }) => HINT.test(url) && AMBIGUOUS_CT.test(contentType || "") ? { format: null, verified: false, source: "heuristic" } : null;
var DETECTORS = [byExtension, byContentType, byHint].map(
  (detect) => (info) => NOT_SUBTITLE_NAME.test(fileName(info.url)) ? null : detect(info)
);
var LANGS = new Set("en eng english es spa spanish fr fre fra french de ger deu german pt por portuguese ru rus russian ja jpn japanese ko kor korean zh chi zho chinese ar ara arabic hi hin hindi tr tur turkish vi vie vietnamese th tha thai ita italian dut nld dutch pol polish swe swedish ind indonesian".split(" "));
function guessLang(url) {
  try {
    const tokens = new URL(url).pathname.toLowerCase().split(/[^a-z]+/).filter(Boolean);
    for (let i = tokens.length - 1; i >= 0; i--) if (LANGS.has(tokens[i])) return tokens[i];
  } catch {
  }
  return "";
}

// src/background/util.js
var hash = (s) => {
  let h = 5381;
  for (let i = 0; i < s.length; i++) h = (h << 5) + h + s.charCodeAt(i) | 0;
  return (h >>> 0).toString(36);
};
var header = (headers, name) => headers?.find((h) => h.name.toLowerCase() === name)?.value || "";
var hostOf = (u) => {
  try {
    return new URL(u).hostname;
  } catch {
    return "";
  }
};
var sanitize = (s) => String(s).replace(/[\\/:*?"<>|\u0000-\u001f]+/g, " ").replace(/\s+/g, " ").trim();
var safeFolder = (s) => {
  const parts = String(s || "").split(/[\\/]+/).map(sanitize).filter((p) => p && p !== "." && p !== "..");
  return parts.join("/") || "Media";
};
var SKIP_REQ_HEADERS = /^(host|connection|content-length|content-type|cookie|accept-encoding|user-agent|upgrade-insecure-requests|range|if-.*|priority|te|transfer-encoding|sec-.*|dnt|pragma|cache-control)$/i;
function pickHeaders(list3) {
  const out = {};
  let n = 0;
  for (const h of list3 || []) {
    const name = String(h.name || "").toLowerCase();
    if (!name || SKIP_REQ_HEADERS.test(name) || h.value == null) continue;
    out[name] = h.value;
    if (++n >= 20) break;
  }
  return n ? out : null;
}
function ruleHeaders({ referer, origin, headers } = {}) {
  const h = { ...referer ? { referer } : {}, ...origin ? { origin } : {}, ...headers || {} };
  return Object.entries(h).map(([header2, value]) => ({ header: header2, operation: "set", value: String(value) }));
}

// src/background/fetcher.js
var seq = 0;
var RULE_BASE = 9e5;
async function fetchBuffer(url, { referer, origin, headers, maxBytes = 8e6 } = {}) {
  const id = RULE_BASE + (seq = (seq + 1) % 5e4);
  const dnr = globalThis.chrome?.declarativeNetRequest;
  const rh = ruleHeaders({ referer, origin, headers });
  const useRule = dnr && rh.length && !/[*^|]/.test(url);
  if (useRule) {
    await dnr.updateSessionRules({
      removeRuleIds: [id],
      addRules: [{
        id,
        priority: 1,
        action: { type: "modifyHeaders", requestHeaders: rh },
        condition: { urlFilter: "|" + url.split("#")[0], tabIds: [-1] }
      }]
    });
  }
  try {
    const res = await fetch(url, { credentials: "include" });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const len = Number(res.headers.get("content-length") || 0);
    if (len > maxBytes) throw new Error("File too large");
    const buf = await res.arrayBuffer();
    if (buf.byteLength > maxBytes) throw new Error("File too large");
    return { buf, contentType: res.headers.get("content-type") || "" };
  } finally {
    if (useRule) dnr.updateSessionRules({ removeRuleIds: [id] }).catch(() => {
    });
  }
}
async function fetchText(url, opts) {
  const { buf } = await fetchBuffer(url, opts);
  return decodeBuffer(buf);
}

// src/background/hls.js
function isPlaylist(url, contentType = "") {
  if (/mpegurl/i.test(contentType)) return true;
  try {
    return /\.m3u8?$/i.test(new URL(url).pathname);
  } catch {
    return false;
  }
}
var attrs = (s) => {
  const out = {};
  for (const m of s.matchAll(/([A-Z0-9-]+)=("[^"]*"|[^,]*)/g)) out[m[1]] = m[2].replace(/^"|"$/g, "");
  return out;
};
var resolve = (u, base) => {
  try {
    return new URL(u, base).href;
  } catch {
    return null;
  }
};
var extOf = (u) => {
  try {
    return new URL(u).pathname.split(".").pop().toLowerCase();
  } catch {
    return "";
  }
};
var SUB_EXT = /^(vtt|webvtt|srt|ttml|dfxp)$/;
var parseRange = (s) => {
  const m = String(s || "").match(/^(\d+)(?:@(\d+))?$/);
  return m ? { start: m[2] != null ? +m[2] : 0, len: +m[1] } : null;
};
function parseM3u8(text, baseUrl) {
  const out = {
    isMaster: false,
    variants: [],
    audio: [],
    subtitles: [],
    segments: [],
    keys: [],
    map: null,
    endList: false,
    vod: false,
    duration: 0,
    mediaSequence: 0
  };
  let inf = null, range = null, stream = null, keyIdx = -1;
  const lastEnd = {};
  for (const raw of text.split(/\r?\n/)) {
    const line = raw.trim();
    if (!line) continue;
    if (line.startsWith("#")) {
      if (line.startsWith("#EXT-X-STREAM-INF:")) {
        stream = attrs(line.slice(18));
        out.isMaster = true;
      } else if (line.startsWith("#EXT-X-MEDIA:")) {
        const a = attrs(line.slice(13));
        const item = {
          url: a.URI ? resolve(a.URI, baseUrl) : null,
          name: a.NAME || "",
          lang: a.LANGUAGE || "",
          groupId: a["GROUP-ID"] || "",
          default: a.DEFAULT === "YES"
        };
        if (a.TYPE === "AUDIO") out.audio.push(item);
        else if (a.TYPE === "SUBTITLES" && item.url) out.subtitles.push(item);
      } else if (line.startsWith("#EXT-X-KEY:")) {
        const a = attrs(line.slice(11));
        if (!a.METHOD || a.METHOD === "NONE") keyIdx = -1;
        else {
          out.keys.push({
            method: a.METHOD,
            url: a.URI ? resolve(a.URI, baseUrl) : null,
            iv: a.IV || null,
            format: a.KEYFORMAT || "identity"
          });
          keyIdx = out.keys.length - 1;
        }
      } else if (line.startsWith("#EXT-X-MAP:")) {
        const a = attrs(line.slice(11));
        out.map = { url: resolve(a.URI, baseUrl), range: parseRange(a.BYTERANGE) };
      } else if (line.startsWith("#EXT-X-MEDIA-SEQUENCE:")) out.mediaSequence = parseInt(line.slice(22)) || 0;
      else if (line.startsWith("#EXT-X-BYTERANGE:")) range = line.slice(17).trim();
      else if (line.startsWith("#EXTINF:")) inf = parseFloat(line.slice(8)) || 0;
      else if (line.startsWith("#EXT-X-ENDLIST")) out.endList = true;
      else if (/^#EXT-X-PLAYLIST-TYPE:VOD/.test(line)) out.vod = true;
      continue;
    }
    const url = resolve(line, baseUrl);
    if (!url) continue;
    if (stream) {
      out.variants.push({
        url,
        bandwidth: +stream.BANDWIDTH || 0,
        resolution: stream.RESOLUTION || "",
        codecs: stream.CODECS || "",
        audioGroup: stream.AUDIO || "",
        name: stream.NAME || ""
      });
      stream = null;
      continue;
    }
    let r = null;
    if (range) {
      const m = range.match(/^(\d+)(?:@(\d+))?$/);
      if (m) {
        const start = m[2] != null ? +m[2] : lastEnd[url] || 0;
        r = { start, len: +m[1] };
        lastEnd[url] = start + r.len;
      }
      range = null;
    }
    out.segments.push({ url, duration: inf || 0, range: r, keyIdx, seq: out.mediaSequence + out.segments.length });
    out.duration += inf || 0;
    inf = null;
  }
  const first = out.segments[0] ? extOf(out.segments[0].url) : "";
  out.kind = out.map || /^(m4s|mp4|cmfv|cmfa|m4a|m4v|m4f)$/.test(first) ? "fmp4" : /^(aac|adts)$/.test(first) ? "adts" : first === "mp3" ? "mp3" : /^(ac3|eac3)$/.test(first) ? "unsupported-audio" : "ts";
  out.isSubtitleMedia = out.segments.length > 0 && out.segments.every((s) => SUB_EXT.test(extOf(s.url)));
  return out;
}
var sortVariants = (v) => [...v].sort((a, b) => b.bandwidth - a.bandwidth);
function qualityLabel(v) {
  const h = v.resolution.match(/x(\d+)/)?.[1];
  const bw = v.bandwidth ? v.bandwidth >= 1e6 ? (v.bandwidth / 1e6).toFixed(1) + " Mbps" : Math.round(v.bandwidth / 1e3) + " kbps" : "";
  return [h ? h + "p" : v.name, bw].filter(Boolean).join(" \xB7 ") || "Auto";
}
function planHosts(plan) {
  const hosts = /* @__PURE__ */ new Set();
  const add3 = (u) => {
    try {
      hosts.add(new URL(u).hostname);
    } catch {
    }
  };
  for (const part of [plan, plan.audio]) {
    if (!part) continue;
    add3(part.playlistUrl);
    part.keys.forEach((k) => k.url && add3(k.url));
    if (part.map) add3(part.map.url);
    for (const s of part.segments) add3(s.url);
  }
  return [...hosts];
}
function problem(pl) {
  if (!pl.segments.length) return "Playlist has no segments";
  if (!pl.endList && !pl.vod) return "Live streams aren't supported (the playlist has no end)";
  if (pl.segments.length > 2e4) return "Too many segments";
  for (const k of pl.keys) {
    if (k.method !== "AES-128" || k.format !== "identity" || !k.url || /^skd:/i.test(k.url)) {
      return `Stream is protected (${k.method}${k.format !== "identity" ? "/" + k.format : ""}); DRM can't be downloaded`;
    }
  }
  return "";
}
async function planHls(url, { referer, origin, headers, variantIndex = -1, mode = "video" } = {}) {
  const opts = { referer, origin, headers, maxBytes: 5e6 };
  let text = await fetchText(url, opts);
  if (!text.trimStart().startsWith("#EXTM3U")) throw new Error("Not an HLS playlist");
  let pl = parseM3u8(text, url);
  let playlistUrl = url, audioRef = null;
  if (pl.isMaster) {
    const vars = sortVariants(pl.variants);
    let chosen;
    if (mode === "video") {
      chosen = vars[variantIndex] || vars[0];
      const cands = chosen?.audioGroup ? pl.audio.filter((a) => a.groupId === chosen.audioGroup && a.url) : [];
      audioRef = cands.find((a) => a.default) || cands[0] || null;
    } else {
      const aud = pl.audio.find((a) => a.url && a.default) || pl.audio.find((a) => a.url);
      chosen = aud ? { url: aud.url } : vars[vars.length - 1];
    }
    if (!chosen) throw new Error("No playable variants in the master playlist");
    playlistUrl = chosen.url;
    text = await fetchText(playlistUrl, opts);
    pl = parseM3u8(text, playlistUrl);
    if (pl.isMaster) throw new Error("Nested master playlists aren't supported");
  }
  const bad = problem(pl);
  if (bad) throw new Error(bad);
  if (pl.kind === "unsupported-audio") throw new Error("Unsupported audio format in playlist");
  if (mode !== "video" && pl.kind === "fmp4") {
    throw new Error("Audio extraction supports TS/AAC streams; this one is fMP4 (use Download, then convert in VLC)");
  }
  let audio = null, audioError = "";
  if (audioRef) {
    try {
      const apl = parseM3u8(await fetchText(audioRef.url, opts), audioRef.url);
      const e = problem(apl);
      if (e) throw new Error(e);
      const ok = (k) => k === "ts" || k === "fmp4";
      if (!ok(apl.kind) || !ok(pl.kind)) throw new Error(`audio is ${apl.kind === "adts" ? "packed AAC" : apl.kind}, video is ${pl.kind}`);
      audio = { playlistUrl: audioRef.url, kind: apl.kind, segments: apl.segments, keys: apl.keys, map: apl.map, name: audioRef.name };
    } catch (e) {
      audioError = e.message;
    }
  }
  return {
    playlistUrl,
    kind: pl.kind,
    segments: pl.segments,
    keys: pl.keys,
    map: pl.map,
    duration: pl.duration,
    separateAudio: !!audioRef,
    audio,
    audioError
  };
}

// src/background/video-detect.js
var EXT = {
  mp4: "mp4",
  m4v: "mp4",
  webm: "webm",
  mkv: "mkv",
  mov: "mov",
  flv: "flv",
  avi: "avi",
  ogv: "ogv",
  m4a: "m4a",
  mp3: "mp3",
  aac: "aac",
  ogg: "ogg",
  opus: "opus",
  wav: "wav"
};
var CT = [
  [/video\/mp4/i, "mp4", "video"],
  [/video\/webm/i, "webm", "video"],
  [/matroska/i, "mkv", "video"],
  [/video\/quicktime/i, "mov", "video"],
  [/video\/x-flv/i, "flv", "video"],
  [/video\/ogg/i, "ogv", "video"],
  [/audio\/mpeg/i, "mp3", "audio"],
  [/audio\/(mp4|x-m4a)/i, "m4a", "audio"],
  [/audio\/aac/i, "aac", "audio"],
  [/audio\/(ogg|opus)/i, "ogg", "audio"],
  [/audio\/webm/i, "webm", "audio"],
  [/audio\/(x-)?wav/i, "wav", "audio"]
];
var SEGMENT_PATH = /\.(ts|m4s|cmfv|cmfa|m4f|mp2t)$/i;
var AUDIO_EXT = /* @__PURE__ */ new Set(["m4a", "mp3", "aac", "ogg", "opus", "wav"]);
var MIN_SIZE = 3e5;
function totalSize(contentRange, contentLength) {
  const m = String(contentRange || "").match(/\/(\d+)\s*$/);
  return m ? +m[1] : Number(contentLength) || 0;
}
function classifyMedia({ url, contentType = "", size = 0 }) {
  let path = "";
  try {
    path = new URL(url).pathname;
  } catch {
    return null;
  }
  if (/dash\+xml/i.test(contentType) || /\.mpd$/i.test(path)) return { kind: "dash", format: "mpd", media: "video" };
  if (/mp2t|iso\.segment|mpegurl/i.test(contentType) || SEGMENT_PATH.test(path)) return null;
  let format = null, media = null;
  for (const [re, f, m] of CT) if (re.test(contentType)) {
    format = f;
    media = m;
    break;
  }
  if (!format) {
    const e = EXT[path.split(".").pop().toLowerCase()];
    if (e && (contentType === "" || /octet-stream|video|audio/i.test(contentType))) {
      format = e;
      media = AUDIO_EXT.has(e) ? "audio" : "video";
    }
  }
  if (!format) return null;
  if (size && size < MIN_SIZE) return null;
  return { kind: "file", format, media };
}
function dedupeKey(url) {
  try {
    const u = new URL(url);
    ["range", "rn", "rbuf"].forEach((k) => u.searchParams.delete(k));
    return u.href;
  } catch {
    return url;
  }
}

// src/background/hls-subs.js
var stripHeader = (t) => t.replace(/^\uFEFF/, "").replace(/\r\n?/g, "\n").replace(/^WEBVTT[^\n]*\n(?:[^\n]+\n)*\n?/, "");
async function downloadHlsSubtitle(url, opts) {
  const { segments } = parseM3u8(await fetchText(url, opts), url);
  if (!segments.length) throw new Error("Playlist has no segments");
  if (segments.length > 800) throw new Error("Too many segments");
  const parts = [];
  for (const s of segments) parts.push(stripHeader(await fetchText(s.url, opts)));
  return "WEBVTT\n\n" + parts.join("\n").trim() + "\n";
}

// src/background/naming.js
var pad = (n) => String(n).padStart(2, "0");
var NOISE = /^(?:watch\b|.*\b(?:online|free)\b)/i;
function cleanTitle(raw = "", host = "") {
  const site = host.replace(/^www\./, "").split(".")[0].toLowerCase();
  const parts = raw.split(/\s+[|–—•]\s+|\s+-\s+/).map((s) => s.trim()).filter(Boolean);
  const isSite = (p) => site && p.toLowerCase().replace(/[^a-z0-9]/g, "").includes(site) && p.split(/\s+/).length <= 3;
  let t = parts.find((p) => !isSite(p) && !NOISE.test(p)) || parts.find((p) => !isSite(p)) || parts[0] || "";
  t = t.replace(/^\s*watch\s+/i, "").replace(/\s+(?:online|free|english\s+(?:sub|dub)(?:bed)?|subbed|dubbed|in\s+hd)\b.*$/i, "").replace(/\(\s*(?:19|20)\d{2}\s*\)/g, "").replace(/\bS\d{1,2}\s*E\d{1,3}\b/gi, "").replace(/\b(?:episode|ep)\.?\s*[-_#:]?\s*0*\d+\b/gi, "").replace(/\bseason\s*0*(\d+)\b/gi, "S$1").replace(/\s+/g, " ").replace(/[\s\-–:|,]+$/g, "").trim();
  return t;
}
function findEpisode({ title = "", h1 = "", url = "", dom = null } = {}) {
  const text = `${title} | ${h1}`;
  let m = text.match(/\bS(\d{1,2})\s*E(\d{1,3})\b/i);
  if (m) return { season: +m[1], ep: +m[2] };
  m = text.match(/\b(?:episode|ep)\.?\s*[-_#:]?\s*0*(\d{1,4})\b/i);
  if (m) return { ep: +m[1] };
  try {
    const u = new URL(url);
    m = decodeURIComponent(u.pathname).match(/(?:^|[\/\-_.])(?:episode|ep)[\s\-_\/.]*0*(\d{1,3})(?!\d)/i);
    if (m) return { ep: +m[1] };
    for (const k of ["ep", "episode", "e"]) {
      const v = u.searchParams.get(k);
      if (v && /^\d{1,3}$/.test(v)) return { ep: +v };
    }
  } catch {
  }
  if (dom != null && /^\d{1,4}$/.test(String(dom))) return { ep: +dom };
  return null;
}
function buildBaseName({ title, h1, url, dom } = {}) {
  let host = "";
  try {
    host = new URL(url).hostname;
  } catch {
  }
  const series = cleanTitle(title, host) || cleanTitle(h1, host) || "video";
  const ep = findEpisode({ title, h1, url, dom });
  const epTag = !ep ? "" : ep.season != null ? `S${pad(ep.season)}E${pad(ep.ep)}` : `E${pad(ep.ep)}`;
  return [series, epTag].filter(Boolean).join(" - ");
}
var LANGS2 = {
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
var LANG_LOOKUP = new Map(Object.entries(LANGS2).flatMap(([code, names]) => names.split(" ").map((n) => [n, code])));
function normalizeLang(raw = "") {
  const tokens = String(raw).toLowerCase().split(/[^a-z]+/).filter(Boolean);
  for (const t of tokens) if (LANG_LOOKUP.has(t)) return LANG_LOOKUP.get(t);
  return "";
}
var subtitleSuffix = (c) => normalizeLang(c.lang) || normalizeLang(c.label) || "";
var subtitleBaseName = (base, c) => {
  const s = subtitleSuffix(c);
  return s ? `${base}.${s}` : base;
};
var matchesLangs = (c, langs) => !langs?.length || langs.includes(subtitleSuffix(c));

// src/background/names.js
async function pageBaseName(tabId) {
  let tab = {}, info = {};
  try {
    tab = await chrome.tabs.get(tabId);
  } catch {
  }
  try {
    info = await chrome.tabs.sendMessage(tabId, { type: "page-info" }, { frameId: 0 }) || {};
  } catch {
  }
  return sanitize(buildBaseName({ title: tab.title, url: tab.url, h1: info.h1, dom: info.episode })).slice(0, 100);
}

// src/background/subs.js
async function getSubtitleText(c) {
  if (c.kind === "inline") return c.text;
  const opts = { referer: c.referer, origin: c.origin, headers: c.headers };
  return c.kind === "hls" ? downloadHlsSubtitle(c.url, opts) : fetchText(c.url, opts);
}
async function downloadSubtitle(tabId, c, { format = "original", saveAs = false, strip = true, folder = "Media", baseName } = {}) {
  const text = await getSubtitleText(c);
  const from = sniffFormat(text) || c.format;
  if (!from) throw new Error("Content doesn't look like a subtitle file");
  const target = format === "original" ? from : format;
  let out = convert(text, from, target);
  if (strip) out = stripFormatting(out, target);
  const meta = FORMATS[target] || FORMATS.srt;
  const base = baseName || await pageBaseName(tabId);
  let name = subtitleBaseName(base, c);
  if (!name || name === base) {
    const extra = sanitize(c.label || "").slice(0, 30);
    if (extra) name = `${base}.${extra}`;
  }
  await startDownload({
    url: `data:${meta.mime};charset=utf-8,` + encodeURIComponent(out),
    filename: `${folder}/${name}.${meta.ext}`,
    saveAs,
    conflictAction: "uniquify"
  });
}

// src/background/store.js
var KEY = "tabs";
var MAX_PER_TAB = 80;
var cache = null;
var chain = Promise.resolve();
async function load() {
  if (!cache) cache = (await chrome.storage.session.get(KEY))[KEY] || {};
  return cache;
}
function mutate(fn) {
  const run2 = chain.then(async () => {
    await load();
    const result = fn(cache);
    await chrome.storage.session.set({ [KEY]: cache });
    return result;
  });
  chain = run2.catch(() => {
  });
  return run2;
}
async function list(tabId) {
  await chain;
  await load();
  return cache[tabId] || [];
}
var add = (tabId, item) => mutate((s) => {
  const items = s[tabId] ||= [];
  if (items.some((c) => c.id === item.id)) return false;
  items.unshift(item);
  if (items.length > MAX_PER_TAB) items.length = MAX_PER_TAB;
  return true;
});
var drop = (tabId, id) => mutate((s) => {
  if (s[tabId]) s[tabId] = s[tabId].filter((c) => c.id !== id);
});
var clear = (tabId) => mutate((s) => {
  delete s[tabId];
});
var get = async (tabId, id) => (await list(tabId)).find((c) => c.id === id);
var upsert = (tabId, item) => mutate((s) => {
  const items = s[tabId] ||= [];
  const i = items.findIndex((c) => c.id === item.id);
  if (i >= 0) items[i] = item;
  else {
    items.unshift(item);
    if (items.length > MAX_PER_TAB) items.length = MAX_PER_TAB;
  }
});

// src/background/dnr.js
var RULE_BASE2 = 8e5;
async function addHeaderRule(id, { hosts, referer, origin, headers }) {
  const requestHeaders = ruleHeaders({ referer, origin, headers });
  const requestDomains = [...new Set(hosts.filter(Boolean).map((h) => h.toLowerCase()))].slice(0, 1e3);
  if (!requestHeaders.length || !requestDomains.length) return;
  await chrome.declarativeNetRequest.updateSessionRules({
    removeRuleIds: [id],
    addRules: [{
      id,
      priority: 1,
      action: { type: "modifyHeaders", requestHeaders },
      condition: { requestDomains, tabIds: [-1] }
    }]
  });
}
var removeRule = (id) => id ? chrome.declarativeNetRequest.updateSessionRules({ removeRuleIds: [id] }).catch(() => {
}) : Promise.resolve();
async function removeStaleRules(liveIds) {
  const rules = await chrome.declarativeNetRequest.getSessionRules();
  const stale = rules.map((r) => r.id).filter((id) => id >= RULE_BASE2 && id < RULE_BASE2 + 1e5 && !liveIds.has(id));
  if (stale.length) await chrome.declarativeNetRequest.updateSessionRules({ removeRuleIds: stale });
}

// src/background/location.js
var WATCH_KEY = "dlwatch";
var locChain = Promise.resolve();
var lockLoc = (fn) => {
  const run2 = locChain.then(fn);
  locChain = run2.catch(() => {
  });
  return run2;
};
var norm = (p) => String(p || "").replace(/\\/g, "/");
var dirOf = (p) => {
  const t = norm(p), i = t.lastIndexOf("/");
  return i < 0 ? "" : t.slice(0, i);
};
var currentFolder = async () => safeFolder((await chrome.storage.local.get({ folder: "Media" })).folder);
async function startDownload(opts) {
  const id = await chrome.downloads.download({ conflictAction: "uniquify", ...opts });
  await lockLoc(async () => {
    const w = (await chrome.storage.session.get(WATCH_KEY))[WATCH_KEY] || {};
    w[id] = { rel: opts.filename, asked: !!opts.saveAs };
    const ids = Object.keys(w);
    if (ids.length > 300) delete w[ids[0]];
    await chrome.storage.session.set({ [WATCH_KEY]: w });
  });
  chrome.downloads.search({ id }).then(([d]) => {
    if (d?.state === "complete") learnLocation(id);
  }).catch(() => {
  });
  return id;
}
var learning = /* @__PURE__ */ new Map();
function learnLocation(id) {
  if (!learning.has(id)) {
    learning.set(id, doLearn(id).catch(() => {
    }).finally(() => setTimeout(() => learning.delete(id), 6e4)));
  }
  return learning.get(id);
}
async function doLearn(id) {
  const entry = await lockLoc(async () => {
    const w = (await chrome.storage.session.get(WATCH_KEY))[WATCH_KEY] || {};
    const e = w[id];
    if (!e) return null;
    delete w[id];
    await chrome.storage.session.set({ [WATCH_KEY]: w });
    return e;
  });
  if (!entry) return;
  const [d] = await chrome.downloads.search({ id });
  if (!d?.filename) return;
  const lc = (x) => x.toLowerCase();
  const absDir = dirOf(d.filename);
  const st = await chrome.storage.local.get({ dlRoot: "" });
  let root = st.dlRoot;
  const req = dirOf(entry.rel);
  if (!entry.asked && !req) root = absDir;
  else if (req && (!entry.asked || !root) && lc(absDir).endsWith("/" + lc(req))) root = absDir.slice(0, absDir.length - req.length - 1);
  const out = { lastDir: absDir };
  if (root) out.dlRoot = root;
  if (entry.asked) {
    out.pickedDir = absDir;
    if (root) {
      if (lc(absDir) === lc(root) || lc(absDir).startsWith(lc(root) + "/")) {
        const rel = absDir.slice(root.length + 1);
        out.outside = false;
        if (rel) out.folder = rel;
      } else out.outside = true;
    }
  }
  await chrome.storage.local.set(out);
}
function waitDone(id) {
  return new Promise((resolve) => {
    const h = (d) => {
      if (d.id === id && d.state?.current && d.state.current !== "in_progress") {
        chrome.downloads.onChanged.removeListener(h);
        resolve(d.state.current);
      }
    };
    chrome.downloads.onChanged.addListener(h);
    chrome.downloads.search({ id }).then(([x]) => {
      if (x && x.state !== "in_progress") {
        chrome.downloads.onChanged.removeListener(h);
        resolve(x.state);
      }
    }).catch(() => {
    });
  });
}

// src/background/jobs.js
var KEY2 = "jobs";
var ACTIVE = /* @__PURE__ */ new Set(["planning", "running", "saving"]);
var chain2 = Promise.resolve();
var lock = (fn) => {
  const run2 = chain2.then(fn);
  chain2 = run2.catch(() => {
  });
  return run2;
};
var load2 = async () => (await chrome.storage.session.get(KEY2))[KEY2] || { seq: 0, list: [] };
var mutate2 = (fn) => lock(async () => {
  const s = await load2();
  const r = fn(s);
  await chrome.storage.session.set({ [KEY2]: s });
  return r;
});
var patch = (id, p) => mutate2((s) => {
  const j = s.list.find((x) => x.id === id);
  if (j) Object.assign(j, p);
  return j && { ...j };
});
var getJob = async (id) => (await load2()).list.find((j) => j.id === id);
async function listJobs(tabId) {
  return (await load2()).list.filter((j) => j.tabId === tabId).slice(-30).map(({ id, itemId, mode, state, done, total, note, msg, filename }) => ({ id, itemId, mode, state, done, total, note, msg, filename }));
}
async function enqueue(job) {
  const id = await mutate2((s) => {
    const id2 = ++s.seq;
    s.list.push({ id: id2, state: "queued", done: 0, total: 0, ...job });
    const finished = s.list.filter((j) => !ACTIVE.has(j.state) && j.state !== "queued");
    if (s.list.length > 300) s.list = s.list.filter((j) => !finished.slice(0, s.list.length - 300).includes(j));
    return id2;
  });
  pump();
  return id;
}
var creating = null;
async function ensureOffscreen() {
  if ((await chrome.runtime.getContexts({ contextTypes: ["OFFSCREEN_DOCUMENT"] })).length) return;
  creating ||= chrome.offscreen.createDocument({
    url: "offscreen/offscreen.html",
    reasons: ["BLOBS"],
    justification: "Fetch media segments and assemble them into one downloadable file"
  }).finally(() => {
    creating = null;
  });
  await creating;
}
async function toOffscreen(msg) {
  for (let i = 0; i < 5; i++) {
    try {
      await chrome.runtime.sendMessage({ target: "offscreen", ...msg });
      return;
    } catch (e) {
      if (i === 4) throw e;
      await new Promise((r) => setTimeout(r, 150));
    }
  }
}
async function maybeCloseOffscreen() {
  if (await mutate2((s) => s.list.some((j) => ACTIVE.has(j.state) || j.state === "queued"))) return;
  if ((await chrome.runtime.getContexts({ contextTypes: ["OFFSCREEN_DOCUMENT"] })).length) {
    await chrome.offscreen.closeDocument().catch(() => {
    });
  }
}
async function pump() {
  const job = await mutate2((s) => {
    if (s.list.some((j) => ACTIVE.has(j.state))) return null;
    const next = s.list.find((j) => j.state === "queued");
    if (!next) return null;
    next.state = "planning";
    return { ...next };
  });
  if (job) run(job);
  else await maybeCloseOffscreen();
}
async function cleanup(job) {
  if (job?.ruleId) await removeRule(job.ruleId);
  if (job?.blobUrl) toOffscreen({ type: "revoke", url: job.blobUrl }).catch(() => {
  });
}
async function fail(id, msg) {
  const j = await getJob(id);
  if (!j || j.state === "done") return;
  await cleanup(j);
  await patch(id, { state: j.cancelRequested ? "canceled" : "error", msg: j.cancelRequested ? "Canceled" : msg, blobUrl: null, ruleId: 0 });
  if (j.batchId && j.saveAs && !j.cancelRequested && /cancel/i.test(String(msg))) {
    await mutate2((s) => {
      for (const x of s.list) if (x.batchId === j.batchId && x.state === "queued") {
        x.state = "canceled";
        x.msg = "Canceled (save dialog dismissed)";
      }
    });
  }
  pump();
}
async function saveSubs(job, folder) {
  let ok = 0, bad = 0;
  for (const sid of job.subIds) {
    const sub = await get(job.tabId, sid);
    if (!sub) continue;
    try {
      await downloadSubtitle(job.tabId, sub, { ...job.subOpts, baseName: job.baseName, folder });
      ok++;
    } catch {
      bad++;
    }
  }
  return `${ok} subtitle file(s) saved${bad ? `, ${bad} failed` : ""}`;
}
var finishing = /* @__PURE__ */ new Set();
async function finish(id) {
  if (finishing.has(id)) return;
  finishing.add(id);
  try {
    const j = await getJob(id);
    if (!j || j.state === "done") return;
    await cleanup(j);
    let note = j.note || "";
    if (j.deferSubs && j.subIds?.length) {
      note = [note, await saveSubs(j, await currentFolder())].filter(Boolean).join("; ");
    }
    await patch(id, { state: "done", blobUrl: null, ruleId: 0, note });
  } finally {
    finishing.delete(id);
  }
  pump();
}
async function settle(jobId, downloadId) {
  const [d] = await chrome.downloads.search({ id: downloadId });
  if (!d) return;
  if (d.state === "complete") {
    await learnLocation(downloadId);
    await finish(jobId);
  } else if (d.state === "interrupted") await fail(jobId, d.error ? `Download interrupted (${d.error})` : "Download interrupted");
}
async function cancelBatch(batchId) {
  const mine = (await load2()).list.filter((j) => j.batchId === batchId && (j.state === "queued" || ACTIVE.has(j.state)));
  for (const j of mine.filter((x) => x.state === "queued")) await cancel(j.id);
  for (const j of mine.filter((x) => x.state !== "queued")) await cancel(j.id);
}
async function batchStatus() {
  const all = (await load2()).list;
  const last = [...all].reverse().find((j) => j.batchId);
  if (!last) return null;
  const mine = all.filter((j) => j.batchId === last.batchId);
  const n = (...st) => mine.filter((j) => st.includes(j.state)).length;
  const cur = mine.find((j) => ACTIVE.has(j.state));
  const meta = (await chrome.storage.session.get("batchmeta")).batchmeta;
  return {
    id: last.batchId,
    total: mine.length,
    queued: n("queued"),
    active: n("planning", "running", "saving"),
    done: n("done"),
    failed: n("error"),
    canceled: n("canceled"),
    current: cur && { label: cur.label || cur.baseName, state: cur.state, done: cur.done, total: cur.total },
    errors: mine.filter((j) => j.state === "error").map((j) => ({ label: j.label || j.baseName, msg: j.msg })),
    skipped: meta && meta.id === last.batchId ? meta.skipped : []
  };
}
// Cases the in-browser download gets wrong (separate audio, MP3 of fMP4 streams, DASH) go to ffmpeg through Automizer.
async function ffmpegSource(job, item, opts) {
  if (item.kind === "dash") return { url: item.url };
  if (job.mode === "mp3" && item.kind === "file") return { url: item.url };
  if (item.kind !== "hls") return null;
  const master = parseM3u8(await fetchText(item.url, opts), item.url);
  if (!master.isMaster) return job.mode === "mp3" ? { url: item.url } : null;
  const variants = sortVariants(master.variants);
  const video = variants[job.variantIndex || 0] || variants[0];
  const group = master.audio.filter((a) => a.url && (!video.audioGroup || a.groupId === video.audioGroup));
  const audio = video.audioGroup ? group.find((a) => a.default) || group[0] : null;
  if (job.mode === "mp3") return { url: audio?.url || variants[variants.length - 1].url };
  return audio ? { url: video.url, audioUrl: audio.url } : null;
}
async function viaAutomizer(message) {
  const [token, port = "8767"] = (await (await fetch(chrome.runtime.getURL("token.txt"))).text()).trim().split(/\s+/);
  return new Promise((resolve, reject) => {
    const id = crypto.randomUUID();
    const ws = new WebSocket(`ws://127.0.0.1:${port}/watch`);
    const ping = setInterval(() => ws.readyState === 1 && ws.send('{"type":"ping"}'), 20000);
    const end = (done, value) => { clearInterval(ping); clearTimeout(noAnswer); done(value); ws.close(); };
    const noAnswer = setTimeout(() => end(reject, new Error("no answer, restart Automizer")), 15000);
    ws.onopen = () => ws.send(JSON.stringify({ type: "hello", token, version: chrome.runtime.getManifest().version }));
    ws.onmessage = (e) => {
      const m = JSON.parse(e.data);
      if (m.type === "ready") return ws.send(JSON.stringify({ ...message, type: "download", id }));
      if (m.id !== id) return;
      clearTimeout(noAnswer);
      if (m.type === "download_done") end(m.ok ? resolve : reject, m.ok ? m.message : new Error(m.message));
    };
    ws.onclose = () => end(reject, new Error("Automizer is not running"));
  });
}
async function run(job) {
  try {
    const item = await get(job.tabId, job.itemId);
    if (!item) throw new Error("Item is gone (the page was reloaded?)");
    const notes = [];
    if (job.followFolder) {
      job.folder = await currentFolder();
      await patch(job.id, { folder: job.folder });
    }
    if (item.kind === "mse") {
      await patch(job.id, { state: "running", note: "Assembling the recording" });
      const r = await save(job.tabId, item, { mode: "video", withSubs: !!job.subIds?.length, options: { ...job.recOptions, folder: job.folder, saveAs: job.saveAs } });
      await patch(job.id, { filename: r.files.join(", "), note: r.note || "" });
      return finish(job.id);
    }
    if (job.subIds?.length) {
      if (job.saveAs) await patch(job.id, { deferSubs: true });
      else notes.push(await saveSubs(job, job.folder));
    }
    const ref = { referer: item.referer, origin: item.origin, headers: item.headers };
    const ruleId = RULE_BASE2 + job.id;
    try {
      const source = await ffmpegSource(job, item, ref);
      if (source) {
        await patch(job.id, { state: "running", note: "Downloading with ffmpeg through Automizer" });
        const said = await viaAutomizer({ ...source, kind: job.mode === "mp3" ? "mp3" : "video", name: job.baseName, folder: job.folder, referer: item.referer, origin: item.origin, ua: navigator.userAgent });
        await patch(job.id, { filename: `${job.folder}/${job.baseName}`, note: [...notes, said].filter(Boolean).join("; ") });
        return finish(job.id);
      }
    } catch (e) {
      notes.push(`ffmpeg route failed (${e.message}), used the browser instead`);
    }
    if (item.kind === "file" && job.mode === "video") {
      await addHeaderRule(ruleId, { hosts: [hostOf(item.url)], ...ref });
      const filename = `${job.folder}/${job.baseName}.${item.format}`;
      const downloadId = await startDownload({ url: item.url, filename, saveAs: job.saveAs, conflictAction: "uniquify" });
      await patch(job.id, { state: "saving", downloadId, ruleId, filename, note: notes.join("; ") });
      await settle(job.id, downloadId);
      return;
    }
    await ensureOffscreen();
    if (item.kind === "file") {
      await addHeaderRule(ruleId, { hosts: [hostOf(item.url)], ...ref });
      await patch(job.id, { state: "running", ruleId, total: 3, note: notes.join("; ") });
      await toOffscreen({ type: "run-direct-audio", id: job.id, url: item.url });
    } else if (item.kind === "hls") {
      const plan = await planHls(item.url, { ...ref, variantIndex: job.variantIndex, mode: job.mode === "video" ? "video" : "audio" });
      if ((await getJob(job.id))?.cancelRequested) return fail(job.id, "Canceled");
      await addHeaderRule(ruleId, { hosts: planHosts(plan), ...ref });
      if (plan.separateAudio && !plan.audio && job.mode === "video") {
        notes.push(`this stream keeps audio separate and it can't be merged (${plan.audioError || "unsupported"}): use REC, or the AAC/MP3 button for the audio`);
      }
      await patch(job.id, { state: "running", ruleId, total: plan.segments.length + (plan.audio?.segments.length || 0), note: notes.join("; ") });
      await toOffscreen({ type: "run-hls", id: job.id, plan, mode: job.mode, container: job.container });
    } else throw new Error("This kind of stream can't be downloaded here (copy the URL and use yt-dlp)");
  } catch (e) {
    await fail(job.id, e?.message || String(e));
  }
}
async function cancel(id) {
  const j = await getJob(id);
  if (!j) return;
  if (j.state === "queued") {
    await patch(id, { state: "canceled", msg: "Canceled" });
    return;
  }
  await patch(id, { cancelRequested: true });
  if (j.state === "running") toOffscreen({ type: "cancel", id }).catch(() => {
  });
  if (j.state === "saving" && j.downloadId != null) chrome.downloads.cancel(j.downloadId).catch(() => {
  });
  if (j.state === "planning") {
  }
}
async function onOffscreenMessage(msg) {
  const j = await getJob(msg.id);
  if (!j) return;
  if (msg.type === "job-progress") {
    await patch(msg.id, { done: msg.done, total: msg.total });
    return;
  }
  if (msg.type === "job-error") return fail(msg.id, msg.error);
  if (msg.type === "job-done") {
    if (j.cancelRequested) {
      await patch(msg.id, { blobUrl: msg.url });
      return fail(msg.id, "Canceled");
    }
    const filename = `${j.folder}/${j.baseName}.${msg.ext}`;
    try {
      const downloadId = await startDownload({ url: msg.url, filename, saveAs: j.saveAs, conflictAction: "uniquify" });
      const note = [j.note, msg.note].filter(Boolean).join("; ");
      await patch(msg.id, { state: "saving", downloadId, blobUrl: msg.url, filename, note, done: j.total });
      await settle(msg.id, downloadId);
    } catch (e) {
      await patch(msg.id, { blobUrl: msg.url });
      await fail(msg.id, e?.message || String(e));
    }
  }
}
async function onDownloadChanged(delta) {
  const state = delta.state?.current;
  if (state !== "complete" && state !== "interrupted") return;
  if (state === "complete") await learnLocation(delta.id);
  const j = (await load2()).list.find((x) => x.downloadId === delta.id && x.state === "saving");
  if (!j) return;
  if (state === "complete") await finish(j.id);
  else await fail(j.id, delta.error?.current ? `Download interrupted (${delta.error.current})` : "Download interrupted");
}
async function recover() {
  const hasOffscreen = (await chrome.runtime.getContexts({ contextTypes: ["OFFSCREEN_DOCUMENT"] })).length > 0;
  await mutate2((s) => {
    for (const j of s.list) {
      if (j.state === "planning" || j.state === "running" && !hasOffscreen) {
        j.state = "error";
        j.msg = "Interrupted (the extension restarted)";
      }
    }
  });
  const live = new Set((await load2()).list.filter((j) => ACTIVE.has(j.state)).map((j) => j.ruleId).filter(Boolean));
  await removeStaleRules(live).catch(() => {
  });
  pump();
}

// src/background/reqlog.js
var KEY3 = "reqlog";
var MAX = 200;
var cache2 = null;
var loading = null;
var timer = null;
async function load3() {
  if (cache2) return cache2;
  loading ||= chrome.storage.session.get(KEY3).then((d) => {
    cache2 = d[KEY3] || {};
  });
  await loading;
  return cache2;
}
var schedule = () => {
  if (timer) return;
  timer = setTimeout(() => {
    timer = null;
    chrome.storage.session.set({ [KEY3]: cache2 }).catch(() => {
    });
  }, 1e3);
};
async function add2(tabId, entry) {
  const c = await load3();
  const arr = c[tabId] ||= [];
  const i = arr.findIndex((x) => x.url === entry.url);
  if (i >= 0) arr.splice(i, 1);
  arr.unshift(entry);
  if (arr.length > MAX) arr.length = MAX;
  schedule();
}
async function list2(tabId) {
  return (await load3())[tabId] || [];
}
async function clear2(tabId) {
  const c = await load3();
  delete c[tabId];
  schedule();
}

// src/background/recording.js
async function onUpdate(tabId, frameId, msg) {
  const tracks = msg.tracks || [];
  const bytes = tracks.reduce((n, t) => n + (t.bytes || 0), 0);
  if (!bytes) return false;
  await upsert(tabId, {
    id: hash(`${frameId}:${msg.msId}`),
    type: "video",
    kind: "mse",
    format: "rec",
    media: "video",
    source: "mse",
    frameId,
    msId: msg.msId,
    tracks,
    bytes,
    duration: msg.duration || 0,
    pos: Math.max(0, ...tracks.map((t) => t.pos || 0)),
    switches: Math.max(0, ...tracks.map((t) => (t.inits || 1) - 1)),
    capped: tracks.some((t) => t.capped),
    url: "",
    fileName: "Recording from the page's player",
    ts: Date.now()
  });
  return true;
}
async function save(tabId, item, { mode = "video", withSubs = false, options = {} } = {}) {
  const folder = safeFolder(options.folder);
  const base = await pageBaseName(tabId);
  const res = await chrome.tabs.sendMessage(tabId, { type: "rec-export", msId: item.msId, mode }, { frameId: item.frameId }).catch(() => null);
  if (!res || res.error) throw new Error(res?.error || "Couldn't reach the page (reload it and play again)");
  const notes = [];
  if (res.note) notes.push(res.note);
  const saved = [];
  let firstId = null;
  for (const [i, f] of res.files.entries()) {
    const name = i === 0 ? base : `${base}.${f.label || "track"}`;
    const filename = `${folder}/${name}.${f.ext}`;
    try {
      const dlId = await startDownload({ url: f.url, filename, saveAs: !!options.saveAs && i === 0, conflictAction: "uniquify" });
      if (i === 0) firstId = dlId;
      saved.push(filename);
    } catch {
      await chrome.tabs.sendMessage(tabId, { type: "rec-anchor", url: f.url, filename: `${name}.${f.ext}` }, { frameId: item.frameId }).catch(() => {
      });
      saved.push(`${name}.${f.ext}`);
      notes.push("saved through the page (in Downloads, not the subfolder)");
    }
  }
  if (withSubs) {
    let subFolder = folder;
    if (options.saveAs && firstId != null) {
      await waitDone(firstId);
      await learnLocation(firstId);
      subFolder = await currentFolder();
    }
    let ok = 0;
    for (const s of (await list(tabId)).filter((i) => i.type === "subtitle" && matchesLangs(i, options.subLangs))) {
      try {
        await downloadSubtitle(tabId, s, { format: options.format, strip: options.strip, baseName: base, folder: subFolder });
        ok++;
      } catch {
      }
    }
    notes.push(`${ok} subtitle file(s) saved`);
  }
  return { files: saved, note: notes.join("; ") };
}
async function setRate(tabId, rate) {
  const frames = await chrome.webNavigation.getAllFrames({ tabId }) || [{ frameId: 0 }];
  await Promise.all(frames.map((f) => chrome.tabs.sendMessage(tabId, { type: "rec-rate", rate }, { frameId: f.frameId }).catch(() => {
  })));
}

// src/background/batch.js
function skipReason(it, mode) {
  if (it.type !== "video") return "not a video";
  if (it.kind === "dash") return "DASH stream (use yt-dlp)";
  if (it.kind === "hls" && it.live) return "live stream";
  if (it.kind === "mse" && !it.bytes) return "nothing recorded yet";
  if (it.kind === "mse" && mode === "mp3") return "player recording can't become MP3";
  return "";
}
function rankItem(it) {
  if (it.kind === "dash") return 0;
  if (it.kind === "hls" && it.live) return 1;
  if (it.kind === "mse") return 10;
  if (it.media === "audio") return 50;
  if (it.kind === "hls") {
    if (!it.variants?.length) return 100;
    const h = Number(String(it.variants[0].label || "").match(/(\d+)p/)?.[1]) || 0;
    return 1e3 + h + it.variants.length;
  }
  return 500 + Math.min((it.size || 0) / 1e6, 400);
}
var mmss = (s2) => `${Math.floor(s2 / 60)}:${String(Math.round(s2 % 60)).padStart(2, "0")}`;
function describeItem(it) {
  if (it.kind === "dash") return "DASH stream (not downloadable here)";
  if (it.kind === "mse") return "Player recording (REC), what the player has loaded so far";
  if (it.kind === "hls") {
    if (it.variants?.length) return it.variants.length > 1 ? `HLS, highest of ${it.variants.length} qualities (${it.variants[0].label})` : `HLS (${it.variants[0].label})`;
    return "HLS, single quality" + (it.duration ? ` \xB7 ${mmss(it.duration)}` : "");
  }
  return `${String(it.format || "file").toUpperCase()} ${it.media === "audio" ? "audio" : "file"}` + (it.size ? ` \xB7 ${Math.round(it.size / 1e6)} MB` : "");
}
async function scanTabs(windowId, scope) {
  const query = scope === "all" || windowId == null ? {} : { windowId };
  const tabs = (await chrome.tabs.query(query)).filter((t) => t.id != null && t.id >= 0);
  tabs.sort((a2, b2) => a2.windowId - b2.windowId || a2.index - b2.index);
  const rows = [];
  for (const t of tabs) {
    const its = await list(t.id);
    const videos = its.filter((i) => i.type === "video").sort((x, y) => rankItem(y) - rankItem(x));
    rows.push({
      tabId: t.id,
      windowId: t.windowId,
      title: t.title || t.url || "",
      url: t.url || "",
      active: !!t.active,
      subs: its.filter((i) => i.type === "subtitle").length,
      videos: videos.map((v) => ({ id: v.id, kind: v.kind, format: v.format, media: v.media, skip: skipReason(v, "video"), label: describeItem(v) }))
    });
  }
  return rows;
}
async function queueTabs(msg) {
  const o = msg.options || {};
  const mode = msg.mode === "mp3" ? "mp3" : "video";
  const withSubs = msg.mode === "videosubs";
  const batchId = Date.now();
  const taken = /* @__PURE__ */ new Set();
  const skipped = [];
  const folder = safeFolder(o.folder);
  let queued = 0;
  for (const tabId of msg.tabIds || []) {
    const tab = await chrome.tabs.get(tabId).catch(() => null);
    if (!tab) continue;
    const all = (await list(tabId)).filter((i) => i.type === "video");
    if (!all.length) continue;
    const base = await pageBaseName(tabId) || "video";
    const ok = all.filter((i) => !skipReason(i, mode)).sort((x, y) => rankItem(y) - rankItem(x));
    if (!ok.length) {
      skipped.push(`${base}: ${skipReason(all[0], mode)}`);
      continue;
    }
    const it = ok.find((i) => i.id === msg.picks?.[tabId]) || ok[0];
    const key = it.kind === "mse" ? `mse|${tabId}|${it.id}` : dedupeKey(it.url);
    if (taken.has(key)) {
      skipped.push(`${base}: same video as another tab`);
      continue;
    }
    taken.add(key);
    const subs = withSubs ? (await list(tabId)).filter((i) => i.type === "subtitle" && matchesLangs(i, o.subLangs)).map((i) => i.id) : [];
    await enqueue({
      tabId,
      itemId: it.id,
      mode,
      variantIndex: -1,
      container: o.container === "mp4" ? "mp4" : "ts",
      baseName: base,
      label: base,
      folder,
      followFolder: true,
      saveAs: !!o.saveAs && queued === 0,
      subIds: subs,
      subOpts: { format: o.format, strip: o.strip },
      recOptions: { subLangs: o.subLangs, format: o.format, strip: o.strip },
      batchId
    });
    queued++;
  }
  await chrome.storage.session.set({ batchmeta: { id: batchId, skipped } });
  return { queued, skipped, batchId };
}

// src/background/index.js
var seen = /* @__PURE__ */ new Set();
var variantSeen = /* @__PURE__ */ new Set();
var sniffCount = /* @__PURE__ */ new Map();
var reqHeaders = /* @__PURE__ */ new Map();
var MAX_INLINE = 15e5;
var MAX_SNIFFS = 150;
var SKIP_TYPES = /* @__PURE__ */ new Set(["main_frame", "stylesheet", "font", "websocket", "csp_report", "ping"]);
async function register(tabId, item) {
  const added = await add(tabId, item);
  if (added) updateBadge(tabId);
  return added;
}
async function updateBadge(tabId) {
  const n = (await list(tabId)).length;
  chrome.action.setBadgeBackgroundColor({ tabId, color: "#2563eb" }).catch(() => {
  });
  chrome.action.setBadgeText({ tabId, text: n ? String(n) : "" }).catch(() => {
  });
}
function baseItem(d, url) {
  return {
    url,
    lang: guessLang(url),
    label: "",
    ts: Date.now(),
    headers: d.headers || reqHeaders.get(d.requestId) || null,
    referer: d.documentUrl || (d.initiator ? d.initiator + "/" : ""),
    origin: d.initiator && d.initiator !== "null" ? d.initiator : "",
    fileName: (() => {
      try {
        return decodeURIComponent(new URL(url).pathname.split("/").pop() || new URL(url).hostname);
      } catch {
        return url;
      }
    })()
  };
}
async function resolveTab(d) {
  const origin = d.initiator && d.initiator !== "null" ? d.initiator : "";
  try {
    const tabs = await chrome.tabs.query({});
    const match = tabs.filter((t) => {
      try {
        return new URL(t.url).origin === origin || d.documentUrl && t.url === d.documentUrl;
      } catch {
        return false;
      }
    }).sort((a, b) => (b.active ? 1 : 0) - (a.active ? 1 : 0) || (b.lastAccessed || 0) - (a.lastAccessed || 0));
    if (match[0]) return match[0].id;
    const [active] = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
    return active?.id ?? -1;
  } catch {
    return -1;
  }
}
var AMBIGUOUS_CT2 = /^(text\/plain|application\/octet-stream|binary\/octet-stream|application\/x-binary|)$/i;
var NO_SNIFF_EXT = /\.(js|mjs|json|css|html?|xml|svg|woff2?|ttf|otf|map|ico|wasm|vtt|srt|ass|ttml|mp4|webm|mkv|ts|m4s|aac|mp3|key)$/i;
function shouldSniff(url, ct, size, type) {
  let path = "";
  try {
    path = new URL(url).pathname;
  } catch {
    return false;
  }
  const main = ct.split(";")[0].trim().toLowerCase();
  if (size > 3e5 || NO_SNIFF_EXT.test(path)) return false;
  if (AMBIGUOUS_CT2.test(main)) return true;
  if (/^text\//.test(main) && !/html|css|javascript|vtt/.test(main) && /(playlist|master|index|manifest|m3u|hls)/i.test(url)) return true;
  return type === "xmlhttprequest" && /[./](m3u|hls)/i.test(url) && size < 102400;
}
async function onHeaders(d) {
  if (d.initiator?.startsWith("chrome-extension://")) return;
  if (d.statusCode < 200 || d.statusCode >= 300 || SKIP_TYPES.has(d.type)) return;
  const ct = header(d.responseHeaders, "content-type");
  const len = header(d.responseHeaders, "content-length");
  const size = totalSize(header(d.responseHeaders, "content-range"), len);
  const playlist = isPlaylist(d.url, ct);
  const media = playlist ? null : classifyMedia({ url: d.url, contentType: ct, size });
  let subHit = null;
  if (!playlist && !media && Number(len) <= 5e6) {
    for (const detect of DETECTORS) {
      subHit = detect({ url: d.url, contentType: ct });
      if (subHit) break;
    }
  }
  const sniff = !playlist && !media && !subHit && shouldSniff(d.url, ct, size, d.type);
  let tabId = d.tabId;
  if (tabId < 0) {
    if (!(playlist || media || subHit || sniff)) return;
    tabId = await resolveTab(d);
  }
  if (tabId < 0) return;
  if (!/^image\//i.test(ct)) {
    add2(tabId, {
      url: d.url,
      type: d.type,
      ct,
      size,
      status: d.statusCode,
      ts: Date.now(),
      referer: d.documentUrl || (d.initiator ? d.initiator + "/" : ""),
      origin: d.initiator && d.initiator !== "null" ? d.initiator : "",
      headers: reqHeaders.get(d.requestId) || null
    });
  }
  if (playlist) return handlePlaylist(d, tabId);
  if (media) {
    const key = tabId + "|" + dedupeKey(d.url);
    if (seen.has(key)) return;
    seen.add(key);
    return void register(tabId, { ...baseItem(d, d.url), id: hash(dedupeKey(d.url)), type: "video", ...media, size, source: "direct" });
  }
  if (subHit) {
    const key = tabId + "|" + d.url;
    if (seen.has(key)) return;
    seen.add(key);
    const item = { ...baseItem(d, d.url), id: hash(d.url), type: "subtitle", kind: "file", source: subHit.source, format: subHit.format };
    if (subHit.verified) return void register(tabId, item);
    try {
      const text = await fetchText(d.url, { referer: item.referer, origin: item.origin, headers: item.headers, maxBytes: 2e6 });
      const format = sniffFormat(text);
      if (format) register(tabId, { ...item, format });
    } catch {
    }
    return;
  }
  if (sniff) {
    const key = tabId + "|" + d.url;
    const n = sniffCount.get(tabId) || 0;
    if (seen.has(key) || n >= MAX_SNIFFS) return;
    seen.add(key);
    sniffCount.set(tabId, n + 1);
    const b = baseItem(d, d.url);
    try {
      const text = await fetchText(d.url, { referer: b.referer, origin: b.origin, headers: b.headers, maxBytes: 3e5 });
      if (text.trimStart().startsWith("#EXTM3U")) {
        seen.delete(key);
        return handlePlaylist(d, tabId, text);
      }
      if (true) {
        const format = sniffFormat(text);
        if (format) register(tabId, { ...b, id: hash(d.url), type: "subtitle", kind: "file", source: "sniffed", format });
      }
    } catch {
    }
  }
}
async function handlePlaylist(d, tabId, given, force = false) {
  const key = tabId + "|" + d.url;
  if (seen.has(key)) return;
  seen.add(key);
  const base = baseItem(d, d.url);
  const id = hash(d.url);
  const early = { ...base, id, type: "video", kind: "hls", format: "hls", media: "video", variants: [], source: "hls-url" };
  const wasVariant = variantSeen.has(key) && !force;
  if (given == null && !wasVariant) await register(tabId, early);
  let text = given;
  if (text == null) {
    try {
      text = await fetchText(d.url, { referer: base.referer, origin: base.origin, headers: base.headers, maxBytes: 2e6 });
    } catch {
      return;
    }
  }
  if (!text.trimStart().startsWith("#EXTM3U")) {
    await drop(tabId, id);
    return;
  }
  const pl = parseM3u8(text, d.url);
  if (pl.isMaster) {
    if (true) {
      for (const t of pl.subtitles) {
        register(tabId, {
          ...baseItem(d, t.url),
          id: hash(t.url),
          type: "subtitle",
          kind: "hls",
          source: "hls-master",
          format: "vtt",
          label: t.name,
          lang: t.lang || guessLang(t.url)
        });
      }
    }
    const variants = sortVariants(pl.variants).map((v) => ({
      url: v.url,
      label: qualityLabel(v),
      separateAudio: !!(v.audioGroup && pl.audio.some((a) => a.groupId === v.audioGroup && a.url))
    }));
    for (const v of pl.variants) {
      variantSeen.add(tabId + "|" + v.url);
      await drop(tabId, hash(v.url));
    }
    for (const a of pl.audio) if (a.url) variantSeen.add(tabId + "|" + a.url);
    await drop(tabId, id);
    if (variants.length) await register(tabId, { ...early, variants, source: "hls-master" });
    updateBadge(tabId);
    return;
  }
  if (pl.isSubtitleMedia) {
    await drop(tabId, id);
    if (true) register(tabId, { ...base, id, type: "subtitle", kind: "hls", source: "hls-playlist", format: "vtt" });
    updateBadge(tabId);
    return;
  }
  if (wasVariant || variantSeen.has(key) && !force || !pl.segments.length) {
    await drop(tabId, id);
    updateBadge(tabId);
    return;
  }
  await drop(tabId, id);
  await register(tabId, {
    ...early,
    source: "hls-media",
    duration: Math.round(pl.duration),
    segments: pl.segments.length,
    hlsKind: pl.kind,
    enc: pl.keys[0]?.method || "",
    live: !pl.endList && !pl.vod
  });
}
chrome.webRequest.onBeforeSendHeaders.addListener(
  (d) => {
    const h = pickHeaders(d.requestHeaders);
    if (!h) return;
    reqHeaders.set(d.requestId, h);
    if (reqHeaders.size > 400) reqHeaders.delete(reqHeaders.keys().next().value);
  },
  { urls: ["<all_urls>"] },
  ["requestHeaders", "extraHeaders"]
);
chrome.webRequest.onHeadersReceived.addListener(
  (d) => {
    onHeaders(d).catch(() => {
    });
  },
  { urls: ["<all_urls>"] },
  ["responseHeaders"]
);
chrome.webNavigation.onCommitted.addListener(async (d) => {
  if (d.frameId !== 0) return;
  for (const set of [seen, variantSeen]) for (const k of [...set]) if (k.startsWith(d.tabId + "|")) set.delete(k);
  sniffCount.delete(d.tabId);
  await clear(d.tabId);
  await clear2(d.tabId);
  updateBadge(d.tabId);
});
chrome.tabs.onRemoved.addListener((tabId) => {
  clear(tabId);
  clear2(tabId);
});
chrome.downloads.onChanged.addListener((delta) => {
  onDownloadChanged(delta).catch(() => {
  });
});
recover().catch(() => {
});
async function grabFromPlayers(tabId) {
  const frames = await chrome.webNavigation.getAllFrames({ tabId }) || [{ frameId: 0 }];
  let added = 0;
  for (const f of frames) {
    let tracks;
    try {
      tracks = await chrome.tabs.sendMessage(tabId, { type: "grab-texttracks" }, { frameId: f.frameId });
    } catch {
      continue;
    }
    for (const t of tracks || []) {
      if (!t.text || t.text.length > MAX_INLINE) continue;
      if (await register(tabId, {
        id: hash(t.text),
        type: "subtitle",
        kind: "inline",
        source: "player",
        format: "vtt",
        text: t.text,
        label: t.label || "",
        lang: t.lang || "",
        url: "",
        ts: Date.now()
      })) added++;
    }
  }
  return added;
}
async function addManual(tabId, url) {
  const entry = (await list2(tabId)).find((e) => e.url === url) || {};
  const d = { url, documentUrl: entry.referer, initiator: entry.origin, headers: entry.headers };
  const looksMedia = /^(video|audio)\//i.test(entry.ct || "") || entry.size && entry.size > 2e6;
  if (!looksMedia) {
    try {
      const text = await fetchText(url, { referer: entry.referer, origin: entry.origin, headers: entry.headers, maxBytes: 2e6 });
      if (text.trimStart().startsWith("#EXTM3U")) {
        seen.delete(tabId + "|" + url);
        await drop(tabId, hash(url));
        await handlePlaylist(d, tabId, text, true);
        return { added: "hls" };
      }
      const format2 = true ? sniffFormat(text) : null;
      if (format2) {
        await register(tabId, { ...baseItem(d, url), id: hash(url), type: "subtitle", kind: "file", source: "manual", format: format2 });
        return { added: "subtitle" };
      }
    } catch {
    }
  }
  const ext = (() => {
    try {
      return new URL(url).pathname.split(".").pop().toLowerCase();
    } catch {
      return "";
    }
  })();
  const format = /^[a-z0-9]{2,4}$/.test(ext) ? ext : "mp4";
  await register(tabId, {
    ...baseItem(d, url),
    id: hash(dedupeKey(url)),
    type: "video",
    kind: "file",
    format,
    media: /^audio\//i.test(entry.ct || "") ? "audio" : "video",
    size: entry.size || 0,
    source: "manual"
  });
  return { added: "file" };
}
async function handle(msg, sender) {
  if (msg.target === "background") return onOffscreenMessage(msg);
  if (msg.target === "offscreen") return;
  switch (msg.type) {
    case "track": {
      if (false) return;
      const tabId = sender.tab?.id;
      if (tabId == null) return;
      const base = {
        id: hash(msg.url || msg.text),
        type: "subtitle",
        source: "track-element",
        format: msg.format || "vtt",
        label: msg.label || "",
        lang: msg.lang || "",
        ts: Date.now(),
        referer: sender.tab.url || "",
        origin: sender.origin || ""
      };
      if (msg.text) await register(tabId, { ...base, kind: "inline", text: msg.text, url: "" });
      else await register(tabId, { ...base, kind: "file", url: msg.url, lang: msg.lang || guessLang(msg.url) });
      return;
    }
    case "list":
      return {
        items: (await list(msg.tabId)).map(({ text, ...rest }) => ({ ...rest, size: rest.size || text?.length })),
        jobs: await listJobs(msg.tabId)
      };
    case "rec-update": {
      const tabId = sender.tab?.id;
      if (tabId == null) return;
      if (await onUpdate(tabId, sender.frameId ?? 0, msg)) updateBadge(tabId);
      return;
    }
    case "saveRec": {
      const item = await get(msg.tabId, msg.id);
      if (!item || item.kind !== "mse") throw new Error("Recording not found");
      return save(msg.tabId, item, { mode: msg.mode, withSubs: msg.withSubs, options: msg.options || {} });
    }
    case "setRate":
      await setRate(msg.tabId, msg.rate);
      return { ok: true };
    case "requests":
      return (await list2(msg.tabId)).slice(0, 200);
    case "addManual":
      return addManual(msg.tabId, msg.url);
    case "preview": {
      const c = await get(msg.tabId, msg.id);
      if (!c || c.type !== "subtitle") throw new Error("Item not found");
      return (await getSubtitleText(c)).slice(0, 1800);
    }
    case "download": {
      const c = await get(msg.tabId, msg.id);
      if (!c) throw new Error("Item not found");
      const o = msg.options || {};
      await downloadSubtitle(msg.tabId, c, { format: o.format, strip: o.strip, saveAs: o.saveAs, folder: safeFolder(o.folder) });
      return { ok: true };
    }
    case "downloadAllSubs": {
      let done = 0, failed = 0;
      const o = msg.options || {};
      const baseName = await pageBaseName(msg.tabId);
      for (const c of (await list(msg.tabId)).filter((i) => i.type === "subtitle" && matchesLangs(i, o.subLangs))) {
        try {
          await downloadSubtitle(msg.tabId, c, { format: o.format, strip: o.strip, folder: safeFolder(o.folder), baseName });
          done++;
        } catch {
          failed++;
        }
      }
      return { done, failed };
    }
    case "queue": {
      const item = await get(msg.tabId, msg.id);
      if (!item) throw new Error("Item not found");
      const o = msg.options || {};
      const subIds = msg.withSubs ? (await list(msg.tabId)).filter((i) => i.type === "subtitle" && matchesLangs(i, o.subLangs)).map((i) => i.id) : [];
      const id = await enqueue({
        tabId: msg.tabId,
        itemId: item.id,
        mode: msg.mode || "video",
        variantIndex: msg.variantIndex ?? -1,
        container: o.container === "mp4" ? "mp4" : "ts",
        baseName: await pageBaseName(msg.tabId),
        folder: safeFolder(o.folder),
        saveAs: !!o.saveAs,
        subIds,
        subOpts: { format: o.format, strip: o.strip }
      });
      return { id };
    }
    case "scanTabs":
      return scanTabs(msg.windowId, msg.scope);
    case "queueTabs":
      return queueTabs(msg);
    case "batchStatus":
      return batchStatus();
    case "cancelBatch":
      await cancelBatch(msg.batchId);
      return { ok: true };
    case "cancel":
      await cancel(msg.jobId);
      return { ok: true };
    case "grab":
      return true ? { added: await grabFromPlayers(msg.tabId) } : { added: 0 };
    case "clear":
      await clear(msg.tabId);
      await clear2(msg.tabId);
      updateBadge(msg.tabId);
      return { ok: true };
  }
}
chrome.runtime.onMessage.addListener((msg, sender, respond) => {
  if (msg?.target === "offscreen") return;
  handle(msg, sender).then(respond).catch((e) => respond({ error: e.message || String(e) }));
  return true;
});
})();
