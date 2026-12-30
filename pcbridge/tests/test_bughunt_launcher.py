"""Regression tests for hotkey recovery, child containment and admin TOML edits."""
from __future__ import annotations

import ctypes
import subprocess
import tomllib
from types import SimpleNamespace

import pytest

from pcbridge import admin, launcher
from pcbridge.hotkeys import Hotkeys


class FakeCall:
    def __init__(self, result):
        self.result = result
        self.restype = None
        self.argtypes = None
        self.calls = []
        self.callback = None

    def __call__(self, *args):
        self.calls.append(args)
        if self.callback:
            self.callback(*args)
        return self.result


class FakeKernel:
    def __init__(self, *, configured=True, assigned=True):
        self.closed = []
        self.CreateJobObjectW = FakeCall(1234)
        self.SetInformationJobObject = FakeCall(configured)
        self.AssignProcessToJobObject = FakeCall(assigned)
        self.CloseHandle = FakeCall(True)
        self.CloseHandle.callback = self.closed.append


class Quick(launcher.ChildProcess):
    def _command(self, **_):
        return ["unused"]


def test_set_secret_only_changes_the_server_table_and_is_safe_for_backslashes():
    source = (
        '[tunnel]\nsecret = "tunnel-value"\n'
        '[server]\nsecret = "old-value"\n'
        '[other]\nsecret = "other-value"\n'
    )
    updated = admin.set_secret(source, r"new\value$1")
    data = tomllib.loads(updated)
    assert data["tunnel"]["secret"] == "tunnel-value"
    assert data["server"]["secret"] == r"new\value$1"
    assert data["other"]["secret"] == "other-value"


def test_set_public_host_only_inserts_or_replaces_inside_server():
    source = (
        '[tunnel]\npublic_host = "tunnel-setting"\n'
        '[server] # bridge\nsecret = "server-secret"\n'
        '[other]\npublic_host = "other-setting"\n'
    )
    inserted = tomllib.loads(admin.set_public_host(source, "bridge.example"))
    assert inserted["tunnel"]["public_host"] == "tunnel-setting"
    assert inserted["server"]["public_host"] == "bridge.example"
    assert inserted["other"]["public_host"] == "other-setting"

    replaced = admin.set_public_host(
        '[server]\nsecret = "server-secret"\npublic_host = "old.example"\n',
        "new.example",
    )
    assert tomllib.loads(replaced)["server"]["public_host"] == "new.example"
    assert replaced.count("public_host") == 1


def test_admin_reader_accepts_utf8_bom(tmp_path):
    path = tmp_path / "pcbridge.toml"
    path.write_bytes(bytes.fromhex("efbbbf") + b'[server]\nsecret = "old"\n')
    assert admin._read(path) == '[server]\nsecret = "old"\n'


@pytest.mark.parametrize("host", [
    "bad..example",
    "-bad.example",
    "bad-.example",
    "good.example..",
    "a" * 64 + ".example",
    "a" * 254,
    "underscore_name.example",
])
def test_checked_host_rejects_invalid_dns_labels(host):
    with pytest.raises(SystemExit, match="valid hostname"):
        admin._checked_host(host)


@pytest.mark.parametrize("host", ["bridge.example", "my-bridge-2.example", "localhost"])
def test_checked_host_accepts_valid_dns_labels(host):
    assert admin._checked_host(host) == host


def test_make_job_closes_handle_when_configuration_fails(monkeypatch):
    kernel = FakeKernel(configured=False)
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(kernel32=kernel), raising=False)

    assert launcher._make_job() is None
    assert kernel.closed == [1234]
    assert len(kernel.SetInformationJobObject.calls) == 1


def test_child_does_not_start_when_job_creation_raises(tmp_path, monkeypatch):
    def fail_job():
        raise OSError("kernel API unavailable")
    monkeypatch.setattr(launcher, "_make_job", fail_job)
    child = Quick(tmp_path, tmp_path / "server.log")

    child.start()

    assert child.proc is None
    assert "kernel API unavailable" in child.error
    assert not (tmp_path / "server.log").exists()


def test_child_does_not_start_without_a_job_object(tmp_path, monkeypatch):
    monkeypatch.setattr(launcher, "_make_job", lambda: None)
    child = Quick(tmp_path, tmp_path / "server.log")

    child.start()

    assert child.proc is None
    assert "job object" in child.error
    assert not (tmp_path / "server.log").exists()


