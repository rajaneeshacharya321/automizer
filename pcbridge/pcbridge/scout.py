"""Bridge to the Manga Scout browser extension (your REAL Chrome, your real profile).

The extension connects OUT to a local-only websocket (`[scout] port`, default 8767, never tunnel it) and pcbridge sends it a few commands:
`status`, `explore` (visit a manga site the way Scout always did, in background tabs of your browser) and `export` (the recording as a zip).
Why this way round: a browser that is driven over the DevTools protocol is easy for a site to spot (and trips anti-debug scripts); an extension
in your normal browser is not attached to anything, has your real fingerprint and passes Cloudflare checks. pcbridge only orchestrates.

Gate: loopback callers only, an Origin that is an extension (`chrome-extension://<id>`, pinned with `[scout] extension_id` if you like; a web
page can never have that Origin), and a token (pcbridge_data/scout_token.txt, `python -m pcbridge scout-token`) in the first message.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import secrets
from pathlib import Path

from starlette.applications import Starlette
from starlette.routing import WebSocketRoute
from starlette.websockets import WebSocket

from .safety import Blocked

HELLO_TIMEOUT_S = 10
MAX_TEXT_CHARS = 4_000_000
LOOPBACK = ("127.0.0.1", "::1")


def token_path(cfg) -> Path:
    return Path(cfg.data_dir) / "scout_token.txt"


def load_token(cfg, create: bool = True) -> str:
    p = token_path(cfg)
    try:
        t = p.read_text(encoding="utf-8").strip()
    except OSError:
        t = ""
    if len(t) >= 24 or not create:
        return t if len(t) >= 24 else ""
    t = secrets.token_urlsafe(24)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(t, encoding="utf-8")
    return t


def origin_allowed(origin: str | None, extension_id: str = "") -> bool:
    """An extension's Origin only. Web pages (http/https) and a missing Origin are refused."""
    o = (origin or "").strip()
    if extension_id:
        return o == f"chrome-extension://{extension_id.strip()}"
    return o.startswith("chrome-extension://") and len(o) > len("chrome-extension://")


def gate_ok(client_host: str | None, origin: str | None, extension_id: str = "") -> bool:
    return client_host in LOOPBACK and origin_allowed(origin, extension_id)


