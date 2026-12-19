r"""Check of the page-structure extractor (extract.js) on REAL recorded pages. No live site, no network, no extension, no Chrome profile.

    .venv\Scripts\python.exe scripts\scout_extract_check.py [extension folder] [recordings folder] [-v]

Defaults: ..\..\scout-extension and ..\..\scout_recordings (next to pcbridge\). -v prints one line per page.

It loads extract.js into the headless Chromium that Playwright brings (the extension runs in Chrome, the same engine) and calls
ScoutExtract.analyze() the way offscreen.js does for a page the extension fetched in the background: DOMParser, so no script of the page
runs and nothing is loaded, with the address the page was really served from (finalUrl) as the base. The pages are the *.raw.html files
that scout_fetch unpacked into scout_recordings\<domain>\pages\ (so far a real mangatop.org and a real manhwatop.com, both Madara).

What it proves: on those real pages a cover that links to the LATEST CHAPTER (mangatop) still gives the series page as the card's link, the
very address that the page's own title link (.post-title) gives; no link leaves the site or invents a second '?'; no card is listed twice;
list pages give cards and every home page gives genre links; the site's own search form is found, and so are mangatop's archive link and
MORE button; chapter pages give their reader images. Nothing here is tied to one snapshot: fetch a site again and the check still holds.
What it does NOT prove: that a live site still looks like the recording, anything about Chrome's extension APIs or the explorer's steps
(scripts/scout_explorer_check.mjs covers those on a fake web), or that a site with other markup works (a recorded site that is not Madara
may fail a check that simply does not fit it: read the FAIL line before blaming extract.js).
"""
import html
import json
import re
import sys
from collections import Counter
from pathlib import Path
from urllib.parse import urljoin, urlsplit

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    sys.exit("playwright is not installed for this Python. Run this with pcbridge's own one: .venv\\Scripts\\python.exe scripts\\scout_extract_check.py")

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(errors="replace")             # a page title the console cannot print must not stop the run

HERE = Path(__file__).resolve().parent
ARGS = [a for a in sys.argv[1:] if not a.startswith("-")]
VERBOSE = "-v" in sys.argv[1:] or "--verbose" in sys.argv[1:]
EXT = Path(ARGS[0]).resolve() if ARGS else HERE.parent.parent / "scout-extension"
REC = Path(ARGS[1]).resolve() if len(ARGS) > 1 else HERE.parent.parent / "scout_recordings"

LIST_ROLES = {"home", "home-page-2", "archive", "archive-latest", "archive-views", "genre", "genre-page-2"}
MIN_CARDS = 8            # a list page of a Madara site shows 12-20 series
MIN_READER = 3           # a chapter page shows many more pictures than this
# What is known about one site's markup, found by reading its recording. mangatop.org: the covers of its home page link to .../chapter-N/
# (that is why its first explorer run opened chapter pages as "manga pages"), and its own MORE button leads to /manga/?m_orderby=latest.
SITE_FACTS = {"mangatop.org": {"covers_link_to_chapters": True, "archive": "/manga/", "more": "more"}}
# My own idea of "a chapter address" and of "the site's own title link", written down again here on purpose: the check must not reuse
# the regexes it is checking.
CHAPTER_TAIL = re.compile(r"(?:^|[-_])(?:chapter|chap|ch|episode|ep)[-_]?\d+(?:[._-]\d+)*$", re.I)
TITLE_LINK = re.compile(r'class="post-title[^"]*"[^>]*>(?:(?!</div>).){0,800}?<a\s[^>]*?href="([^"]+)"', re.S)

PARSE = """([html, base]) => {
  try { const doc = new DOMParser().parseFromString(html, "text/html"); return { ok: true, r: globalThis.ScoutExtract.analyze(doc, base) }; }
  catch (e) { return { ok: false, error: String((e && e.stack) || e).slice(0, 300) }; }
}"""

failed = 0


def check(name, ok, extra=""):
    global failed
    print(("PASS " if ok else "FAIL ") + name + (("   " + str(extra)) if extra else ""))
    if not ok:
        failed += 1


