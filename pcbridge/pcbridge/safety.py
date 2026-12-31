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
        self._allow_all = threading.Event()     # tray "Allow everything": never saved here, off at every server start
        self._stamps: list[float] = []
        self._pending: dict[str, asyncio.Future] = {}
        self._audit_path: Path = cfg.data_dir / "audit.jsonl"
        self._always_path: Path = cfg.data_dir / "approved_scopes.json"   # {"scout_explore": ["example.com", ...]}; delete a line to revoke
        self._always: dict[str, set[str]] = self._load_always()

    # ---- state toggled by hotkeys / overlay (thread-safe) -------------------
    @property
    def panicked(self) -> bool:
        return self._panic.is_set()

    @property
    def paused(self) -> bool:
        return self._paused.is_set()

    def panic(self, source="hotkey"):
        self._panic.set()
        self._allow_all.clear()                 # emergency stop also ends "Allow everything"
        for fut in list(self._pending.values()):   # and cancels waiting approvals: a later "Approve" must not run them
            self._resolve(fut, "panic")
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

    @property
    def allow_all(self) -> bool:
        return self._allow_all.is_set()

    def set_allow_all(self, on: bool):
        on = bool(on) and not self.panicked
        if on == self.allow_all:
            return
        self._allow_all.set() if on else self._allow_all.clear()
        self.audit("allow_all", on=on)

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
    ALWAYS_ASK = frozenset({"fs_add_root", "git_push", "git_pull", "git_merge", "http_request_remote", "scout_explore",
                            "review_record", "review_walk", "wake_agents", "reconnect_connectors", "phone_unlock"})

    # Tools whose approval may be remembered per scope (a domain): the overlay then offers "Always approve <scope>" next to
    # "Approve once" and "Deny". Only scout_explore: it browses a named site in background tabs, and the site is re-checked against
    # the blocked hosts before every call, so a remembered domain never widens what the user excluded. fs_add_root and the
    # git/http tools widen what Claude may touch or reach, so they ask every time.
    REMEMBERABLE = frozenset({"scout_explore", "review_record", "review_walk"})

    def _load_always(self) -> dict[str, set[str]]:
        try:
            raw = json.loads(self._always_path.read_text(encoding="utf-8"))
            return {t: {str(s) for s in v} for t, v in raw.items()
                    if t in self.REMEMBERABLE and isinstance(v, list)}
        except (OSError, ValueError, AttributeError):
            return {}

    def _save_always(self) -> None:
        try:
            tmp = self._always_path.with_suffix(".tmp")
            tmp.write_text(json.dumps({t: sorted(v) for t, v in self._always.items()}, indent=2), encoding="utf-8")
            tmp.replace(self._always_path)
        except OSError:
            pass

    def always_approved(self, tool: str, scope: str | None) -> bool:
        if tool not in self.REMEMBERABLE:
            return False
        have = self._always.get(tool, set())
        return "*" in have or (bool(scope) and scope in have)

    async def approve(self, tool: str, summary: str, scope: str | None = None) -> None:
        if tool not in self.cfg.safety.require_approval and tool not in self.ALWAYS_ASK:
            return
        can_remember = bool(scope) and tool in self.REMEMBERABLE
        if can_remember and self.always_approved(tool, scope):
            self.audit("approved_remembered", tool=tool, scope=scope)
            return
        if self.panicked:                       # pressed between gate() and here
            raise Blocked("Emergency stop is active.")
        # This is the owner's explicit global override. It must work even when
        # the overlay is disconnected; ALWAYS_ASK controls normal mode only.
        if self.allow_all:
            self.audit("approved_allow_all", tool=tool, summary=summary[:300])
            return
        if not self.bus.has_subscribers:
            raise Blocked(f"'{tool}' needs approval, but the overlay is not connected. Ask the user to start it.")
        rid = uuid.uuid4().hex[:8]
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        self.bus.publish("approval_request", id=rid, tool=tool, summary=summary,
                         scope=scope if can_remember else None, can_remember=can_remember)
        try:
            choice = await asyncio.wait_for(fut, self.cfg.safety.approval_timeout_s)
        except asyncio.TimeoutError:
            raise Blocked("Approval timed out. The user did not respond.")
        finally:
            self._pending.pop(rid, None)
        if choice == "panic" or self.panicked:
            raise Blocked("Emergency stop pressed while waiting for approval.")
        if choice == "deny":
            raise Blocked("The user denied this action.")
        if choice == "always" and can_remember:
            self._always.setdefault(tool, set()).add(scope)
            self._save_always()
            self.audit("approval_remembered", tool=tool, scope=scope)
        elif choice == "always_all" and can_remember:
            self._always.setdefault(tool, set()).add("*")      # every site; blocked hosts are refused before any prompt
            self._save_always()
            self.audit("approval_remembered", tool=tool, scope="*")

    def answer_approval(self, rid: str, ok: bool, remember=False):
        """ok False = deny; ok True = approve once; ok True + remember = approve and remember this scope;
        remember == "all" = approve and remember every scope (only honoured for REMEMBERABLE tools)."""
        fut = self._pending.get(rid)
        if fut and not fut.done():
            if not ok:
                choice = "deny"
            elif remember == "all":
                choice = "always_all"
            else:
                choice = "always" if remember else "once"
            self._resolve(fut, choice)

    @staticmethod
    def _resolve(fut: asyncio.Future, choice: str) -> None:
        """Set an approval's answer from any thread. The first answer wins; a second one is ignored."""
        def done():
            if not fut.done():
                fut.set_result(choice)
        fut.get_loop().call_soon_threadsafe(done)

    # ---- audit log ------------------------------------------------------------
    def audit(self, event: str, **data):
        try:
            with self._audit_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"t": time.strftime("%Y-%m-%d %H:%M:%S"), "event": event, **data}) + "\n")
        except OSError:
            pass