"""Review Scout link: pushed files (only the four allowed names), the /review socket and the review_* tools' approvals.
The extension is a test websocket client or a stub for ReviewHub.call; scripts/review_link_check.py runs the real one."""
import pytest
from starlette.testclient import TestClient

from conftest import call
from pcbridge import review, scout
from pcbridge.safety import Safety
from test_scout import EXT, approve_all, make_env


@pytest.mark.parametrize("name", ["summary.md", "pages.ndjson", "api.json", "html/dashboard.html"])
def test_allowed_names_are_written_under_the_site(tmp_path, name):
    p = review.save_file(tmp_path, "example.com", name, "hi \u0928\u092e")
    assert p == tmp_path / "example.com" / name and p.read_bytes().decode("utf-8") == "hi \u0928\u092e"
    assert not list(p.parent.glob("*.tmp"))


@pytest.mark.parametrize("site,name", [("..", "summary.md"), ("a/b", "summary.md"), ("C:", "summary.md"), ("", "summary.md"),
                                       ("example.com", "../x.md"), ("example.com", "run.bat"), ("example.com", "html/../../x.html"),
                                       ("example.com", "html/a.b.html"), ("example.com\n", "summary.md")])
def test_other_names_are_refused(tmp_path, site, name):
    with pytest.raises(ValueError):
        review.save_file(tmp_path / "out", site, name, "x")
    assert not list(tmp_path.rglob("*.*"))


def test_socket_takes_pushed_files_and_shares_the_port(tmp_path):
    _root, cfg, _server, ctx = make_env(tmp_path)
    cfg.scout.review_dir = str(tmp_path / "out")
    hub = ctx.review
    hub.gate = lambda host, origin: scout.origin_allowed(origin)
    with TestClient(scout.scout_app(ctx.scout, hub)) as c:
        with c.websocket_connect("/review", headers={"origin": EXT}) as ws:
            ws.send_json({"type": "hello", "token": hub.token, "version": "0.2.0"})
            assert ws.receive_json() == {"type": "ready"}
            assert hub.connected and not ctx.scout.connected
            ws.send_json({"type": "file", "seq": 1, "site": "example.com", "name": "summary.md", "text": "# hi"})
            ok = ws.receive_json()
            assert ok["type"] == "saved" and ok["seq"] == 1 and ok["ok"]
            ws.send_json({"type": "file", "seq": 2, "site": "example.com", "name": "evil.exe", "text": "x"})
            assert ws.receive_json()["ok"] is False
    assert (tmp_path / "out" / "example.com" / "summary.md").read_text() == "# hi"


@pytest.fixture
def stub(tmp_path):
    _root, cfg, server, ctx = make_env(tmp_path)
    calls = []

    async def fake_call(cmd, timeout=30, **args):
        calls.append((cmd, args))
        return {"ok": True, "on": args.get("on", True), "tabs": 1, "total": len(args.get("urls", [])), "refused": []}
    ctx.review.call = fake_call
    ctx.review.sock = object()
    return cfg, server, ctx, calls


@pytest.mark.asyncio
async def test_recording_and_walking_ask_first_switching_off_does_not(stub):
    cfg, server, ctx, calls = stub
    cfg.safety.require_approval = []                      # a stale config must not switch these prompts off
    for tool, args in (("review_record", {"site": "example.com"}), ("review_walk", {"site": "example.com", "urls": ["/a"]})):
        with pytest.raises(Exception, match="needs approval"):
            await call(server, tool, **args)
    assert not calls
    await call(server, "review_record", site="example.com", on=False)
    asked = approve_all(ctx)
    await call(server, "review_record", site="https://www.Example.com/x")
    await call(server, "review_walk", site="example.com", urls=["/a"])
    assert [t for t, _ in asked] == ["review_record", "review_walk"]
    assert [c for c, _ in calls] == ["record", "record", "walk"] and calls[1][1]["site"] == "example.com"
    assert {"review_record", "review_walk"} <= Safety.REMEMBERABLE


@pytest.mark.asyncio
async def test_claude_is_allowed_but_odd_site_names_never_reach_the_extension(stub):
    _cfg, server, ctx, calls = stub
    approve_all(ctx)
    await call(server, "review_record", site="claude.ai")
    assert calls and calls[0][1]["site"] == "claude.ai"
    calls.clear()
    for site in ("api.anthropic.com", "not a site", ""):
        with pytest.raises(Exception):
            await call(server, "review_record", site=site)
    assert not calls
