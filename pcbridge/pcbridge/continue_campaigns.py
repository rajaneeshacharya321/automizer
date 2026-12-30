"""Validated, persistent per-agent continuation campaigns.

A campaign is a finite sequence of prompts, optionally followed by a repeating
prompt. Each observed completed response can consume at most one prompt.
"""
from __future__ import annotations

import json
import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path

try:
    import msvcrt
except ImportError:  # pragma: no cover - development on non-Windows hosts
    msvcrt = None

VERSION = 1
MAX_TARGETS = 100
MAX_PROMPTS = 20
MAX_PROMPT_CHARS = 5000
MAX_SENDS = 1000
MAX_DELAY_SECONDS = 3600
ACTIVE = "active"
STATUSES = {"active", "paused", "stopped", "completed", "limited", "blocked", "needs_review"}
_DEFAULT_PATH = Path.home() / ".automizer" / "continue_campaigns.json"


def _text(value, limit=MAX_PROMPT_CHARS):
    return str(value or "").strip()[:limit]


def normalize_target(username: str, raw: dict) -> dict:
    """Validate a single agent's independent prompt sequence and runtime settings."""
    name = _text(username, 120)
    if not name:
        raise ValueError("Every campaign target needs an agent username.")
    if not isinstance(raw, dict):
        raise ValueError(f"Campaign settings for {name} must be an object.")
    prompts = raw.get("prompts", [])
    if not isinstance(prompts, list) or len(prompts) > MAX_PROMPTS:
        raise ValueError(f"{name}: prompts must be a list of at most {MAX_PROMPTS} items.")
    prompts = [_text(p) for p in prompts]
    if any(not p for p in prompts):
        raise ValueError(f"{name}: prompts cannot be blank.")
    repeat_prompt = _text(raw.get("repeat_prompt"))
    if not prompts and not repeat_prompt:
        raise ValueError(f"{name}: add at least one prompt or a repeating prompt.")
    maximum = raw.get("max_sends", len(prompts) or 1)
    delay = raw.get("delay_seconds", 0)
    if type(maximum) is not int or not 1 <= maximum <= MAX_SENDS:
        raise ValueError(f"{name}: max_sends must be between 1 and {MAX_SENDS}.")
    if type(delay) is not int or not 0 <= delay <= MAX_DELAY_SECONDS:
        raise ValueError(f"{name}: delay_seconds must be between 0 and {MAX_DELAY_SECONDS}.")
    enabled = raw.get("enabled", True)
    if type(enabled) is not bool:
        raise ValueError(f"{name}: enabled must be true or false.")
    return {
        "username": name,
        "enabled": enabled,
        "prompts": prompts,
        "repeat_prompt": repeat_prompt,
        "max_sends": maximum,
        "delay_seconds": delay,
        "sent": 0,
        "status": "active" if enabled else "paused",
        "last_response_key": "",
        "pending_response_key": "",
        "pending_prompt": "",
        "pending_since": 0.0,
        "last_error": "",
    }


def next_prompt(target: dict) -> str | None:
    """Return the next prompt, respecting the finite prefix and hard send cap."""
    if not target.get("enabled") or target.get("status") != ACTIVE:
        return None
    sent = int(target.get("sent", 0))
    if sent >= int(target.get("max_sends", 0)):
        return None
    prompts = target.get("prompts") or []
    if sent < len(prompts):
        return prompts[sent]
    return _text(target.get("repeat_prompt")) or None


