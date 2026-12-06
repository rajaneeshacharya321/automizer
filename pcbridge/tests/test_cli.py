"""`python -m pcbridge ...` typed with a Python that lacks pcbridge's packages (the system one) re-runs itself with the
project's own .venv Python. Checked for real on 2026-12-06; these tests keep the rules from slipping."""
import importlib.util
import subprocess
import sys

import pytest

from pcbridge import __main__ as cli


def make_venv(root):
    exe = root / ".venv" / "Scripts" / "python.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("")
    return exe


@pytest.fixture
def hop(monkeypatch):
    """run(root, has_mcp) -> (exit code of the hop or None when nothing hopped, the subprocess.call arguments seen)."""
    calls = []
    monkeypatch.delenv("PCBRIDGE_NO_HOP", raising=False)
    monkeypatch.setattr(sys, "argv", ["pcbridge", "doctor", "--config", "x.toml"])
    monkeypatch.setattr(subprocess, "call", lambda argv, env=None: calls.append((argv, env)) or 7)

    def run(root, has_mcp):
        with monkeypatch.context() as m:                     # the fake find_spec only lives for this one call
            m.setattr(importlib.util, "find_spec", lambda name: object() if has_mcp else None)
            try:
                cli.use_project_python(root)
            except SystemExit as stop:
                return stop.code, calls
        return None, calls
    return run


def test_a_python_without_the_packages_runs_the_command_with_the_venv(tmp_path, hop):
    exe = make_venv(tmp_path)
    code, calls = hop(tmp_path, has_mcp=False)
    assert code == 7                                          # the venv run's exit code is passed on
    (argv, env), = calls
    assert argv == [str(exe), "-m", "pcbridge", "doctor", "--config", "x.toml"]
    assert env["PCBRIDGE_NO_HOP"] == "1"                      # the second run must not hop again


def test_nothing_hops_when_the_packages_are_there(tmp_path, hop):
    make_venv(tmp_path)
    assert hop(tmp_path, has_mcp=True) == (None, [])


def test_nothing_hops_without_a_venv(tmp_path, hop):
    assert hop(tmp_path, has_mcp=False) == (None, [])         # nowhere to hop: carry on, the normal import error shows


def test_the_marker_stops_a_second_hop(tmp_path, hop, monkeypatch):
    make_venv(tmp_path)
    monkeypatch.setenv("PCBRIDGE_NO_HOP", "1")
    assert hop(tmp_path, has_mcp=False) == (None, [])
