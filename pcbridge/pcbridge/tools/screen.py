import io
import time

from mcp.server.mcpserver import Image


def register(server, ctx):
    cfg = ctx.cfg.screen

    async def shoot(region, label="Screenshot"):
        async with ctx.action("screenshot"):
            img = await ctx.sync(ctx.backend.screenshot, region)
        full_w = img.width
        scale = 1.0
        if full_w > cfg.max_width:
            scale = full_w / cfg.max_width
            img = img.resize((cfg.max_width, round(img.height / scale)))
        ctx.view.update(ox=region[0] if region else 0, oy=region[1] if region else 0, scale=scale)
        ctx.input_bounds = (img.width, img.height)  # valid screenshot-coordinate extent for mouse tools
        buf = io.BytesIO()
        if cfg.format == "png":
            img.save(buf, "PNG")
        else:
            img.convert("RGB").save(buf, "JPEG", quality=cfg.quality)
        if cfg.save_latest:
            ext = "png" if cfg.format == "png" else "jpg"
            try:
                (ctx.cfg.data_dir / f"latest_screenshot.{ext}").write_bytes(buf.getvalue())
            except OSError:
                pass
        return [Image(data=buf.getvalue(), format=cfg.format),
                f"{label} {img.width}x{img.height}px (scale {scale:.2f} to real screen)."]

    @server.tool()
    async def screenshot(x: int | None = None, y: int | None = None,
                         width: int | None = None, height: int | None = None) -> list:
        """Capture the screen, or a region relative to the active monitor in physical pixels.
        Give all four region values together. The image may be downscaled; all click/move/drag
        coordinates are in the pixels of the MOST RECENT screenshot you took."""
        values = (x, y, width, height)
        supplied = tuple(value is not None for value in values)
        if any(supplied) and not all(supplied):
            return ["A screenshot region needs all four values: x, y, width and height."]
        region = None
        if all(supplied):
            left, top, monitor_width, monitor_height = await ctx.sync(ctx.backend.monitor_rect)
            if x < 0 or y < 0 or width <= 0 or height <= 0:
                return ["A screenshot region must start at non-negative coordinates and have positive width and height."]
            if x + width > monitor_width or y + height > monitor_height:
                return [f"The screenshot region must fit inside the active monitor ({monitor_width}x{monitor_height})."]
            region = (x, y, width, height)
        return await shoot(region)

    @server.tool()
    async def window_screenshot(handle: int) -> list:
        """Capture just one window (handle from window_list), cropped to the active monitor. Cheaper than a full
        screenshot. Coordinates in later clicks refer to this image, like any screenshot."""
        wins = await ctx.sync(ctx.backend.list_windows)
        win = next((w for w in wins if w.handle == handle), None)
        if win is None:
            return ["No such window. Call window_list for current handles."]
        if win.minimized:
            return ["That window is minimized. Restore it first with window_restore."]
        if getattr(ctx.cfg.safety, "block_screenshots_when_sensitive", False):
            low = win.title.lower()
            for kw in ctx.cfg.safety.blocked_window_keywords:
                if kw.lower() in low:
                    return [f"Refused: that window looks sensitive ('{kw}'). Ask the user."]
        ml, mt, mw, mh = await ctx.sync(ctx.backend.monitor_rect)
        l, t, r, b = win.rect
        x0, y0 = max(l - ml, 0), max(t - mt, 0)
        x1, y1 = min(r - ml, mw), min(b - mt, mh)
        if x1 - x0 < 5 or y1 - y0 < 5:
            return ["That window is not on the monitor Claude controls. Use select_monitor or move the window."]
        return await shoot((x0, y0, x1 - x0, y1 - y0), label=f"Window '{win.title[:40]}'")

    @server.tool()
    async def latest_screenshot_file() -> str:
        """Path of the most recent screenshot saved on the PC (for tools that need a file), with its age."""
        for ext in ("jpg", "png"):
            p = ctx.cfg.data_dir / f"latest_screenshot.{ext}"
            if p.exists():
                age = max(0, round(time.time() - p.stat().st_mtime))
                return f"{p.resolve()} ({p.stat().st_size} bytes, taken {age}s ago)"
        return "No screenshot has been saved yet. Take one with the screenshot tool first."

    @server.tool()
    async def screen_info() -> str:
        """Which monitor is controlled and every monitor that exists (sizes in real pixels)."""
        rects = await ctx.sync(ctx.backend.monitors)
        cur = ctx.backend.monitor_index
        lines = [f"Controlling monitor {cur} ({rects[cur - 1][2]}x{rects[cur - 1][3]})."]
        for i, (l, t, w, h) in enumerate(rects, 1):
            lines.append(f"  monitor {i}: {w}x{h} at ({l},{t})" + ("  <- active" if i == cur else ""))
        if len(rects) > 1:
            lines.append("Use select_monitor(n) to switch; take a new screenshot afterwards.")
        return "\n".join(lines)

    @server.tool()
    async def select_monitor(number: int) -> str:
        """Switch which monitor screenshots, clicks and typing refer to (1 = primary). Take a fresh screenshot afterwards."""
        try:
            await ctx.sync(ctx.backend.set_monitor, number)
        except ValueError as e:
            return str(e)
        ctx.view.update(ox=0, oy=0, scale=1.0)       # old screenshot coordinates no longer mean anything
        ctx.input_bounds = (0, 0)                   # require a fresh screenshot on the newly selected monitor
        ctx.announce_monitor()
        ctx.safety.audit("ok", tool="select_monitor", monitor=number)
        w, h = await ctx.sync(ctx.backend.screen_size)
        return f"Now controlling monitor {number} ({w}x{h}). Take a new screenshot before clicking."