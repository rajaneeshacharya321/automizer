"""Manga Scout tools: let Claude have the extension in the user's REAL Chrome explore a manga site, then turn the recording into a
manga_dl plugin. Only registered when `[scout] enabled = true` (and a workspace folder exists). See pcbridge/scout.py for the link itself.

scout_status       what the extension has recorded and what is already unpacked here (read only)
scout_explore      ask the extension to explore a site in background tabs of the user's browser. Asks in the overlay (it browses with the
                   user's real sign-ins) with three answers: Approve once, Always approve <domain> (remembered in
                   data_dir/approved_scopes.json, delete the line to revoke) or Deny. anthropic.com / the tunnel host /
                   [scout] blocked_hosts are refused BEFORE any prompt, so "always" never reaches them
scout_fetch        pull a site's recording (zip) from the extension and unpack it into [scout] recordings_dir
scout_make_plugin  write manga_dl's plugins/<site>.py from an unpacked recording (never overwrites unless overwrite=true)
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from ..browser import effective_blocked_hosts, host_blocked
from ..safety import Blocked
from ..scout import ScoutHub
from ..scout_plugin import PluginError, check_domain, load_profile, render, unpack

EXPLORE_TOOL = "scout_explore"


def register(server, ctx):
    ws = getattr(ctx, "workspace", None)
    cfg = getattr(ctx.cfg, "scout", None)
    if ws is None or cfg is None or not cfg.enabled:
        return
    hub = ctx.scout = ScoutHub(ctx.cfg, ctx.safety.audit)

    def folder(setting: str, default: str) -> Path:
        return ws.resolve(str(getattr(cfg, setting, "") or default))

    def refuse(e: Exception):
        ctx.safety.audit("blocked", tool="scout", reason=str(e)[:300])
        raise Blocked(str(e))

    def local_recordings() -> list[str]:
        try:
            base = folder("recordings_dir", "scout_recordings")
            return sorted(p.parent.name for p in base.glob("*/profile.json"))
        except Blocked:
            return []

    @server.tool()
    async def scout_status() -> str:
        """Is the Manga Scout extension connected, which sites has it recorded (pages, exploration state), and which recordings are
        already unpacked in the workspace."""
        lines = [f"Extension: {'connected (v' + hub.hello.get('version', '?') + ')' if hub.connected else 'NOT connected'}"]
        if hub.connected:
            res = await hub.call("status", timeout=15)
            for d in res.get("domains", [])[:60]:
                ex = (d.get("explore") or {}).get("status", "-")
                lines.append(f"- {d.get('domain')}: {d.get('pages', 0)} pages, {d.get('reqs', 0)} calls, explore: {ex}")
            if not res.get("domains"):
                lines.append("(nothing recorded yet)")
            busy = any((d.get("explore") or {}).get("status") in ("queued", "running") for d in res.get("domains", []))
            back = getattr(ctx, "return_to_origin", None)
            if back and not busy and getattr(ctx, "origin_handle", None) is not None:
                lines.append("Focus: " + await back())          # all exploring is finished: take the user back to where they started
        else:
            lines.append("Open Chrome with the Manga Scout extension, paste the token in its popup (python -m pcbridge scout-token).")
        mine = local_recordings()
        lines.append("Unpacked here: " + (", ".join(mine) if mine else "none"))
        return "\n".join(lines)

    @server.tool()
    async def scout_explore(domain: str) -> str:
        """Ask the Manga Scout extension to explore a manga site (page 2, load-more, search, a few manga and chapters, genres) in
        background tabs of the USER'S REAL Chrome. Needs the user's approval in the overlay (approve once / always approve this
        domain / deny; a domain approved with "always" runs without a prompt) and is refused when no overlay answers. Takes about a minute: poll scout_status until 'explore: done', then call scout_fetch."""
        info = {"domain": (domain or "")[:100]}
        try:
            d = check_domain(domain)
            blocked = effective_blocked_hosts([*ctx.cfg.browser.blocked_hosts, *cfg.blocked_hosts, ctx.cfg.server.public_host])
            if host_blocked("https://" + d, blocked):
                raise Blocked(f"{d} is off limits for the browser tools.")
            if not hub.connected:
                raise Blocked("The Manga Scout extension is not connected (see scout_status).")
        except (PluginError, Blocked) as e:
            ctx.safety.audit("blocked", tool=EXPLORE_TOOL, reason=str(e)[:300], **info)
            ctx.bus.publish("blocked", tool=EXPLORE_TOOL, reason=str(e))
            raise Blocked(str(e))
        summary = (f"Site: https://{d}/\nThe Manga Scout extension opens about 20 pages of this site in background tabs of YOUR Chrome "
                   "(with your sign-ins) and records them. Nothing is sent anywhere else.")
        remember = getattr(ctx, "remember_origin", None)
        if remember:
            await remember()                       # before the approval overlay and the extension take the screen
        async with ctx.action(EXPLORE_TOOL, detail=info, approval=summary, approval_scope=d):
            await hub.call("explore", timeout=30, domain=d, homeUrl=f"https://{d}/")
        return f"Exploring {d} (about a minute). Poll scout_status until it says 'explore: done', then scout_fetch."

    @server.tool()
    async def scout_fetch(domain: str) -> str:
        """Get a site's recording (zip) from the extension and unpack it into the workspace (recordings_dir/<domain>/: profile.json,
        SUMMARY.md, pages/, requests/). Returns the engine guess and the first lines of SUMMARY.md."""
        try:
            d = check_domain(domain)
            res = await hub.call("export", timeout=120, domain=d)
            data = res.get("_bytes") or b""
            if not data:
                raise Blocked("The extension sent no data (nothing recorded for that site yet?).")
            base = folder("recordings_dir", "scout_recordings")
            names = await ctx.sync(unpack, data, base)
            prof = load_profile(base / d)
        except (PluginError, Blocked) as e:
            refuse(e)
        ctx.safety.audit("ok", tool="scout_fetch", domain=d, files=len(names), bytes=len(data))
        head = ""
        try:
            head = "\n".join((base / d / "SUMMARY.md").read_text(encoding="utf-8").splitlines()[:40])
        except OSError:
            pass
        return (f"Unpacked {len(names)} files into {ws.rel(base / d)} ({len(data) // 1024} KB).\n"
                f"Engine guess: {prof.get('engineGuess')}; pages: {prof.get('pagesRecorded')}.\n\n{head}")

    @server.tool()
    async def scout_make_plugin(domain: str, overwrite: bool = False) -> str:
        """Write manga_dl's plugins/<site>.py for an unpacked recording. Madara sites get a complete plugin; MangaReader/MangaThemesia
        sites get one with the theme's usual selectors (UNVERIFIED: test a search and a chapter fetch); other engines get a stub for
        you to finish from the recording. Refuses to replace an existing file unless overwrite=true. manga_dl needs a restart to load it."""
        try:
            d = check_domain(domain)
            rec = folder("recordings_dir", "scout_recordings") / d
            profile = load_profile(rec)
            src, kind, engine, sid = render(d, profile, f"{cfg.recordings_dir}/{d}", date.today().isoformat())
            target = ws.resolve(str(folder("plugins_dir", "manga_dl_pc/plugins") / f"{sid}.py"))
            if target.exists() and not overwrite:
                raise Blocked(f"{ws.rel(target)} already exists. Call again with overwrite=true to replace it (an undo snapshot is kept).")
            target.parent.mkdir(parents=True, exist_ok=True)
            await ctx.sync(ws.write, target, src)
        except (PluginError, Blocked) as e:
            refuse(e)
        ctx.safety.audit("ok", tool="scout_make_plugin", domain=d, engine=engine, kind=kind, file=target.name)
        note = {"complete": "Uses manga_dl's shared Madara scraper.",
                "unverified": "UNVERIFIED selectors: run a real search and a chapter fetch before trusting it.",
                "stub": f"Engine '{engine}' has no shared scraper: it is a STUB. Finish it from {cfg.recordings_dir}/{d}/SUMMARY.md and pages/."}[kind]
        return f"Wrote {ws.rel(target)} ({kind}). {note} Restart manga_dl to load it."
