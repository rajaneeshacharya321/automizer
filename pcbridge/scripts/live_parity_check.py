"""Compare a pcbridge server with LocalBridge's 37 tools, then call the read-only ones for real.

    .venv\\Scripts\\python.exe scripts\\live_parity_check.py            # the server that is running now (needs a restart to see new code)
    .venv\\Scripts\\python.exe scripts\\live_parity_check.py --spawn    # a throwaway copy of the CURRENT code on spare ports (dry-run)

1. Every LocalBridge tool and every option it takes must exist on the server (list: tests/localbridge_tools.py).
2. Read-only smoke calls: the file, git, environment and process tools, and the VS Code bridge (active editor, problems,
   symbols, definition, hover, references) answered by the real VS Code window through a real server. Also one harmless
   command, a refused secret-file command, and a background process (a PowerShell sleep) that is started, read and stopped.
Secrets (the connector URL, pcbridge.toml) are never printed. No file is changed; --spawn leaves the running pcbridge alone
(no hotkeys, no tunnel, own data folder, deleted afterwards). This file is not collected by pytest on purpose.
"""
import argparse
import asyncio
import json
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

from localbridge_tools import gaps  # noqa: E402
from mcp.client import Client  # noqa: E402

from pcbridge import config  # noqa: E402

EXTENSION = ROOT / "vscode-extension" / "extension.js"
RESULTS: list[tuple[bool, str, str]] = []


def unpack(result) -> tuple[bool, str]:
    err = bool(getattr(result, "is_error", None) or getattr(result, "isError", False))
    text = "\n".join(getattr(c, "text", "") or "" for c in (getattr(result, "content", None) or []))
    return err, text.strip()


def record(ok: bool, label: str, detail: str) -> None:
    RESULTS.append((ok, label, detail))
    first = (detail.splitlines() or [""])[0][:110]
    print(f"[{'PASS' if ok else 'FAIL'}] {label}" + (f"  ->  {first}" if first else ""))


async def call(client, tool: str, **args) -> tuple[bool, str]:
    await asyncio.sleep(0.25)                      # the server rate-limits tool calls (8 per second)
    return unpack(await client.call_tool(tool, args))


async def check(client, label: str, tool: str, expect, retries: int = 1, **args) -> None:
    """expect(error, text) -> bool. Retried because VS Code's language servers need a moment after startup."""
    def good(err, text):
        return not text.startswith("Unknown tool") and expect(err, text)
    err, text = False, ""
    for _ in range(retries):
        err, text = await call(client, tool, **args)
        if good(err, text):
            break
        await asyncio.sleep(2)
    record(good(err, text), f"{label} ({tool})", text)


def has(*needles):
    return lambda err, text: all(n in text for n in needles)


def answered(err, text):
    return bool(text)


async def background_process(client) -> None:
    """start_process -> read_terminal -> read_process_output -> list_processes -> stop_process, on a harmless PowerShell sleep."""
    err, text = await call(client, "start_process", command="Write-Output pcbridge-up; Start-Sleep -Seconds 60")
    parts = text.split()
    pid = parts[1] if text.startswith("started ") and len(parts) > 1 else ""
    record(bool(pid), "start a background process (start_process)", text)
    if not pid:
        return
    try:
        await asyncio.sleep(1.5)
        await check(client, "its recent output", "read_terminal", has("pcbridge-up"), retries=3, process_id=pid)
        await check(client, "its new output", "read_process_output", has("pcbridge-up"), retries=3, process_id=pid)
        await check(client, "it is listed", "list_processes", has(pid))
    finally:
        await check(client, "it is stopped again", "stop_process", answered, process_id=pid)


