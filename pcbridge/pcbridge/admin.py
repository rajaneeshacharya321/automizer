"""Command-line helpers: init, url, rotate-secret, set-host, doctor. Everything here edits or inspects pcbridge.toml only."""
from __future__ import annotations

import json
import re
import shutil
import socket
import urllib.error
import urllib.request
from pathlib import Path

from . import config

TEMPLATE = """[server]
secret = "{secret}"
# Your tunnel hostname (no https://). It is added to the allowed hosts automatically.
{host_line}
allowed_hosts = ["127.0.0.1:*", "localhost:*"]
"""

_HOST_RE = re.compile(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$")


def _toml_str(v: str) -> str:
    return json.dumps(v)                       # a JSON string is a valid TOML basic string


def _mask(url: str, secret: str) -> str:
    return url.replace(secret, "<secret>") if secret else url


# ---- editing the toml (small, line-based, tested) -------------------------------------
def set_secret(text: str, secret: str) -> str:
    new, n = re.subn(r'(?m)^secret\s*=.*$', f"secret = {_toml_str(secret)}", text, count=1)
    if n == 0:
        raise SystemExit("No `secret = ...` line found in the config. Run init first.")
    return new


def set_public_host(text: str, host: str) -> str:
    line = f"public_host = {_toml_str(host)}"
    new, n = re.subn(r'(?m)^public_host\s*=.*$', line, text, count=1)
    if n:
        return new
    new, n = re.subn(r'(?m)^(secret\s*=.*)$', lambda m: m.group(1) + "\n" + line, text, count=1)
    if n == 0:
        raise SystemExit("No `secret = ...` line found in the config. Run init first.")
    return new


def set_tunnel_command(text: str, command: list[str]) -> str:
    # The header may carry a comment or trailing spaces: missing it would write a second [tunnel], which is invalid TOML.
    text = re.sub(r'(?ms)^[ \t]*\[tunnel\][ \t]*(?:#[^\n]*)?$.*?(?=^\[|\Z)', "", text).rstrip("\n") + "\n"
    if not command:
        return text
    arr = "[" + ", ".join(_toml_str(c) for c in command) + "]"
    return text + f"\n[tunnel]\ncommand = {arr}\n"


def _read(path: Path) -> str:
    if not path.exists():
        raise SystemExit(f"{path} not found. Run: python -m pcbridge init")
    return path.read_text(encoding="utf-8")


# ---- commands -----------------------------------------------------------------------
def init(path: Path, host: str = "") -> None:
    if path.exists():
        raise SystemExit(f"{path} already exists, leaving it alone.")
    host = _checked_host(host) if host else ""
    secret = config.new_secret()
    host_line = f"public_host = {_toml_str(host)}" if host else '# public_host = "my-bridge.example.com"'
    path.write_text(TEMPLATE.format(secret=secret, host_line=host_line), encoding="utf-8")
    print(f"Wrote {path}.")
    print("Next: python -m pcbridge set-host <your-tunnel-host> [--ngrok], then python -m pcbridge url")


def show_url(path: Path) -> None:
    cfg = config.load(path)
    if not cfg.server.secret:
        raise SystemExit("No secret set. Run: python -m pcbridge init")
    print(config.connector_url(cfg))
    if not cfg.server.public_host:
        print("(local only: set a tunnel host first with `set-host`; Claude cannot reach 127.0.0.1)")
    print("Treat this URL like a password.")


def rotate_secret(path: Path) -> None:
    secret = config.new_secret()
    path.write_text(set_secret(_read(path), secret), encoding="utf-8")
    print("New secret written. The old connector URL no longer works; restart the server, then run `url`\n"
          "and update the connector in Claude.")


def _checked_host(value: str) -> str:
    host = config.clean_host(value)
    if not _HOST_RE.match(host) or ":" in host:
        raise SystemExit(f"'{value}' does not look like a hostname (expected e.g. my-bridge.ngrok-free.dev).")
    return host


def set_host(path: Path, value: str, ngrok: bool = False) -> None:
    host = _checked_host(value)
    text = set_public_host(_read(path), host)
    if ngrok:
        cfg = config.load(path)
        text = set_tunnel_command(text, ["ngrok", "http", f"--url={host}", str(cfg.server.port)])
    path.write_text(text, encoding="utf-8")
    print(f"public_host = {host}" + ("; tunnel command set to ngrok (needs ngrok installed and logged in)" if ngrok else ""))
    print("Run `python -m pcbridge url` for the connector URL.")


# ---- action log -------------------------------------------------------------------------
def format_audit(line: str) -> str:
    """One audit.jsonl line -> 'HH:MM:SS  event  tool  key=value ...' (typed text is never logged, see safety)."""
    try:
        d = json.loads(line)
    except ValueError:
        return line.strip()
    if not isinstance(d, dict):          # a damaged line can still be valid JSON
        return line.strip()
    t = str(d.pop("t", ""))[11:]
    event, tool = d.pop("event", "?"), d.pop("tool", "")
    rest = " ".join(f"{k}={v}" for k, v in d.items())
    return f"{t}  {event:<12} {tool:<16} {rest}".rstrip()


def read_audit(path: Path, n: int = 200) -> list[str]:
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()[-n:] if n > 0 else []
    except OSError:
        return []
    return [format_audit(x) for x in lines if x.strip()]


def show_log(cfg, n: int = 30) -> None:
    rows = read_audit(cfg.data_dir / "audit.jsonl", n)
    print("\n".join(rows) if rows else "No actions logged yet.")


# ---- doctor ---------------------------------------------------------------------------
def mcp_initialize(url: str, timeout: float = 8.0):
    """POST an MCP initialize request. Returns (http_status_or_None, detail)."""
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                       "params": {"protocolVersion": "2025-03-26", "capabilities": {},
                                  "clientInfo": {"name": "pcbridge-doctor", "version": "0"}}}).encode()
    req = urllib.request.Request(url, data=body, headers={
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, "pcbridge" in r.read(4000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, False
    except Exception as e:                                       # noqa: BLE001 - report anything
        return None, str(e)


def _port_open(host: str, port: int) -> bool:
    with socket.socket() as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def browser_checks(cfg, find_chromium=None) -> list[tuple[str, str]]:
    """Doctor lines for the optional Playwright browser. find_chromium() -> executable path (injectable for tests)."""
    b = cfg.browser
    if not b.enabled:
        return [("PASS", "automation browser is off in pcbridge.toml (the tray switch or `serve --browser` can still turn it on)")]
    out = []
    try:
        import playwright  # noqa: F401
    except ImportError:
        return out + [("FAIL", "browser is on but playwright is not installed: pip install -r requirements.txt")]
    if find_chromium is None:
        def find_chromium():
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                return p.chromium.executable_path
    try:
        exe = find_chromium()
        ok = bool(exe) and Path(exe).exists()
    except Exception:                                            # noqa: BLE001
        ok = False
    out.append(("PASS", "automation browser: Chromium installed") if ok else
               ("FAIL", "Chromium for Playwright missing: python -m playwright install chromium"))
    return out


def vscode_checks(cfg, bridge=None) -> list[tuple[str, str]]:
    """Doctor lines for the VS Code bridge (active editor, problems, definition/references/hover). It is optional, so a
    missing connection is a WARN, never a FAIL. bridge is injectable for tests."""
    roots = [r for r in cfg.workspace.roots if str(r).strip()]
    if not roots:
        return [("PASS", "no [workspace] roots: the file, git, command and VS Code tools are off")]
    try:
        from .vscode_bridge import NotAvailable, VSCodeBridge
    except ImportError as e:                                     # a Python without pcbridge's packages (no `mcp`), e.g. the system one
        return [("WARN", f"VS Code bridge not checked: this Python lacks '{e.name or e}'. "
                         "Run the check with the project's own Python: .venv\\Scripts\\python.exe -m pcbridge doctor")]
    bridge = bridge or VSCodeBridge(cfg.workspace.vscode_dir, roots)
    try:
        info = bridge.call("ping", {}, None, timeout=5) or {}
    except NotAvailable:
        return [("WARN", "VS Code bridge not reachable: run `python -m pcbridge vscode-install`, then reload the VS Code "
                         "window that has the project open")]
    except Exception as e:                                       # noqa: BLE001
        return [("WARN", f"VS Code bridge error: {str(e)[:200]}")]
    return [("PASS", f"VS Code bridge connected (extension {info.get('version', '?')}, {len(bridge.windows())} window(s))")]


def doctor(path: Path) -> int:
    results: list[tuple[str, str]] = []

    def add(level, msg):
        results.append((level, msg))

    if not path.exists():
        add("FAIL", f"{path} missing: run `python -m pcbridge init`")
        return _print(results)
    cfg = config.load(path)
    s = cfg.server
    add("PASS" if s.secret else "FAIL", "URL secret is set" if s.secret else "no secret: run init")
    if s.secret:
        ok = len(s.secret) >= 24
        add("PASS" if ok else "FAIL", f"secret length {len(s.secret)} " + ("(fine)" if ok else "(too short: rotate-secret)"))
    if s.overlay_port == s.port:
        add("FAIL", "overlay_port equals port")
    if s.public_host:
        add("PASS", f"public_host = {s.public_host} (allowed automatically)")
    else:
        add("WARN", "no public_host: Claude cannot reach this PC until you run `set-host`")
    if cfg.tunnel.command:
        exe = cfg.tunnel.command[0]
        add("PASS" if shutil.which(exe) else "FAIL", f"tunnel program '{exe}' " + ("found" if shutil.which(exe) else "not on PATH"))
    elif s.public_host:
        add("WARN", "no [tunnel] command: start your tunnel yourself (ngrok/cloudflared) or run `set-host ... --ngrok`")
    for level, msg in browser_checks(cfg):
        add(level, msg)
    for level, msg in vscode_checks(cfg):
        add(level, msg)
    if cfg.shell.enabled:
        gated = "shell_run" in cfg.safety.require_approval
        add("PASS" if gated else "WARN", "shell tool is ON " + ("and needs your approval each time" if gated else "WITHOUT approval"))

    if s.secret:
        local = f"http://{s.host}:{s.port}/{s.secret}/mcp"
        if _port_open(s.host, s.port):
            st, ok = mcp_initialize(local)
            add("PASS" if st == 200 and ok is True else "FAIL", f"local MCP initialize -> HTTP {st}")
            bad, _ = mcp_initialize(f"http://{s.host}:{s.port}/wrong-secret/mcp")
            add("PASS" if bad == 404 else "FAIL", f"wrong secret is refused (HTTP {bad})")
        else:
            add("WARN", f"server not running on {s.host}:{s.port} (start pcbridge, then rerun doctor)")
        if s.public_host:
            pub = config.connector_url(cfg)
            st, ok = mcp_initialize(pub, timeout=12)
            if st == 200 and ok is True:
                add("PASS", f"public URL answers: {_mask(pub, s.secret)}")
            else:
                add("FAIL" if _port_open(s.host, s.port) else "WARN",
                    f"public URL {_mask(pub, s.secret)} -> {st} {ok if st is None else ''}".strip())
    return _print(results)


def _print(results) -> int:
    for level, msg in results:
        print(f"[{level}] {msg}")
    return 1 if any(level == "FAIL" for level, _ in results) else 0
