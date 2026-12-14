"""Safety layer. Every tool call passes through Safety.gate() before it touches the machine."""
from __future__ import annotations

import asyncio
import json
import threading
import time
import uuid
from pathlib import Path

from mcp.server.mcpserver.exceptions import ToolError


class Blocked(ToolError):
    """An action was refused. As a ToolError its message reaches the model, so it knows why and stops."""


class Safety:
    def __init__(self, cfg, bus):
        self.cfg = cfg
        self.bus = bus
        self._panic = threading.Event()
        self._paused = threading.Event()
        self._pause_reason = ""
        self._stamps: list[float] = []
        self._pending: dict[str, asyncio.Future] = {}
        self._audit_path: Path = cfg.data_dir / "audit.jsonl"

    # ---- state toggled by hotkeys / overlay (thread-safe) -------------------
    @property
    def panicked(self) -> bool:
        return self._panic.is_set()

    @property
    def paused(self) -> bool:
        return self._paused.is_set()

    def panic(self, source="hotkey"):
        self._panic.set()
        self.bus.publish("panic", source=source)
        self.audit("panic", source=source)

    def reset(self):
        self._panic.clear()
        self._paused.clear()
        self.bus.publish("reset")
        self.audit("reset")

    def pause(self, reason="user is typing"):
        self._pause_reason = reason
        self._paused.set()
        self.bus.publish("paused", reason=reason)

    def resume(self):
        self._paused.clear()
        self.bus.publish("resumed")

    # ---- gate ---------------------------------------------------------------
    async def gate(self, name: str, foreground_title: str = "", is_input: bool = False):
        if self.panicked:
            raise Blocked("Emergency stop is active. The user must reset it before any action can run.")

        waited = 0.0
        while self.paused:
            if waited >= self.cfg.safety.pause_wait_s:
                raise Blocked(f"The user paused the agent ({self._pause_reason}). Try again later.")
            await asyncio.sleep(0.1)
            waited += 0.1
            if self.panicked:
                raise Blocked("Emergency stop is active.")

        now = time.monotonic()
        self._stamps = [t for t in self._stamps if now - t < 1.0]
        if len(self._stamps) >= self.cfg.safety.max_actions_per_sec:
            raise Blocked("Rate limit hit. Slow down and retry.")
        self._stamps.append(now)

        if is_input and foreground_title:
            low = foreground_title.lower()
            for kw in self.cfg.safety.blocked_window_keywords:
                if kw.lower() in low:
                    what = "Input" if is_input and name != "screenshot" else "Action"
                    raise Blocked(f"{what} refused: the focused window looks sensitive ('{kw}'). Ask the user.")

    # ---- approvals (answered from the overlay) --------------------------------
    # Tools that always ask, even when a pcbridge.toml overrides safety.require_approval with a shorter list:
    # fs_add_root widens what Claude may touch, so a stale config must never switch its prompt off; the opt-in network
    # tools (git_push/pull/merge, http_request_remote) reach beyond this PC, so the connector URL alone is never enough.
    ALWAYS_ASK = frozenset({"fs_add_root", "git_push", "git_pull", "git_merge", "http_request_remote", "scout_explore"})

    async def approve(self, tool: str, summary: str) -> None:
        if tool not in self.cfg.safety.require_approval and tool not in self.ALWAYS_ASK:
            return
        if not self.bus.has_subscribers:
            raise Blocked(f"'{tool}' needs approval, but the overlay is not connected. Ask the user to start it.")
        rid = uuid.uuid4().hex[:8]
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        self.bus.publish("approval_request", id=rid, tool=tool, summary=summary)
        try:
            ok = await asyncio.wait_for(fut, self.cfg.safety.approval_timeout_s)
        except asyncio.TimeoutError:
            raise Blocked("Approval timed out. The user did not respond.")
        finally:
            self._pending.pop(rid, None)
        if not ok:
            raise Blocked("The user denied this action.")

    def answer_approval(self, rid: str, ok: bool):
        fut = self._pending.get(rid)
        if fut and not fut.done():
            fut.get_loop().call_soon_threadsafe(fut.set_result, bool(ok))

    # ---- audit log ------------------------------------------------------------
    def audit(self, event: str, **data):
        try:
            with self._audit_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "event": event, **data}) + "\n")
        except OSError:
            pass