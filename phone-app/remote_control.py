"""Authenticated, bounded command queue for Automizer's remote phone-control session.

This module is deliberately transport- and UI-independent. The HTTP handler and PCBridge
adapter can each open the same SQLite file; commands are never exposed by this module as
an unauthenticated network endpoint.
"""
from __future__ import annotations

import ctypes
import hashlib
import hmac
import json
import os
import math
import re
import secrets
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

PROTOCOL_VERSION = 1
DEFAULT_SESSION_SECONDS = 10 * 60
MAX_SESSION_SECONDS = 60 * 60
MAX_COMMAND_TTL_SECONDS = 60
DEFAULT_COMMAND_TTL_SECONDS = 30
MAX_PENDING_COMMANDS = 20
MAX_ENROLLED_DEVICES = 5
SESSION_HEARTBEAT_TIMEOUT_SECONDS = 60
MAX_TEXT_LENGTH = 512
MAX_SCREENSHOT_WIDTH = 1600
CLOCK_SKEW_MS = 5 * 60 * 1000
NONCE_RETENTION_SECONDS = 10 * 60
MAX_AUTH_BODY_BYTES = 64 * 1024
MAX_FRAME_BYTES = 1_500_000
MAX_FRAME_BODY_BYTES = 2_200_000
MAX_FRAME_WIDTH = 1600
MAX_FRAME_HEIGHT = 4096
ALLOWED_REQUESTS = frozenset({
    ("POST", "/api/remote-control/start"),
    ("POST", "/api/remote-control/state"),
    ("POST", "/api/remote-control/stop"),
    ("POST", "/api/remote-control/poll"),
    ("POST", "/api/remote-control/result"),
    ("POST", "/api/remote-control/frame"),
})

ALLOWED_ACTIONS = frozenset({
    "STATUS", "SCREENSHOT", "TAP", "SWIPE", "TYPE_TEXT", "BACK", "HOME", "RECENTS",
})
_NONCE = re.compile(r"^[0-9a-f]{32}$")
_DEVICE_ID = re.compile(r"^[a-f0-9-]{16,64}$")


class RemoteControlError(ValueError):
    """A request violated the remote-control protocol or session contract."""


_DPAPI_PREFIX = b"ACDP1:"


def _dpapi_transform(data: bytes, *, protect: bool) -> bytes:
    """Encrypt/decrypt bytes with Windows DPAPI in the current user's security scope."""
    if os.name != "nt":
        raise RemoteControlError("Remote-control key storage requires Windows user-scoped DPAPI.")
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [
            ("cbData", wintypes.DWORD),
            ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
        ]

    source_buffer = ctypes.create_string_buffer(data, len(data))
    source = DATA_BLOB(
        len(data),
        ctypes.cast(source_buffer, ctypes.POINTER(ctypes.c_ubyte)),
    )
    target = DATA_BLOB()
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    flags = 0x1  # CRYPTPROTECT_UI_FORBIDDEN

    if protect:
        function = crypt32.CryptProtectData
        function.argtypes = [
            ctypes.POINTER(DATA_BLOB), wintypes.LPCWSTR, ctypes.POINTER(DATA_BLOB),
            ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DATA_BLOB),
        ]
        function.restype = wintypes.BOOL
        ok = function(ctypes.byref(source), "Automizer remote-control device key",
                      None, None, None, flags, ctypes.byref(target))
    else:
        function = crypt32.CryptUnprotectData
        function.argtypes = [
            ctypes.POINTER(DATA_BLOB), ctypes.c_void_p, ctypes.POINTER(DATA_BLOB),
            ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(DATA_BLOB),
        ]
        function.restype = wintypes.BOOL
        ok = function(ctypes.byref(source), None, None, None, None, flags, ctypes.byref(target))

    if not ok:
        code = ctypes.get_last_error()
        raise RemoteControlError(f"Windows DPAPI could not process the remote-control key (error {code}).")
    try:
        return ctypes.string_at(target.pbData, target.cbData)
    finally:
        kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        kernel32.LocalFree.restype = ctypes.c_void_p
        kernel32.LocalFree(ctypes.cast(target.pbData, ctypes.c_void_p))


