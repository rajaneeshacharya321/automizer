// Isolated-world content script: inspects the page (structure only), relays the page's
// ajax calls to the background, and answers "give me the rendered HTML" when asked.
(() => {
  if (window.top !== window || window.__scoutContent) return;
  window.__scoutContent = true;

  const send = (m) => { try { return chrome.runtime.sendMessage(m).catch(() => {}); } catch (e) {} };

  addEventListener("message", (e) => {
    if (e.source !== window || !e.data || e.data.__scout !== 1) return;
    if (e.data.kind === "req") { const { __scout, kind, ...req } = e.data; send({ type: "req", req }); }
    else if (e.data.kind === "nav") schedule(1200);
  });

  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  async function explore(m) {
    const X = globalThis.ScoutExtract;
    if (m.action === "getLinks") {
      const a = X.analyze(document, location.href);
      return { cards: a.cards.slice(0, 40), chapters: a.chapters, genres: a.genres.slice(0, 24), archives: a.archives, forms: a.forms, next: a.next, loadMore: a.loadMore };
    }
    if (m.action === "clickLoadMore") {
      const el = X.findLoadMore(document, true);
      if (!el) return { found: false };
      const before = document.querySelectorAll("a[href]").length;
      el.scrollIntoView({ block: "center" }); await sleep(400); el.click(); await sleep(3000);
      return { found: true, tag: el.tagName, id: el.id || "", cls: String(el.className).slice(0, 80), text: (el.textContent || "").trim().slice(0, 30), linksBefore: before, linksAfter: document.querySelectorAll("a[href]").length };
    }
    if (m.action === "scrollBottom") {
      for (let i = 0; i < 6; i++) { window.scrollTo(0, document.body.scrollHeight); await sleep(700); }
      return { height: document.body.scrollHeight };
    }
    if (m.action === "typeSearch") {
      const cands = [...document.querySelectorAll("input[type=search], input[name=s], input[name=q], input[name=title], input[placeholder*=earch i]")].filter((i) => i.type !== "hidden");
      const inp = cands.find((i) => i.getClientRects().length) || cands[0];
      if (!inp) return { found: false };
      inp.focus();
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
      let v = "";
      for (const ch of m.text) { v += ch; setter.call(inp, v); inp.dispatchEvent(new Event("input", { bubbles: true })); inp.dispatchEvent(new KeyboardEvent("keyup", { bubbles: true, key: ch })); await sleep(350); }
      await sleep(2200);
      return { found: true, name: inp.name || "", id: inp.id || "", typed: v };
    }
    return null;
  }
  chrome.runtime.onMessage.addListener((m, s, reply) => {
    if (!m) return;
    if (m.type === "getRendered") { reply({ html: document.documentElement.outerHTML.slice(0, 3000000) }); }
    else if (m.type === "exploreAction") { explore(m).then(reply).catch((e) => reply({ error: String(e) })); return true; }
  });

  const ENGINE_SEL = {
    madara: ["body.wp-manga", ".wp-manga-chapter", "#manga-chapters-holder", ".c-tabs-item", ".page-item-detail", ".reading-content", ".page-break", "#chapter-protector-data", ".manga-title-badges"],
    mangareader: [".listupd .bs .bsx", "#chapterlist", "#readerarea", ".postbody", ".ts-post-image", ".bixbox"],
    madtheme: [".book-detail", "#chapter-list", ".book-item"],
    wpcomics: [".items .item", ".list-chapter", ".reading-detail"],
    foolslide: [".reader .gbutton", "#page .inner"],
  };
  const CH = /(chapter|chap|ch|episode|ep)[\s._-]*\d+/i;
  const QKEYS = ["s", "q", "query", "keyword", "search", "title", "key", "term"];

  const attrs = (img) => ({
    src: img.getAttribute("src"), dataSrc: img.getAttribute("data-src"), dataLazySrc: img.getAttribute("data-lazy-src"),
    dataOriginal: img.getAttribute("data-original"), srcset: img.getAttribute("srcset"), dataSrcset: img.getAttribute("data-srcset"),
    alt: (img.getAttribute("alt") || "").slice(0, 80), cls: (img.className || "").toString().slice(0, 80),
  });
  const path = (el, d = 3) => {
    const out = []; for (let n = el; n && n.tagName && out.length < d; n = n.parentElement) {
      out.unshift(n.tagName.toLowerCase() + (n.className && typeof n.className === "string" ? "." + n.className.trim().split(/\s+/).slice(0, 2).join(".") : ""));
    } return out.join(" > ");
  };

  function analyze() {
    const d = document, origin = location.origin;
    const anchors = [...d.querySelectorAll("a[href]")];
    const imgs = [...d.images];
    const big = imgs.filter((i) => { const r = i.getBoundingClientRect(); return r.width >= 300 || Number(i.getAttribute("width")) >= 400 || i.naturalWidth >= 400; });
    const chapterLinks = anchors.filter((a) => CH.test(a.textContent || "") || CH.test(a.getAttribute("href") || ""));
    const cardAnchors = anchors.filter((a) => a.querySelector("img") && (a.href || "").startsWith(origin));
    const groups = new Map();
    for (const a of cardAnchors) { const p = a.parentElement; const k = p ? p.tagName + "." + (p.className || "") : "x"; (groups.get(k) || groups.set(k, []).get(k)).push(a); }
    let cards = []; for (const g of groups.values()) if (g.length > cards.length) cards = g;

    const dom = {};
    for (const [eng, sels] of Object.entries(ENGINE_SEL)) dom[eng] = sels.filter((s) => { try { return d.querySelector(s); } catch (e) { return false; } }).length;
    if ([...d.scripts].some((s) => !s.src && /ts_reader\.run/.test(s.textContent))) dom.mangareader = (dom.mangareader || 0) + 2;

    const forms = [...d.forms].map((f) => ({
      action: f.getAttribute("action") || "", method: (f.method || "get").toLowerCase(),
      inputs: [...f.elements].filter((e) => e.name).map((e) => e.name + ":" + (e.type || e.tagName.toLowerCase())).slice(0, 12),
    })).filter((f) => f.inputs.some((i) => /^(s|q|search|keyword|query|title)\b|:search/.test(i))).slice(0, 4);

    const features = {
      url: location.href, title: d.title.slice(0, 200), lang: d.documentElement.lang || "",
      generator: d.querySelector("meta[name=generator]")?.content || "",
      bodyClass: (d.body && d.body.className || "").toString().slice(0, 300),
      counts: { imgs: imgs.length, bigImgs: big.length, anchors: anchors.length, chapterLinks: chapterLinks.length, cards: cards.length },
      dom, forms,
      cardSamples: cards.slice(0, 4).map((a) => { const im = a.querySelector("img"); return { href: a.getAttribute("href"), text: (a.textContent || a.title || "").trim().slice(0, 80), img: attrs(im), path: path(a) }; }),
      readerSamples: big.slice(0, 6).map((i) => ({ img: attrs(i), path: path(i) })),
      chapterSamples: chapterLinks.slice(0, 5).map((a) => ({ href: a.getAttribute("href"), text: (a.textContent || "").trim().slice(0, 60), path: path(a) })),
      searchInputs: [...d.querySelectorAll("input[type=search], input[name=s], input[name=q]")].length,
      renderedLen: d.documentElement.outerHTML.length,
    };

    const u = new URL(location.href);
    const P = u.pathname;
    const hasQ = QKEYS.some((k) => u.searchParams.has(k)) || /\/search\b/i.test(P);
    const isHomePath = /^\/(home|index\.\w+)?\/?$/.test(P) || /^\/(home\/)?page\/\d+\/?$/.test(P);
    const chapterUrl = /(^|\/)(chapter|chap|ch|episode|ep)[-_]?\d/i.test(P);
    const holder = !!d.querySelector("#manga-chapters-holder, .wp-manga-chapter, #chapterlist, .eplister, .chapter-list li");
    let type = "other";
    if (hasQ) type = "search";
    else if ((chapterUrl && features.counts.bigImgs >= 1) || (features.counts.bigImgs >= 3 && features.counts.cards < 8 && features.counts.chapterLinks < 40 && !isHomePath)) type = "chapter";
    else if (isHomePath) type = "home";
    else if (holder || features.counts.chapterLinks >= 5) type = "manga";
    else if (features.counts.cards >= 8) type = "listing";

    const urlHint = /manga|manhwa|manhua|webtoon|comic|scan|toon|chapter/i.test(location.hostname + location.pathname);
    const mangaLike = Object.values(dom).some((n) => n >= 2) || features.counts.chapterLinks >= 5 ||
      (features.counts.bigImgs >= 3 && urlHint) || (features.counts.cards >= 8 && urlHint);
    return { features, pageType: type, mangaLike };
  }

  let timer = null, lastSig = "";
  function schedule(ms) { clearTimeout(timer); timer = setTimeout(run, ms); }
  async function run() {
    try {
      const a = analyze();
      const sig = location.href + JSON.stringify(a.features.counts) + a.pageType;
      if (sig === lastSig) return;
      lastSig = sig;
      send({ type: "page", ...a });
    } catch (e) {}
  }
  if (document.readyState === "complete") schedule(1500); else addEventListener("load", () => schedule(1500));
  addEventListener("scroll", () => schedule(2500), { passive: true });
  addEventListener("popstate", () => schedule(1200));
  addEventListener("hashchange", () => schedule(1200));
})();
