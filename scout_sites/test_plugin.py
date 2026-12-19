r"""Real check of a generated manga_dl plugin: search, chapter list, chapter images, ONE image fetch, home feed.

Run it with the Python that manga_dl uses (it has requests + bs4), from anywhere:
  & 'C:\Users\alexis\AppData\Local\Programs\Python\Python312\python.exe' -B scout_sites\test_plugin.py <plugins\site.py> [query]

The plugin is copied to a temp folder with a throwaway id (<id>_scouttest) and a domain alias (scouttest.<domain>), because manga_dl's
plugin_loader skips a plugin whose id or domain sites.py already has. It is then loaded through the REAL plugin_loader and its
functions are called on the live site. Logs and caches go to a temp working folder that is deleted at the end: nothing is written
into manga_dl_pc and no image is saved (only the first bytes of one image are read to see that it really is an image).
Exit code 0 = no FAIL line. WARN lines (home feed) do not fail the run.
"""
import os
import re
import shutil
import sys
import tempfile
import time
from urllib.parse import urlsplit

MANGA_DL = r"C:\Users\alexis\Downloads\manga_dl_pc\manga_dl_pc"
FAILS = 0


def say(tag, msg):
    global FAILS
    if tag == "FAIL":
        FAILS += 1
    print(f"[{tag}] {msg}", flush=True)


def short(e):
    return f"{type(e).__name__}: {str(e)[:240]}"


def host(u):
    return (urlsplit(u or "").hostname or "").removeprefix("www.")


def number(title):
    m = re.search(r"(\d+(?:\.\d+)?)", title or "")
    return float(m.group(1)) if m else None


def alias(src):
    """Throwaway id + scouttest. domain so the loader does not skip the plugin as a duplicate of a site sites.py already has."""
    src, n1 = re.subn(r"""("id"\s*:\s*)(['"])([^'"]+)\2""", lambda m: f"{m[1]}{m[2]}{m[3]}_scouttest{m[2]}", src, count=1)
    src, n2 = re.subn(r"""("domain"\s*:\s*)(['"])([^'"]+)\2""", lambda m: f"{m[1]}{m[2]}scouttest.{m[3]}{m[2]}", src, count=1)
    return src if (n1 and n2) else None