def test_child_is_terminated_and_reaped_if_job_assignment_fails(tmp_path, monkeypatch):
    kernel = FakeKernel(assigned=False)
    monkeypatch.setattr(launcher, "_make_job", lambda: 1234)
    monkeypatch.setattr(ctypes, "windll", SimpleNamespace(kernel32=kernel), raising=False)

    class FakeProc:
        _handle = 5678

        def __init__(self):
            self.terminated = False
            self.waited = False

        def poll(self):
            return None if not self.terminated else 1

        def terminate(self):
            self.terminated = True

        def wait(self, timeout=None):
            self.waited = True
            return 1

        def kill(self):
            self.terminated = True

    proc = FakeProc()
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda *a, **k: proc)
    child = Quick(tmp_path, tmp_path / "server.log")

    child.start()

    assert kernel.AssignProcessToJobObject.calls == [(1234, 5678)]
    assert proc.terminated and proc.waited
    assert child.proc is None and not child.running
    assert "could not be tied" in child.error
    assert child._log is None


def test_stop_child_waits_after_force_kill():
    class Stubborn:
        def __init__(self):
            self.calls = []
            self.dead = False

        def poll(self):
            return 1 if self.dead else None

        def terminate(self):
            self.calls.append("terminate")

        def wait(self, timeout=None):
            self.calls.append(("wait", timeout))
            if not self.dead:
                raise subprocess.TimeoutExpired("child", timeout)
            return 0

        def kill(self):
            self.calls.append("kill")
            self.dead = True

    proc = Stubborn()
    launcher._stop_child(proc)
    assert proc.calls == ["terminate", ("wait", 3), "kill", ("wait", None)]


def test_open_prompt_resumes_agent_when_claude_focus_fails(env, monkeypatch):
    cfg, _, _, ctx = env
    hk = Hotkeys(cfg, ctx)
    hk._find_claude = lambda: 123
    hk.prev_hwnd = 111
    monkeypatch.setattr("pcbridge.hotkeys.winapi.foreground_handle", lambda: 456)
    monkeypatch.setattr("pcbridge.hotkeys.winapi.user32.IsWindow", lambda hwnd: True)
    calls = []

    def focus(hwnd):
        calls.append(hwnd)
        if hwnd == 123:
            raise OSError("focus denied")

    monkeypatch.setattr("pcbridge.hotkeys.winapi.focus", focus)
    errors = []
    hk._report = errors.append

    hk._open_prompt()

    assert not ctx.safety.paused
    assert not hk.prompt_mode
    assert hk.prev_hwnd == 111
    assert calls == [123, 456]
    assert errors and "Could not open the Claude prompt window" in errors[0]


def test_open_prompt_preserves_preexisting_safety_pause_when_focus_fails(env, monkeypatch):
    cfg, _, _, ctx = env
    hk = Hotkeys(cfg, ctx)
    hk._find_claude = lambda: 123
    hk.prev_hwnd = 111
    ctx.safety.pause("owner paused")
    monkeypatch.setattr("pcbridge.hotkeys.winapi.foreground_handle", lambda: 456)
    monkeypatch.setattr("pcbridge.hotkeys.winapi.user32.IsWindow", lambda hwnd: True)

    calls = []
    def focus(hwnd):
        calls.append(hwnd)
        if hwnd == 123:
            raise OSError("focus denied")

    monkeypatch.setattr("pcbridge.hotkeys.winapi.focus", focus)
    errors = []
    hk._report = errors.append

    hk._open_prompt()

    assert ctx.safety.paused
    assert ctx.safety._pause_reason == "owner paused"
    assert not hk.prompt_mode
    assert not hk._prompt_owns_pause
    assert hk.prev_hwnd == 111
    assert calls == [123, 456]
    assert errors and "Could not open the Claude prompt window" in errors[0]


def test_close_prompt_does_not_clear_a_new_owner_pause(env, monkeypatch):
    cfg, _, _, ctx = env
    hk = Hotkeys(cfg, ctx)
    hk._find_claude = lambda: 123
    cfg.hotkeys.return_mode = "minimize"
    monkeypatch.setattr("pcbridge.hotkeys.winapi.foreground_handle", lambda: 123)
    monkeypatch.setattr("pcbridge.hotkeys.winapi.focus", lambda _hwnd: None)
    monkeypatch.setattr("pcbridge.hotkeys.winapi.minimize", lambda _hwnd: None)

    hk._open_prompt()
    assert hk.prompt_mode and ctx.safety.paused
    assert hk._prompt_owns_pause

    ctx.safety.pause("owner paused during prompt")
    hk._close_prompt(sent=False)

    assert not hk.prompt_mode
    assert ctx.safety.paused
    assert ctx.safety._pause_reason == "owner paused during prompt"
    assert not hk._prompt_owns_pause