def origin(url):
    u = urlsplit(url)
    return f"{u.scheme}://{u.netloc}"


def is_chapter_url(url):
    return bool(CHAPTER_TAIL.search(urlsplit(url).path.rstrip("/").rsplit("/", 1)[-1]))


def load_pages():
    out = []
    for site in sorted(d for d in REC.iterdir() if d.is_dir()):
        for meta_file in sorted((site / "pages").glob("*.json")):
            raw = meta_file.with_name(meta_file.stem + ".raw.html")
            if not raw.is_file():
                continue
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            out.append({"site": site.name, "file": raw.name, "role": str(meta.get("role") or meta.get("type") or ""),
                        "base": str(meta.get("finalUrl") or meta.get("url") or ""),
                        "html": raw.read_text(encoding="utf-8", errors="replace")})
    return out


def line(p, a):
    more = a["loadMore"]["text"] if a.get("loadMore") else "-"
    return (f"{p['site']:<14} {p['file']:<26} {p['role']:<16} cards={len(a['cards']):<3} chapters={len(a['chapters']):<4} "
            f"genres={len(a['genres']):<3} archives={len(a['archives']):<2} forms={len(a['forms'])} reader={len(a['readerImgs']):<3} more={more}")


def links(a):
    return [(k, x["href"]) for k in ("cards", "chapters", "genres", "archives") for x in a[k]]


def run(pages):
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        try:
            tab = browser.new_page()
            tab.goto("about:blank")
            tab.add_script_tag(content=(EXT / "extract.js").read_text(encoding="utf-8"))
            have = tab.evaluate("typeof globalThis.ScoutExtract === 'object' && typeof globalThis.ScoutExtract.analyze === 'function'")
            check("extract.js defines ScoutExtract.analyze", have)
            if not have:
                return []
            return [(p, tab.evaluate(PARSE, [p["html"], p["base"]])) for p in pages]
        finally:
            browser.close()


