"""Manga Scout link: the extension websocket (gate, token, commands, binary recording), the scout_* tools and the plugin generator.
No real browser or website: the extension is played by a test websocket client or by a stub for ScoutHub.call."""
import io
import json
import zipfile
from functools import partial

import pytest
from starlette.testclient import TestClient

from conftest import call
from pcbridge import config, scout, scout_plugin
from pcbridge.safety import Blocked
from pcbridge.server import build
from test_workspace import text

SECRET = "S3CRETconnectorsecret0123456789abcd"
EXT = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"


def profile(engine="madara", home="https://example.com/"):
    return {"domain": "example.com", "engineGuess": engine, "pagesRecorded": 20,
            "pageUrlsByType": {"home": [{"n": 1, "url": "https://example.com/", "finalUrl": home}]}}


def recording_zip(domain="example.com", engine="madara") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"{domain}/profile.json", json.dumps(profile(engine, f"https://www.{domain}/")))
        z.writestr(f"{domain}/SUMMARY.md", "# example.com\n\nEngine guess: **madara**\n")
    return buf.getvalue()


def make_env(tmp_path, enabled=True):
    root = tmp_path / "proj"
    root.mkdir(exist_ok=True)
    cfg = config.load(None)
    cfg.data_dir = tmp_path / "data"
    cfg.data_dir.mkdir(exist_ok=True)
    cfg.server.secret = SECRET
    cfg.input.intent_delay_ms = 0
    cfg.safety.max_actions_per_sec = 1000
    cfg.workspace.roots = [str(root)]
    cfg.scout.enabled = enabled
    server, _app, ctx = build(cfg, dry_run=True)
    return root, cfg, server, ctx


def approve_all(ctx):
    asked = []

    async def yes(tool, summary):
        asked.append((tool, summary))
    ctx.safety.approve = yes
    return asked


# ---- generator --------------------------------------------------------------------------------
def test_madara_plugin_is_complete_and_compiles(monkeypatch):
    src, kind, engine, sid = scout_plugin.render("example.com", profile(), "scout_recordings/example.com", "2026-12-06")
    assert (kind, engine, sid) == ("complete", "madara", "example")
    assert "madara.smart_search" in src and "madara.get_chapter_list" in src and "BASE = 'https://example.com'" in src
    ns: dict = {}
    import sys, types
    monkeypatch.setitem(sys.modules, "madara", types.SimpleNamespace(smart_search=None, get_chapter_list=None,
                                                                     get_chapter_image_urls=None, get_home_listing=None))
    exec(compile(src, "plugin", "exec"), ns)
    assert ns["SITE"]["id"] == "example" and ns["SITE"]["domain"] == "example.com"


def test_base_url_follows_a_redirect_only_within_the_same_domain():
    assert scout_plugin.base_url(profile(home="https://www.example.com/"), "example.com") == "https://www.example.com"
    assert scout_plugin.base_url(profile(home="https://evil.test/"), "example.com") == "https://example.com"


def test_themesia_is_marked_unverified_and_unknown_engines_get_a_stub():
    src, kind, *_ = scout_plugin.render("example.com", profile("mangareader"), "r", "d")
    assert kind == "unverified" and "UNVERIFIED" in src and "#readerarea img" in src
    src, kind, engine, _ = scout_plugin.render("example.com", profile("madtheme"), "r", "d")
    assert kind == "stub" and engine == "madtheme" and "NotImplementedError" in src
    src, kind, *_ = scout_plugin.render("example.com", {}, "r", "d")
    assert kind == "stub"


@pytest.mark.parametrize("bad", ["", "localhost", "a b.com", "x.com/../y", "x.com\"\n__import__('os')", "-a.com", "a" * 120 + ".com"])
def test_a_hostile_domain_never_reaches_generated_source(bad):
    with pytest.raises(scout_plugin.PluginError):
        scout_plugin.render(bad, profile(), "r", "d")


def test_unpack_refuses_paths_that_escape(tmp_path):
    ok = scout_plugin.unpack(recording_zip(), tmp_path / "out")
    assert "example.com/profile.json" in ok and (tmp_path / "out" / "example.com" / "profile.json").is_file()
    for evil in ("../escape.txt", "/abs.txt", "C:/x.txt", "a/../../b.txt"):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr(evil, "x")
        with pytest.raises(scout_plugin.PluginError):
            scout_plugin.unpack(buf.getvalue(), tmp_path / "out2")
    assert not (tmp_path / "escape.txt").exists()
    with pytest.raises(scout_plugin.PluginError):
        scout_plugin.unpack(b"not a zip", tmp_path / "out3")


