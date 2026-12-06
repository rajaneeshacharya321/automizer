"""Tests for the code-intelligence tools (tools/code.py, against a fake VS Code window), the system tools (tools/system.py),
the doctor's VS Code check and the extension installer (without touching the real VS Code)."""
import http.server
import json
import socket
import sys
import threading
import time
import zipfile

import pytest

from conftest import call
from pcbridge import config, vscode_install
from pcbridge.admin import vscode_checks
from pcbridge.server import build
from pcbridge.tools.system import descendants, parse_netstat
from test_workspace import text


# ---- small local servers --------------------------------------------------------------------
class Serve:
    """Runs a tiny HTTP server on a free loopback port in a thread."""

    def __init__(self, handler):
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def fake_vscode(replies: dict, token: str = "tok123", seen: list | None = None) -> Serve:
    """Answers POST /rpc like the pcbridge VS Code extension, with a canned result per method."""

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.headers.get("Authorization") != f"Bearer {token}":
                self.send_response(401)
                self.end_headers()
                return
            if seen is not None:
                seen.append(body["method"])
            data = json.dumps({"ok": True, "result": replies.get(body["method"])}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Serve(Handler)


def echo_server() -> Serve:
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            data = b"pong " + self.path.encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_POST(self):
            data = b"posted " + self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(201)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Serve(Handler)


def announce(directory, port: int, folders, token: str = "tok123", name: str = "w1") -> None:
    (directory / f"{name}.json").write_text(json.dumps(
        {"port": port, "token": token, "folders": [str(f) for f in folders], "lastFocused": 1}), encoding="utf-8")


@pytest.fixture
def env(tmp_path):
    root = (tmp_path / "proj").resolve()
    root.mkdir()
    (root / "a.py").write_text("print('hello')\nx = 1\n", encoding="utf-8")
    (root / ".env").write_text("TOKEN=abc\n", encoding="utf-8")
    outside = tmp_path / "outside.py"
    outside.write_text("secret = 1\n", encoding="utf-8")
    vsc = tmp_path / "vsc"
    vsc.mkdir()
    cfg = config.load(None)
    cfg.data_dir = tmp_path / "data"
    cfg.data_dir.mkdir()
    cfg.server.secret = "s" * 32
    cfg.input.intent_delay_ms = 0
    cfg.safety.max_actions_per_sec = 1000                  # these tests fire many calls in a row
    cfg.workspace.roots = [str(root)]
    cfg.workspace.vscode_dir = str(vsc)
    server, app, ctx = build(cfg, dry_run=True)
    return root, outside, vsc, cfg, server, ctx


# ---- code tools without VS Code -------------------------------------------------------------
@pytest.mark.asyncio
async def test_code_tools_say_so_when_vscode_is_not_connected(env):
    root, _, _, _, server, _ = env
    for tool, args in (("get_active_editor", {}), ("lsp_hover", {"path": "a.py", "line": 1, "character": 1}),
                       ("lsp_go_to_definition", {"path": "a.py", "line": 1, "character": 1}),
                       ("lsp_find_references", {"path": "a.py", "line": 1, "character": 1})):
        with pytest.raises(Exception, match="VS Code is not connected"):
            await call(server, tool, **args)
    out = text(await call(server, "get_diagnostics"))
    assert "syntax check only" in out
    (root / "good.py").write_text("class A:\n    def m(self):\n        pass\n", encoding="utf-8")
    assert "class A" in text(await call(server, "file_symbols", path="good.py"))   # falls back to ast


@pytest.mark.asyncio
async def test_a_window_for_another_folder_or_with_a_wrong_token_is_never_used(env):
    root, _, vsc, _, server, _ = env
    seen: list = []
    fake = fake_vscode({"activeEditor": {"file": str(root / "a.py"), "languageId": "python"}}, seen=seen)
    try:
        announce(vsc, fake.port, [root.parent / "elsewhere"], name="other")             # not an allowed folder
        announce(vsc, fake.port, [root], token="wrong", name="bad")                     # right folder, wrong token
        with pytest.raises(Exception, match="VS Code is not connected"):
            await call(server, "get_active_editor")
        assert "activeEditor" not in seen
    finally:
        fake.close()


# ---- code tools with a fake VS Code window --------------------------------------------------
@pytest.mark.asyncio
async def test_active_editor_diagnostics_and_symbols_come_from_vscode(env):
    root, outside, vsc, _, server, _ = env
    a = str(root / "a.py")
    replies = {
        "activeEditor": {"file": a, "languageId": "python", "isDirty": True, "line": 2, "character": 1,
                         "selectedText": "x = 1", "selStartLine": 2, "selEndLine": 2},
        "diagnostics": [
            {"file": a, "line": 1, "character": 1, "severity": "error", "message": "bad call", "source": "pyright"},
            {"file": a, "line": 2, "character": 5, "severity": "warning", "message": "unused", "source": ""},
            {"file": str(root / ".env"), "line": 1, "character": 1, "severity": "error", "message": "LEAK-ENV"},
            {"file": str(outside), "line": 1, "character": 1, "severity": "error", "message": "LEAK-OUTSIDE"},
        ],
        "documentSymbols": [{"name": "A", "kind": "Class", "line": 1, "depth": 0},
                            {"name": "m", "kind": "Method", "line": 2, "depth": 1}],
    }
    fake = fake_vscode(replies)
    try:
        announce(vsc, fake.port, [root])
        ed = text(await call(server, "get_active_editor"))
        assert "a.py" in ed and "unsaved changes" in ed and "cursor: line 2, column 1" in ed and "x = 1" in ed
        both = text(await call(server, "get_diagnostics"))
        assert "a.py:1:1: error: bad call  [pyright]" in both and "a.py:2:5: warning: unused" in both
        assert "LEAK" not in both
        errors = text(await call(server, "get_diagnostics", errors_only=True))
        assert "bad call" in errors and "unused" not in errors
        warnings = text(await call(server, "get_diagnostics", path="a.py", warnings_only=True))
        assert "unused" in warnings and "bad call" not in warnings
        syms = text(await call(server, "file_symbols", path="a.py"))
        assert "class A  (line 1)" in syms and "  method m  (line 2)" in syms
    finally:
        fake.close()


@pytest.mark.asyncio
async def test_active_editor_on_a_secret_or_outside_file_shares_nothing(env):
    root, outside, vsc, _, server, _ = env
    replies = {"activeEditor": {"file": str(root / ".env"), "languageId": "dotenv", "line": 1, "character": 1,
                                "selectedText": "TOKEN=abc", "selStartLine": 1, "selEndLine": 1}}
    fake = fake_vscode(replies)
    try:
        announce(vsc, fake.port, [root])
        out = text(await call(server, "get_active_editor"))
        assert "TOKEN" not in out and "secret" in out
        replies["activeEditor"]["file"] = str(outside)
        out = text(await call(server, "get_active_editor"))
        assert "secret = 1" not in out and "outside" in out
    finally:
        fake.close()


@pytest.mark.asyncio
async def test_definition_references_and_hover(env):
    root, outside, vsc, _, server, _ = env
    a = str(root / "a.py")
    replies = {
        "definition": [{"file": a, "line": 1, "character": 1}],
        "references": [{"file": a, "line": 2, "character": 1}, {"file": str(root / ".env"), "line": 1, "character": 1},
                       {"file": str(outside), "line": 1, "character": 1}],
        "hover": ["```python\ndef f()\n```", "Does the thing."],
    }
    fake = fake_vscode(replies)
    try:
        announce(vsc, fake.port, [root])
        d = text(await call(server, "lsp_go_to_definition", path="a.py", line=1, character=1))
        assert "a.py:1:1" in d and "print('hello')" in d                 # the line is shown with the location
        refs = text(await call(server, "lsp_find_references", path="a.py", line=1, character=1))
        assert "a.py:2:1  x = 1" in refs
        assert ".env" not in refs                                        # secret file: not even mentioned
        assert "secret = 1" not in refs                                  # outside file: location only, no content
        hover = text(await call(server, "lsp_hover", path="a.py", line=1, character=1))
        assert "def f()" in hover and "Does the thing." in hover
        with pytest.raises(Exception, match="1-based"):
            await call(server, "lsp_hover", path="a.py", line=0, character=1)
        replies["definition"] = [{"file": str(root / ".env"), "line": 1, "character": 1}]
        with pytest.raises(Exception, match="secret"):                   # symbol defined in a secret file
            await call(server, "lsp_hover", path="a.py", line=1, character=1)
    finally:
        fake.close()


# ---- system tools ---------------------------------------------------------------------------
def test_parse_netstat_and_descendants():
    sample = ("  Proto  Local Address          Foreign Address        State           PID\n"
              "  TCP    127.0.0.1:5173         0.0.0.0:0              LISTENING       4242\n"
              "  TCP    [::]:3000              [::]:0                 LISTENING       99\n"
              "  TCP    127.0.0.1:5173         127.0.0.1:50000        ESTABLISHED     4242\n"
              "  UDP    0.0.0.0:5353           *:*                                    7\n")
    assert parse_netstat(sample) == [("127.0.0.1", 5173, 4242), ("::", 3000, 99)]
    assert descendants([(2, 1), (3, 2), (4, 3), (6, 5)], 2) == {2, 3, 4}


@pytest.mark.asyncio
async def test_get_environment_lists_os_runtimes_and_folders(env):
    root, _, _, _, server, _ = env
    out = text(await call(server, "get_environment"))
    assert "OS:" in out and "runtimes:" in out and "python" in out and str(root) in out


@pytest.mark.asyncio
async def test_list_local_servers_without_processes(env):
    _, _, _, _, server, _ = env
    assert "No running background processes" in text(await call(server, "list_local_servers"))


@pytest.mark.asyncio
async def test_list_local_servers_finds_the_port_of_a_background_server(env):
    _, _, _, _, server, _ = env
    with socket.socket() as s:                                       # a free port
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    started = text(await call(server, "start_process",
                              command=f'& "{sys.executable}" -m http.server {port} --bind 127.0.0.1'))
    pid = started.split()[1]
    try:
        out = ""
        for _ in range(40):                                          # up to ~20 s for the server to bind
            out = text(await call(server, "list_local_servers"))
            if f"port {port}" in out:
                break
            time.sleep(0.5)
        assert f"port {port}" in out and pid in out
    finally:
        await call(server, "stop_process", process_id=pid, force=True)


@pytest.mark.asyncio
async def test_http_request_reaches_local_servers_only(env):
    _, _, _, cfg, server, ctx = env
    echo = echo_server()
    try:
        url = f"http://localhost:{echo.port}"
        out = text(await call(server, "http_request", method="get", url=url + "/ping?x=1"))
        assert out.startswith("HTTP 200") and "pong /ping?x=1" in out
        for bad, why in (("http://example.com/", "Only this PC"), ("http://user:pw@localhost:1/", "Only this PC"),
                         ("ftp://localhost/x", "http://"), (f"http://localhost:{cfg.server.port}/x", "off limits"),
                         (f"http://127.0.0.1:{cfg.server.overlay_port}/", "off limits"),
                         ("http://localhost:4040/api/requests", "off limits"),
                         (url + "/pcbridge.toml", "secret")):
            with pytest.raises(Exception, match=why):
                await call(server, "http_request", method="GET", url=bad)
        with pytest.raises(Exception, match="Unsupported"):
            await call(server, "http_request", method="TRACE", url=url)
    finally:
        echo.close()


@pytest.mark.asyncio
async def test_http_writes_need_approval(env):
    _, _, _, _, server, ctx = env
    echo = echo_server()
    try:
        url = f"http://127.0.0.1:{echo.port}/save"
        with pytest.raises(Exception, match="needs approval"):          # no overlay connected
            await call(server, "http_request", method="POST", url=url, body="hi")
        asked = []

        async def yes(tool, summary):
            asked.append((tool, summary))
        ctx.safety.approve = yes
        out = text(await call(server, "http_request", method="POST", url=url, body="hi"))
        assert out.startswith("HTTP 201") and "posted hi" in out
        assert asked and asked[0][0] == "run_command_risky" and "POST" in asked[0][1]
    finally:
        echo.close()


# ---- doctor check and the extension installer -------------------------------------------------
def test_doctor_vscode_check_levels(env):
    root, _, vsc, cfg, _, _ = env
    assert vscode_checks(cfg)[0][0] == "WARN"                        # nothing announced yet: optional, so only a warning
    fake = fake_vscode({"ping": {"version": "9.9.9", "folders": [str(root)]}})
    try:
        announce(vsc, fake.port, [root])
        level, msg = vscode_checks(cfg)[0]
        assert level == "PASS" and "9.9.9" in msg and "1 window" in msg
    finally:
        fake.close()
    cfg.workspace.roots = []
    assert vscode_checks(cfg)[0][0] == "PASS"                        # file tools off: nothing to check


def test_vsix_is_built_without_the_tests_folder(tmp_path):
    out = vscode_install.build_vsix(out=tmp_path / "x.vsix")
    with zipfile.ZipFile(out) as z:
        names = set(z.namelist())
        manifest = z.read("extension.vsixmanifest").decode("utf-8")
    assert {"[Content_Types].xml", "extension.vsixmanifest", "extension/package.json", "extension/extension.js"} <= names
    assert not any(n.startswith("extension/test/") for n in names)
    assert "Microsoft.VisualStudio.Code.Engine" in manifest


def test_install_runs_code_with_the_right_arguments(tmp_path, monkeypatch):
    args = tmp_path / "args.txt"
    fake = tmp_path / "code.cmd"
    fake.write_text(f'@echo off\r\necho %*> "{args}"\r\necho Extension installed\r\n', encoding="utf-8")
    vsix = tmp_path / "x.vsix"
    vsix.write_bytes(b"zip")
    out = vscode_install.install(vsix, code=str(fake), extensions_dir=str(tmp_path / "ext"), user_data_dir=str(tmp_path / "ud"))
    assert "installed" in out
    seen = args.read_text(encoding="utf-8")
    assert "--install-extension" in seen and "--force" in seen and "--extensions-dir" in seen and "--user-data-dir" in seen
    bad = tmp_path / "bad.cmd"
    bad.write_text("@echo off\r\necho no way\r\nexit /b 3\r\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="failed"):
        vscode_install.install(vsix, code=str(bad))
    monkeypatch.setattr(vscode_install, "find_code", lambda: None)
    with pytest.raises(SystemExit, match="`code` command was not found"):
        vscode_install.install(vsix)


def test_server_instructions_mention_workspace_tools_only_with_roots(env):
    from pcbridge.server import instructions
    _, _, _, cfg, _, _ = env
    assert "fs_roots" in instructions(cfg) and "read_terminal" in instructions(cfg)
    cfg.workspace.roots = []
    assert "fs_roots" not in instructions(cfg)
