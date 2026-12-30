"""auralis_status / auralis_command against a fake controller API on 127.0.0.1.

The fake speaks Auralis contract v1 (docs/integration/PLAN.md in the Auralis repository). No real server, phone or
port 8787 is used, and every token and coordinate here is made up."""
import json
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from conftest import call
from pcbridge import config
from pcbridge.backends.dry import DryBackend
from pcbridge.safety import Blocked
from pcbridge.server import build
from pcbridge.tools import auralis
from test_workspace import text

TOKEN = "fake-controller-token-" + "x" * 24
TOOLS = {"auralis_status", "auralis_command"}
STATUS = {
    "lastContactAt": "2026-12-28T03:00:00.000Z", "recoveryActive": False, "ringActive": False,
    "battery": {"percent": 71}, "network": {"value": "wifi", "connected": True},
    "location": {"available": True, "latitude": 1.25, "longitude": 2.5, "accuracyMeters": 9, "freshness": "fresh",
                 "mapsUrl": "https://maps.example/1.25,2.5"},
    "pendingCommand": None, "remoteAddress": "10.0.0.5",
    "activeBlackoutSession": None, "pendingBlackoutRelease": None, "lastBlackoutReleaseContactAt": None,
}


class Fake(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.seen = []                  # (method, path, Authorization header, body)
        self.status_answer = (200, STATUS)
        self.command_answer = (200, {"queued": True, "command_id": "cmd-1", "expires_at": 1798460600000})
        self.delay = 0.0


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self.server.seen.append((self.command, self.path, self.headers.get("Authorization"), body))
        time.sleep(self.server.delay)
        code, answer = self.server.status_answer if self.command == "GET" else self.server.command_answer
        raw = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        except OSError:                 # the client gave up first
            pass

    do_POST = do_GET

    def log_message(self, *args):
        pass


@pytest.fixture
def fake():
    server = Fake()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def make_cfg(tmp_path, url="", config_file=""):
    cfg = config.load(None)
    cfg.data_dir = tmp_path / "data"
    cfg.data_dir.mkdir(exist_ok=True)
    cfg.server.secret = "s" * 32
    cfg.input.intent_delay_ms = 0
    cfg.safety.max_actions_per_sec = 1000
    cfg.auralis.url, cfg.auralis.config_file = url, str(config_file)
    return cfg


@pytest.fixture
def au_env(fake, tmp_path):
    config_file = tmp_path / "access-config.local.json"
    config_file.write_text(json.dumps({"controllerToken": TOKEN}), encoding="utf-8")
    server, _app, ctx = build(make_cfg(tmp_path, f"http://127.0.0.1:{fake.server_port}", config_file), dry_run=True)
    return server, ctx, fake, config_file


def go_live(ctx):
    """auralis_command only sends with a real backend: the dry one under another name."""
    ctx.backend.__class__ = type("LiveBackend", (DryBackend,), {})


def approve_all(ctx) -> list:
    asked = []

    async def yes(tool, summary):
        asked.append((tool, summary))
    ctx.safety.approve = yes
    return asked


def login(ctx, name="ToolAgent") -> str:
    ctx.agents.register(name, "")
    return ctx.agents.login(name)


# ---- registration ------------------------------------------------------------------------------
def test_off_by_default():
    assert config.DEFAULTS["auralis"] == {"url": "", "config_file": ""}


@pytest.mark.asyncio
@pytest.mark.parametrize("url, config_file, expected", [
    ("", "", set()), ("http://127.0.0.1:1", "", set()), ("", "c.json", set()), ("http://127.0.0.1:1", "c.json", TOOLS)])
async def test_tools_exist_only_when_both_settings_are_set(tmp_path, url, config_file, expected):
    server, _, _ = build(make_cfg(tmp_path, url, config_file), dry_run=True)
    assert {t.name for t in await server.list_tools()} & TOOLS == expected


# ---- status and location ------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_status_leaves_the_location_and_extra_fields_out(au_env):
    server, ctx, fake, _ = au_env
    asked = approve_all(ctx)
    out = json.loads(text(await call(server, "auralis_status")))
    assert out["battery"] == {"percent": 71} and out["network"] == {"value": "wifi", "connected": True}
    assert out["location"] == {"available": True, "freshness": "fresh"}
    assert "remoteAddress" not in out and out["pendingCommand"] is None
    assert asked == []
    assert fake.seen == [("GET", "/auralis/controller/v1/status", f"Bearer {TOKEN}", b"")]


@pytest.mark.asyncio
async def test_a_waiting_command_is_shown_with_its_known_fields_only(au_env):
    server, _, fake, _ = au_env
    fake.status_answer = (200, {**STATUS, "pendingCommand": {"command": "RING", "command_id": "c1", "expires_at": 5,
                                                             "actor": "ToolAgent", "signature": "abc"}})
    out = json.loads(text(await call(server, "auralis_status")))
    assert out["pendingCommand"] == {"command": "RING", "command_id": "c1", "expires_at": 5, "actor": "ToolAgent"}


@pytest.mark.asyncio
async def test_blackout_release_state_is_visible_without_exposing_unlisted_fields(au_env):
    server, _, fake, _ = au_env
    fake.status_answer = (200, {
        **STATUS,
        "activeBlackoutSession": {
            "session_id": "session-1", "started_at": "2026-12-31T00:00:00Z",
            "expires_at": 1798761900000, "secret": "not-for-agent"
        },
        "pendingBlackoutRelease": {
            "command": "BLACKOUT_STOP", "command_id": "cmd-2",
            "session_id": "session-1", "expires_at": 1798761600000,
            "secret": "not-for-agent"
        },
        "lastBlackoutReleaseContactAt": "2026-12-31T00:01:00Z",
        "controllerToken": "must-not-escape"
    })
    out = json.loads(text(await call(server, "auralis_status")))
    assert out["activeBlackoutSession"] == {
        "session_id": "session-1", "started_at": "2026-12-31T00:00:00Z", "expires_at": 1798761900000
    }
    assert out["pendingBlackoutRelease"] == {
        "command": "BLACKOUT_STOP", "command_id": "cmd-2",
        "session_id": "session-1", "expires_at": 1798761600000
    }
    assert out["lastBlackoutReleaseContactAt"] == "2026-12-31T00:01:00Z"
    assert "secret" not in str(out) and "controllerToken" not in out
@pytest.mark.asyncio
async def test_the_location_is_always_asked_for(au_env):
    server, ctx, fake, _ = au_env
    ctx.cfg.safety.require_approval = []            # a stale config must not switch the prompt off
    with pytest.raises(Exception, match="needs approval"):
        await call(server, "auralis_status", include_location=True)
    assert fake.seen == []                          # nothing is fetched before the owner says yes

    asked = approve_all(ctx)
    out = json.loads(text(await call(server, "auralis_status", include_location=True)))
    assert [tool for tool, _ in asked] == ["auralis_location"]
    assert out["location"] == {"available": True, "freshness": "fresh", "latitude": 1.25, "longitude": 2.5,
                               "accuracyMeters": 9}


@pytest.mark.asyncio
async def test_a_denied_location_request_reads_nothing(au_env):
    server, ctx, fake, _ = au_env

    async def no(tool, summary):
        raise Blocked("The user denied this action.")
    ctx.safety.approve = no
    with pytest.raises(Exception, match="denied"):
        await call(server, "auralis_status", include_location=True)
    assert fake.seen == []


# ---- commands ----------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_a_command_carries_the_agents_name(au_env):
    server, ctx, fake, _ = au_env
    go_live(ctx)
    out = json.loads(text(await call(server, "auralis_command", token=login(ctx), command=" ring ")))
    assert out == {"command": "RING", "queued": True, "command_id": "cmd-1", "expires_at": 1798460600000}
    method, path, auth, body = fake.seen[-1]
    assert (method, path, auth) == ("POST", "/auralis/controller/v1/command", f"Bearer {TOKEN}")
    assert json.loads(body) == {"command": "RING", "actor": "ToolAgent"}


@pytest.mark.asyncio
async def test_blackout_release_is_available_as_a_typed_owner_command(au_env):
    server, ctx, fake, _ = au_env
    go_live(ctx)
    out = json.loads(text(await call(server, "auralis_command", token=login(ctx), command="blackout_stop")))
    assert out["command"] == "BLACKOUT_STOP" and out["queued"] is True
    assert json.loads(fake.seen[-1][3]) == {"command": "BLACKOUT_STOP", "actor": "ToolAgent"}


@pytest.mark.asyncio
@pytest.mark.parametrize("command", ["STOP_RECOVERY", "SHELL", ""])
async def test_only_allow_listed_commands_go_out(au_env, command):
    server, ctx, fake, _ = au_env
    go_live(ctx)
    with pytest.raises(Exception, match="Only RING, RING_STOP, STATUS_NOW, BLACKOUT_STOP"):
        await call(server, "auralis_command", token=login(ctx), command=command)
    assert fake.seen == []


@pytest.mark.asyncio
async def test_a_command_needs_a_login(au_env):
    server, ctx, fake, _ = au_env
    go_live(ctx)
    with pytest.raises(Exception, match="agent_login"):
        await call(server, "auralis_command", token="not-a-session", command="RING")
    assert fake.seen == []


@pytest.mark.asyncio
async def test_dry_run_sends_nothing(au_env):
    server, ctx, fake, _ = au_env
    assert "dry-run" in text(await call(server, "auralis_command", token=login(ctx), command="RING"))
    assert fake.seen == []


# ---- failures: server down, bad token, slow, bad JSON -------------------------------------------
@pytest.mark.asyncio
@pytest.mark.parametrize("code, answer, message", [
    (401, {"error": "unauthorized"}, "refused the controller token"),
    (404, {"error": "not_found"}, "no controller API"),
    (409, {"error": "stop_recovery_pending"}, "409: stop_recovery_pending"),
    (429, {"error": "rate_limited"}, "one command every 5 s"),
    (500, b"<html>oops</html>", "500: unexpected answer"),
    (500, {"error": TOKEN}, r"500: \[hidden\]"),
    (200, b"not json", "not a JSON object"),
    (200, b"[1, 2]", "not a JSON object"),
    (200, b"[" * 30000 + b"]" * 30000, "not a JSON object"),
    (200, {"pad": "y" * (70 * 1024)}, "too large"),
], ids=["401", "404", "409", "429", "500-html", "500-echo", "not-json", "list", "deep", "huge"])
async def test_server_errors_are_explained_without_the_token(au_env, code, answer, message):
    server, ctx, fake, _ = au_env
    go_live(ctx)
    fake.command_answer = (code, answer)
    with pytest.raises(Exception, match=message) as err:
        await call(server, "auralis_command", token=login(ctx), command="RING")
    assert TOKEN not in str(err.value)


@pytest.mark.asyncio
async def test_a_server_that_is_not_running(au_env):
    server, ctx, _, _ = au_env
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    ctx.cfg.auralis.url = f"http://127.0.0.1:{port}"
    with pytest.raises(Exception, match="Is the Auralis server running"):
        await call(server, "auralis_status")


@pytest.mark.asyncio
async def test_a_slow_server_times_out_and_says_the_command_may_be_queued(au_env, monkeypatch):
    server, ctx, fake, _ = au_env
    go_live(ctx)
    monkeypatch.setattr(auralis, "TIMEOUT_S", 0.3)
    fake.delay = 1.0
    with pytest.raises(Exception, match="may still have been queued"):
        await call(server, "auralis_command", token=login(ctx), command="RING")


@pytest.mark.asyncio
async def test_the_token_is_cut_out_of_answers(au_env):
    server, _, fake, _ = au_env
    fake.status_answer = (200, {**STATUS, "lastContactAt": TOKEN, "battery": {"percent": TOKEN}})
    out = text(await call(server, "auralis_status"))
    assert TOKEN not in out and "[hidden]" in out


# ---- where the token may go, and the config file ------------------------------------------------
def test_loopback_forms_are_accepted():
    assert auralis._address("http://localhost:8787") == ("127.0.0.1", 8787)
    assert auralis._address(" http://127.0.0.1:8787/ ") == ("127.0.0.1", 8787)
    assert auralis._address("http://[::1]:8787") == ("::1", 8787)


@pytest.mark.asyncio
@pytest.mark.parametrize("url", ["http://192.168.1.5:8787", "https://127.0.0.1:8787", "http://example.com",
                                 "http://127.0.0.1.example.com", "ftp://127.0.0.1", "127.0.0.1:8787",
                                 "http://127.0.0.1:99999"])
async def test_the_token_never_leaves_this_pc(au_env, monkeypatch, url):
    server, ctx, _, _ = au_env

    def no_connection(*args, **kwargs):
        raise AssertionError("tried to connect")
    monkeypatch.setattr(auralis.http.client, "HTTPConnection", no_connection)
    ctx.cfg.auralis.url = url
    with pytest.raises(Exception, match="must be this PC"):
        await call(server, "auralis_status")


@pytest.mark.asyncio
@pytest.mark.parametrize("content, message", [
    (None, "cannot be read"), ("{nope", "not JSON"), ("[]", "no controllerToken"), ("{}", "no controllerToken"),
    (json.dumps({"controllerToken": "short"}), "32 or more"),
    (json.dumps({"controllerToken": TOKEN + "\r\nX-Injected: 1"}), "32 or more"),
], ids=["missing", "broken", "list", "empty", "short", "newline"])
async def test_a_bad_config_file_is_reported_and_nothing_is_sent(au_env, content, message):
    server, _, fake, config_file = au_env
    if content is None:
        config_file.unlink()
    else:
        config_file.write_text(content, encoding="utf-8")
    with pytest.raises(Exception, match=message) as err:
        await call(server, "auralis_status")
    assert TOKEN not in str(err.value) and fake.seen == []


@pytest.mark.asyncio
async def test_a_config_file_saved_by_notepad_with_a_bom_works(au_env):
    server, _, _, config_file = au_env
    config_file.write_text(json.dumps({"controllerToken": TOKEN}), encoding="utf-8-sig")
    assert "battery" in text(await call(server, "auralis_status"))


@pytest.mark.asyncio
async def test_the_file_tools_cannot_read_the_auralis_config(fake, tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    config_file = root / "access-config.local.json"
    config_file.write_text(json.dumps({"controllerToken": TOKEN}), encoding="utf-8")
    cfg = make_cfg(tmp_path, f"http://127.0.0.1:{fake.server_port}", config_file)
    cfg.workspace.roots = [str(root)]
    server, _, _ = build(cfg, dry_run=True)
    with pytest.raises(Exception, match="looks like a secret") as err:
        await call(server, "fs_read", path="access-config.local.json")
    assert TOKEN not in str(err.value)
    assert TOKEN not in text(await call(server, "fs_search", query="fake-controller-token"))