# ---- gate -------------------------------------------------------------------------------------
def test_gate_needs_loopback_and_an_extension_origin():
    assert scout.gate_ok("127.0.0.1", EXT) and scout.gate_ok("::1", EXT)
    assert not scout.gate_ok("127.0.0.1", None)                       # no Origin: not a browser extension
    assert not scout.gate_ok("127.0.0.1", "https://evil.example")     # a web page
    assert not scout.gate_ok("127.0.0.1", "http://127.0.0.1:8767")
    assert not scout.gate_ok("192.168.1.5", EXT)                      # another machine
    assert scout.gate_ok("127.0.0.1", EXT, extension_id="abcdefghijklmnopabcdefghijklmnop")
    assert not scout.gate_ok("127.0.0.1", "chrome-extension://other", extension_id="abcdefghijklmnopabcdefghijklmnop")


def test_token_is_created_once_and_is_long_enough(tmp_path):
    cfg = config.load(None)
    cfg.data_dir = tmp_path
    assert scout.load_token(cfg, create=False) == ""
    t = scout.load_token(cfg)
    assert len(t) >= 24 and scout.load_token(cfg) == t


# ---- the websocket ----------------------------------------------------------------------------
def test_websocket_token_commands_and_binary_recording(tmp_path):
    _root, cfg, _server, ctx = make_env(tmp_path)
    hub = ctx.scout
    hub.gate = lambda host, origin: scout.origin_allowed(origin)       # TestClient's host is not loopback; origin check stays real
    with TestClient(scout.scout_app(hub)) as c:
        with pytest.raises(Exception):                                  # no Origin: refused before accept
            with c.websocket_connect("/scout"):
                pass
        with c.websocket_connect("/scout", headers={"origin": EXT}) as ws:        # wrong token
            ws.send_json({"type": "hello", "token": "nope"})
            with pytest.raises(Exception):
                ws.receive_json()
        assert not hub.connected
        with c.websocket_connect("/scout", headers={"origin": EXT}) as ws:
            ws.send_json({"type": "hello", "token": hub.token, "version": "1.2.0"})
            assert ws.receive_json() == {"type": "ready"}
            assert hub.connected and hub.hello["version"] == "1.2.0"

            fut = c.portal.start_task_soon(hub.call, "status")
            msg = ws.receive_json()
            assert msg["cmd"] == "status"
            ws.send_json({"id": msg["id"], "ok": True, "domains": [{"domain": "example.com"}]})
            assert fut.result(5)["domains"][0]["domain"] == "example.com"

            fut = c.portal.start_task_soon(partial(hub.call, "export", 30, domain="example.com"))     # text header, then the zip as one binary frame
            msg = ws.receive_json()
            data = recording_zip()
            ws.send_json({"id": msg["id"], "ok": True, "binary": True, "size": len(data)})
            ws.send_bytes(data)
            assert fut.result(5)["_bytes"] == data

            fut = c.portal.start_task_soon(partial(hub.call, "explore", 30, domain="x.com"))
            msg = ws.receive_json()
            ws.send_json({"id": msg["id"], "ok": False, "error": "site not recorded yet"})
            with pytest.raises(Blocked, match="site not recorded yet"):
                fut.result(5)
    assert not hub.connected


@pytest.mark.asyncio
async def test_a_call_without_the_extension_says_how_to_connect(tmp_path):
    _root, _cfg, _server, ctx = make_env(tmp_path)
    with pytest.raises(Blocked, match="not connected"):
        await ctx.scout.call("status")


# ---- tools ------------------------------------------------------------------------------------
def test_tools_exist_only_when_scout_is_enabled(tmp_path):
    for name in ("a", "b"):
        (tmp_path / name).mkdir()
    assert make_env(tmp_path / "a", enabled=True)[3].scout is not None
    assert getattr(make_env(tmp_path / "b", enabled=False)[3], "scout", None) is None


@pytest.fixture
def stub_ext(tmp_path):
    root, cfg, server, ctx = make_env(tmp_path)
    calls = []

    async def fake_call(cmd, timeout=30, **args):
        calls.append((cmd, args))
        if cmd == "status":
            return {"ok": True, "domains": [{"domain": "example.com", "pages": 20, "reqs": 5, "explore": {"status": "done"}}]}
        if cmd == "export":
            return {"ok": True, "_bytes": recording_zip(args["domain"])}
        return {"ok": True}
    ctx.scout.call = fake_call
    ctx.scout.sock = object()                                   # "connected"
    ctx.scout.hello = {"version": "1.2.0"}
    return root, cfg, server, ctx, calls


