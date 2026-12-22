"""Review Scout tools: drive the site recorder in the user's REAL Chrome (see pcbridge/review.py). Registered with the scout tools.

review_status    link state, the sites recorded so far and where their files are (read only)
review_record    switch recording of a site on or off. Switching ON asks in the overlay
review_links     the same-site links of the site's open tab, risky ones marked
review_walk      open chosen pages one by one in a background tab. Asks in the overlay. Never clicks, types or submits
review_stopwalk  stop that
review_snapshot  keep the page as it looks now (optionally its HTML too)
review_save      write summary.md, pages.ndjson and api.json now
"""
from __future__ import annotations

from ..browser import effective_blocked_hosts, host_blocked
from ..review import SITE_RE, ReviewHub, review_dir
from ..safety import Blocked


def register(server, ctx):
    if getattr(ctx, "scout", None) is None:        # same switch, port and token as Manga Scout
        return
    cfg = ctx.cfg.scout
    hub = ctx.review = ReviewHub(ctx.cfg, ctx.safety.audit)

    def check(tool: str, site: str) -> str:
        d = (site or "").strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0].removeprefix("www.")
        try:
            if not SITE_RE.fullmatch(d):
                raise Blocked("Give a plain site name such as example.com.")
            if host_blocked("https://" + d, blocked_now()):
                raise Blocked(f"{d} is off limits for the browser tools.")
            if not hub.connected:
                raise Blocked("The Review Scout extension is not connected (see review_status).")
        except Blocked as e:
            ctx.safety.audit("blocked", tool=tool, reason=str(e)[:300], site=d[:100])
            ctx.bus.publish("blocked", tool=tool, reason=str(e))
            raise
        return d

    def blocked_now() -> list[str]:
        return effective_blocked_hosts([*ctx.cfg.browser.blocked_hosts, *cfg.blocked_hosts, ctx.cfg.server.public_host])

    def line(s: dict) -> str:
        return (f"{s.get('states', 0)} states, {s.get('routes', 0)} routes, {s.get('api', 0)} API endpoints, "
                f"{s.get('flags', 0)} kinds of flag, {s.get('errs', 0)} page errors")

    @server.tool()
    async def review_status() -> str:
        """Is the Review Scout extension (site recorder in the user's REAL Chrome) linked, what has it recorded, and where are the
        files. Read the files (summary.md first) instead of taking screenshots."""
        if not hub.connected:
            return ("Review Scout: NOT connected. Open Chrome with the extension loaded, click its icon, paste the token "
                    f"(python -m pcbridge scout-token) and press Link.\nFiles go to {review_dir(ctx.cfg)}")
        res = await hub.call("status", timeout=15)
        out = [f"Review Scout: connected (v{hub.hello.get('version', '?')}). Files: {review_dir(ctx.cfg)}\\<site>\\"]
        for s in res.get("sites", [])[:40]:
            out.append(f"- {s.get('site')}: {'recording' if s.get('on') else 'off'}, {s.get('tabs', 0)} open tab(s), {line(s)}")
        if not res.get("sites"):
            out.append("(no site recorded yet)")
        if res.get("walk"):
            w = res["walk"]
            out.append(f"Walking {w.get('site')}: {w.get('done')}/{w.get('total')}")
        return "\n".join(out)

    @server.tool()
    async def review_record(site: str, on: bool = True, label: str = "", reload: bool = False) -> str:
        """Switch recording of a site on or off in the user's Chrome. label names the section being looked at (e.g. "mock test").
        reload=true reloads the site's open tabs so API calls are captured from the start (anything unsent on them is lost).
        Switching on needs the user's approval in the overlay."""
        d = check("review_record", site)
        approval = None
        if on:
            approval = (f"Site: https://{d}/\nReview Scout records the pages you open there (text, layout, API shapes; no passwords, "
                        "cookies or typed values) and saves them on this PC.")
        async with ctx.action("review_record", detail={"site": d, "on": on}, approval=approval, approval_scope=d if on else None):
            res = await hub.call("record", timeout=30, site=d, on=bool(on), label=str(label)[:40], reload=bool(reload))
        if not res.get("on"):
            return f"Recording of {d} is off. Its data and files are kept."
        tabs = res.get("tabs", 0)
        return (f"Recording {d}. " + (f"{tabs} tab(s) open." if tabs else "No tab of it is open: open one (target_open_url).")
                + ("" if reload or not tabs else " Reload the tab once (reload=true) if API calls are missing."))

    @server.tool()
    async def review_links(site: str) -> str:
        """The same-site links on the recorded site's open tab, to choose pages for review_walk."""
        d = check("review_links", site)
        res = await hub.call("links", timeout=30, site=d)
        rows = [f"{x.get('url')}  |  {str(x.get('text') or '')[:60]}" + ("  |  RISKY, will be refused" if x.get("risky") else "")
                for x in res.get("links", [])[:80]]
        return f"Links on {res.get('page')}:\n" + ("\n".join(rows) or "(none)")

    @server.tool()
    async def review_walk(site: str, urls: list[str]) -> str:
        """Open up to 40 pages of a recorded site one by one in a background tab and record them. Never clicks, types or submits;
        links that could start, spend, delete or sign out are refused. Needs the user's approval in the overlay. Poll review_status."""
        d = check("review_walk", site)
        pages = [str(u)[:500] for u in (urls or [])][:40]
        # The extension also walks subdomains of the site, and one of those can be off limits when the site is not.
        off = [u for u in pages if host_blocked(u.strip().replace("\\", "/"), blocked_now())]   # Chrome reads \ as /
        if off:
            reason = "Off limits for the browser tools: " + ", ".join(off[:5])
            ctx.safety.audit("blocked", tool="review_walk", reason=reason[:300], site=d[:100])
            ctx.bus.publish("blocked", tool="review_walk", reason=reason)
            raise Blocked(reason)
        summary = (f"Site: https://{d}/\nReview Scout opens {len(pages)} page(s) in a background tab of YOUR Chrome "
                   "(with your sign-ins):\n" + "\n".join(pages[:15]) + ("\n..." if len(pages) > 15 else ""))
        async with ctx.action("review_walk", detail={"site": d, "pages": len(pages)}, approval=summary, approval_scope=d):
            res = await hub.call("walk", timeout=30, site=d, urls=pages)
        refused = res.get("refused") or []
        return (f"Walking {res.get('total')} page(s) of {d} (about 5 s each). Poll review_status."
                + ("\nRefused: " + "; ".join(refused) if refused else ""))

    @server.tool()
    async def review_stopwalk() -> str:
        """Stop a running review_walk."""
        if not hub.connected:
            raise Blocked("The Review Scout extension is not connected.")
        await hub.call("stopwalk", timeout=15)
        return "Stop requested."

    @server.tool()
    async def review_snapshot(site: str, html: bool = False) -> str:
        """Record the recorded site's open page as it looks now; html=true also saves its HTML (15 per site)."""
        d = check("review_snapshot", site)
        async with ctx.action("review_snapshot", detail={"site": d}):
            res = await hub.call("snapshot", timeout=40, site=d, html=bool(html))
        return f"Recorded {res.get('page')}." + (f" HTML: {review_dir(ctx.cfg) / d / 'html' / (res['html'] + '.html')}" if res.get("html") else "")

    @server.tool()
    async def review_save(site: str) -> str:
        """Write the site's summary.md, pages.ndjson and api.json now, then read summary.md."""
        d = check("review_save", site)
        res = await hub.call("save", timeout=60, site=d)
        return f"Saved to {review_dir(ctx.cfg) / d}: {line(res)}. Read summary.md first."
