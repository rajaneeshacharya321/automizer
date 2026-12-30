"""Regression tests for network-tool redirect and push-destination safety."""
from __future__ import annotations

import subprocess

import pytest

from conftest import call
from pcbridge import config
from pcbridge.server import build
from pcbridge.tools import network
from test_workspace import text


def git(path, *args) -> str:
    result = subprocess.run(
        ["git", "-C", str(path), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert result.returncode == 0, f"git {' '.join(args)} failed: {result.stderr or result.stdout}"
    return result.stdout.strip()


def make_bare(path):
    subprocess.run(["git", "init", "--bare", "-b", "main", str(path)], check=True, capture_output=True)


@pytest.fixture
def push_env(tmp_path):
    root = tmp_path / "work"
    fetch_remote = tmp_path / "fetch.git"
    push_one = tmp_path / "push-one.git"
    push_two = tmp_path / "push-two.git"
    for remote in (fetch_remote, push_one, push_two):
        make_bare(remote)

    subprocess.run(["git", "init", "-b", "main", str(root)], check=True, capture_output=True)
    git(root, "config", "user.name", "Network Bug Test")
    git(root, "config", "user.email", "network-bug-test@example.invalid")
    (root / "initial.txt").write_text("initial\n", encoding="utf-8")
    git(root, "add", "initial.txt")
    git(root, "commit", "-m", "initial")
    git(root, "remote", "add", "origin", str(fetch_remote))
    git(root, "push", "origin", "main")

    cfg = config.load(None)
    cfg.data_dir = tmp_path / "data"
    cfg.data_dir.mkdir()
    cfg.server.secret = "test-connector-secret"
    cfg.input.intent_delay_ms = 0
    cfg.safety.max_actions_per_sec = 1000
    cfg.workspace.roots = [str(root)]
    cfg.network.git = True
    cfg.network.http = False
    server, _app, ctx = build(cfg, dry_run=True)

    asked = []

    async def approve(tool, summary):
        asked.append((tool, summary))

    ctx.safety.approve = approve
    return root, fetch_remote, push_one, push_two, server, asked


def commit(path, name, contents):
    (path / name).write_text(contents, encoding="utf-8")
    git(path, "add", name)
    git(path, "commit", "-m", f"add {name}")
    return git(path, "rev-parse", "HEAD")


@pytest.mark.asyncio
async def test_push_approval_lists_every_effective_pushurl(push_env):
    root, fetch_remote, push_one, push_two, server, asked = push_env
    initial_fetch_head = git(fetch_remote, "rev-parse", "main")
    git(root, "remote", "set-url", "--add", "--push", "origin", str(push_one))
    git(root, "remote", "set-url", "--add", "--push", "origin", str(push_two))
    pushed_head = commit(root, "next.txt", "next\n")

    result = text(await call(server, "git_push"))
    assert "pushed main to origin" in result
    assert git(push_one, "rev-parse", "main") == pushed_head
    assert git(push_two, "rev-parse", "main") == pushed_head
    assert git(fetch_remote, "rev-parse", "main") == initial_fetch_head

    tool, summary = asked[0]
    assert tool == "git_push"
    assert "Remote: origin" in summary
    assert "Push destination(s):" in summary
    assert str(push_one) in summary and str(push_two) in summary
    assert str(fetch_remote) not in summary


def _mock_http(monkeypatch, responses):
    calls = []

    monkeypatch.setattr(network, "resolve", lambda host, port: ["8.8.8.8"])
    monkeypatch.setattr(network, "address_problem", lambda ip, allow_private: None)

    def request_once(scheme, host, port, ips, method, target, headers, data, deadline, max_bytes):
        calls.append({
            "scheme": scheme,
            "host": host,
            "port": port,
            "method": method,
            "headers": dict(headers),
            "data": data,
        })
        return responses.pop(0)

    monkeypatch.setattr(network, "request_once", request_once)
    return calls


def run_http(url, method="GET", headers=None, data=b""):
    return network.run_http(
        url,
        method,
        headers or {},
        data,
        blocked=[],
        secret="",
        allow_private=False,
        max_bytes=1000,
        max_redirects=5,
        timeout=5,
    )


def test_https_to_http_same_explicit_port_is_not_treated_as_same_origin(monkeypatch):
    calls = _mock_http(monkeypatch, [
        (307, "Temporary Redirect", [("Location", "http://upload.example:8443/next")], b"", False),
    ])

    response, result = run_http(
        "https://upload.example:8443/start",
        method="POST",
        headers={"Content-Type": "application/octet-stream"},
        data=b"private upload",
    )

    assert len(calls) == 1
    assert calls[0]["scheme"] == "https" and calls[0]["data"] == b"private upload"
    assert "Not followed" in response
    assert result["redirects"] == 0


def test_https_to_http_get_downgrade_drops_credentials_even_on_the_same_host(monkeypatch):
    calls = _mock_http(monkeypatch, [
        (302, "Found", [("Location", "http://upload.example:8443/result")], b"", False),
        (200, "OK", [("Content-Type", "text/plain")], b"ok", False),
    ])

    response, result = run_http(
        "https://upload.example:8443/start",
        headers={"Authorization": "Bearer secret", "X-API-Key": "private", "X-Keep": "ordinary"},
    )

    second = {key.casefold(): value for key, value in calls[1]["headers"].items()}
    assert "authorization" not in second and "x-api-key" not in second
    assert second["x-keep"] == "ordinary"
    assert response.endswith("ok")
    assert result["redirects"] == 1


def test_cross_origin_get_drops_custom_credential_headers_but_keeps_ordinary_headers(monkeypatch):
    calls = _mock_http(monkeypatch, [
        (302, "Found", [("Location", "https://cdn.example/resource")], b"", False),
        (200, "OK", [("Content-Type", "text/plain")], b"ok", False),
    ])
    headers = {
        "Authorization": "Bearer standard-auth",
        "Cookie": "sid=standard-cookie",
        "X-API-Key": "custom-api-key",
        "X-Auth-Token": "custom-auth-token",
        "X-Session-ID": "custom-session",
        "X-Client-Secret": "custom-secret",
        "X-Keep": "ordinary",
    }

    response, result = run_http("https://origin.example/start", headers=headers)

    first = {key.casefold(): value for key, value in calls[0]["headers"].items()}
    second = {key.casefold(): value for key, value in calls[1]["headers"].items()}
    for credential in ("authorization", "cookie", "x-api-key", "x-auth-token", "x-session-id", "x-client-secret"):
        assert credential in first
        assert credential not in second
    assert second["x-keep"] == "ordinary"
    assert response.endswith("ok")
    assert result["redirects"] == 1
