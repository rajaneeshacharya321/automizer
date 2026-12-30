import asyncio
import re
from urllib.parse import urlsplit

from ..browser import effective_blocked_hosts, host_blocked

ELEVATED = ("That window runs as administrator and pcbridge does not, so Windows hides its controls and blocks clicks and "
            "typing into it. Any input there has to be done by the user.")
_BAD_ADDR = re.compile(r"[\s\x00-\x1f\x7f]")


def normalize_address(url: str) -> str:
    """An http(s) address with a host, from what the agent passed ('example.com' becomes 'https://example.com'). ValueError otherwise.
    No whitespace or control characters: the address is typed into a browser, and a newline would submit it early."""
    url = (url or "").strip()
    if not url or _BAD_ADDR.search(url):
        raise ValueError("give one address with no spaces or line breaks")
    if "://" not in url:
        if re.match(r"^[A-Za-z][A-Za-z0-9+.-]*:(?!\d+(?:[/?#]|$))", url):      # 'javascript:...', 'mailto:...'; 'host:8080' is fine
            raise ValueError("only http(s) addresses can be opened")
        url = "https://" + url
    try:
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise ValueError("only http(s) addresses can be opened")
        parts.port  # force urllib to validate numeric/range-limited ports and bracketed IPv6 authorities
    except ValueError as e:
        raise ValueError("give a valid http(s) address with a valid host and port") from e
    return url


