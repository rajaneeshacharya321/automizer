// Shared page-structure extractor. Loaded as a classic script by content.js (live page)
// and by offscreen.html (to parse raw HTML in the background). Structure only, no side effects.
(function (g) {
  const CH = /(chapter|chap|ch|episode|ep)[\s._-]*\d+/i;
  const CH_URL = /^(chapter|chap|ch|episode|ep)[-_ ]?\d/i;
  // genre/tag archives: /genre/x/, /manga-genre/x/, /comic-genre/x/, /manhua-genre/x/, /manga-tag/x/, /category/x/ ...
  const GENRE = /\/(?:[a-z0-9_]+-)?(?:genres?|tags?|categor(?:y|ies))\/[^\/?#]+\/?$/i;
  // a path segment that is only a chapter number (chapter-5, ch-12-5), or one that ends in one (my-series-chapter-5)
  const CH_TAIL = /^(?:chapter|chap|ch|episode|ep)[-_ ]?\d+(?:[._-]\d+)*$/i;
  const CH_END = /(?:^|[-_])(?:chapter|chap|ch|episode|ep)[-_]?\d+(?:[._-]\d+)*$/i;
  const ARCHIVE = /^\/(manga|mangas|series|comic|comics|title|titles|webtoon|webtoons|manhwa|manhua|manga-list|list|library|browse)\/?$/i;
  const LM_TEXT = /^(load more|show more|view more|see more|more|load next|older posts|next page)\b/i;
  const LM_ATTR = /load[-_ ]?more|loadmore|navigation-ajax|btn-more|more-btn/i;
  const abs = (u, b) => { try { return new URL(u, b).href; } catch (e) { return null; } };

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

  function findLoadMore(doc, live) {
    const els = [...doc.querySelectorAll("a, button, div, span, li")];
    for (const el of els) {
      if (live && el.getClientRects && !el.getClientRects().length) continue;
      const text = (el.textContent || "").trim();
      const idc = (el.id || "") + " " + (typeof el.className === "string" ? el.className : "");
      const leaf = el.children.length <= 1;
      if ((LM_ATTR.test(idc) && text.length < 40) || (leaf && text.length < 24 && LM_TEXT.test(text))) return el.querySelector("a,button") || el;
    }
    return null;
  }

  function analyze(doc, base) {
    const origin = new URL(base).origin;
    const same = (h) => h && h.startsWith(origin);
    const anchors = [...doc.querySelectorAll("a[href]")];

    // The cards are the covers of the MAIN list: the biggest group of picture links that share a parent. Two things must not win that vote:
    // the logo (it links to the site root, which is no series) and a sidebar / "popular" / slider strip, which on manhwatop holds MORE covers
    // (18) than the list of the page itself (12) but is not the list. A cover inside such a strip counts a tenth: still used when nothing else
    // is there (a manga detail page lists only "related" covers), never preferred over a real list.
    const rootLink = (h) => { try { return new URL(h).pathname.replace(/\/+$/, "") === ""; } catch (e) { return true; } };
    const SIDE_CLS = /(?:^|\s)(?:widget(?:[-_]\S*)?|c-sidebar|sidebar\S*|popular\S*|trending\S*|slider\S*|carousel\S*|swiper\S*|recommend\S*|related\S*)(?=\s|$)/i;
    const aside = (el) => {
      for (let n = el, i = 0; n && n.tagName && i < 8; n = n.parentElement, i++) {
        if (/^(aside|footer|nav|header)$/i.test(n.tagName) || SIDE_CLS.test(typeof n.className === "string" ? n.className : "") || /sidebar/i.test(n.id || "")) return true;
      }
      return false;
    };
    const groups = new Map();
    for (const a of anchors) {
      const href = abs(a.getAttribute("href"), base);
      if (!same(href) || rootLink(href) || !a.querySelector("img")) continue;
      const p = a.parentElement, k = p ? p.tagName + "." + (p.className || "") : "x";
      (groups.get(k) || groups.set(k, []).get(k)).push({ a, href });
    }
    let best = [], bestScore = 0;
    for (const gr of groups.values()) { const s = gr.length * (aside(gr[0].a) ? 0.1 : 1); if (s > bestScore) { best = gr; bestScore = s; } }

    // A card's picture often links to the LATEST CHAPTER (mangatop: /series/<slug>/chapter-839/), not to the series page. The card's own title
    // link, or else the picture link with its chapter tail cut off, is the series page, which is what a scraper needs.
    const lastSeg = (p) => p.replace(/\/+$/, "").split("/").pop() || "";
    const chapterish = (h) => CH_END.test(lastSeg(new URL(h).pathname));
    const related = (seriesPath, chapterPath) => chapterPath.startsWith(seriesPath + "/") || lastSeg(chapterPath).startsWith(lastSeg(seriesPath) + "-");
    const cardAnchors = new Set(best.map((x) => x.a));
    function seriesLink(a, href) {
      if (!chapterish(href)) return href;
      const cp = new URL(href).pathname;
      let box = a.parentElement;
      for (let i = 0; box && i < 6; i++, box = box.parentElement) {
        let n = 0; for (const x of cardAnchors) if (box.contains(x) && ++n > 1) break;
        if (n > 1) break;                                                // this box already holds the next card
        let pick = "", pickLen = 0;
        for (const t of box.querySelectorAll("a[href]")) {
          const h = abs(t.getAttribute("href"), base);
          if (!same(h) || h === href || chapterish(h)) continue;
          const p = new URL(h).pathname.replace(/\/+$/, "");
          if (!p || ARCHIVE.test(p + "/") || GENRE.test(p + "/") || !related(p, cp)) continue;
          if (p.length > pickLen) { pick = h; pickLen = p.length; }
        }
        if (pick) return pick;
      }
      const segs = cp.split("/").filter(Boolean);
      if (segs.length > 1 && CH_TAIL.test(segs[segs.length - 1])) {
        const u = new URL(href); u.pathname = "/" + segs.slice(0, -1).join("/") + "/"; u.search = ""; u.hash = ""; return u.href;
      }
      return href;
    }

    const seen = new Set(), cards = [];
    for (const { a, href: thumb } of best) {
      const href = seriesLink(a, thumb);
      if (seen.has(href)) continue; seen.add(href);
      const im = a.querySelector("img");
      let title = (a.getAttribute("title") || "").trim();
      if (!title) { const box = a.closest("[class*=item],[class*=card],[class*=post]") || a.parentElement; const h = box && box.querySelector("h1,h2,h3,h4,h5,.post-title,.title"); title = h ? h.textContent.trim() : (im.getAttribute("alt") || a.textContent || "").trim(); }
      cards.push({ href, thumb: href !== thumb ? thumb : undefined, title: title.slice(0, 100), img: attrs(im), path: path(a) });
    }

    const chapters = [], cs = new Set();
    for (const a of anchors) {
      const href = abs(a.getAttribute("href"), base);
      if (!same(href) || cs.has(href)) continue;
      const text = (a.textContent || "").trim();
      const last = new URL(href).pathname.split("/").filter(Boolean).pop() || "";
      if (!(CH.test(text) || CH_URL.test(last))) continue;
      cs.add(href);
      const m = text.match(/(?:chapter|chap|ch|episode|ep)[\s._-]*(\d+(?:[.-]\d+)?)/i) || last.match(/(\d+(?:[.-]\d+)?)/);
      chapters.push({ href, text: text.slice(0, 60), num: m ? parseFloat(m[1].replace("-", ".")) : null });
    }

    const genres = [], gs = new Set(), archives = [], as = new Set();
    for (const a of anchors) {
      const href = abs(a.getAttribute("href"), base); if (!same(href)) continue;
      const p = new URL(href).pathname;
      if (GENRE.test(p) && !gs.has(href)) { gs.add(href); genres.push({ href, text: (a.textContent || "").trim().slice(0, 40) }); }
      if (ARCHIVE.test(p) && !as.has(href)) { as.add(href); archives.push({ href, text: (a.textContent || "").trim().slice(0, 40) }); }
    }

    const forms = [...doc.forms].map((f) => {
      const inputs = [...f.elements].filter((e) => e.name);
      const q = inputs.find((e) => /^(s|q|search|keyword|query|title|key|term)$/i.test(e.name) || e.type === "search");
      if (!q) return null;
      const hidden = {}; inputs.filter((e) => e.type === "hidden" && e !== q && !/\[\]$/.test(e.name)).forEach((e) => (hidden[e.name] = e.value));
      return { action: abs(f.getAttribute("action") || base, base), method: (f.method || "get").toLowerCase(), qName: q.name, hidden, names: inputs.map((e) => e.name + ":" + (e.type || e.tagName.toLowerCase())).slice(0, 12) };
    }).filter(Boolean);

    let next = null;
    const rel = doc.querySelector("link[rel=next]"); if (rel) next = abs(rel.getAttribute("href"), base);
    if (!next) { const a = doc.querySelector("a.nextpostslink, a.next.page-numbers, a[rel=next]"); if (a) next = abs(a.getAttribute("href"), base); }
    if (!next) { const a = anchors.find((x) => /\/page\/2\/?(\?|$)/.test(x.getAttribute("href") || "")); if (a) next = abs(a.getAttribute("href"), base); }

    const rc = doc.querySelector(".reading-content, #readerarea, .chapter-content, #chapter-reader, .reader-area, .container-chapter-reader");
    const rimgs = rc ? [...rc.querySelectorAll("img")] : [...doc.querySelectorAll("img.wp-manga-chapter-img, img.ts-main-image")];
    const lm = findLoadMore(doc, false);
    return {
      title: (doc.title || "").slice(0, 200), cards, chapters, genres, archives, forms, next,
      loadMore: lm ? { tag: lm.tagName, id: lm.id || "", cls: (typeof lm.className === "string" ? lm.className : "").slice(0, 80), text: (lm.textContent || "").trim().slice(0, 30) } : null,
      readerImgs: rimgs.slice(0, 300).map((i) => ({ img: attrs(i), path: path(i) })),
      counts: { imgs: doc.querySelectorAll("img").length, anchors: anchors.length },
    };
  }
  g.ScoutExtract = { analyze, findLoadMore, attrs, path };
})(globalThis);