def _protect_secret(secret: bytes) -> bytes:
    if not isinstance(secret, bytes) or len(secret) != 32:
        raise RemoteControlError("Device secret must be 256 bits.")
    return _DPAPI_PREFIX + _dpapi_transform(secret, protect=True)


def _unprotect_secret(protected: bytes) -> bytes:
    if not isinstance(protected, bytes) or not protected.startswith(_DPAPI_PREFIX):
        raise RemoteControlError("Stored device key is not DPAPI-protected. Re-enrol this phone.")
    secret = _dpapi_transform(protected[len(_DPAPI_PREFIX):], protect=False)
    if len(secret) != 32:
        raise RemoteControlError("Stored device key is invalid. Re-enrol this phone.")
    return secret


def canonical_json(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sign_request(
    secret: bytes,
    method: str,
    path: str,
    timestamp_ms: int,
    nonce: str,
    body: bytes = b"",
) -> str:
    """Build the request MAC used by both the phone and server test clients."""
    if not isinstance(secret, bytes) or len(secret) != 32:
        raise RemoteControlError("Device secret must be 256 bits.")
    if not isinstance(nonce, str) or not _NONCE.fullmatch(nonce):
        raise RemoteControlError("Nonce must be 16 random bytes encoded as lowercase hex.")
    if method.upper() not in {"GET", "POST"} or not isinstance(path, str) or not path.startswith("/"):
        raise RemoteControlError("Invalid authenticated request target.")
    if isinstance(timestamp_ms, bool) or not isinstance(timestamp_ms, int):
        raise RemoteControlError("Invalid request timestamp.")
    body_hash = hashlib.sha256(body).hexdigest()
    message = f"v{PROTOCOL_VERSION}\n{method.upper()}\n{path}\n{timestamp_ms}\n{nonce}\n{body_hash}".encode()
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


def validate_action(action: str, args: Any) -> dict[str, Any]:
    """Validate and normalize a typed action; reject unknown fields and arbitrary commands."""
    if not isinstance(action, str) or action not in ALLOWED_ACTIONS:
        raise RemoteControlError("Action is not in the remote-control allow-list.")
    if not isinstance(args, dict) or any(not isinstance(key, str) for key in args):
        raise RemoteControlError("Action arguments must be an object with string keys.")

    def exact(allowed: set[str]) -> None:
        extra = set(args) - allowed
        if extra:
            raise RemoteControlError(f"Unsupported arguments: {', '.join(sorted(extra))}.")

    def coordinate(name: str) -> float:
        value = args.get(name)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise RemoteControlError(f"{name} must be a finite normalized coordinate.")
        number = float(value)
        if not 0.0 <= number <= 1.0:
            raise RemoteControlError(f"{name} must be between 0 and 1.")
        return number

    if action in {"STATUS", "BACK", "HOME", "RECENTS"}:
        exact(set())
        return {}
    if action == "SCREENSHOT":
        exact({"width"})
        width = args.get("width", 1280)
        if isinstance(width, bool) or not isinstance(width, int) or not 320 <= width <= MAX_SCREENSHOT_WIDTH:
            raise RemoteControlError(f"Screenshot width must be between 320 and {MAX_SCREENSHOT_WIDTH}.")
        return {"width": width}
    if action == "TAP":
        exact({"x", "y"})
        return {"x": coordinate("x"), "y": coordinate("y")}
    if action == "SWIPE":
        exact({"x1", "y1", "x2", "y2", "duration_ms"})
        duration = args.get("duration_ms", 300)
        if isinstance(duration, bool) or not isinstance(duration, int) or not 50 <= duration <= 2000:
            raise RemoteControlError("Swipe duration must be between 50 and 2000 ms.")
        return {
            "x1": coordinate("x1"), "y1": coordinate("y1"),
            "x2": coordinate("x2"), "y2": coordinate("y2"),
            "duration_ms": duration,
        }
    if action == "TYPE_TEXT":
        exact({"text"})
        value = args.get("text")
        if not isinstance(value, str) or not value or len(value) > MAX_TEXT_LENGTH or "\x00" in value:
            raise RemoteControlError(f"Text must contain 1 to {MAX_TEXT_LENGTH} characters and no NUL bytes.")
        return {"text": value}
    raise RemoteControlError("Unsupported action.")


class RemoteControlStore:
    """SQLite-backed device enrollment, sessions and one-time typed commands.

    The default database lives under the user's .automizer directory, outside the public
    repository. Each process opens its own instance against the same file. SQLite's
    BEGIN IMMEDIATE transactions serialize queue updates across the phone server and PC tools.
    """

    def __init__(
        self, path: str | Path | None = None, clock: Callable[[], float] = time.time,
        frame_dir: str | Path | None = None,
    ):
        if path is None:
            path = Path.home() / ".automizer" / "remote-control.db"
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.frame_dir = Path(frame_dir) if frame_dir is not None else (
            Path(self.path).parent / "remote-frames" if self.path != ":memory:"
            else Path.home() / ".automizer" / "remote-frames"
        )
        self._clock = clock
        self._lock = threading.RLock()
        self._db = sqlite3.connect(self.path, timeout=5.0, isolation_level=None, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.execute("PRAGMA busy_timeout=5000")
        if self.path != ":memory:":
            self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS devices (
                device_id TEXT PRIMARY KEY,
                secret BLOB NOT NULL,
                created_at REAL NOT NULL,
                revoked INTEGER NOT NULL DEFAULT 0
            );
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                device_id TEXT NOT NULL REFERENCES devices(device_id),
                owner TEXT NOT NULL,
                started_at REAL NOT NULL,
                expires_at REAL NOT NULL,
                state TEXT NOT NULL CHECK (state IN ('active','stopped','expired')),
                last_sequence INTEGER NOT NULL DEFAULT 0,
                last_seen_at REAL NOT NULL DEFAULT 0
            );
            CREATE INDEX IF NOT EXISTS sessions_device_state ON sessions(device_id, state, expires_at);
            CREATE TABLE IF NOT EXISTS commands (
                command_id TEXT PRIMARY KEY,
                session_id TEXT NOT NULL REFERENCES sessions(session_id),
                sequence INTEGER NOT NULL,
                action TEXT NOT NULL,
                issued_by TEXT NOT NULL,
                args_json TEXT NOT NULL,
                issued_at REAL NOT NULL,
                expires_at REAL NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('pending','delivered','acked','expired','cancelled')),
                delivered_at REAL,
                acked_at REAL,
                result_json TEXT,
                UNIQUE(session_id, sequence)
            );
            CREATE INDEX IF NOT EXISTS commands_session_state ON commands(session_id, status, sequence);
            CREATE TABLE IF NOT EXISTS nonces (
                device_id TEXT NOT NULL REFERENCES devices(device_id),
                nonce TEXT NOT NULL,
                used_at REAL NOT NULL,
                PRIMARY KEY(device_id, nonce)
            );
            CREATE TABLE IF NOT EXISTS frames (
                command_id TEXT PRIMARY KEY REFERENCES commands(command_id),
                session_id TEXT NOT NULL REFERENCES sessions(session_id),
                device_id TEXT NOT NULL REFERENCES devices(device_id),
                file_path TEXT NOT NULL,
                width INTEGER NOT NULL,
                height INTEGER NOT NULL,
                byte_count INTEGER NOT NULL,
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS frames_session_time ON frames(session_id, created_at);
        """)
        # Existing local development databases may predate the heartbeat column.
        columns = {row["name"] for row in self._db.execute("PRAGMA table_info(sessions)")}
        if "last_seen_at" not in columns:
            self._db.execute(
                "ALTER TABLE sessions ADD COLUMN last_seen_at REAL NOT NULL DEFAULT 0"
            )
            self._db.execute("UPDATE sessions SET last_seen_at=started_at WHERE last_seen_at=0")

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _now(self) -> float:
        return float(self._clock())

    def enroll_device(self, device_id: str | None = None) -> tuple[str, bytes]:
        """Create a paired control identity; return its one-time secret to the enrollment flow."""
        identifier = device_id or uuid.uuid4().hex
        if not _DEVICE_ID.fullmatch(identifier):
            raise RemoteControlError("Invalid device ID.")
        secret = secrets.token_bytes(32)
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                count = self._db.execute(
                    "SELECT COUNT(*) AS n FROM devices WHERE revoked=0"
                ).fetchone()["n"]
                if count >= MAX_ENROLLED_DEVICES:
                    raise RemoteControlError("The remote-control device limit has been reached.")
                self._db.execute(
                    "INSERT INTO devices(device_id, secret, created_at, revoked) VALUES(?,?,?,0)",
                    (identifier, _protect_secret(secret), self._now()),
                )
                self._db.execute("COMMIT")
            except sqlite3.IntegrityError:
                self._db.execute("ROLLBACK")
                raise RemoteControlError("Device ID is already enrolled.") from None
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return identifier, secret

    def revoke_device(self, device_id: str) -> None:
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                changed = self._db.execute(
                    "UPDATE devices SET revoked=1, secret=zeroblob(32) WHERE device_id=?", (device_id,)
                ).rowcount
                if not changed:
                    raise RemoteControlError("Device is not enrolled.")
                self._db.execute(
                    "UPDATE sessions SET state='stopped' WHERE device_id=? AND state='active'",
                    (device_id,),
                )
                self._db.execute("""
                    UPDATE commands SET status='cancelled', args_json='{}'
                    WHERE session_id IN (SELECT session_id FROM sessions WHERE device_id=?)
                      AND status IN ('pending','delivered')
                """, (device_id,))
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise

    def authenticate(
        self,
        device_id: str,
        method: str,
        path: str,
        timestamp_ms: int,
        nonce: str,
        body: bytes,
        signature: str,
    ) -> bool:
        if not isinstance(device_id, str) or not _DEVICE_ID.fullmatch(device_id):
            raise RemoteControlError("Invalid device identity.")
        if not isinstance(nonce, str) or not _NONCE.fullmatch(nonce):
            raise RemoteControlError("Invalid request nonce.")
        if (method.upper(), path) not in ALLOWED_REQUESTS:
            raise RemoteControlError("Request target is outside the remote-control API.")
        body_limit = MAX_FRAME_BODY_BYTES if path == "/api/remote-control/frame" else MAX_AUTH_BODY_BYTES
        if not isinstance(body, bytes) or len(body) > body_limit:
            raise RemoteControlError("Request body is too large or invalid.")
        if not isinstance(signature, str) or not re.fullmatch(r"[0-9a-f]{64}", signature):
            raise RemoteControlError("Invalid request signature.")
        if isinstance(timestamp_ms, bool) or not isinstance(timestamp_ms, int):
            raise RemoteControlError("Invalid request timestamp.")
        now = self._now()
        if abs(int(now * 1000) - timestamp_ms) > CLOCK_SKEW_MS:
            raise RemoteControlError("Request timestamp has expired.")
        with self._lock:
            row = self._db.execute(
                "SELECT secret, revoked FROM devices WHERE device_id=?", (device_id,)
            ).fetchone()
            if row is None or row["revoked"]:
                raise RemoteControlError("Device is not authorized.")
            expected = sign_request(_unprotect_secret(bytes(row["secret"])), method, path, timestamp_ms, nonce, body)
            if not hmac.compare_digest(expected, str(signature)):
                raise RemoteControlError("Request authentication failed.")
            self._db.execute("BEGIN IMMEDIATE")
            try:
                self._db.execute(
                    "DELETE FROM nonces WHERE used_at < ?", (now - NONCE_RETENTION_SECONDS,)
                )
                try:
                    self._db.execute(
                        "INSERT INTO nonces(device_id, nonce, used_at) VALUES(?,?,?)",
                        (device_id, nonce, now),
                    )
                except sqlite3.IntegrityError:
                    raise RemoteControlError("Request nonce has already been used.") from None
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return True

    def start_session(
        self,
        device_id: str,
        owner: str,
        duration_seconds: int = DEFAULT_SESSION_SECONDS,
    ) -> dict[str, Any]:
        if isinstance(duration_seconds, bool) or not isinstance(duration_seconds, int):
            raise RemoteControlError("Session duration must be an integer.")
        if not 60 <= duration_seconds <= MAX_SESSION_SECONDS:
            raise RemoteControlError(f"Session duration must be between 60 and {MAX_SESSION_SECONDS} seconds.")
        label = str(owner).strip()
        if not label or len(label) > 80:
            raise RemoteControlError("Session owner must contain 1 to 80 characters.")
        now = self._now()
        session_id = uuid.uuid4().hex
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                device = self._db.execute(
                    "SELECT revoked FROM devices WHERE device_id=?", (device_id,)
                ).fetchone()
                if device is None or device["revoked"]:
                    raise RemoteControlError("Device is not authorized.")
                self._expire_locked(now)
                active = self._db.execute(
                    "SELECT session_id FROM sessions WHERE device_id=? AND state='active'",
                    (device_id,),
                ).fetchone()
                if active:
                    raise RemoteControlError("A remote-control session is already active.")
                self._db.execute("""
                    INSERT INTO sessions(session_id, device_id, owner, started_at, expires_at, state, last_seen_at)
                    VALUES(?,?,?,?,?,'active',?)
                """, (session_id, device_id, label, now, now + duration_seconds, now))
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return self.session_status(session_id)

    def stop_session(self, session_id: str, device_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute(
                    "SELECT state, device_id FROM sessions WHERE session_id=?", (session_id,)
                ).fetchone()
                if row is None:
                    raise RemoteControlError("Session does not exist.")
                if device_id is not None and row["device_id"] != device_id:
                    raise RemoteControlError("Session is not owned by this device.")
                self._db.execute(
                    "UPDATE sessions SET state='stopped' WHERE session_id=? AND state='active'",
                    (session_id,),
                )
                self._db.execute("""
                    UPDATE commands SET status='cancelled', args_json='{}'
                    WHERE session_id=? AND status IN ('pending','delivered')
                """, (session_id,))
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return self.session_status(session_id)

    def session_status(self, session_id: str, device_id: str | None = None) -> dict[str, Any]:
        now = self._now()
        with self._lock:
            self._expire_locked(now)
            row = self._db.execute(
                "SELECT session_id, device_id, owner, started_at, expires_at, state FROM sessions WHERE session_id=?",
                (session_id,),
            ).fetchone()
        if row is None:
            raise RemoteControlError("Session does not exist.")
        if device_id is not None and row["device_id"] != device_id:
            raise RemoteControlError("Session is not owned by this device.")
        return dict(row)

    def enqueue(
        self,
        session_id: str,
        action: str,
        args: Any,
        issued_by: str,
        ttl_seconds: int = DEFAULT_COMMAND_TTL_SECONDS,
    ) -> dict[str, Any]:
        normalized = validate_action(action, args)
        actor = str(issued_by).strip()
        if not actor or len(actor) > 80:
            raise RemoteControlError("Command issuer must contain 1 to 80 characters.")
        if isinstance(ttl_seconds, bool) or not isinstance(ttl_seconds, int):
            raise RemoteControlError("Command expiry must be an integer.")
        if not 1 <= ttl_seconds <= MAX_COMMAND_TTL_SECONDS:
            raise RemoteControlError(f"Command expiry must be between 1 and {MAX_COMMAND_TTL_SECONDS} seconds.")
        now = self._now()
        command_id = uuid.uuid4().hex
        with self._lock:
            self._expire_locked(now)
            self._db.execute("BEGIN IMMEDIATE")
            try:
                session = self._db.execute("""
                    SELECT state, expires_at, last_sequence, last_seen_at FROM sessions WHERE session_id=?
                """, (session_id,)).fetchone()
                if session is None:
                    raise RemoteControlError("Session does not exist.")
                if session["state"] != "active" or session["expires_at"] <= now:
                    raise RemoteControlError("Remote-control session is not active.")
                count = self._db.execute("""
                    SELECT COUNT(*) AS n FROM commands
                    WHERE session_id=? AND status IN ('pending','delivered')
                """, (session_id,)).fetchone()["n"]
                if count >= MAX_PENDING_COMMANDS:
                    raise RemoteControlError("Remote-control command queue is full.")
                sequence = int(session["last_sequence"]) + 1
                self._db.execute(
                    "UPDATE sessions SET last_sequence=? WHERE session_id=?",
                    (sequence, session_id),
                )
                expires = min(now + ttl_seconds, float(session["expires_at"]))
                self._db.execute("""
                    INSERT INTO commands(command_id, session_id, sequence, action, issued_by, args_json,
                                          issued_at, expires_at, status)
                    VALUES(?,?,?,?,?,?,?,?,'pending')
                """, (command_id, session_id, sequence, action, actor,
                      canonical_json(normalized).decode(), now, expires))
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return {
            "command_id": command_id, "session_id": session_id, "sequence": sequence,
            "action": action, "issued_at": now, "expires_at": expires,
        }

    def fetch_next(self, session_id: str, device_id: str) -> dict[str, Any] | None:
        now = self._now()
        with self._lock:
            self._expire_locked(now)
            self._db.execute("BEGIN IMMEDIATE")
            try:
                session = self._db.execute("""
                    SELECT state, device_id FROM sessions WHERE session_id=?
                """, (session_id,)).fetchone()
                if session is None or session["device_id"] != device_id or session["state"] != "active":
                    raise RemoteControlError("Session is not active for this device.")
                self._db.execute(
                    "UPDATE sessions SET last_seen_at=? WHERE session_id=?", (now, session_id)
                )
                row = self._db.execute("""
                    SELECT command_id, sequence, action, args_json, issued_at, expires_at
                    FROM commands
                    WHERE session_id=? AND status='pending' AND expires_at>?
                    ORDER BY sequence LIMIT 1
                """, (session_id, now)).fetchone()
                if row is None:
                    self._db.execute("COMMIT")
                    return None
                changed = self._db.execute("""
                    UPDATE commands SET status='delivered', delivered_at=?
                    WHERE command_id=? AND status='pending'
                """, (now, row["command_id"])).rowcount
                if changed != 1:
                    raise RemoteControlError("Command was already claimed.")
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return {
            "command_id": row["command_id"], "session_id": session_id,
            "sequence": row["sequence"], "action": row["action"],
            "args": json.loads(row["args_json"]), "issued_at": row["issued_at"],
            "expires_at": row["expires_at"],
        }

    def acknowledge(
        self, session_id: str, command_id: str, ok: bool, message: str = "",
        device_id: str | None = None,
    ) -> dict[str, Any]:
        if not isinstance(ok, bool):
            raise RemoteControlError("Command result must include a boolean success value.")
        note = str(message)
        if len(note) > 200 or "\x00" in note:
            raise RemoteControlError("Command result message is too long or invalid.")
        result = canonical_json({"ok": ok, "message": note}).decode()
        now = self._now()
        with self._lock:
            self._expire_locked(now)
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute("""
                    SELECT c.status, c.result_json, s.device_id
                    FROM commands c JOIN sessions s ON s.session_id=c.session_id
                    WHERE c.command_id=? AND c.session_id=?
                """, (command_id, session_id)).fetchone()
                if row is None:
                    raise RemoteControlError("Command does not belong to this session.")
                if device_id is not None and row["device_id"] != device_id:
                    raise RemoteControlError("Command is not owned by this device.")
                if row["status"] == "acked":
                    prior = json.loads(row["result_json"] or "{}")
                    if prior != json.loads(result):
                        raise RemoteControlError("Command was already acknowledged with a different result.")
                    self._db.execute("COMMIT")
                    return {"acknowledged": True, "duplicate": True}
                if row["status"] != "delivered":
                    raise RemoteControlError("Command is not awaiting acknowledgement.")
                self._db.execute("""
                    UPDATE commands
                    SET status='acked', acked_at=?, result_json=?, args_json='{}'
                    WHERE command_id=?
                """, (now, result, command_id))
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
        return {"acknowledged": True, "duplicate": False}

    def _expire_locked(self, now: float) -> None:
        self._db.execute("""
            UPDATE sessions SET state='expired'
            WHERE state='active' AND (
                expires_at<=? OR last_seen_at<=?
            )
        """, (now, now - SESSION_HEARTBEAT_TIMEOUT_SECONDS))
        self._db.execute("""
            UPDATE commands SET status='cancelled', args_json='{}'
            WHERE status IN ('pending','delivered')
              AND session_id IN (SELECT session_id FROM sessions WHERE state IN ('stopped','expired'))
        """)
        self._db.execute("""
            UPDATE commands SET status='expired', args_json='{}'
            WHERE status IN ('pending','delivered') AND expires_at<=?
        """, (now,))

    def record_frame(
        self, session_id: str, device_id: str, command_id: str,
        image_bytes: bytes, width: int, height: int,
    ) -> dict[str, Any]:
        """Persist a validated screenshot only for an outstanding SCREENSHOT command."""
        if not isinstance(image_bytes, bytes) or not 0 < len(image_bytes) <= MAX_FRAME_BYTES:
            raise RemoteControlError("Screenshot payload is empty or too large.")
        if not isinstance(session_id, str) or not re.fullmatch(r"[a-f0-9]{32}", session_id):
            raise RemoteControlError("Invalid session ID.")
        if not isinstance(command_id, str) or not re.fullmatch(r"[a-f0-9]{32}", command_id):
            raise RemoteControlError("Invalid command ID.")
        if not isinstance(width, int) or isinstance(width, bool) or not 1 <= width <= MAX_FRAME_WIDTH:
            raise RemoteControlError("Screenshot width is invalid.")
        if not isinstance(height, int) or isinstance(height, bool) or not 1 <= height <= MAX_FRAME_HEIGHT:
            raise RemoteControlError("Screenshot height is invalid.")
        now = self._now()
        self.purge_old_frames()
        destination = self.frame_dir / session_id / f"{command_id}.jpg"
        with self._lock:
            self._expire_locked(now)
            self._db.execute("BEGIN IMMEDIATE")
            try:
                row = self._db.execute("""
                    SELECT c.action, c.status, c.expires_at, s.device_id, s.state
                    FROM commands c JOIN sessions s ON s.session_id=c.session_id
                    WHERE c.command_id=? AND c.session_id=?
                """, (command_id, session_id)).fetchone()
                if row is None or row["device_id"] != device_id:
                    raise RemoteControlError("Screenshot command is not owned by this device.")
                if row["action"] != "SCREENSHOT" or row["status"] != "delivered":
                    raise RemoteControlError("No outstanding screenshot command matches this upload.")
                if row["state"] != "active" or row["expires_at"] <= now:
                    raise RemoteControlError("Screenshot command or session has expired.")
                destination.parent.mkdir(parents=True, exist_ok=True)
                protected_frame = _DPAPI_PREFIX + _dpapi_transform(image_bytes, protect=True)
                temporary = destination.with_suffix(".tmp")
                temporary.write_bytes(protected_frame)
                temporary.replace(destination)
                self._db.execute("""
                    INSERT OR REPLACE INTO frames(command_id, session_id, device_id, file_path,
                                                   width, height, byte_count, created_at)
                    VALUES(?,?,?,?,?,?,?,?)
                """, (command_id, session_id, device_id, str(destination), width, height, len(image_bytes), now))
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                try:
                    if destination.exists():
                        destination.unlink()
                except OSError:
                    pass
                raise
        return {"received": True, "command_id": command_id, "width": width,
                "height": height, "byte_count": len(image_bytes)}

    def purge_old_frames(self) -> int:
        """Remove unclaimed screenshots after five minutes."""
        cutoff = self._now() - 300
        with self._lock:
            rows = self._db.execute(
                "SELECT command_id, file_path FROM frames WHERE created_at<?", (cutoff,)
            ).fetchall()
            self._db.executemany(
                "DELETE FROM frames WHERE command_id=?", [(row["command_id"],) for row in rows]
            )
        for row in rows:
            try:
                Path(row["file_path"]).unlink(missing_ok=True)
            except OSError:
                pass
        return len(rows)

    def frame_bytes(self, session_id: str, command_id: str) -> bytes | None:
        """Read and delete a returned frame so screenshots do not accumulate on disk."""
        now = self._now()
        path: Path | None = None
        with self._lock:
            row = self._db.execute("""
                SELECT f.file_path, f.byte_count, f.created_at, s.state
                FROM frames f JOIN sessions s ON s.session_id=f.session_id
                WHERE f.session_id=? AND f.command_id=?
            """, (session_id, command_id)).fetchone()
            if row is None:
                return None
            path = Path(row["file_path"])
            valid = (
                row["state"] == "active"
                and now - float(row["created_at"]) <= 60
                and row["byte_count"] <= MAX_FRAME_BYTES
            )
            if valid:
                try:
                    protected_frame = path.read_bytes()
                    if len(protected_frame) > MAX_FRAME_BYTES + 4096 or not protected_frame.startswith(_DPAPI_PREFIX):
                        data = b""
                    else:
                        data = _dpapi_transform(
                            protected_frame[len(_DPAPI_PREFIX):], protect=False
                        )
                except (OSError, RemoteControlError):
                    data = b""
            else:
                data = b""
            self._db.execute(
                "DELETE FROM frames WHERE session_id=? AND command_id=?", (session_id, command_id)
            )
        try:
            path.unlink(missing_ok=True)
            parent = path.parent
            if parent.exists() and not any(parent.iterdir()):
                parent.rmdir()
        except OSError:
            pass
        return data if valid and len(data) == row["byte_count"] else None

    def active_sessions(self) -> list[dict[str, Any]]:
        """List live sessions for the trusted local PC command adapter; never expose device secrets."""
        now = self._now()
        with self._lock:
            self._expire_locked(now)
            rows = self._db.execute("""
                SELECT session_id, device_id, owner, started_at, expires_at, state
                FROM sessions WHERE state='active' ORDER BY started_at
            """).fetchall()
        return [dict(row) for row in rows]

    def enrolled_devices(self) -> list[dict[str, Any]]:
        """List device identifiers and lifecycle state without returning secret material."""
        now = self._now()
        with self._lock:
            self._expire_locked(now)
            rows = self._db.execute("""
                SELECT d.device_id, d.created_at, d.revoked,
                       s.session_id AS active_session_id,
                       s.expires_at AS active_session_expires_at
                FROM devices d
                LEFT JOIN sessions s ON s.device_id=d.device_id AND s.state='active'
                ORDER BY d.created_at DESC
            """).fetchall()
        return [dict(row) for row in rows]

    def device_status(self, device_id: str) -> dict[str, Any]:
        now = self._now()
        with self._lock:
            self._expire_locked(now)
            row = self._db.execute("""
                SELECT device_id, created_at, revoked FROM devices WHERE device_id=?
            """, (device_id,)).fetchone()
            if row is None:
                raise RemoteControlError("Device does not exist.")
            active = self._db.execute("""
                SELECT session_id, owner, started_at, expires_at, state
                FROM sessions WHERE device_id=? AND state='active' ORDER BY started_at DESC LIMIT 1
            """, (device_id,)).fetchone()
        result = dict(row)
        result["active_session"] = dict(active) if active else None
        return result

    def command_status(self, command_id: str) -> dict[str, Any]:
        now = self._now()
        with self._lock:
            self._expire_locked(now)
            row = self._db.execute("""
                SELECT command_id, session_id, sequence, action, issued_by, issued_at, expires_at,
                       status, delivered_at, acked_at, result_json
                FROM commands WHERE command_id=?
            """, (command_id,)).fetchone()
        if row is None:
            raise RemoteControlError("Command does not exist.")
        result = dict(row)
        result["result"] = json.loads(result.pop("result_json") or "{}")
        return result