async def smoke(client) -> None:
    lines = EXTENSION.read_text(encoding="utf-8").splitlines()
    use = next(i for i, line in enumerate(lines, 1) if "= fileUri(p);" in line)
    column = lines[use - 1].index("fileUri") + 1
    ext = str(EXTENSION)
    at = {"path": ext, "line": use, "character": column}

    await check(client, "allowed folders", "fs_roots", has("Automizer"))
    await check(client, "workspace info", "get_workspace_info", has("type:"))
    await check(client, "environment", "get_environment", has("OS:", "docker"))
    await check(client, "git (a repository or a clear refusal)", "git_status", answered)
    await check(client, "list files", "fs_list", has("README.md"), pattern="*.md", max_results=20)
    await check(client, "read a file", "fs_read", has("pcbridge"), path="pcbridge/README.md", limit=3)
    await check(client, "search", "fs_search", has("README.md"), query="LocalBridge", path="pcbridge/README.md", max_results=3)
    await check(client, "project notes", "get_project_context", answered)
    await check(client, "background processes", "list_processes", answered)
    await check(client, "listening ports", "list_local_servers", answered)
    await check(client, "http_request refuses a closed port", "http_request", has("Request failed"),
                method="GET", url="http://localhost:9/")
    await check(client, "run a command", "run_command", has("pcbridge-live-check", "exit 0"), command="echo pcbridge-live-check")
    await check(client, "a command that mentions a secret file is refused", "run_command", has("secret"), command="Get-Content .env")
    await background_process(client)
    print("-- VS Code bridge (needs the extension and a VS Code window with the project open) --")
    await check(client, "active editor", "get_active_editor", answered)
    await check(client, "problems", "get_diagnostics", lambda e, t: bool(t) and "not connected" not in t, path=str(EXTENSION.parent))
    await check(client, "symbols of extension.js", "file_symbols", has("activate", "fileUri"), retries=3, path=ext)
    await check(client, "go to definition of fileUri", "lsp_go_to_definition", has("function fileUri"), retries=4, **at)
    await check(client, "hover on fileUri", "lsp_hover", lambda e, t: bool(t) and "Nothing to show" not in t, retries=4, **at)
    await check(client, "references of fileUri", "lsp_find_references", lambda e, t: len(t.splitlines()) >= 3, retries=4, **at)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def spawned_server(real_cfg):
    """A copy of the current code in dry-run on spare ports, with the same workspace folders, no hotkeys, no tunnel."""
    tmp = Path(tempfile.mkdtemp(prefix="pcbridge-check-"))
    port, secret = free_port(), secrets.token_urlsafe(24)
    roots = [str(r) for r in real_cfg.workspace.roots if str(r).strip()]
    (tmp / "check.toml").write_text(
        f"data_dir = {json.dumps(str(tmp / 'data'))}\n[server]\nsecret = {json.dumps(secret)}\nport = {port}\n"
        f"overlay_port = {free_port()}\n[hotkeys]\nenabled = false\n[workspace]\nroots = {json.dumps(roots)}\n"
        f"vscode_dir = {json.dumps(str(real_cfg.workspace.vscode_dir or ''))}\n", encoding="utf-8")
    log = (tmp / "server.log").open("wb")
    proc = subprocess.Popen([sys.executable, "-m", "pcbridge", "serve", "--dry-run", "--config", str(tmp / "check.toml")],
                            cwd=ROOT, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        for _ in range(100):
            if proc.poll() is not None:
                raise SystemExit("The throwaway server stopped at once:\n" + (tmp / "server.log").read_text(errors="replace")[-1500:])
            with socket.socket() as s:
                s.settimeout(0.3)
                if s.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.2)
        else:
            raise SystemExit("The throwaway server did not start within 20 s.")
        yield f"http://127.0.0.1:{port}/{secret}/mcp", port
    finally:
        proc.terminate()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()
        log.close()
        shutil.rmtree(tmp, ignore_errors=True)


async def run_checks(url: str, label: str, names_only: bool) -> None:
    async with Client(url) as client:
        listed = await client.list_tools()
        tools = {t.name: set((getattr(t, "input_schema", None) or getattr(t, "inputSchema", None) or {}).get("properties", {}))
                 for t in getattr(listed, "tools", listed)}
        missing = gaps(tools)
        record(not missing, f"all 37 LocalBridge tools and their options exist on {label} ({len(tools)} tools there)",
               "; ".join(missing))
        for line in missing:
            print(f"       missing: {line}")
        if not names_only:
            await smoke(client)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config", default="pcbridge.toml")
    ap.add_argument("--spawn", action="store_true", help="test a throwaway copy of the current code instead of the running server")
    ap.add_argument("--names-only", action="store_true", help="only compare tool names and options, call nothing")
    a = ap.parse_args()
    cfg = config.load(a.config)
    s = cfg.server
    if not [r for r in cfg.workspace.roots if str(r).strip()]:
        raise SystemExit("No [workspace] roots in the config: the file, git and VS Code tools are off, nothing to compare.")
    try:
        if a.spawn:
            with spawned_server(cfg) as (url, port):
                asyncio.run(run_checks(url, f"a fresh server on port {port}", a.names_only))
        else:
            if not s.secret:
                raise SystemExit("No secret in the config. Run: python -m pcbridge init")
            asyncio.run(run_checks(f"http://{s.host}:{s.port}/{s.secret}/mcp", "the running server", a.names_only))
    except (OSError, ConnectionError) as e:
        raise SystemExit(f"Cannot reach the server ({e}). Start pcbridge first, or use --spawn.")
    failed = [label for ok, label, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)} of {len(RESULTS)} checks passed" + (f"; failed: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
