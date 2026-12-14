// Turns the raw recorded pages/requests of one site into profile.json + a readable SUMMARY.md
const shape = (name) => (name || "").replace(/[0-9a-f]{8,}/gi, "<hex>").replace(/\d+/g, "<n>");
const base = (u) => { try { return decodeURIComponent(new URL(u, "http://x/").pathname.split("/").pop() || ""); } catch (e) { return String(u || "").split("/").pop(); } };
const pick = (a) => a.dataSrc || a.dataLazySrc || a.dataOriginal || (a.dataSrcset || "").split(" ")[0] || (a.srcset || "").split(" ")[0] || a.src || "";
const attrUsed = (a) => (a.dataSrc ? "data-src" : a.dataLazySrc ? "data-lazy-src" : a.dataOriginal ? "data-original" : a.dataSrcset ? "data-srcset" : a.srcset ? "srcset" : a.src ? "src" : "none");

export function buildProfile(dom, pages, reqs) {
  pages.sort((a, b) => a.t - b.t); reqs.sort((a, b) => a.t - b.t);
  const votes = {};
  for (const p of pages) {
    for (const [k, v] of Object.entries(p.fp && p.fp.engines || {})) votes[k] = (votes[k] || 0) + v;
    for (const [k, v] of Object.entries(p.features.dom || {})) votes[k] = (votes[k] || 0) + v;
  }
  const ranked = Object.entries(votes).filter(([k, v]) => v > 0 && !/^(nextjs|nuxt)$/.test(k)).sort((a, b) => b[1] - a[1]);
  const byType = {};
  pages.forEach((p, i) => { (byType[p.role || p.type] ||= []).push({ n: i + 1, url: p.url, finalUrl: p.finalUrl !== p.url ? p.finalUrl : undefined, status: p.http && p.http.status, title: p.features.title }); });

  const redirects = pages.filter((p) => (p.nav && p.nav.chain && p.nav.chain.length) || (p.http && p.http.redirected) || (p.finalUrl && new URL(p.finalUrl).hostname !== new URL(p.url).hostname))
    .map((p) => ({ url: p.url, chain: p.nav && p.nav.chain, rawFinalUrl: p.finalUrl }));
  const servers = [...new Set(pages.flatMap((p) => [p.http && p.http.server, p.nav && p.nav.headers && p.nav.headers.server]).filter(Boolean))];
  const challenged = pages.some((p) => (p.http && (p.http.cfMitigated || ([403, 503].includes(p.http.status) && p.fp && p.fp.cloudflareChallenge))) || (p.nav && p.nav.headers && p.nav.headers["cf-mitigated"]));
  const tabOnly = pages.filter((p) => p.viaTab).map((p) => p.url);
  const behindCf = servers.some((s) => /cloudflare/i.test(s)) || pages.some((p) => p.nav && p.nav.headers && p.nav.headers["cf-ray"]);

  const searchPages = pages.filter((x) => x.type === "search").map((x) => { const u = new URL(x.url); return { url: x.url, role: x.role, queryParams: [...u.searchParams.keys()], path: u.pathname }; });
  const searchForms = [...new Map(pages.flatMap((p) => p.features.forms || []).map((f) => [JSON.stringify(f), f])).values()];
  const ajax = reqs.filter((r) => !/^image\//.test(r.ct)).map((r) => ({
    n: 0, method: r.method, url: r.url, status: r.status, contentType: r.ct, afterTyping: r.typing || undefined,
    requestFields: r.reqBody ? r.reqBody.split("&").map((x) => x.split("=")[0]).slice(0, 30) : undefined, fromPage: r.pageUrl,
    bodyBytes: (r.body || "").length,
  }));
  ajax.forEach((a, i) => (a.n = i + 1));

  const covers = [], reader = [], attrCount = {};
  for (const p of pages) {
    for (const c of p.features.cardSamples || []) { const u = pick(c.img); if (u) { covers.push({ url: u, alt: c.img.alt, attr: attrUsed(c.img), page: p.type }); attrCount[attrUsed(c.img)] = (attrCount[attrUsed(c.img)] || 0) + 1; } }
    for (const r of p.features.readerSamples || []) { const u = pick(r.img); if (u) { reader.push({ url: u, attr: attrUsed(r.img), container: r.path }); attrCount["reader:" + attrUsed(r.img)] = (attrCount["reader:" + attrUsed(r.img)] || 0) + 1; } }
  }
  const uniq = (a) => [...new Map(a.map((x) => [x.url, x])).values()];
  const naming = (list) => { const m = {}; list.forEach((x) => { const s = shape(base(x.url)); m[s] = (m[s] || 0) + 1; }); return Object.entries(m).sort((a, b) => b[1] - a[1]).slice(0, 8).map(([shapeName, count]) => ({ shape: shapeName, count })); };

  const markers = {}; for (const p of pages) for (const [k, v] of Object.entries(p.fp && p.fp.markers || {})) markers[k] = typeof v === "boolean" ? (markers[k] || v) : (markers[k] || 0) + v;
  return {
    domain: dom.domain, firstSeen: new Date(dom.firstSeen).toISOString(), lastSeen: new Date(dom.lastSeen).toISOString(),
    pagesRecorded: pages.length, requestsRecorded: reqs.length,
    engineGuess: ranked.length ? ranked[0][0] : "unknown", engineVotes: Object.fromEntries(ranked),
    wordpress: { theme: (pages.find((p) => p.fp && p.fp.theme) || {}).fp?.theme || "", generator: (pages.find((p) => p.fp && p.fp.generator) || {}).fp?.generator || "", plugins: [...new Set(pages.flatMap((p) => (p.fp && p.fp.plugins) || []))].slice(0, 30) },
    markers, cloudflare: { behindCloudflare: behindCf, challengeSeen: challenged, pagesThatNeededARealTab: tabOnly }, exploration: dom.explore ? { status: dom.explore.status, steps: dom.explore.log || [] } : null, servers, redirects,
    pageUrlsByType: byType, search: { pages: searchPages, forms: searchForms }, ajaxCalls: ajax,
    images: { attributeUsage: attrCount, coverNameShapes: naming(uniq(covers)), readerNameShapes: naming(uniq(reader)), coverSamples: uniq(covers).slice(0, 15), readerSamples: uniq(reader).slice(0, 15) },
  };
}