def check(plugin_path, query, work):
    with open(plugin_path, encoding="utf-8") as f:
        src = alias(f.read())
    if src is None:
        return say("FAIL", 'no "id" / "domain" line found in the plugin to alias')
    pdir = os.path.join(work, "plugins")
    os.makedirs(pdir)
    with open(os.path.join(pdir, os.path.basename(plugin_path)), "w", encoding="utf-8") as f:
        f.write(src)

    import requests
    import common
    import plugin_loader
    import sites

    notes = []
    loaded = plugin_loader.load_plugins(pdir, log=notes.append)
    if not loaded:
        return say("FAIL", "plugin_loader did not load it: " + " | ".join(" ".join(n.split())[-300:] for n in notes))
    site = sites.SITES_BY_ID[loaded[0]]
    real = site["domain"].removeprefix("scouttest.")
    say("PASS", f"plugin_loader loaded {loaded[0]!r} (domain alias {site['domain']})")
    sess = requests.Session()

    # 1. search
    t = time.time()
    try:
        results = site["search_fn"](query, session=sess)
    except Exception as e:
        return say("FAIL", f"search {query!r}: {short(e)}")
    say("PASS" if results else "FAIL", f"search {query!r}: {len(results)} result(s) in {time.time() - t:.1f}s")
    for r in results[:5]:
        print(f"    {r.get('title')} -> {r.get('url')}")
    if not results:
        return
    pick = next((r for r in results if host(r.get("url")) == real), results[0])
    if host(pick.get("url")) != real:
        say("WARN", f"no result is on {real}; using {pick.get('url')}")

    # 2. chapter list (manga_dl wants oldest first)
    t = time.time()
    try:
        chapters = site["chapter_list_fn"](pick["url"], session=sess)
    except Exception as e:
        return say("FAIL", f"chapter list {pick['url']}: {short(e)}")
    urls = [c.get("url") for c in chapters]
    known = [n for n in (number(c.get("title")) for c in chapters) if n is not None]
    order = "unknown" if len(known) < 3 else "oldest first" if known[0] <= known[-1] else "NEWEST FIRST"
    dups = len(urls) - len(set(urls))
    foreign = sum(1 for u in urls if host(u) != real)
    good = bool(chapters) and order != "NEWEST FIRST" and not dups
    say("PASS" if good else "FAIL",
        f"chapter list of {pick.get('title')!r}: {len(chapters)} chapter(s) in {time.time() - t:.1f}s, order {order}, "
        f"{dups} duplicate url(s), {foreign} on another host")
    for c in chapters[:2] + chapters[-2:]:
        print(f"    {c.get('title')} -> {c.get('url')}")
    if not chapters:
        return

    # 3. chapter images of the OLDEST chapter
    ch = chapters[0]
    t = time.time()
    try:
        imgs = site["chapter_images_fn"](ch["url"], session=sess)
    except Exception as e:
        return say("FAIL", f"chapter images {ch['url']}: {short(e)}")
    hosts = sorted({urlsplit(u).netloc for u in imgs})
    relative = [u for u in imgs if not u.startswith(("http://", "https://"))]
    themed = [u for u in imgs if "/wp-content/themes/" in u]
    say("PASS" if imgs and not relative else "FAIL",
        f"chapter images of {ch.get('title')!r}: {len(imgs)} url(s) in {time.time() - t:.1f}s, hosts {hosts}, "
        f"{len(relative)} not absolute, {len(themed)} theme asset(s)")
    for u in imgs[:3]:
        print(f"    {u}")
    if not imgs:
        return

    # 4. ONE image: status, type and first bytes (nothing is saved)
    headers = dict(common.HEADERS)
    headers["Referer"] = ch["url"]
    try:
        r = sess.get(imgs[0], headers=headers, timeout=25, stream=True)
        head = b""
        for chunk in r.iter_content(4096):
            head += chunk
            if len(head) >= 16:
                break
        r.close()
        kind = ("jpeg" if head[:3] == b"\xff\xd8\xff" else "png" if head[:4] == b"\x89PNG"
                else "webp" if head[:4] == b"RIFF" and head[8:12] == b"WEBP" else "gif" if head[:3] == b"GIF" else "unknown")
        say("PASS" if r.status_code == 200 and kind != "unknown" else "FAIL",
            f"first image: HTTP {r.status_code}, {r.headers.get('Content-Type')}, {r.headers.get('Content-Length', '?')} bytes, "
            f"looks like {kind} (Referer = the chapter URL)")
    except Exception as e:
        say("FAIL", f"first image fetch: {short(e)}")

    # 5. home feed (extra)
    if site.get("home_fn"):
        try:
            home = site["home_fn"](page=1, session=sess)
            say("PASS" if home else "WARN", f"home feed page 1: {len(home)} item(s)")
            for x in home[:3]:
                print(f"    {x.get('title')} -> {x.get('url')}")
            chapterish = [x for x in home if re.search(r"(?:^|[-_])(?:chapter|chap|ch|episode|ep)[-_]?\d+(?:[._-]\d+)*$",
                                                       urlsplit(x.get("url") or "").path.rstrip("/").rsplit("/", 1)[-1], re.I)]
            if home:                    # mangatop's covers link to the latest chapter; the generated plugin must hand on the series page
                say("PASS" if not chapterish else "WARN", f"home feed items that link to a chapter, not the series: {len(chapterish)} of {len(home)}")
        except Exception as e:
            say("WARN", f"home feed: {short(e)}")


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    plugin_path = os.path.abspath(args[0])
    query = args[1] if len(args) > 1 else "the"
    sys.dont_write_bytecode = True
    work = tempfile.mkdtemp(prefix="scouttest_")
    os.chdir(work)                      # manga_dl's get_logger() makes ./logs in the working folder: keep it out of manga_dl_pc
    sys.path.insert(0, MANGA_DL)
    try:
        check(plugin_path, query, work)
    except Exception as e:
        say("FAIL", f"unexpected: {short(e)}")
    finally:
        import logging
        logging.shutdown()
        os.chdir(tempfile.gettempdir())
        shutil.rmtree(work, ignore_errors=True)
    print("RESULT:", "OK" if not FAILS else f"{FAILS} FAIL")
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())

