"""Android phone tools over adb (USB or wireless debugging). Nothing is installed on the phone."""
import os
import shlex
import shutil
import subprocess

from mcp.server.mcpserver import Image

KEYS = {"home": 3, "back": 4, "recents": 187, "enter": 66, "delete": 67, "power": 26, "volume_up": 24, "volume_down": 25}


def adb(*args, binary=False):
    exe = shutil.which("adb") or os.path.expandvars(r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe")
    r = subprocess.run([exe, *args], capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode:
        raise RuntimeError(r.stderr.decode(errors="replace").strip() or "adb failed: is the phone connected and USB debugging allowed?")
    return r.stdout if binary else r.stdout.decode(errors="replace").strip()


def register(server, ctx):
    async def act(name, *args, **detail):
        async with ctx.action(name, detail=detail):
            if type(ctx.backend).__name__.lower().startswith("dry"):
                return "dry-run: nothing sent to the phone"
            return await ctx.sync(adb, "shell", *args)

    @server.tool()
    async def phone_status() -> str:
        """Phones that adb can see."""
        async with ctx.action("phone_status"):
            return await ctx.sync(adb, "devices", "-l")

    @server.tool()
    async def phone_screenshot() -> Image:
        """Picture of the phone screen. phone_tap and phone_swipe use its pixels."""
        async with ctx.action("phone_screenshot"):
            return Image(data=await ctx.sync(adb, "exec-out", "screencap", "-p", binary=True), format="png")

    @server.tool()
    async def phone_tap(x: int, y: int) -> str:
        """Tap the phone screen."""
        return await act("phone_tap", "input", "tap", str(x), str(y), x=x, y=y) or "tapped"

    @server.tool()
    async def phone_swipe(x1: int, y1: int, x2: int, y2: int, ms: int = 300) -> str:
        """Swipe on the phone screen."""
        return await act("phone_swipe", "input", "swipe", *map(str, (x1, y1, x2, y2, ms))) or "swiped"

    @server.tool()
    async def phone_type(text: str) -> str:
        """Type plain ASCII text into the focused field on the phone."""
        if not text.isascii() or "\n" in text:
            raise ValueError("adb can only type one line of ASCII text")
        return await act("phone_type", "input", "text", shlex.quote(text.replace(" ", "%s")), chars=len(text)) or "typed"

    @server.tool()
    async def phone_key(key: str) -> str:
        """Press home, back, recents, enter, delete, power, volume_up or volume_down."""
        return await act("phone_key", "input", "keyevent", str(KEYS[key.lower()]), key=key) or "pressed"