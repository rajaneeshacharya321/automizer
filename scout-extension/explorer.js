// Auto-explorer: once a manga-like site has been recorded, it visits the pages a scraper needs
// (page 2, load-more, search + live search, several manga, first/middle/last chapters, genres,
// archive/sort) on its own, in background tabs of YOUR browser (so Cloudflare etc. just work).
// Same-origin only, polite delays, a fixed small budget per site.
const BAD = /(login|log-in|signin|sign-in|register|signup|account|profile|wp-admin|wp-login|logout|checkout|password)/i;
const bad = (u) => { try { return BAD.test(new URL(u).pathname); } catch (e) { return true; } };
const word = (t) => ((t || "").match(/[A-Za-z]{4,}/) || [""])[0].toLowerCase();

export async function explore(domain, D) {
  const log = [];
  const S = async (name, fn) => {
    try { log.push({ step: name, ok: true, detail: await fn() }); }
    catch (e) { log.push({ step: name, ok: false, detail: String((e && e.message) || e) }); }
    await D.persistLog(domain, log);
    await D.sleep(700 + Math.random() * 900);
  };
  const dom0 = await D.getDomain(domain);
  const homeUrl = (dom0.explore && dom0.explore.homeUrl) || "https://" + domain + "/";
  const origin = new URL(homeUrl).origin;
  const parsedOf = async (r, u) => r.parsed || (await D.parse(r.rec.html || r.rec.renderedHtml, u));

  const home = await D.recordFetched(domain, homeUrl, "home");
  const hp = await parsedOf(home, homeUrl);
  if (!hp) { log.push({ step: "home", ok: false, detail: "could not read the home page" }); return log; }
  log.push({ step: "home", ok: true, detail: { url: homeUrl, cards: hp.cards.length, genres: hp.genres.length, searchForms: hp.forms.length, nextLink: hp.next, loadMoreButtonInStaticHtml: hp.loadMore } });

  // 1. pagination: does /page/2/ (or the site's own "next" link) really give a different list?
  await S("home-page-2", async () => {
    const base = homeUrl.endsWith("/") ? homeUrl : homeUrl + "/";
    const tried = [];
    for (const u of [...new Set([hp.next, base + "page/2/", origin + "/page/2/"].filter(Boolean))]) {
      const r = await D.recordFetched(domain, u, "home-page-2");
      const p = await parsedOf(r, u);
      const hrefs = new Set((p ? p.cards : []).map((c) => c.href)), homeHrefs = new Set(hp.cards.map((c) => c.href));
      const overlap = [...hrefs].filter((h) => homeHrefs.has(h)).length;
      tried.push({ url: u, status: r.rec.http && r.rec.http.status, cards: hrefs.size, overlapWithHome: overlap });
      if (hrefs.size && overlap < hrefs.size) return { pageNWorks: true, tried };
    }
    return { pageNWorks: false, tried };
  });

  // 2. load-more / infinite scroll + live search, in one real tab
  const q = word((hp.cards[1] || hp.cards[0] || {}).title) || "manga";
  await S("load-more+live-search", () => D.withTab(homeUrl, async (tabId) => {
    const r0 = await D.reqCount(domain);
    const lm = await D.send(tabId, { type: "exploreAction", action: "clickLoadMore" });
    if (!lm || !lm.found) await D.send(tabId, { type: "exploreAction", action: "scrollBottom" });
    await D.sleep(1200); const r1 = await D.reqCount(domain);
    const ty = await D.send(tabId, { type: "exploreAction", action: "typeSearch", text: q.slice(0, 5) });
    await D.sleep(1500); const r2 = await D.reqCount(domain);
    return { loadMoreButton: lm, scrolledInstead: !(lm && lm.found), ajaxCallsFromLoadMore: r1 - r0, searchBox: ty, typed: q.slice(0, 5), ajaxCallsFromTyping: r2 - r1 };
  }));

  // 3. search results page + page 2
  await S("search-results", async () => {
    const f = hp.forms.find((x) => x.method === "get");
    let url;
    if (f) { const u = new URL(f.action); u.search = ""; for (const [k, v] of Object.entries(f.hidden)) u.searchParams.set(k, v); u.searchParams.set(f.qName, q); url = u.href; }
    else url = origin + "/?s=" + encodeURIComponent(q) + "&post_type=wp-manga";
    const r = await D.recordFetched(domain, url, "search-results");
    const p = await parsedOf(r, url);
    const out = { url, formUsed: !!f, status: r.rec.http && r.rec.http.status, results: p ? p.cards.length : 0 };
    const u2 = new URL(url); u2.pathname = u2.pathname.replace(/\/$/, "") + "/page/2/";
    const r2 = await D.recordFetched(domain, u2.href, "search-page-2");
    const p2 = await parsedOf(r2, u2.href);
    out.page2 = { url: u2.href, status: r2.rec.http && r2.rec.http.status, results: p2 ? p2.cards.length : 0 };
    return out;
  });

  // 4. a few manga detail pages (real tab: chapter lists usually arrive by ajax)
  const infos = [];
  await S("manga-pages", async () => {
    const picks = [0, 3, 7].map((i) => hp.cards[i]).filter(Boolean).filter((c, i, a) => a.findIndex((x) => x.href === c.href) === i && !bad(c.href));
    for (const c of picks) {
      const got = await D.withTab(c.href, async (tabId) => {
        await D.sleep(2500);
        let links = await D.send(tabId, { type: "exploreAction", action: "getLinks" });
        if (!links || !links.chapters.length) { await D.sleep(3000); links = await D.send(tabId, { type: "exploreAction", action: "getLinks" }); }
        return { links, rendered: await D.rendered(tabId) };
      });
      await D.recordFetched(domain, c.href, "manga-detail", { rendered: got.rendered });
      const l = got.links || {};
      infos.push({ url: c.href, chapters: l.chapters || [], genres: l.genres || [], archives: l.archives || [] });
      await D.sleep(800);
    }
    return infos.map((m) => ({ url: m.url, chapters: m.chapters.length }));
  });

  // 5. chapters: first (real tab, scrolled), middle, last, and one of another manga
  await S("chapters", async () => {
    const best = [...infos].sort((a, b) => b.chapters.length - a.chapters.length)[0];
    if (!best || !best.chapters.length) throw new Error("no chapter links found on any manga page");
    const num = best.chapters.filter((c) => c.num != null).sort((a, b) => a.num - b.num);
    const list = num.length ? num : best.chapters;
    const first = list[0], last = list[list.length - 1], mid = list[Math.floor(list.length / 2)];
    const out = { manga: best.url, chapterCount: best.chapters.length, first: first.href };
    const rendered = await D.withTab(first.href, async (tabId) => {
      await D.send(tabId, { type: "exploreAction", action: "scrollBottom" });
      await D.sleep(1500); return D.rendered(tabId);
    });
    await D.recordFetched(domain, first.href, "chapter-first", { rendered });
    for (const [role, c] of [["chapter-mid", mid], ["chapter-last", last]]) {
      if (c && c.href !== first.href && c.href !== out["chapter-mid"]) { await D.recordFetched(domain, c.href, role); out[role] = c.href; await D.sleep(700); }
    }
    const other = infos.find((m) => m.url !== best.url && m.chapters.length);
    if (other) { const o = other.chapters.filter((x) => x.num != null).sort((a, b) => a.num - b.num)[0] || other.chapters[0]; await D.recordFetched(domain, o.href, "chapter-other"); out.other = o.href; }
    return out;
  });

  // 6. genres / tags (+ page 2 of one)
  await S("genres", async () => {
    const all = [...hp.genres, ...infos.flatMap((m) => m.genres)];
    const uniq = [...new Map(all.map((g) => [g.href, g])).values()].filter((g) => !bad(g.href)).slice(0, 2);
    if (!uniq.length) throw new Error("no genre/tag links found");
    const out = [];
    for (const g of uniq) {
      const r = await D.recordFetched(domain, g.href, "genre"); const p = await parsedOf(r, g.href);
      out.push({ url: g.href, status: r.rec.http && r.rec.http.status, items: p ? p.cards.length : 0 }); await D.sleep(700);
    }
    const g2 = uniq[0].href.replace(/\/?(\?.*)?$/, "/") + "page/2/";
    const r2 = await D.recordFetched(domain, g2, "genre-page-2");
    out.push({ url: g2, status: r2.rec.http && r2.rec.http.status });
    return out;
  });

  // 7. archive / sort variants
  await S("archive", async () => {
    let base = [...hp.archives, ...infos.flatMap((m) => m.archives)][0]?.href;
    if (!base && infos[0]) { const seg = new URL(infos[0].url).pathname.split("/").filter(Boolean)[0]; if (seg) base = origin + "/" + seg + "/"; }
    if (!base) throw new Error("no archive/listing page found");
    const out = [];
    for (const [role, suffix] of [["archive", ""], ["archive-latest", "?m_orderby=latest"], ["archive-views", "?m_orderby=views"]]) {
      const u = base + suffix; const r = await D.recordFetched(domain, u, role); const p = await parsedOf(r, u);
      out.push({ url: u, status: r.rec.http && r.rec.http.status, items: p ? p.cards.length : 0 }); await D.sleep(700);
    }
    return out;
  });
  return log;
}
