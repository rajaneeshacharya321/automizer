"""Shared state handed to every tool module, plus the one wrapper all actions go through."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from .safety import Blocked


class Ctx:
    def __init__(self, cfg, backend, safety, bus):
        self.cfg, self.backend, self.safety, self.bus = cfg, backend, safety, bus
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

    def sync(self, fn, *a, **kw):
        return asyncio.to_thread(fn, *a, **kw)

    @asynccontextmanager
    async def action(self, name: str, *, is_input=False, target=None, detail: dict | None = None,
                     approval: str | None = None):
        """gate -> (approval) -> announce intent -> pause so overlay can highlight -> run -> announce done."""
        detail = detail or {}
        fg = await self.sync(self.backend.foreground)
        guard_title = is_input or (name == "screenshot" and getattr(self.cfg.safety, "block_screenshots_when_sensitive", False))
        try:
            await self.safety.gate(name, foreground_title=fg.title if fg else "", is_input=guard_title)
            if approval:
                await self.safety.approve(name, approval)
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