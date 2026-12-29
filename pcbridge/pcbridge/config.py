"""Settings: defaults + optional pcbridge.toml, exposed as nested attributes (cfg.safety.rate_limit)."""
from __future__ import annotations

import copy
import secrets
import tomllib
from pathlib import Path
from types import SimpleNamespace

DEFAULTS: dict = {
    "server": {
        "host": "127.0.0.1",
        "port": 8765,
        "overlay_port": 8766,          # local-only websocket for the overlay app, never tunnel this
        "secret": "",                  # URL path secret; `python -m pcbridge init` fills it in
        "allowed_hosts": ["127.0.0.1:*", "localhost:*"],   # add your tunnel hostname here
        "allowed_origins": ["http://127.0.0.1:*", "http://localhost:*", "https://claude.ai"],
        "public_host": "",             # your tunnel hostname, e.g. "my-bridge.ngrok-free.dev" (no https://, no path)
        "max_bad_requests": 20,        # wrong-secret requests per minute before the server answers 429 for a while
    },
    "tunnel": {
        "command": [],                 # optional: program the launcher keeps running, e.g.
                                       # ["ngrok", "http", "--url=my-bridge.ngrok-free.dev", "8765"]
    },
    "screen": {
        "monitor": 1,                  # 1 = primary
        "max_width": 1280,             # screenshots are downscaled to this width
        "format": "jpeg",              # jpeg is far cheaper in tokens than png
        "quality": 80,
        "save_latest": True,           # keep the newest screenshot as pcbridge_data/latest_screenshot.<ext> (overwritten each time)
    },
    "input": {
        "move_duration": 0.0,          # 0 = teleport. Raise (e.g. 0.25) for a smoother cursor
        "intent_delay_ms": 250,        # time the overlay gets to highlight a target before the action fires
    },
    "safety": {
        "max_actions_per_sec": 8,
        "pause_wait_s": 120,           # how long a tool waits while the user is typing a prompt
        "blocked_window_keywords": ["password", "keepass", "bitwarden", "1password", "user account control"],
        "block_screenshots_when_sensitive": False,   # True: also refuse screenshots while a blocked window is focused
        "require_approval": ["shell_run", "fs_delete", "run_command_risky"],   # a tool NOT listed here never asks
        "approval_timeout_s": 60,
        "log_typed_text": False,
    },
    "browser": {
        "enabled": False,              # separate Chromium driven by Playwright (own profile, none of your logins)
        "headless": False,             # False: you can watch the window
        "blocked_hosts": ["anthropic.com"],   # claude.ai chat is allowed
        "max_snapshot_chars": 8000,
    },
    "workspace": {
        "roots": [],                   # folders Claude may read and edit, e.g. ['C:\\Users\\me\\Downloads\\Automizer']. Empty = file tools off
        "blocked_files": ["pcbridge.toml", "ngrok.yml", ".env", ".env.*", "*.pem", "*.key", "*.pfx", "id_rsa*",
                          "id_ed25519*", "*.kdbx", "credentials*", "secrets.*"],
        "skip_dirs": [".git", "node_modules", ".venv", "venv", "__pycache__", ".mypy_cache", ".pytest_cache",
                      "dist", "build", ".gradle", ".idea"],
        "max_read_chars": 60000,
        "vscode_dir": "",              # where the pcbridge VS Code extension announces its window. Empty = ~/.pcbridge/vscode
    },
    "shell": {
        "enabled": False,
        "allowed_commands": [],        # first word must be in this list, e.g. ["git", "dir", "python"]
        "timeout_s": 30,
    },
    "network": {                       # opt-in extras LocalBridge does not have; every call asks in the overlay, always
        "git": False,                  # true: git_push / git_pull / git_merge (configured remotes only, no force push, pull is --ff-only)
        "http": False,                 # true: http_request_remote (other hosts on the internet; http_request stays for this PC)
        "git_timeout_s": 120,          # push / fetch limit (10..600)
        "http_timeout_s": 30,          # whole-request limit, redirects included
        "http_max_bytes": 200000,      # answer is cut here
        "http_max_redirects": 5,       # 0..10, each one re-checked
        "http_allow_private": False,   # true: also allow your own network (192.168.x.x ...); this PC is never allowed
        "blocked_hosts": [],           # extra hosts refused (anthropic.com and your tunnel host always are)
    },
    "auralis": {                       # find-my-phone through the Auralis server on this PC; nothing is registered until both are set
        "url": "",                     # this PC only, with the port, e.g. "http://127.0.0.1:8787"
        "config_file": "",             # absolute path of Auralis's access-config.local.json (holds controllerToken)
    },
    "scout": {                         # link to the Manga Scout Chrome extension (your real browser); needs [workspace] roots
        "enabled": False,              # true: open a local-only websocket for the extension and register the scout_* tools
        "port": 8767,                  # 127.0.0.1 only, never tunnel it; must differ from server.port and server.overlay_port
        "extension_id": "",            # optional: pin the extension's id (chrome://extensions) so no other extension can connect
        "max_zip_mb": 200,             # largest recording accepted from the extension
        "recordings_dir": "scout_recordings",   # relative to the first workspace root (or absolute inside one)
        "plugins_dir": "manga_dl_pc/plugins",   # where scout_make_plugin writes <site>.py (manga_dl's plugins folder)
        "blocked_hosts": [],           # extra sites scout_explore refuses (anthropic.com / your tunnel host always are)
        "review_dir": "",              # where Review Scout's files are written. Empty = Downloads/QuizScout
        "review_extension_id": "",     # optional: pin Review Scout's extension id (extension_id pins Manga Scout's)
    },
    "hotkeys": {
        "enabled": True,
        "trigger": "copilot",          # "copilot" (Win+Shift+F23) or "ctrl+alt+space"
        # Emergency stop and its reset: one or more of ctrl/alt/shift/win plus ONE key, e.g. "ctrl+alt+insert".
        # Keys: a-z, 0-9, f1-f24, insert, delete, home, end, pageup, pagedown, backspace, space, esc, pause,
        # scrolllock, printscreen, and the media keys playpause, mute, volumeup, volumedown, nexttrack, prevtrack
        # (a matched media key is swallowed, so the player does not react). With the same key for both, reset needs
        # all of panic's modifiers plus at least one more. A setting that does not work falls back to these defaults.
        "panic": "ctrl+alt+insert",
        "reset": "ctrl+alt+shift+insert",
        "window_title_match": "Claude",
        "window_class": "Chrome_WidgetWin_1",
        "return_mode": "previous",     # "previous" window or "minimize" the Claude window
    },
    "data_dir": "pcbridge_data",
}


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def _ns(d: dict):
    return SimpleNamespace(**{k: _ns(v) if isinstance(v, dict) else v for k, v in d.items()})