class ScoutHub:
    """One extension connection at a time (a newer one replaces an older one: the extension's service worker restarts now and then)."""

    title = "Manga Scout"              # used in messages
    kind = "scout"                     # prefix of the audit events
    path = "/scout"                    # websocket path on [scout] port
    pin_setting = "extension_id"       # [scout] key that may pin the extension's id
    max_text = MAX_TEXT_CHARS

    def __init__(self, cfg, audit):
        self.cfg, self.audit = cfg, audit
        self.token = load_token(cfg)
        self.sock = None
        self.hello: dict = {}
        self.max_bytes = int(cfg.scout.max_zip_mb) * 1024 * 1024
        self._pending: dict[int, asyncio.Future] = {}
        self._meta: dict[int, dict] = {}
        self._bin_for: int | None = None
        self._next = 1

    @property
    def connected(self) -> bool:
        return self.sock is not None

    def gate(self, client_host, origin) -> bool:
        return gate_ok(client_host, origin, getattr(self.cfg.scout, self.pin_setting, ""))

    async def handle(self, sock, m: dict) -> bool:
        """A message the extension sends on its own (not an answer). True = dealt with."""
        return False

    # ---- one connection ---------------------------------------------------------------------
    async def serve_socket(self, sock) -> None:
        """Runs for the lifetime of one (already accepted) websocket."""
        try:
            first = await asyncio.wait_for(sock.receive(), HELLO_TIMEOUT_S)
            hello = json.loads(first.get("text") or "")
        except (asyncio.TimeoutError, ValueError, TypeError, AttributeError):
            self.audit(f"{self.kind}_ws_refused", reason="no valid hello")
            await sock.close(code=1008)
            return
        token = str(hello.get("token", "")) if isinstance(hello, dict) else ""
        if not isinstance(hello, dict) or hello.get("type") != "hello" or not hmac.compare_digest(token.encode(), self.token.encode()):
            self.audit(f"{self.kind}_ws_refused", reason="bad token")
            await sock.close(code=1008)
            return
        old = self.sock
        self.sock = sock
        self.hello = {"version": str(hello.get("version", ""))[:20]}
        if old is not None:
            try:
                await old.close(code=1012)
            except Exception:
                pass
        await sock.send_text(json.dumps({"type": "ready"}))
        self.audit(f"{self.kind}_connected", version=self.hello["version"])
        try:
            await self._read_loop(sock)
        finally:
            if self.sock is sock:
                self.sock, self.hello = None, {}
                self._fail_all(f"The {self.title} extension disconnected.")
                self.audit(f"{self.kind}_disconnected")

    async def _read_loop(self, sock) -> None:
        while True:
            msg = await sock.receive()
            if msg.get("type") == "websocket.disconnect":
                return
            data = msg.get("bytes")
            if data is not None:
                rid, self._bin_for = self._bin_for, None
                fut = self._pending.get(rid)
                if fut is not None and not fut.done():
                    meta = self._meta.pop(rid, {})
                    meta["_bytes"] = data
                    fut.set_result(meta)
                continue
            text = msg.get("text")
            if not text or len(text) > self.max_text:
                continue
            try:
                m = json.loads(text)
            except ValueError:
                continue
            if not isinstance(m, dict) or m.get("type") in ("ping", "pong"):
                continue
            if await self.handle(sock, m):
                continue
            rid = m.get("id")
            fut = self._pending.get(rid)
            if fut is None or fut.done():
                continue
            if m.get("binary") and m.get("ok"):
                size = int(m.get("size") or 0)
                if size > self.max_bytes:
                    fut.set_exception(Blocked(f"The recording is {size // 1048576} MB, more than [scout] max_zip_mb ({self.cfg.scout.max_zip_mb})."))
                    continue
                self._bin_for, self._meta[rid] = rid, m
                continue
            fut.set_result(m)

    def _fail_all(self, why: str) -> None:
        for fut in self._pending.values():
            if not fut.done():
                fut.set_exception(Blocked(why))
        self._bin_for = None

    # ---- commands -----------------------------------------------------------------------------
    async def call(self, cmd: str, timeout: float = 30, **args) -> dict:
        sock = self.sock
        if sock is None:
            raise Blocked(f"The {self.title} extension is not connected. In Chrome open the extension's popup, paste the token "
                          "(python -m pcbridge scout-token) and press Link, and keep Chrome open.")
        rid, self._next = self._next, self._next + 1
        fut = asyncio.get_running_loop().create_future()
        self._pending[rid] = fut
        try:
            await sock.send_text(json.dumps({"id": rid, "cmd": cmd, **args}))
            res = await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            raise Blocked(f"The extension did not answer '{cmd}' within {int(timeout)}s.")
        finally:
            self._pending.pop(rid, None)
            self._meta.pop(rid, None)
            if self._bin_for == rid:
                self._bin_for = None
        if not res.get("ok"):
            raise Blocked(f"The extension refused '{cmd}': {str(res.get('error', 'no reason given'))[:300]}")
        return res


def _route(hub: ScoutHub) -> WebSocketRoute:
    async def ws(sock: WebSocket):
        origin = sock.headers.get("origin")
        host = sock.client.host if sock.client else None
        if not hub.gate(host, origin):
            hub.audit(f"{hub.kind}_ws_refused", origin=(origin or "")[:80], host=str(host)[:40])
            await sock.close(code=1008)
            return
        await sock.accept()
        await hub.serve_socket(sock)

    return WebSocketRoute(hub.path, ws)


def scout_app(*hubs: ScoutHub | None) -> Starlette:
    """One local port for every extension hub given (Manga Scout, Review Scout)."""
    return Starlette(routes=[_route(h) for h in hubs if h is not None])
