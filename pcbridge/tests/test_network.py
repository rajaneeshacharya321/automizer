"""Opt-in network tools: git_push / git_pull / git_merge and http_request_remote.

Git runs on tmp repositories with a local bare repository as the remote. HTTP talks to a throw-away server on 127.0.0.1 that two
test-only patches make reachable: `network.resolve` maps the made-up *.example names to it, and `network.address_problem` lets that one
address through. The refusal of this PC, private ranges and blocked hosts is tested WITHOUT those patches. No real internet is used."""
import json
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from conftest import call
from pcbridge import config
from pcbridge.safety import Blocked, Safety
from pcbridge.server import build
from pcbridge.tools import network
from test_workspace import text

SECRET = "S3CRETconnectorsecret0123456789abcd"
NETWORK_TOOLS = {"git_push", "git_pull", "git_merge", "http_request_remote"}


def g(folder, *args) -> str:
    r = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, f"git {' '.join(args)} failed: {r.stderr or r.stdout}"
    return r.stdout.strip()


def commit(folder, name: str, content: str, message: str = "change") -> str:
    (folder / name).write_text(content, encoding="utf-8")
    g(folder, "add", "-f", name)
    g(folder, "commit", "-m", message)
    return g(folder, "rev-parse", "HEAD")


def make_cfg(tmp_path, root, *, git=True, http=True):
    cfg = config.load(None)
    cfg.data_dir = tmp_path / "data"
    cfg.data_dir.mkdir(exist_ok=True)
    cfg.server.secret = SECRET
    cfg.input.intent_delay_ms = 0
    cfg.safety.max_actions_per_sec = 1000
    cfg.workspace.roots = [str(root)]
    cfg.network.git, cfg.network.http = git, http
    return cfg


def approve_all(ctx) -> list:
    asked = []

    async def yes(tool, summary):
        asked.append((tool, summary))
    ctx.safety.approve = yes
    return asked


def audit_lines(ctx) -> list[dict]:
    return [json.loads(x) for x in ctx.safety._audit_path.read_text(encoding="utf-8").splitlines() if x.strip()]


@pytest.fixture
def net_env(tmp_path):
    """A repository (branch main, one commit, already pushed) with a local bare remote called origin."""
    root = tmp_path / "proj"
    root.mkdir()
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", "-b", "main", str(remote)], check=True, capture_output=True)
    g(root, "init", "-b", "main")
    g(root, "config", "user.name", "t")
    g(root, "config", "user.email", "t@example.com")
    commit(root, "a.txt", "one\n", "first")
    g(root, "remote", "add", "origin", str(remote))
    g(root, "push", "origin", "main")
    server, _app, ctx = build(make_cfg(tmp_path, root), dry_run=True)
    return root, remote, server, ctx


def remote_head(remote) -> str:
    return g(remote, "rev-parse", "main")


def clone_of_remote(tmp_path, remote):
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-b", "main", str(remote), str(other)], check=True, capture_output=True)
    g(other, "config", "user.name", "o")
    g(other, "config", "user.email", "o@example.com")
    return other


# ---- switches and approval ------------------------------------------------------------------
def test_defaults_are_off():
    assert config.DEFAULTS["network"]["git"] is False and config.DEFAULTS["network"]["http"] is False
    assert NETWORK_TOOLS <= Safety.ALWAYS_ASK


