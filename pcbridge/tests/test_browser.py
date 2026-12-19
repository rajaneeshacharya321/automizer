import functools
import http.server
import threading

import pytest

from conftest import call
from pcbridge import config
from pcbridge.browser import check_url, host_blocked
from pcbridge.safety import Blocked
from pcbridge.server import build

BLOCKED = ["anthropic.com"]
PAGE = b"""<html><head><title>Test page</title></head><body>
<h1>Hello bridge</h1>
<label>Name <input id="name" type="text"></label>
<label>Secret <input id="pw" type="password"></label>
<button onclick="document.getElementById('out').textContent='clicked ' + document.getElementById('name').value">Go</button>
<p id="out">idle</p>
<a href="http://anthropic.com/">Open Anthropic</a>
<a href="/two" target="_blank">New tab</a>
<select id="size"><option value="s">Small</option><option value="l">Large</option></select>
<nav><a href="/two">Only in nav</a></nav>
</body></html>"""
PAGE_TWO = b"<html><head><title>Second</title></head><body><h1>Second page</h1></body></html>"


def test_host_blocked_covers_subdomains_and_lookalikes():
    assert not host_blocked("https://claude.ai/new", BLOCKED)
    assert not host_blocked("https://www.CLAUDE.AI./x", BLOCKED)
    assert host_blocked("https://api.anthropic.com", BLOCKED)
    assert not host_blocked("https://notclaude.ai", BLOCKED)
    assert not host_blocked("https://claude.ai.evil.example", BLOCKED)
    assert not host_blocked("https://example.com", BLOCKED)


def test_check_url_adds_scheme_and_refuses_bad_ones():
    assert check_url("example.com/a", BLOCKED) == "https://example.com/a"
    for bad in ("file:///C:/secret.txt", "javascript:alert(1)", "https://anthropic.com/chat", "ftp://x.org"):
        with pytest.raises(Blocked):
            check_url(bad, BLOCKED)


def test_claude_chat_is_allowed_but_anthropic_stays_blocked():
    from pcbridge.browser import effective_blocked_hosts
    hosts = effective_blocked_hosts(["Example.ORG.", ""])
    assert hosts == ["anthropic.com", "example.org"]
    assert check_url("https://claude.ai/new", effective_blocked_hosts([])) == "https://claude.ai/new"
    with pytest.raises(Blocked):
        check_url("https://anthropic.com", effective_blocked_hosts([]))


def test_doctor_browser_checks(tmp_path):
    from pcbridge.admin import browser_checks
    cfg = config.load(None)
    assert browser_checks(cfg)[0][0] == "PASS"                     # off -> nothing to check
    cfg.browser.enabled = True
    exe = tmp_path / "chrome.exe"
    exe.write_text("x")
    assert browser_checks(cfg, find_chromium=lambda: str(exe)) == [("PASS", "automation browser: Chromium installed")]
    level, msg = browser_checks(cfg, find_chromium=lambda: str(tmp_path / "nope.exe"))[0]
    assert level == "FAIL" and "playwright install chromium" in msg


def test_instructions_mention_browser_only_when_enabled():
    from pcbridge.server import instructions
    cfg = config.load(None)
    assert "browser_" not in instructions(cfg) and "window_controls" in instructions(cfg)
    cfg.browser.enabled = True
    assert "browser_snapshot" in instructions(cfg)


def test_launcher_passes_browser_flag(tmp_path):
    from pcbridge.launcher import ServerProcess
    sp = ServerProcess(tmp_path, tmp_path)
    assert sp._command(dry_run=True, browser=True)[-2:] == ["--dry-run", "--browser"]
    assert "--browser" not in sp._command(dry_run=False, browser=False)
    assert "browser" in sp._banner(dry_run=True, browser=True)


def test_browser_tools_not_advertised_when_disabled(env):
    _, server, _, ctx = env
    assert not hasattr(ctx, "browser")


@pytest.fixture
def web(tmp_path):
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(PAGE_TWO if self.path.startswith("/two") else PAGE)

        def log_message(self, *a):
            pass

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/"
    srv.shutdown()


@pytest.mark.asyncio
async def test_browser_flow_against_local_page(tmp_path, web):
    pytest.importorskip("playwright")
    cfg = config.load(None)
    cfg.data_dir = tmp_path
    cfg.server.secret = "s3cret"
    cfg.input.intent_delay_ms = 0
    cfg.safety.max_actions_per_sec = 1000            # the flow fires many calls quickly; the limiter has its own tests
    cfg.browser.enabled, cfg.browser.headless = True, True
    server, _, ctx = build(cfg, dry_run=True)
    try:
        try:
            out = str(await call(server, "browser_open", url=web))
        except Exception as e:
            pytest.skip(f"Chromium not available: {e}")
        assert "Test page" in out
        snap = str(await call(server, "browser_snapshot"))
        assert "Hello bridge" in snap and "Go" in snap
        assert "typed" in str(await call(server, "browser_type", target="#name", text="Ada"))
        assert "clicked" in str(await call(server, "browser_click", target='role=button[name="Go"]'))
        assert "clicked Ada" in str(await call(server, "browser_snapshot"))
        assert "password field" in str(await call(server, "browser_type", target="#pw", text="x"))
        assert "value l" in str(await call(server, "browser_select", target="#size", option="Large"))
        assert "Could not select" in str(await call(server, "browser_select", target="#size", option="Huge"))
        part = str(await call(server, "browser_snapshot", target="role=navigation"))
        assert "Only in nav" in part and "Hello bridge" not in part
        assert "Could not read" in str(await call(server, "browser_snapshot", target="css=#missing"))
        # a target=_blank link opens a new tab; the tools follow it
        assert "new tab" in str(await call(server, "browser_click", target="text=New tab"))
        assert "Second page" in str(await call(server, "browser_snapshot"))
        tabs = str(await call(server, "browser_tabs"))
        assert "* 2. Second" in tabs and "  1. Test page" in tabs
        assert "Test page" in str(await call(server, "browser_switch_tab", index=1))
        with pytest.raises(Exception, match="No tab 9"):
            await call(server, "browser_switch_tab", index=9)
        assert "pressed PageDown" in str(await call(server, "browser_press", key="PageDown"))
        assert "key name" in str(await call(server, "browser_press", key="type this text"))
        await call(server, "browser_open", url=web + "two")
        assert "Test page" in str(await call(server, "browser_back"))
        await call(server, "browser_open", url=web)
        # Anthropic's API/site host remains blocked.
        await call(server, "browser_click", target="text=Open Anthropic")
        assert "Blocked by pcbridge" in str(await call(server, "browser_snapshot"))
        # The pure URL-guard test above verifies claude.ai is no longer blocked; avoid a live external navigation here.
        shot = await call(server, "browser_screenshot")
        assert shot
    finally:
        await ctx.browser.close()