export function summary(p) {
  const L = [`# ${p.domain}`, "", `Engine guess: **${p.engineGuess}** (votes: ${JSON.stringify(p.engineVotes)})`,
    `Pages recorded: ${p.pagesRecorded} | ajax/fetch calls: ${p.requestsRecorded}`,
    `Cloudflare: behind=${p.cloudflare.behindCloudflare}, challenge seen=${p.cloudflare.challengeSeen}`, ""];
  if (p.redirects.length) { L.push("## Redirects"); p.redirects.forEach((r) => L.push(`- ${r.url} -> ${(r.chain || []).map((c) => c.to).join(" -> ") || r.rawFinalUrl}`)); L.push(""); }
  L.push("## Pages by type");
  for (const [t, list] of Object.entries(p.pageUrlsByType)) { L.push(`### ${t}`); list.forEach((x) => L.push(`- #${x.n} ${x.url}${x.finalUrl ? " => " + x.finalUrl : ""} (HTTP ${x.status ?? "?"})`)); }
  L.push("", "## Search", ...p.search.pages.map((s) => `- ${s.url}  params: ${s.queryParams.join(", ")}`), ...p.search.forms.map((f) => `- form ${f.method.toUpperCase()} ${f.action || "(same page)"}  fields: ${f.inputs.join(", ")}`));
  L.push("", "## Ajax / fetch calls (bodies in requests/)");
  p.ajaxCalls.forEach((a) => L.push(`- #${a.n} ${a.method} ${a.url} -> ${a.status} ${a.contentType}${a.afterTyping ? "  [fired while typing = live search]" : ""}${a.requestFields ? "  fields: " + a.requestFields.join(",") : ""}`));
  if (p.exploration) { L.push("", `## Auto-exploration (${p.exploration.status})`); p.exploration.steps.forEach((s) => L.push(`- ${s.ok ? "OK  " : "FAIL"} ${s.step}: ${JSON.stringify(s.detail).slice(0, 420)}`)); }
  if (p.cloudflare.pagesThatNeededARealTab.length) L.push("", `Pages that a plain request could not get (read through a real tab): ${p.cloudflare.pagesThatNeededARealTab.length}`);
  L.push("", "## Images", `Attribute usage: ${JSON.stringify(p.images.attributeUsage)}`, `Cover name shapes: ${JSON.stringify(p.images.coverNameShapes)}`, `Reader name shapes: ${JSON.stringify(p.images.readerNameShapes)}`);
  return L.join("\n");
}
