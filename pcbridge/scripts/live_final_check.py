"""Last live checks before pcbridge replaces LocalBridge: what pytest and live_parity_check.py cannot reach.

    .venv\\Scripts\\python.exe scripts\\live_final_check.py                      # quiet checks on the running server
    .venv\\Scripts\\python.exe scripts\\live_final_check.py --spawn              # the same on a throwaway dry-run copy of the CURRENT code
    .venv\\Scripts\\python.exe scripts\\live_final_check.py --git-real [--commit "message"]
    .venv\\Scripts\\python.exe scripts\\live_final_check.py --supervised

quiet        get_active_editor on a normal file (open one in VS Code first), run_tests with `command` and auto-detected.
--git-real   make the project folder a git repository with the server's own git tools (git_init, git_add, git_commit). Nothing is
             committed when anything secret, private or over 1 MB is staged; a second commit must have nothing to do.
--supervised the REAL desktop (the tray switch "Real desktop mode" must be ON; the server restarts when you flip it) and the
             approval dialogs. It opens its own small window (scripts/_check_target.py) and moves, clicks, drags, scrolls and
             types into it, but types only while that window and its field have the focus. Three dialogs ask you to answer, in
             this order: Deny (delete the scratch file), Approve (delete it again), Approve (the command `git push -h`, which
             only prints usage). Hands off the mouse and keyboard meanwhile; panic key: hotkeys.panic (default Ctrl+Alt+Insert).
Secrets are never printed. The clipboard is only touched when it holds text, and that text is put back. This file is not
collected by pytest on purpose.
"""
import argparse
import asyncio
import base64
import fnmatch
import json
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]

from live_parity_check import RESULTS, call, check, has, record, spawned_server  # noqa: E402
from mcp.client import Client  # noqa: E402

from pcbridge import config  # noqa: E402
from pcbridge.hotkey_spec import resolve  # noqa: E402

TARGET = Path(__file__).with_name("_check_target.py")
PRIVATE_PARTS = {"pcbridge_data", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".git"}
PROJECT = "pcbridge"                                  # the project folder, relative to the workspace root
SCRATCH = f"{PROJECT}/_live_scratch.txt"


# ---- quiet --------------------------------------------------------------------------------------------------------

async def quiet(client) -> None:
    print("-- quiet checks --")
    await check(client, "VS Code active editor on a normal file (open one in VS Code first)", "get_active_editor",
                has("cursor: line"), retries=3)
    await check(client, "run_tests with a custom command", "run_tests", has("pcbridge-run-tests-live"),
                path=PROJECT, command="echo pcbridge-run-tests-live")
    await check(client, "run_tests auto-detects pytest and the project's .venv", "run_tests",
                lambda e, t: "passed" in t and "failed" not in t, path=PROJECT, args="tests/test_parity.py tests/test_cli.py")


# ---- git in the real folder -----------------------------------------------------------------------------------------

def staged_names(status: str) -> list[str]:
    """Paths of the staged entries in `git status --short` output (the extra '(unstaged secret files ...)' line is skipped)."""
    return [ln[3:].strip().strip('"') for ln in status.splitlines() if len(ln) > 3 and ln[0] in "AMDRC" and ln[2] == " "]


def forbidden(names: list[str], blocked: list[str], root: Path) -> list[str]:
    """Staged paths that must never be committed: secret file names, private folders, files over 1 MB."""
    out = []
    for n in names:
        p = Path(n)
        if PRIVATE_PARTS & set(p.parts) or any(fnmatch.fnmatch(p.name.lower(), pat.lower()) for pat in blocked):
            out.append(n)
        elif (root / p).is_file() and (root / p).stat().st_size > 1_000_000:
            out.append(f"{n} (over 1 MB)")
    return out


async def git_real(client, cfg, message: str) -> None:
    print("-- git tools in the real project folder --")
    err, text = await call(client, "git_init", path=PROJECT)
    record(not err and ".gitignore" in text, "git_init", text)
    err, status = await call(client, "git_add", path=PROJECT)
    names = staged_names(status)
    bad = forbidden(names, list(getattr(cfg.workspace, "blocked_files", [])), ROOT)
    record(not err and bool(names) and not bad, f"git_add staged {len(names)} files, none secret, private or large",
           "; ".join(bad) or status)
    tops = {}
    for n in names:
        top = n.split("/")[0] if "/" in n else "(project root)"
        tops[top] = tops.get(top, 0) + 1
    print("       staged per folder: " + ", ".join(f"{k} {v}" for k, v in sorted(tops.items())))
    if err or not names or bad:
        print("Not committing. Look at git_status, fix .gitignore, run again.")
        return
    if not message:
        print(f"{len(names)} files are staged. Run again with --commit \"message\" to commit them.")
        return
    err, text = await call(client, "git_commit", message=message, path=PROJECT)
    record(not err and text.startswith("committed"), "git_commit makes the commit", text)
    err, text = await call(client, "git_commit", message="pcbridge live check: must not be created", path=PROJECT)
    record("nothing to commit" in text, "a second commit has nothing to do", text)
    err, text = await call(client, "git_log", path=PROJECT, max_count=3)
    record(not err and message[:20] in text, "git_log lists the commit", text)


