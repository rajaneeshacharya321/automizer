def register(server, ctx):
    @server.tool()
    async def clipboard_get() -> str:
        """Read the clipboard text."""
        async with ctx.action("clipboard_get"):
            return await ctx.sync(ctx.backend.clipboard_get)

    @server.tool()
    async def clipboard_set(text: str) -> str:
        """Replace the clipboard text."""
        async with ctx.action("clipboard_set", detail={"chars": len(text)}):
            await ctx.sync(ctx.backend.clipboard_set, text)
        return "clipboard set"