def main():
    if not (EXT / "extract.js").is_file():
        sys.exit(f"no extract.js in {EXT}")
    if not REC.is_dir():
        sys.exit(f"no recordings folder at {REC}: run scout_fetch first")
    pages = load_pages()
    if not pages:
        sys.exit(f"no recorded pages (pages/*.raw.html) under {REC}")
    print(f"extract.js: {EXT}\nrecordings: {REC}   {len(pages)} page(s) of {len({p['site'] for p in pages})} site(s)")
    odd = sorted(f"{p['site']}/{p['file']}" for p in pages if p["base"].count("?") > 1)
    if odd:                                                # the old explorer fetched some archive pages at a doubled '?m_orderby=..?m_orderby=..'
        print(f"note: {len(odd)} recorded page(s) were fetched at an address with two '?' ({', '.join(odd)});\n"
              "      their own '#' and self links inherit it, so a second '?' on them is not counted against extract.js")
    print()
    results = run(pages)
    if not results:
        return
    errors = [f"{p['site']}/{p['file']}: {r['error']}" for p, r in results if not r["ok"]]
    check(f"analyze() ran on all {len(pages)} pages without an error", not errors, errors[:3])
    good = [(p, r["r"]) for p, r in results if r["ok"]]
    if VERBOSE:
        for p, a in good:
            print("  " + line(p, a))
        print()

    off_site = [f"{p['file']}: {k} {h}" for p, a in good for k, h in links(a) if origin(h) != origin(p["base"])]
    check("every link it returns is on the host the page was served from", not off_site, off_site[:3])
    two_q = [f"{p['file']}: {k} {h}" for p, a in good for k, h in links(a) if h.count("?") > max(1, p["base"].count("?"))]
    check("no link carries a second '?' that the page's own address did not have", not two_q, two_q[:3])
    dupes = [f"{p['file']}: {h}" for p, a in good for h, n in Counter(x["href"] for x in a["cards"]).items() if n > 1]
    check("no card is listed twice on a page", not dupes, dupes[:3])
    chapter_cards = [f"{p['file']}: {x['href']}" for p, a in good for x in a["cards"] if is_chapter_url(x["href"])]
    check("no card links to a chapter page (a cover that links to the latest chapter must give the series page)",
          not chapter_cards, f"{len(chapter_cards)} card(s), e.g. {chapter_cards[:2]}" if chapter_cards else "")
    root_cards = [f"{p['file']}: {x['href']}" for p, a in good for x in a["cards"] if urlsplit(x["href"]).path.strip("/") == ""]
    check("no card is the site's own root (the logo links there; it is not a series)", not root_cards, root_cards[:2])

    judged, not_title = 0, []                              # a card's link must be the one the page's own title block (.post-title) gives
    for p, a in good:
        if p["role"] not in LIST_ROLES | {"search-results"}:
            continue
        titles = {urljoin(p["base"], html.unescape(h)) for h in TITLE_LINK.findall(p["html"])}
        if not titles:
            continue
        judged += len(a["cards"])
        not_title += [f"{p['file']}: {x['href']}" for x in a["cards"] if x["href"] not in titles]
    check(f"every one of the {judged} cards on list pages is the series page that the page's own title link gives",
          judged > 0 and not not_title, f"{len(not_title)} are not, e.g. {not_title[:2]}" if not_title else "")
    untitled = [f"{p['file']}: {x['href']}" for p, a in good for x in a["cards"] if not x["title"].strip()]
    check("every card has a title", not untitled, untitled[:3])

    lists = [(p, a) for p, a in good if p["role"] in LIST_ROLES]
    thin = [f"{p['file']} ({p['role']}): {len(a['cards'])}" for p, a in lists if len(a["cards"]) < MIN_CARDS]
    check(f"each of the {len(lists)} list pages (home, page 2, archives, genres) gives at least {MIN_CARDS} cards", bool(lists) and not thin, thin[:4])

    homes = [(p, a) for p, a in good if p["role"] == "home"]
    no_form = [p["site"] for p, a in homes
               if not any(f["qName"].lower() in ("s", "q", "search") and origin(f["action"]) == origin(p["base"]) for f in a["forms"])]
    check(f"each of the {len(homes)} home pages offers the site's own search form", bool(homes) and not no_form, no_form)
    no_genre = [p["site"] for p, a in homes if not a["genres"]]
    check("each home page gives genre links (the explorer's genre step needs them)", bool(homes) and not no_genre, no_genre)

    chapters = [(p, a) for p, a in good if p["role"].startswith("chapter")]
    bare = [f"{p['file']} ({p['role']}): {len(a['readerImgs'])}" for p, a in chapters if len(a["readerImgs"]) < MIN_READER]
    check(f"each of the {len(chapters)} chapter pages gives at least {MIN_READER} reader images", bool(chapters) and not bare, bare[:4])

    for domain, facts in SITE_FACTS.items():
        home = next(((p, a) for p, a in homes if p["site"] == domain), None)
        if not home:
            print(f"SKIP {domain}: no recorded home page")
            continue
        p, a = home
        if facts.get("covers_link_to_chapters"):
            thumbed = [c for c in a["cards"] if c.get("thumb")]
            stray = [c["href"] for c in thumbed if not urlsplit(c["thumb"]).path.startswith(urlsplit(c["href"]).path)]
            check(f"{domain}: a cover that linked to a chapter keeps that link as 'thumb' under the series page",
                  len(thumbed) >= MIN_CARDS and not stray, f"{len(thumbed)} of {len(a['cards'])} cards; stray: {stray[:2]}")
        check(f"{domain}: the home page's archive link ({facts['archive']}) is found",
              any(urlsplit(x["href"]).path == facts["archive"] for x in a["archives"]), [x["href"] for x in a["archives"]][:3])
        more = (a.get("loadMore") or {}).get("text", "")
        check(f"{domain}: the MORE button of the home page is found", more.strip().lower() == facts["more"], repr(more))


main()
print()
print("all checks passed" if not failed else f"{failed} check(s) FAILED")
sys.exit(1 if failed else 0)
