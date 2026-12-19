"""Shared state handed to every tool module, plus the one wrapper all actions go through."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from .safety import Blocked


class Ctx:
    def __init__(self, cfg, backend, safety, bus):
        self.cfg, self.backend, self.safety, self.bus = cfg, backend, safety, bus
        self.target_hwnd = 0             # the window the user marked as the one to work on: a note, never a lock
        self.hotkeys = None              # set by server.serve() once the keyboard hook is running
        # maps screenshot pixels -> screen pixels: screen = offset + shot * scale
        self.view = {"ox": 0, "oy": 0, "scale": 1.0}

    def to_screen(self, x: float, y: float) -> tuple[int, int]:
        v = self.view
        return round(v["ox"] + x * v["scale"]), round(v["oy"] + y * v["scale"])

    def monitor_info(self) -> dict:
        """The monitor the agent controls, in physical desktop pixels (the overlay follows it)."""
        try:
            left, top, width, height = self.backend.monitor_rect()
        except Exception:
            return {}
        return {"index": self.backend.monitor_index, "left": left, "top": top, "width": width, "height": height}

    def announce_monitor(self):
        info = self.monitor_info()
        if info:
            self.bus.publish("monitor", **info)

    # ---- target window: the one the user marked from the tray menu ------------------------
    # Marking only writes this note. Nothing is focused, moved, resized or locked, and the user keeps using the window.
    async def target_info(self) -> dict:
        """The marked window as {"hwnd", "title", "minimized"}; hwnd is 0 when none is marked or it has been closed."""
        none = {"hwnd": 0, "title": "", "minimized": False}
        if not self.target_hwnd:
            return none
        wins = await self.sync(self.backend.list_windows)
        win = next((w for w in wins if w.handle == self.target_hwnd), None)
        if win is None:                                   # closed since it was marked: drop the note
            self.target_hwnd = 0
            return none
        return {"hwnd": win.handle, "title": win.title, "minimized": bool(win.minimized)}

    async def set_target(self, hwnd: int) -> dict:
        """Mark a window as the target. Raises ValueError when there is no such window."""
        wins = await self.sync(self.backend.list_windows)
        if not any(w.handle == hwnd for w in wins):
            raise ValueError("No such window")
        self.target_hwnd = hwnd
        info = await self.target_info()
        self.bus.publish("target", **info)
        return info

    def clear_target(self):
        self.target_hwnd = 0
        self.bus.publish("target", hwnd=0, title="", minimized=False)

    async def on_target_message(self, msg: dict):
        """The tray menu's choice as the overlay socket delivers it: {"type": "set_target", "hwnd": N} or
        {"type": "clear_target"}. Bad input is audited and ignored, never raised into the socket loop."""
        if msg.get("type") == "clear_target":
            self.clear_target()
            return
        try:
            await self.set_target(int(msg.get("hwnd")))
        except (TypeError, ValueError, OverflowError):
            self.safety.audit("overlay_bad_target", hwnd=str(msg.get("hwnd"))[:20])

    def sync(self, fn, *a, **kw):
        return asyncio.to_thread(fn, *a, **kw)

    @asynccontextmanager
    async def action(self, name: str, *, is_input=False, target=None, detail: dict | None = None,
                     approval: str | None = None, approval_scope: str | None = None):
        """gate -> (approval) -> announce intent -> pause so overlay can highlight -> run -> announce done.
        approval_scope (a domain) lets the user answer "always approve" for tools in Safety.REMEMBERABLE."""
        detail = detail or {}
        fg = await self.sync(self.backend.foreground)
        guard_title = is_input or (name == "screenshot" and getattr(self.cfg.safety, "block_screenshots_when_sensitive", False))
        try:
            await self.safety.gate(name, foreground_title=fg.title if fg else "", is_input=guard_title)
            if approval:
                await self.safety.approve(name, approval, **({"scope": approval_scope} if approval_scope else {}))
        except Blocked as e:
            self.safety.audit("blocked", tool=name, reason=str(e), **detail)
            self.bus.publish("blocked", tool=name, reason=str(e))
            raise
        self.bus.publish("intent", tool=name, target=target, **detail)
        if target is not None or is_input:
            await asyncio.sleep(self.cfg.input.intent_delay_ms / 1000)
            if self.safety.panicked:          # re-check: user may have hit panic during the highlight
                raise Blocked("Emergency stop pressed during the action.")
        try:
            yield
        except Exception as e:
            self.safety.audit("error", tool=name, error=repr(e), **detail)
            self.bus.publish("error", tool=name, error=str(e))
            raise
        self.safety.audit("ok", tool=name, **detail)
        self.bus.publish("done", tool=name)