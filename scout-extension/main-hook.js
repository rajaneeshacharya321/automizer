// Runs in the PAGE's own JS world so it can see the page's fetch/XHR calls.
// It only observes and forwards (via postMessage -> content.js); it never changes a request.
(() => {
  if (window.top !== window || window.__scoutHooked) return;
  window.__scoutHooked = true;
  const MAX = 300 * 1024;
  let lastTyping = 0;
  addEventListener("input", () => { lastTyping = Date.now(); }, true);

  const SKIP_URL = /\.(png|jpe?g|gif|webp|avif|svg|ico|css|woff2?|ttf|otf|mp4|webm|ts|m3u8|map)(\?|#|$)/i;
  const SKIP_HOST = /google|doubleclick|googletag|facebook|twitter|cloudflareinsights|gstatic|analytics|adsystem|adservice|histats|clarity\.ms|disqus|gravatar|yandex|statcounter|onesignal|pushengage|hotjar|sentry|bing\.com|cdn-cgi/i;
  const SECRET = /((?:pass(?:word)?|pwd|secret|auth\w*|session\w*|cookie|token)[^=&:"']*["']?\s*[=:]\s*["']?)[^&"',}\s]+/gi;
  const redact = (s) => String(s).replace(SECRET, "$1[redacted]");
  const redactUrl = (u) => String(u).replace(/([?&][^=&#]*(?:pass|pwd|secret|auth|session|cookie|token)[^=&#]*=)[^&#]*/gi, "$1[redacted]");

  const post = (o) => { try { window.postMessage({ __scout: 1, ...o }, "*"); } catch (e) {} };
  const abs = (u) => { try { return new URL(u, location.href).href; } catch (e) { return String(u); } };

  function bodyToString(b) {
    try {
      if (b == null) return "";
      if (typeof b === "string") return b;
      if (b instanceof URLSearchParams) return b.toString();
      if (typeof FormData !== "undefined" && b instanceof FormData) {
        const p = []; for (const [k, v] of b.entries()) p.push(k + "=" + (typeof v === "string" ? v : "[file]")); return p.join("&");
      }
      return "[binary]";
    } catch (e) { return ""; }
  }

  function report(method, url, reqBody, status, ct, text) {
    let host = ""; try { host = new URL(url).hostname; } catch (e) {}
    if (SKIP_URL.test(url) || SKIP_HOST.test(host)) return;
    post({
      kind: "req", method: String(method || "GET").toUpperCase(), url: redactUrl(url),
      reqBody: redact(bodyToString(reqBody)).slice(0, 20000),
      status, ct: ct || "", body: typeof text === "string" ? text.slice(0, MAX) : "",
      truncated: typeof text === "string" && text.length > MAX,
      typing: Date.now() - lastTyping < 4000, pageUrl: redactUrl(location.href), t: Date.now(),
    });
  }

  const _fetch = window.fetch;
  if (_fetch) {
    window.fetch = function (input, init) {
      const p = _fetch.apply(this, arguments);
      try {
        const method = (init && init.method) || (input && input.method) || "GET";
        const url = abs(typeof input === "string" || input instanceof URL ? input : input.url);
        const body = init && init.body;
        p.then((res) => {
          try {
            const ct = res.headers.get("content-type") || "";
            if (/json|html|text|xml|javascript/i.test(ct)) {
              res.clone().text().then((t) => report(method, url, body, res.status, ct, t)).catch(() => {});
            } else report(method, url, body, res.status, ct, "");
          } catch (e) {}
        }).catch(() => {});
      } catch (e) {}
      return p;
    };
  }

  const XO = XMLHttpRequest.prototype.open, XS = XMLHttpRequest.prototype.send;
  XMLHttpRequest.prototype.open = function (m, u) { this.__s = { method: m, url: abs(u) }; return XO.apply(this, arguments); };
  XMLHttpRequest.prototype.send = function (body) {
    try {
      const s = this.__s; if (s) {
        s.body = body;
        this.addEventListener("loadend", () => {
          try {
            const ct = this.getResponseHeader("content-type") || "";
            let text = "";
            if (this.responseType === "" || this.responseType === "text") text = this.responseText;
            else if (this.responseType === "json") text = JSON.stringify(this.response);
            report(s.method, s.url, s.body, this.status, ct, text);
          } catch (e) {}
        });
      }
    } catch (e) {}
    return XS.apply(this, arguments);
  };

  for (const fn of ["pushState", "replaceState"]) {
    const o = history[fn];
    history[fn] = function () { const r = o.apply(this, arguments); post({ kind: "nav", url: location.href }); return r; };
  }
})();