class CampaignStore:
    """Atomic JSON campaign state with a cross-process lock on Windows."""

    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else _DEFAULT_PATH
        self.lock_path = self.path.with_suffix(self.path.suffix + ".lock")
        self._thread_lock = threading.RLock()

    @contextmanager
    def _locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._thread_lock:
            handle = open(self.lock_path, "a+b")
            try:
                if msvcrt:
                    handle.seek(0)
                    if self.lock_path.stat().st_size == 0:
                        handle.write(b"0")
                        handle.flush()
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
                yield
            finally:
                if msvcrt:
                    try:
                        handle.seek(0)
                        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                    except OSError:
                        pass
                handle.close()

    def _read(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError, TypeError):
            data = {}
        targets = data.get("targets") if isinstance(data, dict) else {}
        return {
            "version": VERSION,
            "enabled": bool(data.get("enabled", False)) if isinstance(data, dict) else False,
            "targets": targets if isinstance(targets, dict) else {},
            "updated_at": data.get("updated_at", 0) if isinstance(data, dict) else 0,
        }

    def _write(self, data: dict) -> None:
        tmp = self.path.with_name(self.path.name + f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        tmp.replace(self.path)

    def snapshot(self) -> dict:
        with self._locked():
            return self._read()

    def configure(self, targets: dict, enabled: bool = True, replace: bool = False) -> dict:
        """Create/update named targets without disturbing other agents; replace=True resets the whole campaign set."""
        if not isinstance(targets, dict) or len(targets) > MAX_TARGETS:
            raise ValueError(f"targets must be an object with at most {MAX_TARGETS} agents.")
        if type(enabled) is not bool or type(replace) is not bool:
            raise ValueError("enabled and replace must be true or false.")
        cleaned = {name: normalize_target(name, raw) for name, raw in targets.items()}
        for target in cleaned.values():
            if target["enabled"]:
                target["status"] = ACTIVE if enabled else "paused"
        with self._locked():
            data = self._read()
            merged = {} if replace else dict(data["targets"])
            merged.update(cleaned)
            data["targets"] = merged
            data["enabled"] = enabled or any(t.get("status") == ACTIVE for t in merged.values())
            data["updated_at"] = time.time()
            self._write(data)
            return data

    def update_targets(self, targets: dict) -> dict:
        """Create or replace only the named targets, preserving other agents' progress."""
        return self.configure(targets, enabled=True, replace=False)

    def start(self, usernames: list[str] | None = None) -> dict:
        with self._locked():
            data = self._read()
            wanted = {str(n) for n in usernames} if usernames is not None else set(data["targets"])
            for name, target in data["targets"].items():
                if name in wanted and target.get("enabled") and target.get("status") not in ("limited", "blocked", "needs_review"):
                    target["status"] = ACTIVE
            data["enabled"] = True
            data["updated_at"] = time.time()
            self._write(data)
            return data

    def stop(self, usernames: list[str] | None = None) -> dict:
        with self._locked():
            data = self._read()
            wanted = {str(n) for n in usernames} if usernames is not None else set(data["targets"])
            for name, target in data["targets"].items():
                if name in wanted and target.get("status") not in ("completed", "limited", "blocked"):
                    target["status"] = "stopped"
                    target["pending_response_key"] = ""
                    target["pending_prompt"] = ""
                    target["pending_since"] = 0.0
            data["enabled"] = any(t.get("status") == ACTIVE for t in data["targets"].values())
            data["updated_at"] = time.time()
            self._write(data)
            return data

    def pause(self, username: str, reason: str = "blocked") -> dict:
        if reason not in ("limited", "blocked", "needs_review", "paused"):
            reason = "blocked"
        with self._locked():
            data = self._read()
            target = data["targets"].get(username)
            if target:
                target["status"] = reason
                target["last_error"] = _text(reason, 200)
                target["pending_response_key"] = ""
                target["pending_prompt"] = ""
                target["pending_since"] = 0.0
                data["updated_at"] = time.time()
                self._write(data)
            return data

    def claim(self, username: str, response_key: str, now: float | None = None) -> str | None:
        """Reserve one response event before typing; a stale reservation is never resent blindly."""
        key = _text(response_key, 300)
        if not key:
            return None
        with self._locked():
            data = self._read()
            target = data["targets"].get(username)
            if not data.get("enabled") or not target or target.get("status") != ACTIVE or not target.get("enabled"):
                return None
            if key == target.get("last_response_key") or key == target.get("pending_response_key"):
                return None
            if target.get("pending_response_key"):
                return None
            prompt = next_prompt(target)
            if prompt is None:
                target["status"] = "completed"
                self._write(data)
                return None
            target["pending_response_key"] = key
            target["pending_prompt"] = prompt
            target["pending_since"] = time.time() if now is None else float(now)
            data["updated_at"] = time.time()
            self._write(data)
            return prompt

    def finish(self, username: str, response_key: str, outcome: str, now: float | None = None) -> dict:
        """Record a send outcome. Ambiguous outcomes pause for human review to prevent duplicate prompts."""
        with self._locked():
            data = self._read()
            target = data["targets"].get(username)
            if not target or target.get("pending_response_key") != response_key:
                return data
            result = str(outcome or "")
            if result == "started":
                target["sent"] = int(target.get("sent", 0)) + 1
                target["last_response_key"] = response_key
                target["last_error"] = ""
                target["status"] = "completed" if next_prompt({**target, "status": ACTIVE}) is None else ACTIVE
            elif "not sure" in result.casefold() or "pasted" in result.casefold():
                target["status"] = "needs_review"
                target["last_error"] = _text(result, 300)
            else:
                # Definite non-send: release the reservation so a later safe tick can retry the same event.
                target["last_error"] = _text(result, 300)
            target["pending_response_key"] = ""
            target["pending_prompt"] = ""
            target["pending_since"] = 0.0
            data["updated_at"] = time.time() if now is None else float(now)
            self._write(data)
            return data
