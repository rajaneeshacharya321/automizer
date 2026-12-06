import pytest

from pcbridge import admin, config
from pcbridge.guard import AuthGuard
from pcbridge.server import build, ws_allowed


async def ok_app(scope, receive, send):
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b"ok"})


async def hit(app, path, headers=None):
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(m):
        sent.append(m)

    scope = {"type": "http", "path": path, "method": "POST", "headers": headers or [], "client": ("9.9.9.9", 1)}
    await app(scope, receive, send)
    return sent[0]["status"]


# ---- AuthGuard ------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_guard_passes_only_the_secret_path():
    g = AuthGuard(ok_app, "topsecret")
    assert await hit(g, "/topsecret/mcp") == 200
    assert await hit(g, "/nope/mcp") == 404
    assert await hit(g, "/") == 404
    assert await hit(g, "/topsecre/mcp") == 404          # near miss
    assert await hit(g, "/topsecretX/mcp") == 404


@pytest.mark.asyncio
async def test_guard_flood_gets_429_but_real_client_is_never_throttled():
    logged = []
    g = AuthGuard(ok_app, "topsecret", max_bad_per_min=3, audit=lambda ev, **d: logged.append((ev, d)))
    codes = [await hit(g, f"/guess{i}/mcp") for i in range(6)]
    assert codes[:3] == [404, 404, 404] and codes[3:] == [429, 429, 429]
    assert await hit(g, "/topsecret/mcp") == 200           # the owner still gets through during a flood
    events = [e for e, _ in logged]
    assert events.count("auth_bad_path") == 3 and events.count("auth_flood") == 1


@pytest.mark.asyncio
async def test_guard_logs_forwarded_client_and_not_the_full_path():
    logged = []
    g = AuthGuard(ok_app, "topsecret", audit=lambda ev, **d: logged.append(d))
    await hit(g, "/a-very-long-wrong-path-that-should-be-cut/mcp", headers=[(b"x-forwarded-for", b"203.0.113.7")])
    assert logged[0]["client"] == "203.0.113.7"
    assert len(logged[0]["path"]) <= 16


def test_build_wraps_the_mcp_app_in_the_guard(env):
    _, _, app, _ = env
    assert isinstance(app, AuthGuard)


def test_build_refuses_short_secret_on_public_tunnel(env):
    cfg, *_ = env
    cfg.server.public_host = "bridge.example.com"
    with pytest.raises(SystemExit, match="too short"):
        build(cfg, dry_run=True)


def test_build_refuses_overlay_port_equal_to_server_port(env):
    cfg, *_ = env
    cfg.server.overlay_port = cfg.server.port
    with pytest.raises(SystemExit, match="overlay_port"):
        build(cfg, dry_run=True)


# ---- overlay websocket gate -------------------------------------------------------------
def test_overlay_ws_rejects_browsers_and_remote_callers():
    assert ws_allowed("127.0.0.1", None)
    assert ws_allowed("::1", "")
    assert not ws_allowed("127.0.0.1", "https://evil.example")      # any web page: browsers always send Origin
    assert not ws_allowed("127.0.0.1", "null")
    assert not ws_allowed("192.168.1.20", None)
    assert not ws_allowed(None, None)


# ---- public host / connector URL ---------------------------------------------------------
def test_public_host_is_allowed_and_url_is_https(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text('[server]\nsecret = "abc"\npublic_host = "https://My-Bridge.Example.com/"\n', encoding="utf-8")
    cfg = config.load(p)
    cfg.data_dir = tmp_path
    assert cfg.server.public_host == "my-bridge.example.com"
    assert "my-bridge.example.com" in cfg.server.allowed_hosts and "my-bridge.example.com:*" in cfg.server.allowed_hosts
    assert "https://my-bridge.example.com" in cfg.server.allowed_origins
    assert config.connector_url(cfg) == "https://my-bridge.example.com/abc/mcp"
    assert "127.0.0.1:*" in cfg.server.allowed_hosts            # local access keeps working


def test_connector_url_without_host_is_local_http():
    cfg = config.load(None)
    cfg.server.secret = "abc"
    assert config.connector_url(cfg) == "http://127.0.0.1:8765/abc/mcp"


# ---- toml editing helpers ------------------------------------------------------------------
BASE = '[server]\nsecret = "old"\n# comment\nallowed_hosts = ["127.0.0.1:*"]\n'


def test_set_public_host_inserts_then_replaces():
    once = admin.set_public_host(BASE, "a.example.com")
    assert once.splitlines()[1:3] == ['secret = "old"', 'public_host = "a.example.com"']
    twice = admin.set_public_host(once, "b.example.com")
    assert twice.count("public_host") == 1 and 'public_host = "b.example.com"' in twice


def test_set_tunnel_command_adds_replaces_removes():
    t = admin.set_tunnel_command(BASE, ["ngrok", "http", "--url=a.example.com", "8765"])
    assert '[tunnel]\ncommand = ["ngrok", "http", "--url=a.example.com", "8765"]' in t
    t2 = admin.set_tunnel_command(t, ["cloudflared", "tunnel", "run"])
    assert t2.count("[tunnel]") == 1 and "cloudflared" in t2 and "ngrok" not in t2
    assert "[tunnel]" not in admin.set_tunnel_command(t2, [])
    assert t2.startswith(BASE.rstrip("\n"))                         # [server] untouched


def test_edited_toml_still_loads(tmp_path):
    p = tmp_path / "c.toml"
    p.write_text(admin.set_tunnel_command(admin.set_public_host(BASE, "a.example.com"),
                                          ["ngrok", "http", "--url=a.example.com", "8765"]), encoding="utf-8")
    cfg = config.load(p)
    assert cfg.server.public_host == "a.example.com" and cfg.tunnel.command[0] == "ngrok"


def test_init_url_rotate_roundtrip(tmp_path, capsys):
    p = tmp_path / "pcbridge.toml"
    admin.init(p, "bridge.example.com")
    first = config.load(p).server.secret
    assert len(first) >= 24 and config.load(p).server.public_host == "bridge.example.com"
    admin.rotate_secret(p)
    second = config.load(p).server.secret
    assert second != first and len(second) >= 24
    with pytest.raises(SystemExit, match="already exists"):
        admin.init(p)


def test_set_host_rejects_garbage(tmp_path):
    p = tmp_path / "pcbridge.toml"
    admin.init(p)
    with pytest.raises(SystemExit, match="hostname"):
        admin.set_host(p, "not a host!/x")
    admin.set_host(p, "https://ok.example.com/", ngrok=True)
    cfg = config.load(p)
    assert cfg.server.public_host == "ok.example.com"
    assert cfg.tunnel.command == ["ngrok", "http", "--url=ok.example.com", "8765"]
