# Manga Scout

Silent recorder for manga sites. You just browse; it saves everything needed to write a scraper for the site.

## Install
1. Chrome (or any Chromium browser that supports extensions) -> `chrome://extensions`
2. Turn on **Developer mode** -> **Load unpacked** -> pick this folder.

## Use (no clicks needed)
**Just open a manga site's home page, that's all.** The extension notices it is a manga site, and about 15-30 seconds
after you stop clicking it explores the site by itself in background tabs (they open and close on their own, about
a minute in total):
- page 2 of the home list (does `/page/N/` work?), the **Load more** button / infinite scroll, and **live search** typing
- a search results page and its page 2 (through the site's manga search form, Madara's `post_type=wp-manga`, not its blog search)
- three different manga (chapter lists usually load by ajax, so these are opened in real tabs)
- the first, a middle and the last chapter of the manga with the most chapters, plus a chapter of another manga
- two genre/tag pages (+ page 2), the manga archive and its sort variants (latest, views)

Pages a plain request cannot get (Cloudflare, 403) are read through a real tab of your browser, so those sites work too.
When it is done (and a minute idle) it writes `Downloads/MangaScout/<site>.zip` by itself. Send me those zips.
Popup: **Explore** per site (run it again), **Auto-explore: ON/OFF**, Download everything, Pause, Erase.
It also still records whatever you browse yourself.
The toolbar icon shows how many pages are recorded for the current site; its popup lets you
download everything as one zip, pause, force-record a site, or erase a site.

## What it records
- Page URLs by type (home / listing / manga / chapter / search), redirects and HTTP status
- Raw HTML exactly as a plain HTTP client gets it (what manga_dl sees), plus the rendered HTML when they differ a lot
- Every fetch/XHR the page makes (method, URL, form fields, response body), flagged when fired while typing (= live search)
- Engine fingerprint (Madara, MangaReader, ...), WordPress theme/plugins, Cloudflare signs
- Cover and chapter-image URLs, which attribute holds them (src / data-src / ...), and name patterns

## What it will NOT do
- It starts recording a site only when the page looks like a manga site (or you force it), so banking, mail, etc. are never recorded
- Login/account/checkout-looking pages are skipped
- Cookies, Authorization headers and storage are never saved; values of fields named password/token/session/auth/secret are replaced by `[redacted]`
- Auto-explore only follows links on the same site (never external; a redirect to another domain stops it, a redirect inside the site, like example.com -> www.example.com, is followed), skips login/account pages, waits ~1-2 s between steps, and stops after a fixed small budget (about 20 pages, 5 tabs)
- Limits per site: 3-8 pages per page type, 250 ajax calls
