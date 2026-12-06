ELEVATED = ("That window runs as administrator and pcbridge does not, so Windows hides its controls and blocks clicks and "
            "typing into it. Any input there has to be done by the user.")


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
        """Bring a window (by handle from window_list) to the front."""
        async with ctx.action("window_focus", is_input=True, detail={"handle": handle}):
            await ctx.sync(ctx.backend.focus, handle)
        return "focused"

    @server.tool()
    async def window_minimize(handle: int | None = None) -> str:
        """Minimize a window; with no handle, minimize the focused one. Use this to clear the screen."""
        async with ctx.action("window_minimize", detail={"handle": handle}):
            h = handle
            if h is None:
                fg = await ctx.sync(ctx.backend.foreground)
                h = fg.handle if fg else None
            if h is None:
                return "nothing to minimize"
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
        if len(lines) == 1:
            if await ctx.sync(ctx.backend.elevation_blocks, handle):
                lines.append(ELEVATED)
            elif errors:
                lines.append("No controls could be read. Use a screenshot.")
            else:
                lines.append("No named controls found. This app may not expose them; use a screenshot.")
        elif len(items) >= max_items:
            lines.append(f"(stopped at {max_items} controls; raise max_items for more)")
        if errors:
            lines.append(f"({errors} UI Automation error(s) while reading: the list may be incomplete)")
        return "\n".join(lines)

    @server.tool()
    async def window_restore(handle: int) -> str:
        """Restore a minimized window."""
        async with ctx.action("window_restore", detail={"handle": handle}):
            await ctx.sync(ctx.backend.restore, handle)
        return "restored"