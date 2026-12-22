"""Client for the pcbridge VS Code extension (vscode-extension/).

The extension answers read-only editor questions on 127.0.0.1 and leaves one small file per VS Code window in
~/.pcbridge/vscode/ with its port, a random token and the folders it has open. Only windows that have an allowed
workspace folder open (or are inside one) are ever asked.
"""
from __future__ import annotations

import http.client
import json
from pathlib import Path

from .safety import Blocked

MAX_REPLY = 4_000_000


class NotAvailable(Exception):
    """No VS Code window with the extension is reachable."""


def _overlaps(a: Path, b: Path) -> bool:
    return a.is_relative_to(b) or b.is_relative_to(a)


class VSCodeBridge:
    def __init__(self, directory: str = "", roots=()):
        self.dir = Path(directory).expanduser() if directory else Path.home() / ".pcbridge" / "vscode"
        self._roots = roots                  # kept as given: a live list, so folders added later (fs_add_root) count too

    @property
    def roots(self) -> list[Path]:
        return [Path(r).expanduser().resolve() for r in self._roots if str(r).strip()]

    def windows(self) -> list[dict]:
        """Announced windows that show an allowed folder, most recently focused first."""
        found = []
        for f in self.dir.glob("*.json"):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                d["port"], d["token"] = int(d["port"]), str(d["token"])
                # One damaged file must not break every VS Code tool, and text is not a list of folders.
                if not 0 < d["port"] < 65536 or not isinstance(d["folders"], list):
                    continue
                d["folders"] = [Path(x).resolve() for x in d["folders"]]
                d["lastFocused"] = float(d.get("lastFocused") or 0)
            except (OSError, ValueError, KeyError, TypeError, OverflowError):
                continue
            if any(_overlaps(a, r) for a in d["folders"] for r in self.roots):
                found.append(d)
        return sorted(found, key=lambda d: d["lastFocused"], reverse=True)

    def call(self, method: str, params: dict | None = None, path: Path | None = None, timeout: float = 20):
        windows = self.windows()
        if path is not None:                  # prefer the window that has this file's folder open
            windows.sort(key=lambda d: not any(path.is_relative_to(f) for f in d["folders"]))
        for w in windows:
            conn = http.client.HTTPConnection("127.0.0.1", w["port"], timeout=timeout)
            try:
                conn.request("POST", "/rpc", body=json.dumps({"method": method, "params": params or {}}),
                             headers={"Authorization": f"Bearer {w['token']}", "Content-Type": "application/json"})
                r = conn.getresponse()
                status, data = r.status, json.loads(r.read(MAX_REPLY))
            except (OSError, ValueError, http.client.HTTPException):
                continue                      # a window that closed without cleaning up
            finally:
                conn.close()
            if status != 200 or not isinstance(data, dict):     # e.g. another server that reused a stale port
                continue
            if not data.get("ok"):
                raise Blocked(f"VS Code: {str(data.get('error'))[:300]}")
            return data.get("result")
        raise NotAvailable()
