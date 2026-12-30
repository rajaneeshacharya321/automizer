"""Tests for the elevated, self-healing Windows startup helpers without changing system state."""
from types import SimpleNamespace

from pcbridge.overlay import shortcuts


def test_startup_enabled_reflects_schtasks_query(monkeypatch):
    calls = []
    monkeypatch.setattr(
        shortcuts.subprocess,
        "run",
        lambda args, **kwargs: (calls.append((args, kwargs)) or SimpleNamespace(returncode=0)),
    )

    assert shortcuts.startup_enabled() is True
    assert calls[0][0] == ["schtasks.exe", "/Query", "/TN", shortcuts.TASK]
    assert calls[0][1]["capture_output"] is True
    assert calls[0][1]["text"] is True


def test_startup_enabled_reports_missing_task(monkeypatch):
    monkeypatch.setattr(shortcuts.subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=1))
    assert shortcuts.startup_enabled() is False


def test_set_startup_launches_elevated_setup_and_removes_old_shortcut(tmp_path, monkeypatch):
    setup = tmp_path / "startup_setup.ps1"
    setup.write_text("# test only", encoding="utf-8")
    legacy = tmp_path / "Automizer.lnk"
    legacy.write_text("legacy shortcut", encoding="utf-8")
    calls = []
    monkeypatch.setattr(shortcuts, "SETUP", setup)
    monkeypatch.setattr(shortcuts, "STARTUP", legacy)
    monkeypatch.setattr(
        shortcuts.ctypes,
        "windll",
        SimpleNamespace(shell32=SimpleNamespace(ShellExecuteW=lambda *args: (calls.append(args) or 33))),
        raising=False,
    )

    assert shortcuts.set_startup(True) is True
    assert len(calls) == 1
    assert calls[0][1] == "runas"
    assert str(setup) in calls[0][3]
    assert "-Remove" not in calls[0][3]
    assert not legacy.exists()


def test_cancelled_elevation_does_not_remove_legacy_shortcut(tmp_path, monkeypatch):
    setup = tmp_path / "startup_setup.ps1"
    setup.write_text("# test only", encoding="utf-8")
    legacy = tmp_path / "Automizer.lnk"
    legacy.write_text("legacy shortcut", encoding="utf-8")
    calls = []
    monkeypatch.setattr(shortcuts, "SETUP", setup)
    monkeypatch.setattr(shortcuts, "STARTUP", legacy)
    monkeypatch.setattr(
        shortcuts.ctypes,
        "windll",
        SimpleNamespace(shell32=SimpleNamespace(ShellExecuteW=lambda *args: (calls.append(args) or 31))),
        raising=False,
    )

    assert shortcuts.set_startup(False) is False
    assert "-Remove" in calls[0][3]
    assert legacy.exists()


def test_set_startup_fails_closed_when_script_is_missing(monkeypatch):
    monkeypatch.setattr(shortcuts, "SETUP", shortcuts.ROOT / "missing-startup-setup.ps1")
    assert shortcuts.set_startup(True) is False