def register(server, ctx):
    def fmt(w):
        state = "minimized" if w.minimized else "open"
        return f"{w.handle}\t{state}\t{w.title}"

    @server.tool()
    async def window_list() -> str:
        """List visible top-level windows: handle, state, title."""
        async with ctx.action("window_list"):
            wins = await ctx.sync(ctx.backend.list_windows)
        return "\n".join(fmt(w) for w in wins) or "no windows"

    @server.tool()
    async def window_focus(handle: int) -> str:
        """Bring a window (by handle from window_list) to the front and verify it became foreground."""
        wins = await ctx.sync(ctx.backend.list_windows)
        if not any(w.handle == handle for w in wins):
            return "No such window. Call window_list for current handles."
        async with ctx.action("window_focus", is_input=True, detail={"handle": handle}):
            focused = await bring_to_front(handle)
        return "focused" if focused else "Windows would not bring that window to the front."

    @server.tool()
    async def window_minimize(handle: int | None = None) -> str:
        """Minimize a window; with no handle, minimize the focused one. Use this to clear the screen."""
        h = handle
        if h is None:
            fg = await ctx.sync(ctx.backend.foreground)
            h = fg.handle if fg else None
        if h is None:
            return "nothing to minimize"
        wins = await ctx.sync(ctx.backend.list_windows)
        if not any(w.handle == h for w in wins):
            return "No such window. Call window_list for current handles."
        async with ctx.action("window_minimize", detail={"handle": h}):
            await ctx.sync(ctx.backend.minimize, h)
        return f"minimized {h}"

    @server.tool()
    async def window_controls(handle: int, max_items: int = 120) -> str:
        """Text outline of a window's buttons, menus, tabs and fields (UI Automation), with the click point of each.
        Much cheaper and more exact than reading a screenshot. Coordinates are REAL monitor pixels and this call resets the
        click mapping to 1:1, so mouse_click(x, y) with these numbers hits the control (take a screenshot first if you
        want to look at it again). Text typed into fields is never included."""
        max_items = max(1, min(int(max_items), 300))
        wins = await ctx.sync(ctx.backend.list_windows)
        win = next((w for w in wins if w.handle == handle), None)
        if win is None:
            return "No such window. Call window_list for current handles."
        if win.minimized:
            return "That window is minimized. Restore it first with window_restore."
        if getattr(ctx.cfg.safety, "block_screenshots_when_sensitive", False):
            low = win.title.lower()
            for kw in ctx.cfg.safety.blocked_window_keywords:
                if kw.lower() in low:
                    return f"Refused: that window looks sensitive ('{kw}'). Ask the user."
        async with ctx.action("window_controls", detail={"handle": handle}):
            ml, mt, mw, mh = await ctx.sync(ctx.backend.monitor_rect)
            try:
                items = await ctx.sync(ctx.backend.ui_controls, handle, max_items)
            except Exception as e:                      # app without UI Automation support, library missing, ...
                if await ctx.sync(ctx.backend.elevation_blocks, handle):
                    return ELEVATED
                return f"Could not read this window's controls ({type(e).__name__}). Use a screenshot instead."
        ctx.view.update(ox=0, oy=0, scale=1.0)
        ctx.input_bounds = (mw, mh)  # window_controls reports real pixels across the active monitor
        lines = [f"{win.title[:60]} (monitor {ctx.backend.monitor_index}, real pixels; click point in brackets)"]
        for it in items:
            l, t, r, b = it["rect"]
            cx, cy = (l + r) // 2 - ml, (t + b) // 2 - mt
            if not (0 <= cx < mw and 0 <= cy < mh):
                continue
            tag = f' #{it["id"]}' if it["id"] else ""
            off = "" if it["enabled"] else " (disabled)"
            lines.append(f'{"  " * (it["depth"] - 1)}{it["type"]} "{it["name"]}"{tag} [{cx},{cy}] {r - l}x{b - t}{off}')
        errors = getattr(items, "errors", 0)
        elevated = await ctx.sync(ctx.backend.elevation_blocks, handle)
        if len(lines) == 1:
            if elevated:
                lines.append(ELEVATED)
            elif errors:
                lines.append("No controls could be read. Use a screenshot.")
            else:
                lines.append("No named controls found. This app may not expose them; use a screenshot.")
        else:
            if len(items) >= max_items:
                lines.append(f"(stopped at {max_items} controls; raise max_items for more)")
            if elevated:   # a partial list (usually just the title bar) is still partial: say why
                lines.append(ELEVATED)
        if errors:
            lines.append(f"({errors} UI Automation error(s) while reading: the list may be incomplete)")
        return "\n".join(lines)

    @server.tool()
    async def window_restore(handle: int) -> str:
        """Restore a minimized window."""
        wins = await ctx.sync(ctx.backend.list_windows)
        if not any(w.handle == handle for w in wins):
            return "No such window. Call window_list for current handles."
        async with ctx.action("window_restore", detail={"handle": handle}):
            await ctx.sync(ctx.backend.restore, handle)
        return "restored"

    @server.tool()
    async def window_maximize(handle: int) -> str:
        """Maximize a window so its whole content is on screen (a minimized window comes back maximized).
        Use it before window_screenshot or window_controls. It only changes the size: the user can still resize,
        move or minimize the window afterwards."""
        wins = await ctx.sync(ctx.backend.list_windows)
        if not any(w.handle == handle for w in wins):
            return "No such window. Call window_list for current handles."
        async with ctx.action("window_maximize", is_input=True, detail={"handle": handle}):
            done = await ctx.sync(ctx.backend.maximize, handle)
        if done is False:
            return ("Windows did not maximize that window (fixed-size windows such as dialogs and Calculator cannot be). "
                    "It stays as it is: read it with window_screenshot.")
        return "maximized"

    async def bring_to_front(handle: int) -> bool:
        """Focus a window and confirm it is really the foreground one (Windows sometimes refuses the first try)."""
        for _ in range(4):
            await ctx.sync(ctx.backend.focus, handle)
            await asyncio.sleep(0.3)
            fg = await ctx.sync(ctx.backend.foreground)
            if fg and fg.handle == handle:
                return True
        return False

    # The window the user was looking at (usually the Claude chat) before browser work took the screen: remembered once per job,
    # put back when the job ends so the user lands where they started.
    ctx.origin_handle = None

    async def remember_origin(skip: int | None = None) -> None:
        if ctx.origin_handle is not None:
            return
        try:
            fg = await ctx.sync(ctx.backend.foreground)
        except Exception:
            return
        if fg and fg.handle != skip:
            ctx.origin_handle = fg.handle

    async def return_to_origin() -> str:
        h, ctx.origin_handle = ctx.origin_handle, None
        if h is None:
            return "no earlier window was remembered"
        try:
            wins = await ctx.sync(ctx.backend.list_windows)
            win = next((w for w in wins if w.handle == h), None)
            if win is None:
                return "the window you started from no longer exists"
            if win.minimized:
                await ctx.sync(ctx.backend.restore, h)
            ok = await bring_to_front(h)
        except Exception as e:
            return f"could not go back to the starting window ({type(e).__name__})"
        return f"back in the window you started from ({h})" if ok else "Windows would not bring the starting window forward"

    ctx.remember_origin = remember_origin
    ctx.return_to_origin = return_to_origin

    @server.tool()
    async def focus_return() -> str:
        """Take the user back to the window they were in before browser work started (remembered by target_open_url and
        scout_explore, usually the Claude chat). Call it at the very end of a batch of site checks. It is also done automatically
        when scout_status sees no exploration running."""
        async with ctx.action("focus_return", is_input=True):
            return await return_to_origin()

    @server.tool()
    async def target_open_url(url: str) -> str:
        """Open an address in a NEW TAB of the window the user marked as the target, and bring that window to the front so the
        user is looking at the page and can solve a Cloudflare / captcha check. Use this, not key_press/key_type, to open a site
        in the user's marked browser window: it restores the window if it is minimized, checks it is really in front before it
        types and again after the new tab opens, and types nothing if it is not. Needs a marked window (window_target)."""
        try:
            addr = normalize_address(url)
        except ValueError as e:
            return f"Refused: {e}. Nothing was opened."
        blocked = effective_blocked_hosts([*ctx.cfg.browser.blocked_hosts, ctx.cfg.server.public_host])
        if host_blocked(addr, blocked):
            return "Refused: that site is off limits for the browser tools. Nothing was opened."
        info = await ctx.target_info()
        if not info["hwnd"]:
            return ("No window is marked, so nothing was opened. Ask the user to mark their browser window from the tray menu, "
                    "or find it with window_list.")
        h = info["hwnd"]
        async with ctx.action("target_open_url", is_input=True, detail={"url": addr[:200], "handle": h}):
            await remember_origin(skip=h)
            if info["minimized"]:
                await ctx.sync(ctx.backend.restore, h)
            if not await bring_to_front(h):
                return ("Could not bring the marked window to the front, so nothing was typed. "
                        "Ask the user to click that window, then try again.")
            await ctx.sync(ctx.backend.press, "ctrl+t")
            await asyncio.sleep(0.4)
            fg = await ctx.sync(ctx.backend.foreground)
            if not fg or fg.handle != h:                    # lost focus after the new tab opened: do not type into some other window
                return ("The marked window lost focus right after the new tab opened, so the address was NOT typed. "
                        "A stray new tab may have opened in another window.")
            await ctx.sync(ctx.backend.type_text, addr + "\n")
        return (f"Opened {addr} in a new tab of the marked window ({h}) and brought it to the front. "
                "Take a window_screenshot of it to see whether there is a verification page for the user to solve.")

    @server.tool()
    async def window_target() -> str:
        """The window the user marked as the one to work on (handle, state, title), or a note that none is marked.
        Marking is only a note: the window is not locked and the user keeps using it. With no mark, find the window
        by its title with window_list. Either way, window_restore it if it is minimized, window_maximize it, then
        read it with window_screenshot or window_controls."""
        async with ctx.action("window_target"):
            info = await ctx.target_info()
        if not info["hwnd"]:
            return ("No window is marked. Find the window by its title with window_list, restore it if it is minimized, "
                    "maximize it, then read it.")
        return f"{info['hwnd']}\t{'minimized' if info['minimized'] else 'open'}\t{info['title']}"