# ---- real desktop + approvals ---------------------------------------------------------------------------------------

def parse_windows(text: str) -> list[tuple[int, str, str]]:
    """window_list lines 'handle<TAB>state<TAB>title' -> [(handle, state, title)]."""
    out = []
    for line in text.splitlines():
        parts = line.split("\t", 2)
        if len(parts) == 3 and parts[0].strip().isdigit():
            out.append((int(parts[0]), parts[1], parts[2]))
    return out


def field_point(outline: str) -> tuple[int, int, int, int] | None:
    """(centre x, centre y, width, height) of the 'check field' line of window_controls, in real monitor pixels."""
    m = re.search(r'"check field"[^\[\n]*\[(-?\d+),(-?\d+)\]\s+(\d+)x(\d+)', outline)
    return tuple(int(g) for g in m.groups()) if m else None


async def shot(client, tool: str, **args) -> tuple[bool, str, int]:
    """(is_error, text, bytes of picture) of a screenshot-style tool."""
    await asyncio.sleep(0.25)
    res = await client.call_tool(tool, args)
    items = getattr(res, "content", None) or []
    size = sum(len(base64.b64decode(getattr(c, "data", "") or "")) for c in items if getattr(c, "type", "") == "image")
    text = "\n".join(getattr(c, "text", "") or "" for c in items if getattr(c, "type", "") == "text")
    return bool(getattr(res, "is_error", None) or getattr(res, "isError", False)), text.strip(), size


async def raw_text(client, tool: str, **args) -> str:
    """The tool's text exactly as returned (call() strips it; the clipboard must come back byte for byte)."""
    await asyncio.sleep(0.25)
    res = await client.call_tool(tool, args)
    return "".join(getattr(c, "text", "") or "" for c in (getattr(res, "content", None) or []))