@pytest.mark.asyncio
async def test_tools_exist_only_when_their_switch_is_on(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    for git, http, expected in ((False, False, set()), (True, False, {"git_push", "git_pull", "git_merge"}),
                                (False, True, {"http_request_remote"}), (True, True, NETWORK_TOOLS)):
        server, _, _ = build(make_cfg(tmp_path, root, git=git, http=http), dry_run=True)
        assert {t.name for t in await server.list_tools()} & NETWORK_TOOLS == expected


@pytest.mark.asyncio
async def test_every_call_needs_approval_even_with_a_shortened_config_and_without_overlay(net_env):
    root, remote, server, ctx = net_env
    ctx.cfg.safety.require_approval = []                       # a stale config must not switch the prompt off
    commit(root, "b.txt", "two\n")
    before = remote_head(remote)
    for tool, args in (("git_push", {}), ("git_pull", {}), ("git_merge", {"branch": "origin/main"}),
                       ("http_request_remote", {"method": "GET", "url": "https://files.example/x"})):
        with pytest.raises(Exception, match="needs approval"):
            await call(server, tool, **args)
    assert remote_head(remote) == before                       # refused: nothing was pushed


@pytest.mark.asyncio
async def test_a_denied_approval_stops_the_push(net_env):
    root, remote, server, ctx = net_env
    commit(root, "b.txt", "two\n")
    before = remote_head(remote)

    async def no(tool, summary):
        raise Blocked("The user denied this action.")
    ctx.safety.approve = no
    with pytest.raises(Exception, match="denied"):
        await call(server, "git_push")
    assert remote_head(remote) == before


# ---- git_push -------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_push_shows_the_exact_action_pushes_and_is_audited(net_env):
    root, remote, server, ctx = net_env
    head = commit(root, "b.txt", "two\n")
    asked = approve_all(ctx)
    out = text(await call(server, "git_push"))
    assert "pushed main to origin (1 commit" in out and remote_head(remote) == head
    tool, summary = asked[0]
    assert tool == "git_push" and "Remote: origin" in summary and "Branch: main -> origin/main" in summary and "No force push" in summary
    ok = [x for x in audit_lines(ctx) if x["event"] == "ok" and x["tool"] == "git_push"]
    assert ok and ok[0]["remote"] == "origin" and ok[0]["branch"] == "main" and ok[0]["commits"] == 1


@pytest.mark.asyncio
async def test_push_takes_only_configured_remote_names_and_plain_branch_names(net_env, tmp_path):
    root, remote, server, ctx = net_env
    approve_all(ctx)
    commit(root, "b.txt", "two\n")
    before = remote_head(remote)
    for bad in (str(tmp_path / "remote.git"), "https://example.com/x.git", "--force", "-f", "origin;calc", "nope"):
        with pytest.raises(Exception, match="remote"):
            await call(server, "git_push", remote=bad)
    for bad in ("--force", "+main", "a..b", "main:evil", "no-such-branch"):
        with pytest.raises(Exception):
            await call(server, "git_push", branch=bad)
    assert remote_head(remote) == before


@pytest.mark.asyncio
async def test_push_never_forces(net_env, tmp_path):
    root, remote, server, ctx = net_env
    approve_all(ctx)
    other = clone_of_remote(tmp_path, remote)
    theirs = commit(other, "c.txt", "theirs\n")
    g(other, "push", "origin", "main")
    commit(root, "b.txt", "mine\n")                             # diverged from the remote
    with pytest.raises(Exception, match="push failed"):
        await call(server, "git_push")
    assert remote_head(remote) == theirs                        # their commit is still the remote's head


@pytest.mark.asyncio
async def test_push_refuses_commits_that_contain_secret_files(net_env):
    root, remote, server, ctx = net_env
    approve_all(ctx)
    before = remote_head(remote)
    commit(root, ".env", "KEY=1\n", "oops")
    with pytest.raises(Exception, match="secret"):
        await call(server, "git_push")
    assert remote_head(remote) == before
    assert any(x["event"] == "blocked" and x["tool"] == "git_push" for x in audit_lines(ctx))


@pytest.mark.asyncio
async def test_push_a_new_branch(net_env):
    root, remote, server, ctx = net_env
    approve_all(ctx)
    g(root, "checkout", "-b", "feature/x")
    head = commit(root, "f.txt", "f\n")
    assert "pushed feature/x" in text(await call(server, "git_push", branch="feature/x"))
    assert g(remote, "rev-parse", "feature/x") == head


@pytest.mark.asyncio
async def test_push_refuses_a_repository_outside_the_workspace(net_env, tmp_path):
    root, remote, server, ctx = net_env
    approve_all(ctx)
    with pytest.raises(Exception, match="outside"):
        await call(server, "git_push", path=str(tmp_path))


# ---- git_pull -------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_pull_fast_forwards(net_env, tmp_path):
    root, remote, server, ctx = net_env
    asked = approve_all(ctx)
    other = clone_of_remote(tmp_path, remote)
    theirs = commit(other, "c.txt", "theirs\n")
    g(other, "push", "origin", "main")
    await call(server, "git_pull")
    assert g(root, "rev-parse", "HEAD") == theirs and (root / "c.txt").exists()
    assert asked[0][0] == "git_pull" and "--ff-only" in asked[0][1] and "Remote: origin" in asked[0][1]


@pytest.mark.asyncio
async def test_pull_refuses_diverged_history_and_changes_nothing(net_env, tmp_path):
    root, remote, server, ctx = net_env
    approve_all(ctx)
    other = clone_of_remote(tmp_path, remote)
    commit(other, "c.txt", "theirs\n")
    g(other, "push", "origin", "main")
    mine = commit(root, "b.txt", "mine\n")
    with pytest.raises(Exception, match="diverged"):
        await call(server, "git_pull")
    assert g(root, "rev-parse", "HEAD") == mine and not (root / "c.txt").exists()


@pytest.mark.asyncio
async def test_pull_refuses_incoming_secret_files(net_env, tmp_path):
    root, remote, server, ctx = net_env
    approve_all(ctx)
    other = clone_of_remote(tmp_path, remote)
    commit(other, "credentials.txt", "pw\n")
    g(other, "push", "origin", "main")
    before = g(root, "rev-parse", "HEAD")
    with pytest.raises(Exception, match="secret"):
        await call(server, "git_pull")
    assert g(root, "rev-parse", "HEAD") == before and not (root / "credentials.txt").exists()


@pytest.mark.asyncio
async def test_pull_rejects_urls_and_detached_head(net_env, tmp_path):
    root, remote, server, ctx = net_env
    approve_all(ctx)
    with pytest.raises(Exception, match="remote"):
        await call(server, "git_pull", remote=str(tmp_path / "remote.git"))
    g(root, "checkout", "--detach")
    with pytest.raises(Exception, match="detached"):
        await call(server, "git_pull")


# ---- git_merge ------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_merge_fast_forward_and_merge_commit(net_env):
    root, remote, server, ctx = net_env
    asked = approve_all(ctx)
    g(root, "checkout", "-b", "feature")
    feat = commit(root, "f.txt", "f\n")
    g(root, "checkout", "main")
    await call(server, "git_merge", branch="feature")
    assert g(root, "rev-parse", "HEAD") == feat and "1 new commit" in asked[0][1]
    g(root, "checkout", "-b", "other", "HEAD~1")
    commit(root, "o.txt", "o\n")
    g(root, "checkout", "main")
    commit(root, "m.txt", "m\n")
    await call(server, "git_merge", branch="other")
    assert (root / "o.txt").exists() and (root / "m.txt").exists()
    assert len(g(root, "rev-list", "--parents", "-n", "1", "HEAD").split()) == 3          # a merge commit has two parents


@pytest.mark.asyncio
async def test_merge_conflict_is_left_in_the_tree_and_abort_undoes_it(net_env):
    root, remote, server, ctx = net_env
    approve_all(ctx)
    g(root, "checkout", "-b", "feature")
    commit(root, "a.txt", "feature\n")
    g(root, "checkout", "main")
    mine = commit(root, "a.txt", "main\n")
    out = text(await call(server, "git_merge", branch="feature"))
    assert "conflicts in: a.txt" in out and "<<<<<<<" in (root / "a.txt").read_text(encoding="utf-8")
    assert "aborted" in text(await call(server, "git_merge", abort=True))
    assert g(root, "status", "--porcelain") == "" and g(root, "rev-parse", "HEAD") == mine


@pytest.mark.asyncio
async def test_merge_accepts_only_branch_names_and_refuses_secrets(net_env):
    root, remote, server, ctx = net_env
    approve_all(ctx)
    for bad in ("--abort", "-s ours", "HEAD~1", "a..b", "main", "", "no-such-branch"):
        with pytest.raises(Exception):
            await call(server, "git_merge", branch=bad)
    g(root, "checkout", "-b", "feature")
    commit(root, "id_rsa", "key\n")
    g(root, "checkout", "main")
    before = g(root, "rev-parse", "HEAD")
    with pytest.raises(Exception, match="secret"):
        await call(server, "git_merge", branch="feature")
    assert g(root, "rev-parse", "HEAD") == before


# ---- http_request_remote: refusals that need no server ----------------------------------------
@pytest.mark.asyncio
async def test_http_refuses_this_pc_private_networks_and_blocked_hosts(net_env):
    _, _, server, ctx = net_env
    approve_all(ctx)
    cases = (("http://127.0.0.1:9/x", "this PC"), ("http://[::1]:9/x", "this PC"), ("http://0.0.0.0/x", "this PC"),
             ("http://192.168.1.5/x", "private"), ("http://10.0.0.1/x", "private"), ("http://169.254.169.254/x", "not an ordinary"),
             ("https://claude.ai/x", "off limits"), ("https://api.claude.ai/x", "off limits"), ("https://anthropic.com/x", "off limits"),
             ("https://user:pw@files.example/x", "user name"), ("file:///C:/x", "http"), ("javascript:alert(1)", "http"),
             ("https://files.example/a b", "spaces"))
    for url, why in cases:
        with pytest.raises(Exception, match=why):
            await call(server, "http_request_remote", method="GET", url=url)
    ctx.cfg.server.public_host = "tunnel.ngrok-free.dev"
    with pytest.raises(Exception, match="off limits"):
        await call(server, "http_request_remote", method="GET", url="https://tunnel.ngrok-free.dev/x")
    ctx.cfg.network.blocked_hosts = ["bad.example"]
    with pytest.raises(Exception, match="off limits"):
        await call(server, "http_request_remote", method="GET", url="https://www.bad.example/x")
    with pytest.raises(Exception, match="Unsupported method"):
        await call(server, "http_request_remote", method="TRACE", url="https://files.example/x")


@pytest.mark.asyncio
async def test_http_localhost_name_is_refused_after_the_lookup(net_env):
    _, _, server, ctx = net_env
    approve_all(ctx)
    with pytest.raises(Exception, match="this PC"):
        await call(server, "http_request_remote", method="GET", url="http://localhost:9/x")


def test_address_rules():
    assert network.address_problem("8.8.8.8", False) is None
    assert network.address_problem("2606:4700:4700::1111", False) is None
    assert "this PC" in network.address_problem("127.0.0.1", True)                   # allow_private never lets this PC in
    assert "this PC" in network.address_problem("::ffff:127.0.0.1", True)
    assert "private" in network.address_problem("192.168.0.9", False) and network.address_problem("192.168.0.9", True) is None
    assert "private" in network.address_problem("fd00::1", False)
    assert "not an ordinary" in network.address_problem("224.0.0.1", True)


@pytest.mark.asyncio
async def test_http_never_sends_the_connector_secret_or_secret_files(net_env):
    root, _, server, ctx = net_env
    approve_all(ctx)
    (root / "notes.txt").write_text(f"token={SECRET}\n", encoding="utf-8")
    (root / ".env").write_text("A=1\n", encoding="utf-8")
    url = "https://files.example/x"
    for kwargs in ({"url": f"{url}?k={SECRET}"}, {"url": url + "?k=" + SECRET.replace("S", "%53")},
                   {"url": url, "headers": {"X-Key": SECRET}}, {"url": url, "body": f"a {SECRET} b"},
                   {"url": url, "body_file": "notes.txt"}):
        with pytest.raises(Exception, match="connector secret"):
            await call(server, "http_request_remote", method="POST", **kwargs)
    with pytest.raises(Exception):                                                      # a secret-looking file name
        await call(server, "http_request_remote", method="POST", url=url, body_file=".env")
    with pytest.raises(Exception):                                                      # outside the workspace
        await call(server, "http_request_remote", method="POST", url=url, body_file=str(root.parent / "data" / "audit.jsonl"))
    with pytest.raises(Exception, match="header"):
        await call(server, "http_request_remote", method="GET", url=url, headers={"Host": "evil"})
    with pytest.raises(Exception, match="line break"):
        await call(server, "http_request_remote", method="GET", url=url, headers={"X-A": "1\r\nX-B: 2"})
    with pytest.raises(Exception, match="not both"):
        await call(server, "http_request_remote", method="POST", url=url, body="a", body_file="notes.txt")
    with pytest.raises(Exception, match="no body"):
        await call(server, "http_request_remote", method="GET", url=url, body="a")


# ---- http_request_remote: against a local server -----------------------------------------------
@pytest.fixture
def web(net_env, monkeypatch):
    seen: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def send(self, status, body=b"", headers=None):
            self.send_response(status)
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def handle_any(self):
            n = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(n) if n else b""
            seen.append({"method": self.command, "path": self.path, "headers": dict(self.headers), "body": body})
            port = self.server.server_address[1]
            p = self.path
            if p == "/ok":
                self.send(200, b"hello", {"Content-Type": "text/plain"})
            elif p == "/big":
                self.send(200, b"x" * 3000)
            elif p == "/slow":
                import time
                time.sleep(2.5)
                self.send(200, b"late")
            elif p == "/to-ok":
                self.send(302, headers={"Location": "/ok"})
            elif p == "/loop":
                self.send(302, headers={"Location": "/loop"})
            elif p == "/to-other":
                self.send(302, headers={"Location": f"http://other.example:{port}/ok"})
            elif p == "/post-to-other":
                self.send(307, headers={"Location": f"http://other.example:{port}/ok"})
            elif p == "/to-claude":
                self.send(302, headers={"Location": "http://www.claude.ai/x"})
            elif p == "/to-private":
                self.send(302, headers={"Location": f"http://private.example:{port}/ok"})
            else:
                self.send(404, b"nope")

        do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = handle_any

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    real_problem, real_resolve = network.address_problem, network.resolve

    def fake_resolve(host, port):
        if host == "private.example":
            return ["10.0.0.5"]
        if host.endswith(".example"):
            return ["127.0.0.1"]
        return real_resolve(host, port)

    monkeypatch.setattr(network, "resolve", fake_resolve)
    monkeypatch.setattr(network, "address_problem", lambda ip, allow: None if ip == "127.0.0.1" else real_problem(ip, allow))
    root, remote, server, ctx = net_env
    yield server, ctx, seen, f"http://files.example:{httpd.server_address[1]}", httpd.server_address[1]
    httpd.shutdown()
    httpd.server_close()


@pytest.mark.asyncio
async def test_http_get_asks_with_the_exact_url_and_returns_the_answer(web):
    server, ctx, seen, base, _ = web
    asked = approve_all(ctx)
    out = text(await call(server, "http_request_remote", method="get", url=f"{base}/ok", headers={"X-Test": "1"}))
    assert out.startswith("HTTP 200 OK") and out.endswith("hello")
    tool, summary = asked[0]
    assert tool == "http_request_remote" and summary.startswith(f"GET {base}/ok") and "Headers sent (names only): X-Test\n" in summary
    sent = seen[0]
    assert sent["headers"]["User-Agent"] == "pcbridge" and SECRET not in json.dumps(sent["headers"])
    ok = [x for x in audit_lines(ctx) if x["event"] == "ok" and x["tool"] == "http_request_remote"]
    assert ok[0]["method"] == "GET" and ok[0]["host"] == "files.example" and ok[0]["status"] == 200 and ok[0]["path"] == "/ok"


@pytest.mark.asyncio
async def test_http_nothing_is_sent_without_approval(web):
    server, ctx, seen, base, _ = web
    with pytest.raises(Exception, match="needs approval"):                              # no overlay answers
        await call(server, "http_request_remote", method="GET", url=f"{base}/ok")

    async def no(tool, summary):
        raise Blocked("The user denied this action.")
    ctx.safety.approve = no
    with pytest.raises(Exception, match="denied"):
        await call(server, "http_request_remote", method="GET", url=f"{base}/ok")
    assert seen == []


@pytest.mark.asyncio
async def test_http_post_sends_the_body_and_a_file_comes_from_the_workspace(web):
    server, ctx, seen, base, _ = web
    approve_all(ctx)
    root = ctx.workspace.roots[0]
    await call(server, "http_request_remote", method="POST", url=f"{base}/ok", body='{"a": 1}', headers={"Content-Type": "application/json"})
    assert seen[-1]["method"] == "POST" and seen[-1]["body"] == b'{"a": 1}'
    (root / "up.txt").write_text("from file", encoding="utf-8")
    await call(server, "http_request_remote", method="PUT", url=f"{base}/ok", body_file="up.txt")
    assert seen[-1]["method"] == "PUT" and seen[-1]["body"] == b"from file"


@pytest.mark.asyncio
async def test_http_answer_is_capped(web):
    server, ctx, _, base, _ = web
    approve_all(ctx)
    ctx.cfg.network.http_max_bytes = 1000
    out = text(await call(server, "http_request_remote", method="GET", url=f"{base}/big"))
    assert "cut off at 1000 bytes" in out
    assert out.split("\n\n", 1)[1].split("\n(cut off")[0] == "x" * 1000


@pytest.mark.asyncio
async def test_http_time_limit(web):
    server, ctx, _, base, _ = web
    approve_all(ctx)
    with pytest.raises(Exception, match="timed out|time limit"):
        await call(server, "http_request_remote", method="GET", url=f"{base}/slow", timeout_ms=1000)


@pytest.mark.asyncio
async def test_http_redirects_are_followed_and_checked_each_time(web):
    server, ctx, seen, base, port = web
    approve_all(ctx)
    out = text(await call(server, "http_request_remote", method="GET", url=f"{base}/to-ok"))
    assert "followed 1 redirect" in out and out.endswith("hello")
    ctx.cfg.network.http_max_redirects = 2
    with pytest.raises(Exception, match="More than 2 redirects"):
        await call(server, "http_request_remote", method="GET", url=f"{base}/loop")
    with pytest.raises(Exception, match="Redirect to .* refused.*off limits"):
        await call(server, "http_request_remote", method="GET", url=f"{base}/to-claude")
    with pytest.raises(Exception, match="Redirect to .* refused.*private"):
        await call(server, "http_request_remote", method="GET", url=f"{base}/to-private")


@pytest.mark.asyncio
async def test_http_credentials_do_not_follow_a_redirect_to_another_host(web):
    server, ctx, seen, base, _ = web
    approve_all(ctx)
    out = text(await call(server, "http_request_remote", method="GET", url=f"{base}/to-other",
                          headers={"Authorization": "Bearer t", "Cookie": "a=1", "X-Keep": "1"}))
    assert out.endswith("hello")
    first, second = seen[0]["headers"], seen[1]["headers"]
    assert first["Authorization"] == "Bearer t" and second.get("Host", "").startswith("other.example")
    assert "Authorization" not in second and "Cookie" not in second and second["X-Keep"] == "1"


@pytest.mark.asyncio
async def test_http_a_write_is_not_sent_on_to_another_host(web):
    server, ctx, seen, base, _ = web
    approve_all(ctx)
    out = text(await call(server, "http_request_remote", method="POST", url=f"{base}/post-to-other", body="secret-ish"))
    assert "Not followed" in out and "other.example" in out
    assert len(seen) == 1                                                               # the second host never got the body
