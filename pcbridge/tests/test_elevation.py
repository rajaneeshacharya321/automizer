"""Elevated windows (pcbridge is not administrator), UI Automation error counts, and the live check's summary/admin stop."""
import importlib
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import call
from pcbridge.backends.base import ControlList

ROOT = Path(__file__).resolve().parents[1]


def _item(name="Save"):
    return {"depth": 1, "type": "Button", "name": name, "id": "", "rect": (10, 10, 90, 40), "enabled": True}


def _controls(items, errors):
    out = ControlList(items)
    out.errors = errors
    return out


# ---- window_controls tool ------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_window_controls_says_when_the_window_is_elevated(env, monkeypatch):
    _, server, _, ctx = env
    monkeypatch.setattr(ctx.backend, "elevation_blocks", lambda handle: True)
    out = str(await call(server, "window_controls", handle=100))        # the dry backend lists nothing for it
    assert "runs as administrator" in out and "No named controls" not in out


@pytest.mark.asyncio
async def test_window_controls_elevated_when_ui_automation_raises(env, monkeypatch):
    _, server, _, ctx = env

    def boom(handle, max_items=120, max_depth=12):
        raise RuntimeError("access denied")

    monkeypatch.setattr(ctx.backend, "ui_controls", boom)
    monkeypatch.setattr(ctx.backend, "elevation_blocks", lambda handle: True)
    assert "runs as administrator" in str(await call(server, "window_controls", handle=200))
    monkeypatch.setattr(ctx.backend, "elevation_blocks", lambda handle: False)
    assert "Could not read this window's controls (RuntimeError)" in str(await call(server, "window_controls", handle=200))


@pytest.mark.asyncio
async def test_window_controls_not_elevated_keeps_the_old_message(env):
    _, server, _, _ = env
    out = str(await call(server, "window_controls", handle=100))
    assert "No named controls found" in out and "administrator" not in out


@pytest.mark.asyncio
async def test_window_controls_partial_list_of_an_elevated_window_still_gets_the_note(env, monkeypatch):
    _, server, _, ctx = env
    monkeypatch.setattr(ctx.backend, "ui_controls", lambda handle, max_items=120, max_depth=12: _controls([_item("Close")], 0))
    monkeypatch.setattr(ctx.backend, "elevation_blocks", lambda handle: True)
    out = str(await call(server, "window_controls", handle=100))
    assert 'Button "Close"' in out and "runs as administrator" in out          # the title bar came back, the rest did not
    monkeypatch.setattr(ctx.backend, "elevation_blocks", lambda handle: False)
    assert "administrator" not in str(await call(server, "window_controls", handle=100))


@pytest.mark.asyncio
async def test_window_controls_reports_ui_automation_errors(env, monkeypatch):
    _, server, _, ctx = env
    monkeypatch.setattr(ctx.backend, "ui_controls", lambda handle, max_items=120, max_depth=12: _controls([], 3))
    out = str(await call(server, "window_controls", handle=200))
    assert "No controls could be read" in out and "No named controls" not in out
    assert "3 UI Automation error(s)" in out
    monkeypatch.setattr(ctx.backend, "ui_controls", lambda handle, max_items=120, max_depth=12: _controls([_item()], 2))
    out = str(await call(server, "window_controls", handle=200))
    assert 'Button "Save"' in out and "2 UI Automation error(s)" in out and "incomplete" in out
    monkeypatch.setattr(ctx.backend, "ui_controls", lambda handle, max_items=120, max_depth=12: _controls([_item()], 0))
    assert "UI Automation error" not in str(await call(server, "window_controls", handle=200))


# ---- the real backend's elevation rule -------------------------------------------------------------------------------

@pytest.mark.parametrize("window, ours, blocked", [(True, False, True), (True, True, False), (False, False, False),
                                                   (None, False, False), (True, None, False)])
def test_backend_elevation_blocks_only_when_window_is_admin_and_we_are_not(monkeypatch, window, ours, blocked):
    try:
        from pcbridge.backends import winapi
        from pcbridge.backends.windows import WindowsBackend
    except (ImportError, AttributeError, OSError):
        pytest.skip("the Windows backend cannot be imported here")
    monkeypatch.setattr(winapi, "window_elevated", lambda hwnd: window)
    monkeypatch.setattr(winapi, "self_elevated", lambda: ours)
    assert WindowsBackend.elevation_blocks(object(), 1) is blocked


# ---- scripts/live_final_check.py -------------------------------------------------------------------------------------

@pytest.fixture
def live():
    sys.path[:0] = [str(ROOT), str(ROOT / "scripts")]
    try:
        return importlib.import_module("live_final_check")
    except ImportError as e:
        pytest.skip(f"live_final_check cannot be imported here: {e}")


def test_summary_all_ran_is_ok(live):
    report, code = live.summarize(["a", "b"], [(True, "a", ""), (True, "b", "")], {})
    assert code == 0 and report.splitlines()[0] == "2 passed, 0 failed, 0 skipped, 0 never run (2 planned)"


def test_summary_counts_skipped_and_never_run(live):
    report, code = live.summarize(["a", "b", "c"], [(True, "a", "")], {"b": "no message"})
    assert code == 1                                                    # c never ran
    assert report.splitlines()[0] == "1 passed, 0 failed, 1 skipped, 1 never run (3 planned)"
    assert "skipped:   b (no message)" in report and "never run: c" in report
    assert live.summarize(["a", "b"], [(True, "a", "")], {"b": "why"})[1] == 0      # a skip on purpose is fine


def test_summary_failed_check_exits_with_error(live):
    report, code = live.summarize(["a"], [(False, "a", "boom")], {})
    assert code == 1 and "failed:    a" in report


def test_plans_have_no_duplicates(live):
    for plan in (live.QUIET_PLAN, live.GIT_PLAN, live.SUPERVISED_PLAN):
        assert len(plan) == len(set(plan))


def test_admin_shell_stops_before_any_check(live, monkeypatch):
    monkeypatch.setattr(live, "running_as_admin", lambda: True)
    monkeypatch.setattr(sys, "argv", ["live_final_check.py"])
    monkeypatch.setattr(live.config, "load", lambda *a, **k: pytest.fail("the config must not be read in an admin shell"))
    with pytest.raises(SystemExit) as stop:
        live.main()
    assert stop.value.code == live.ADMIN_STOP and "normal PowerShell" in live.ADMIN_STOP


def test_running_as_admin_reads_the_shell_token(live, monkeypatch):
    for answer in (1, 0):
        shell32 = SimpleNamespace(IsUserAnAdmin=lambda answer=answer: answer)
        monkeypatch.setattr(live.ctypes, "windll", SimpleNamespace(shell32=shell32), raising=False)
        assert live.running_as_admin() is bool(answer)
