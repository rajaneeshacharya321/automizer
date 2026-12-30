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
STATUSES = {"active", "paused", "pausing", "stopping", "stopped", "completed", "limited", "blocked", "needs_review"}
_DEFAULT_PATH = Path.home() / ".automizer" / "continue_campaigns.json"


def _bounded_text(value, limit: int) -> str:
    return str(value or "").strip()[:limit]


def _prompt(value, label: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{label} must be text.")
    text = value.strip()
    if len(text) > MAX_PROMPT_CHARS:
        raise ValueError(f"{label} cannot exceed {MAX_PROMPT_CHARS} characters.")
    return text


def normalize_target(username: str, raw: dict) -> dict:
    """Validate a single agent's independent prompt sequence and runtime settings."""
    if not isinstance(username, str):
        raise ValueError("Every campaign target needs an agent username.")
    name = username.strip()[:120]
    if not name:
        raise ValueError("Every campaign target needs an agent username.")
    if len(username.strip()) > 120:
        raise ValueError("Agent usernames cannot exceed 120 characters.")
    if not isinstance(raw, dict):
        raise ValueError(f"Campaign settings for {name} must be an object.")
    prompts = raw.get("prompts", [])
    if not isinstance(prompts, list) or len(prompts) > MAX_PROMPTS:
        raise ValueError(f"{name}: prompts must be a list of at most {MAX_PROMPTS} items.")
    prompts = [_prompt(p, f"{name}: prompt {i + 1}") for i, p in enumerate(prompts)]
    if any(not p for p in prompts):
        raise ValueError(f"{name}: prompts cannot be blank.")
    repeat_prompt = _prompt(raw.get("repeat_prompt", ""), f"{name}: repeat_prompt")
    if not prompts and not repeat_prompt:
        raise ValueError(f"{name}: add at least one prompt or a repeating prompt.")
    maximum = raw.get("max_sends", len(prompts) + (1 if repeat_prompt else 0) or 1)
    delay = raw.get("delay_seconds", 6)
    if type(maximum) is not int or not 1 <= maximum <= MAX_SENDS:
        raise ValueError(f"{name}: max_sends must be between 1 and {MAX_SENDS}.")
    if type(delay) is not int or not 6 <= delay <= MAX_DELAY_SECONDS:
        raise ValueError(f"{name}: delay_seconds must be between 6 and {MAX_DELAY_SECONDS}.")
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
        "uncertain_response_key": "",
        "uncertain_prompt": "",
        "pause_after_pending": False,
        "stop_after_pending": False,
        "status_after_pending": "",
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
    return target.get("repeat_prompt") or None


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
            for name, target in cleaned.items():
                old = merged.get(name)
                if old:
                    if old.get("pending_response_key"):
                        raise ValueError(f"{name}: a prompt is still being sent; wait for its outcome before editing this campaign.")
                    target["sent"] = int(old.get("sent", 0))
                    target["last_response_key"] = old.get("last_response_key", "")
                    if old.get("status") in ("limited", "blocked", "needs_review"):
                        target["status"] = old["status"]
                        target["last_error"] = old.get("last_error", "")
                        target["uncertain_response_key"] = old.get("uncertain_response_key", "")
                        target["uncertain_prompt"] = old.get("uncertain_prompt", "")
                    elif int(target.get("sent", 0)) >= int(target.get("max_sends", 0)):
                        target["status"] = "completed"
                    elif target.get("enabled"):
                        target["status"] = ACTIVE if enabled else "paused"
                    else:
                        target["status"] = "paused"
                elif not enabled and target.get("enabled"):
                    target["status"] = "paused"
                merged[name] = target
            data["targets"] = merged
            data["enabled"] = any(t.get("status") == ACTIVE for t in merged.values())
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
                if name in wanted and target.get("enabled") and target.get("status") not in ("limited", "blocked", "needs_review", "completed", "pausing", "stopping"):
                    target["status"] = ACTIVE
            data["enabled"] = any(t.get("status") == ACTIVE for t in data["targets"].values())
            data["updated_at"] = time.time()
            self._write(data)
            return data

    def stop(self, usernames: list[str] | None = None) -> dict:
        with self._locked():
            data = self._read()
            wanted = {str(n) for n in usernames} if usernames is not None else set(data["targets"])
            for name, target in data["targets"].items():
                if name not in wanted or target.get("status") in ("completed", "limited", "blocked", "needs_review"):
                    continue
                if target.get("pending_response_key"):
                    target["status"] = "stopping"
                    target["stop_after_pending"] = True
                    target["pause_after_pending"] = False
                else:
                    target["status"] = "stopped"
                    target["stop_after_pending"] = False
                    target["pause_after_pending"] = False
                    target["status_after_pending"] = ""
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
            if target and not (
                reason == "paused"
                and (target.get("status") in ("limited", "blocked", "needs_review", "completed")
                     or target.get("status_after_pending") in ("limited", "blocked", "needs_review"))
            ):
                target["last_error"] = _bounded_text(reason, 200)
                if target.get("pending_response_key"):
                    target["status"] = "pausing"
                    target["pause_after_pending"] = reason == "paused"
                    target["stop_after_pending"] = False
                    target["status_after_pending"] = "" if reason == "paused" else reason
                else:
                    target["status"] = reason
                    target["pause_after_pending"] = False
                    target["stop_after_pending"] = False
                    target["status_after_pending"] = ""
                    target["pending_response_key"] = ""
                    target["pending_prompt"] = ""
                    target["pending_since"] = 0.0
                data["enabled"] = any(t.get("status") == ACTIVE for t in data["targets"].values())
                data["updated_at"] = time.time()
                self._write(data)
            return data

    def recover_inflight(self) -> dict:
        """A watcher restart cannot know whether a reserved prompt was sent; require owner review."""
        with self._locked():
            data = self._read()
            changed = False
            for target in data["targets"].values():
                if target.get("pending_response_key"):
                    target["status"] = "needs_review"
                    target["last_error"] = "Automation restarted while this prompt was in flight. Verify the chat before resuming."
                    target["uncertain_response_key"] = target.get("pending_response_key", "")
                    target["uncertain_prompt"] = target.get("pending_prompt", "")
                    target["pending_response_key"] = ""
                    target["pending_prompt"] = ""
                    target["pending_since"] = 0.0
                    target["pause_after_pending"] = False
                    target["stop_after_pending"] = False
                    target["status_after_pending"] = ""
                    changed = True
            if changed:
                data["enabled"] = any(t.get("status") == ACTIVE for t in data["targets"].values())
                data["updated_at"] = time.time()
                self._write(data)
            return data

    def resolve_review(self, username: str, outcome: str) -> dict:
        """Owner records whether an uncertain send reached the provider, or confirms a blocker was resolved."""
        if outcome not in ("sent", "not_sent", "resolved"):
            raise ValueError("Review outcome must be sent, not_sent, or resolved.")
        with self._locked():
            data = self._read()
            target = data["targets"].get(username)
            if not target or target.get("status") not in ("needs_review", "blocked", "limited"):
                raise ValueError(f"{username}: no campaign is waiting for review.")
            key = target.get("uncertain_response_key", "")
            prompt = target.get("uncertain_prompt", "")
            if key and prompt:
                if outcome not in ("sent", "not_sent"):
                    raise ValueError("Inspect the chat and confirm whether the uncertain prompt was sent.")
                if outcome == "sent":
                    target["sent"] = int(target.get("sent", 0)) + 1
                    target["last_response_key"] = key
            elif outcome != "resolved":
                raise ValueError("There is no uncertain prompt; use resolved after fixing the blocked screen.")
            target["uncertain_response_key"] = ""
            target["uncertain_prompt"] = ""
            target["pause_after_pending"] = False
            target["stop_after_pending"] = False
            target["status_after_pending"] = ""
            target["last_error"] = ""
            target["status"] = "completed" if next_prompt({**target, "status": ACTIVE}) is None else "paused"
            data["enabled"] = any(t.get("status") == ACTIVE for t in data["targets"].values())
            data["updated_at"] = time.time()
            self._write(data)
            return data

    def claim(self, username: str, response_key: str, now: float | None = None) -> str | None:
        """Reserve one response event before typing; a stale reservation is never resent blindly."""
        key = _bounded_text(response_key, 300)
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
                data["enabled"] = any(t.get("status") == ACTIVE for t in data["targets"].values())
                data["updated_at"] = time.time()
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
            stop_after = bool(target.get("stop_after_pending")) or target.get("status") == "stopping"
            pause_after = bool(target.get("pause_after_pending")) or target.get("status") == "pausing"
            forced_status = target.get("status_after_pending", "")
            if result == "started":
                target["sent"] = int(target.get("sent", 0)) + 1
                target["last_response_key"] = response_key
                target["last_error"] = forced_status or ""
                if next_prompt({**target, "status": ACTIVE}) is None:
                    target["status"] = "completed"
                elif forced_status in ("limited", "blocked", "needs_review"):
                    target["status"] = forced_status
                elif stop_after:
                    target["status"] = "stopped"
                elif pause_after:
                    target["status"] = "paused"
                else:
                    target["status"] = ACTIVE
            elif "not sure" in result.casefold() or "pasted" in result.casefold():
                target["status"] = "needs_review"
                target["last_error"] = _bounded_text(result, 300)
                target["uncertain_response_key"] = response_key
                target["uncertain_prompt"] = target.get("pending_prompt", "")
            else:
                # Definite non-send: release the reservation so a later safe tick can retry the same event.
                target["last_error"] = forced_status or _bounded_text(result, 300)
                target["status"] = forced_status if forced_status in ("limited", "blocked", "needs_review") else (
                    "stopped" if stop_after else "paused" if pause_after else ACTIVE
                )
            target["pending_response_key"] = ""
            target["pending_prompt"] = ""
            target["pending_since"] = 0.0
            target["stop_after_pending"] = False
            target["pause_after_pending"] = False
            target["status_after_pending"] = ""
            data["enabled"] = any(t.get("status") == ACTIVE for t in data["targets"].values())
            data["updated_at"] = time.time() if now is None else float(now)
            self._write(data)
            return data
