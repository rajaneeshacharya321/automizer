def register(server, ctx):
    dur = lambda: ctx.cfg.input.move_duration  # noqa: E731

    @server.tool()
    async def mouse_move(x: int, y: int) -> str:
        """Move the cursor to (x, y) in the latest screenshot's pixels."""
        sx, sy = ctx.to_screen(x, y)
        async with ctx.action("mouse_move", is_input=True, target={"x": sx, "y": sy}):
            await ctx.sync(ctx.backend.move, sx, sy, dur())
        return f"moved to {sx},{sy}"

    @server.tool()
    async def mouse_click(x: int, y: int, button: str = "left", clicks: int = 1) -> str:
        """Click at (x, y) in the latest screenshot's pixels. button: left|right|middle. clicks: 1 or 2."""
        if button not in ("left", "right", "middle") or clicks not in (1, 2, 3):
            return "button must be left/right/middle and clicks 1-3"
        sx, sy = ctx.to_screen(x, y)
        async with ctx.action("mouse_click", is_input=True, target={"x": sx, "y": sy},
                              detail={"button": button, "clicks": clicks}):
            await ctx.sync(ctx.backend.move, sx, sy, dur())
            await ctx.sync(ctx.backend.click, sx, sy, button, clicks)
        return f"{button} click x{clicks} at {sx},{sy}"

    @server.tool()
    async def mouse_drag(x1: int, y1: int, x2: int, y2: int) -> str:
        """Drag from (x1, y1) to (x2, y2), latest screenshot's pixels."""
        a, b = ctx.to_screen(x1, y1), ctx.to_screen(x2, y2)
        async with ctx.action("mouse_drag", is_input=True, target={"x": a[0], "y": a[1]},
                              detail={"to": list(b)}):
            await ctx.sync(ctx.backend.drag, *a, *b)
        return f"dragged {a} -> {b}"

    @server.tool()
    async def mouse_scroll(amount: int, x: int | None = None, y: int | None = None) -> str:
        """Scroll the wheel. Positive = up, negative = down. Optionally at (x, y)."""
        t = ctx.to_screen(x, y) if x is not None and y is not None else (None, None)
        async with ctx.action("mouse_scroll", is_input=True,
                              target={"x": t[0], "y": t[1]} if t[0] is not None else None,
                              detail={"amount": amount}):
            await ctx.sync(ctx.backend.scroll, amount, *t)
        return f"scrolled {amount}"

    @server.tool()
    async def key_type(text: str) -> str:
        """Type text into the focused window (unicode ok). A newline presses Enter."""
        shown = text[:200] if ctx.cfg.safety.log_typed_text else f"<{len(text)} chars>"
        async with ctx.action("key_type", is_input=True, detail={"text": shown}):
            await ctx.sync(ctx.backend.type_text, text)
        return f"typed {len(text)} characters"

    @server.tool()
    async def key_press(combo: str) -> str:
        """Press a key or combo, e.g. 'enter', 'ctrl+c', 'alt+tab', 'ctrl+shift+t'."""
        async with ctx.action("key_press", is_input=True, detail={"combo": combo}):
            await ctx.sync(ctx.backend.press, combo)
        return f"pressed {combo}"