@pytest.mark.asyncio
async def test_explore_asks_with_the_site_and_refuses_blocked_hosts(stub_ext):
    root, cfg, server, ctx, calls = stub_ext
    with pytest.raises(Exception, match="needs approval"):                       # no overlay answers
        await call(server, "scout_explore", domain="example.com")
    assert calls == []
    asked = approve_all(ctx)
    out = text(await call(server, "scout_explore", domain="www.Example.com"))
    assert "Exploring example.com" in out
    assert asked[0][0] == "scout_explore" and "https://example.com/" in asked[0][1]
    assert calls == [("explore", {"domain": "example.com", "homeUrl": "https://example.com/"})]
    for host in ("claude.ai", "chat.claude.ai", "anthropic.com", "x.com/../y", "localhost"):
        with pytest.raises(Exception):
            await call(server, "scout_explore", domain=host)
    assert len(asked) == 1                                                          # refusals never bothered the user


@pytest.mark.asyncio
async def test_explore_is_always_asked_even_if_require_approval_is_emptied(stub_ext):
    _root, cfg, server, ctx, _calls = stub_ext
    cfg.safety.require_approval = []
    with pytest.raises(Exception, match="needs approval"):
        await call(server, "scout_explore", domain="example.com")


@pytest.mark.asyncio
async def test_status_fetch_and_plugin_end_to_end(stub_ext):
    root, cfg, server, ctx, calls = stub_ext
    out = text(await call(server, "scout_status"))
    assert "connected (v1.2.0)" in out and "example.com: 20 pages" in out and "explore: done" in out and "Unpacked here: none" in out

    out = text(await call(server, "scout_fetch", domain="example.com"))
    assert "Engine guess: madara" in out and (root / "scout_recordings" / "example.com" / "profile.json").is_file()
    assert "Unpacked here: example.com" in text(await call(server, "scout_status"))

    out = text(await call(server, "scout_make_plugin", domain="example.com"))
    plugin = root / "manga_dl_pc" / "plugins" / "example.py"
    assert "(complete)" in out and plugin.is_file() and "madara.smart_search" in plugin.read_text(encoding="utf-8")
    assert "BASE = 'https://www.example.com'" in plugin.read_text(encoding="utf-8")       # the recorded redirect to www

    with pytest.raises(Exception, match="already exists"):
        await call(server, "scout_make_plugin", domain="example.com")
    assert "(complete)" in text(await call(server, "scout_make_plugin", domain="example.com", overwrite=True))


@pytest.mark.asyncio
async def test_make_plugin_needs_a_recording_and_stays_inside_the_workspace(stub_ext):
    root, cfg, server, ctx, _calls = stub_ext
    with pytest.raises(Exception, match="profile.json"):
        await call(server, "scout_make_plugin", domain="example.com")
    await call(server, "scout_fetch", domain="example.com")
    cfg.scout.plugins_dir = str(root.parent / "elsewhere")                            # outside every allowed folder
    with pytest.raises(Exception, match="outside the allowed folders"):
        await call(server, "scout_make_plugin", domain="example.com")
    assert not (root.parent / "elsewhere").exists()
    audit = [json.loads(x) for x in ctx.safety._audit_path.read_text(encoding="utf-8").splitlines() if x.strip()]
    assert any(x["event"] == "blocked" and x["tool"] == "scout" for x in audit)


@pytest.mark.asyncio
async def test_fetch_refuses_an_unsafe_zip_and_an_empty_answer(stub_ext):
    root, cfg, server, ctx, calls = stub_ext
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("../evil.txt", "x")

    async def evil(cmd, timeout=30, **a):
        return {"ok": True, "_bytes": buf.getvalue()}
    ctx.scout.call = evil
    with pytest.raises(Exception, match="unsafe path"):
        await call(server, "scout_fetch", domain="example.com")
    assert not (root / "evil.txt").exists() and not (root.parent / "evil.txt").exists()

    async def empty(cmd, timeout=30, **a):
        return {"ok": True}
    ctx.scout.call = empty
    with pytest.raises(Exception, match="no data"):
        await call(server, "scout_fetch", domain="example.com")