def load(path: str | Path | None = None):
    data = {}
    if path and Path(path).exists():
        data = tomllib.loads(Path(path).read_text(encoding="utf-8-sig"))   # Notepad / PowerShell 5 add a BOM
    cfg = _ns(_merge(DEFAULTS, data))
    cfg.data_dir = Path(cfg.data_dir)
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    _apply_public_host(cfg.server)
    return cfg


def clean_host(value: str) -> str:
    """'https://My-Bridge.example.com/' -> 'my-bridge.example.com'."""
    v = (value or "").strip().lower()
    for prefix in ("https://", "http://"):
        v = v.removeprefix(prefix)
    return v.split("/")[0].strip()


def _apply_public_host(server) -> None:
    """The tunnel hostname is the only extra host/origin the MCP server accepts."""
    server.public_host = clean_host(server.public_host)
    if not server.public_host:
        return
    for h in (server.public_host, f"{server.public_host}:*"):
        if h not in server.allowed_hosts:
            server.allowed_hosts.append(h)
    origin = f"https://{server.public_host}"
    if origin not in server.allowed_origins:
        server.allowed_origins.append(origin)


def connector_url(cfg) -> str:
    """What you paste into Claude's custom connector dialog. Treat it like a password."""
    host = cfg.server.public_host or f"{cfg.server.host}:{cfg.server.port}"
    scheme = "https" if cfg.server.public_host else "http"
    return f"{scheme}://{host}/{cfg.server.secret}/mcp"


def new_secret() -> str:
    return secrets.token_urlsafe(24)