def read_state(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


async def wait_state(path: Path, ok, seconds: float = 4.0) -> tuple[bool, dict]:
    end = time.time() + seconds
    state = read_state(path)
    while True:
        state = read_state(path)
        if state and ok(state):
            return True, state
        if time.time() >= end:
            return False, state
        await asyncio.sleep(0.1)


async def clipboard_roundtrip(client) -> None:
    original = await raw_text(client, "clipboard_get")
    if not original.strip():
        print("[SKIP] clipboard_set/clipboard_get: the clipboard is empty or not text, so it is not touched")
        return
    probe = "pcbridge-clipboard-" + secrets.token_hex(3)
    await call(client, "clipboard_set", text=probe)
    back = await raw_text(client, "clipboard_get")
    await call(client, "clipboard_set", text=original)                  # the user's own text goes back at once
    record(back == probe, "clipboard_set then clipboard_get", back)
    record(await raw_text(client, "clipboard_get") == original, "the clipboard holds the user's own text again", "")


async def drive(client, title: str, state_file: Path) -> None:
    handle = None
    for _ in range(30):
        err, wins = await call(client, "window_list")
        handle = next((h for h, _s, t in parse_windows(wins) if t == title), None)
        if handle:
            break
        await asyncio.sleep(0.5)
    record(handle is not None, "window_list shows the check window", title if handle else "not listed after 15 s")
    if handle is None:
        return
    await check(client, "window_focus", "window_focus", has("focused"), handle=handle)
    # pictures first: they set the click mapping, window_controls below resets it to 1:1
    err, text, size = await shot(client, "screenshot")
    record(not err and size > 10_000, "screenshot returns a real picture", f"{text}; {size} bytes")
    err, text, size = await shot(client, "window_screenshot", handle=handle)
    record(not err and size > 2_000, "window_screenshot of the check window", f"{text}; {size} bytes")
    err, outline = await call(client, "window_controls", handle=handle)
    point = field_point(outline)
    record(point is not None, "window_controls lists the field with a click point", outline.splitlines()[0] if outline else "")
    if point is None:
        print(outline)
        return
    cx, cy, w, _h = point
    await check(client, "mouse_move", "mouse_move", has("moved"), x=cx, y=cy)
    await check(client, "mouse_click on the field", "mouse_click", has("click"), x=cx, y=cy)
    ok, st = await wait_state(state_file, lambda s: s.get("window_active") and s.get("field_focus"))
    record(ok, "the click put the focus into the field", json.dumps(st))
    if not ok:
        print("Not typing: the field has no focus, so the keys would go to another window.")
        return

    async def typed(label: str, expect: str, tool: str, **args) -> bool:
        ready, _ = await wait_state(state_file, lambda s: s.get("window_active") and s.get("field_focus"), 2)
        if not ready:
            record(False, label, "the field lost the focus: nothing was sent")
            return False
        err, text = await call(client, tool, **args)
        ok, st = await wait_state(state_file, lambda s: s.get("text") == expect)
        record(ok and not err, label, text if ok else f"the field holds {st.get('text')!r}, expected {expect!r}")
        return ok

    if not await typed("key_type, including a non-ASCII letter", "pcbridge ok \u00e9", "key_type", text="pcbridge ok \u00e9"):
        return
    await call(client, "key_press", combo="ctrl+a")
    await typed("key_press ctrl+a selects, typing replaces", "second", "key_type", text="second")
    err, text = await call(client, "mouse_drag", x1=cx - w // 2 + 8, y1=cy, x2=cx + w // 2 - 8, y2=cy)
    record(not err, "mouse_drag across the field", text)
    await typed("typing after the drag replaces the selection", "Z", "key_type", text="Z")
    await typed("key_press backspace", "", "key_press", combo="backspace")
    await check(client, "mouse_scroll over the field", "mouse_scroll", has("scrolled"), amount=-1, x=cx, y=cy)


async def approvals(client) -> None:
    print("-- approval dialogs: answer them in the overlay (each waits 60 s) --")
    err, text = await call(client, "fs_write", path=SCRATCH, content="pcbridge live check: delete me\n")
    record(not err, "fs_write creates a scratch file", text)
    if err:
        return
    print(">>> Dialog 1 asks to delete the scratch file: click DENY.", flush=True)
    err, text = await call(client, "fs_delete", path=SCRATCH)
    record(err and "denied" in text.lower(), "Deny: fs_delete is refused", text)
    err, still = await call(client, "fs_read", path=SCRATCH, limit=1)
    record(not err and "delete me" in still, "the denied file is still there", still)
    print(">>> Dialog 2 asks again: click APPROVE.", flush=True)
    err, text = await call(client, "fs_delete", path=SCRATCH)
    record(not err, "Approve: fs_delete deletes the file", text)
    err, gone = await call(client, "fs_read", path=SCRATCH, limit=1)
    record(err, "the file is gone (fs_read now fails)", gone)
    print(">>> Dialog 3 asks to run `git push -h` (it only prints usage, nothing is sent): click APPROVE.", flush=True)
    err, text = await call(client, "run_command", command="git push -h", cwd=PROJECT)
    record("usage: git push" in text, "Approve: a risky-looking command runs (run_command_risky)", text)


async def supervised(client, cfg) -> None:
    print("-- SUPERVISED: real desktop + approval dialogs --")
    print(f"Hands off the mouse and keyboard until it says done. Panic key: {resolve(cfg.hotkeys)[0].pretty()}.", flush=True)
    err, wins = await call(client, "window_list")
    dry = any(h == 100 and t == "Claude - Google Chrome" for h, _s, t in parse_windows(wins))
    record(not err and not dry, "the server controls the REAL desktop (not the dry-run fake one)", "dry-run fake desktop" if dry else "")
    if err or dry:
        print("Turn on 'Real desktop mode' in the pcbridge tray menu (the server restarts), then run this again.")
        return
    err, info = await call(client, "screen_info")
    record(not err and "monitor" in info.lower(), "screen_info", info)
    await clipboard_roundtrip(client)
    tmp = Path(tempfile.mkdtemp(prefix="pcbridge-target-"))
    title = f"pcbridge check {secrets.token_hex(3)}"
    proc = subprocess.Popen([sys.executable, str(TARGET), title, str(tmp / "state.json")], cwd=ROOT, stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    try:
        await drive(client, title, tmp / "state.json")
    finally:
        proc.terminate()
        try:
            proc.wait(5)
        except subprocess.TimeoutExpired:
            proc.kill()
        shutil.rmtree(tmp, ignore_errors=True)
    await approvals(client)
    print("Done: you can use the mouse and keyboard again.")


# ---- main -------------------------------------------------------------------------------------------------------------

def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--config", default="pcbridge.toml")
    ap.add_argument("--spawn", action="store_true", help="use a throwaway dry-run copy of the current code instead of the running server")
    ap.add_argument("--git-real", action="store_true", help="make the project folder a git repository (see the top of this file)")
    ap.add_argument("--commit", default="", metavar="MESSAGE", help="with --git-real: commit what was staged")
    ap.add_argument("--supervised", action="store_true", help="real desktop + approval dialogs (see the top of this file)")
    a = ap.parse_args()
    cfg = config.load(a.config)
    s = cfg.server
    if not [r for r in cfg.workspace.roots if str(r).strip()]:
        raise SystemExit("No [workspace] roots in the config: nothing to check.")

    async def run(url: str) -> None:
        async with Client(url) as client:
            if a.supervised:
                await supervised(client, cfg)
            elif a.git_real:
                await git_real(client, cfg, a.commit)
            else:
                await quiet(client)

    try:
        if a.spawn:
            with spawned_server(cfg) as (url, _port):
                asyncio.run(run(url))
        else:
            if not s.secret:
                raise SystemExit("No secret in the config. Run: python -m pcbridge init")
            asyncio.run(run(f"http://{s.host}:{s.port}/{s.secret}/mcp"))
    except (OSError, ConnectionError) as e:
        raise SystemExit(f"Cannot reach the server ({e}). Start pcbridge first, or use --spawn.")
    failed = [label for ok, label, _ in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)} of {len(RESULTS)} checks passed" + (f"; failed: {', '.join(failed)}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
