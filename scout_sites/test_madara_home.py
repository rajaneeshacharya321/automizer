r"""Offline check of manga_dl's Madara home-feed parser (madara._parse_home_listing_html) on REAL recorded pages. No network, nothing is written.

    & 'C:\Users\alexis\AppData\Local\Programs\Python\Python312\python.exe' -B scout_sites\test_madara_home.py [manga_dl folder] [recordings folder]

Defaults: C:\Users\alexis\Downloads\manga_dl_pc\manga_dl_pc and ..\scout_recordings (next to this folder). Run it with manga_dl's own Python (it has bs4).
The pages are the archive pages (/manga/, ?m_orderby=latest|views) that scout_fetch unpacked: the same markup get_home_listing reads.

What it proves, per recorded page: every card of the page comes back (the cards are counted by the page's own .post-title links, NOT by the
selector under test), each url is the SERIES page (the title link, never a .../chapter-N/ cover link), the order is the page's, and no title is empty.
Run it against an older copy of manga_dl to see it fail there (mangatop: every url was a chapter; manhwatop: 3 of 12 cards).
Exit code 0 = no FAIL line.
"""
import html as htmllib
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from urllib.parse import urljoin, urlsplit

HERE = Path(__file__).resolve().parent
MANGA_DL = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(r"C:\Users\alexis\Downloads\manga_dl_pc\manga_dl_pc")
REC = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE.parent / "scout_recordings"
ROLES = {"archive", "archive-latest", "archive-views"}
# my own idea of the site's title link and of a chapter address, written down again on purpose: the check must not reuse the code it checks
TITLE_LINK = re.compile(r'class="post-title[^"]*"[^>]*>(?:(?!</div>).){0,800}?<a\s[^>]*?href="([^"]+)"', re.S)
CHAPTER_END = re.compile(r"(?:^|[-_])(?:chapter|chap|ch|episode|ep)[-_]?\d+(?:[._-]\d+)*$", re.I)
FAILS = 0


def say(tag, msg):
    global FAILS
    if tag == "FAIL":
        FAILS += 1
    print(f"[{tag}] {msg}", flush=True)


def pages():
    out = []
    for site in sorted(d for d in REC.iterdir() if d.is_dir()):
        for meta_file in sorted((site / "pages").glob("*.json")):
            raw = meta_file.with_name(meta_file.stem + ".raw.html")
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
            if raw.is_file() and str(meta.get("role") or meta.get("type") or "") in ROLES:
                out.append((site.name, raw.name, str(meta.get("finalUrl") or meta.get("url") or ""), raw.read_text(encoding="utf-8", errors="replace")))
    return out


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    if not (MANGA_DL / "madara.py").is_file():
        return say("FAIL", f"no madara.py in {MANGA_DL}") or 1
    if not REC.is_dir():
        return say("FAIL", f"no recordings folder at {REC}: run scout_fetch first") or 1
    sys.dont_write_bytecode = True
    work = tempfile.mkdtemp(prefix="madarahome_")
    os.chdir(work)                                   # manga_dl's get_logger() makes ./logs in the working folder: keep it out of manga_dl
    sys.path.insert(0, str(MANGA_DL))
    import madara

    todo = pages()
    if not todo:
        return say("FAIL", f"no recorded archive pages (roles {sorted(ROLES)}) under {REC}") or 1
    print(f"madara.py: {MANGA_DL / 'madara.py'}\nrecordings: {REC}   {len(todo)} archive page(s)\n")
    short, chapterish, wrong_order, untitled = [], [], [], []
    for site, name, base, text in todo:
        expected = [urljoin(base, htmllib.unescape(h)) for h in TITLE_LINK.findall(text)]
        got = madara._parse_home_listing_html(text)
        urls = [x["url"] for x in got]
        print(f"   {site:<14} {name:<24} {len(got):>3} of {len(expected):>3} cards")
        if len(got) != len(expected):
            short.append(f"{site}/{name}: {len(got)} of {len(expected)}")
        chapterish += [f"{site}/{name}: {u}" for u in urls if CHAPTER_END.search(urlsplit(u).path.rstrip("/").rsplit("/", 1)[-1])]
        if urls != expected:
            wrong_order.append(f"{site}/{name}")
        untitled += [f"{site}/{name}: {x['url']}" for x in got if not x["title"].strip()]
    print()
    say("PASS" if not short else "FAIL", f"every card of the page comes back on all {len(todo)} pages" + (f"   {short[:4]}" if short else ""))
    say("PASS" if not chapterish else "FAIL", "no url is a chapter page (the series page is used)" + (f"   {len(chapterish)} chapter url(s), e.g. {chapterish[:2]}" if chapterish else ""))
    say("PASS" if not wrong_order else "FAIL", "the urls are exactly the page's own title links, in the page's order" + (f"   differs on {wrong_order[:4]}" if wrong_order else ""))
    say("PASS" if not untitled else "FAIL", "every item has a title" + (f"   {untitled[:3]}" if untitled else ""))
    return 1 if FAILS else 0


if __name__ == "__main__":
    code = main()
    import logging
    logging.shutdown()
    os.chdir(tempfile.gettempdir())
    print("RESULT:", "OK" if not FAILS else f"{FAILS} FAIL")
    sys.exit(code)
