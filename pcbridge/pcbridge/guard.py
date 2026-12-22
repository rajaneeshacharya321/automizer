"""Outermost ASGI layer in front of the MCP app (the part that faces the tunnel).

Only paths under /<secret>/ reach the MCP app; everything else gets a bare 404 and is written to the audit log.
Scanners that keep guessing get a 429 (and one summary audit line per minute instead of a line per request).
Requests that carry the right secret are never throttled here, so a noisy attacker cannot lock you out.
"""
from __future__ import annotations

import hmac
import time


class AuthGuard:
    def __init__(self, app, secret: str, max_bad_per_min: int = 20, audit=None):
        self.app = app
        self._secret = secret.encode()
        self.max_bad = max(1, int(max_bad_per_min))
        self._audit = audit or (lambda *a, **k: None)
        self._bad: list[float] = []
        self._flood_logged = float("-inf")

    def _is_ours(self, path: str) -> bool:
        parts = path.split("/", 2)                      # "", "<secret>", "mcp"
        seg = parts[1] if len(parts) > 1 else ""
        return hmac.compare_digest(seg.encode(), self._secret)

    @staticmethod
    def _client(scope) -> str:
        for k, v in scope.get("headers", []):
            if k == b"x-forwarded-for":                 # set by ngrok / cloudflared: the real caller
                return v.decode("latin-1")[:64]
        c = scope.get("client")
        return c[0] if c else "?"

    async def __call__(self, scope, receive, send):
        kind = scope["type"]
        if kind == "lifespan" or self._is_ours(scope.get("path", "")):
            await self.app(scope, receive, send)
            return

        now = time.monotonic()
        self._bad = [t for t in self._bad if now - t < 60]
        self._bad.append(now)
        del self._bad[:-max(1000, self.max_bad + 1)]        # a flood must not grow this without limit
        flooded = len(self._bad) > self.max_bad
        if not flooded:
            path = scope.get("path", "")
            if self._secret and self._secret.decode() in path:   # right secret, wrong place: keep it out of the log
                path = "(contains the secret)"
            self._audit("auth_bad_path", client=self._client(scope), method=scope.get("method", kind),
                        path=path[:16])
        elif now - self._flood_logged > 60:
            self._flood_logged = now
            self._audit("auth_flood", client=self._client(scope), per_minute=len(self._bad))

        if kind == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        status, body = (429, b"Too Many Requests") if flooded else (404, b"Not Found")
        headers = [(b"content-type", b"text/plain"), (b"content-length", str(len(body)).encode())]
        if flooded:
            headers.append((b"retry-after", b"60"))
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})
