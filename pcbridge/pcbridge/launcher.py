"""Runs pcbridge's helper processes (the MCP server, optionally a tunnel) as hidden children that can never outlive us.

Each child is placed in its own Windows job object with KILL_ON_JOB_CLOSE, so if the overlay quits, crashes or is
killed, Windows kills the children too (no orphaned processes). Output goes to <data_dir>/server.log and tunnel.log.
"""
from __future__ import annotations

import ctypes
import os
import subprocess
import sys
from ctypes import wintypes
from pathlib import Path

CREATE_NO_WINDOW = 0x08000000
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JobObjectExtendedLimitInformation = 9


class _Basic(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD)]


class _IO(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint64) for n in ("r", "w", "o", "rb", "wb", "ob")]


class _Ext(ctypes.Structure):
    _fields_ = [("Basic", _Basic), ("IO", _IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t)]


def _make_job():
    """Create the kill-on-close job. A partially configured job is closed, never leaked."""
    k = ctypes.windll.kernel32
    k.CreateJobObjectW.restype = ctypes.c_void_p
    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k.SetInformationJobObject.restype = wintypes.BOOL
    k.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k.AssignProcessToJobObject.restype = wintypes.BOOL
    k.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    k.CloseHandle.restype = wintypes.BOOL
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    job = k.CreateJobObjectW(None, None)
    if not job:
        return None
    info = _Ext()
    info.Basic.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not k.SetInformationJobObject(job, JobObjectExtendedLimitInformation,
                                     ctypes.byref(info), ctypes.sizeof(info)):
        k.CloseHandle(job)
        return None
    return job


def _stop_child(proc: subprocess.Popen) -> None:
    """Terminate and reap a child, tolerating the race where it exits during stop."""
    if proc.poll() is None:
        try:
            proc.terminate()
        except OSError:
            pass
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def console_python() -> str:
    """python.exe even when we run under pythonw.exe: a hidden console child always has valid stdout/stderr."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and (exe.parent / "python.exe").exists():
        return str(exe.parent / "python.exe")
    return sys.executable


class ChildProcess:
    """One hidden child process tied to our lifetime. Subclasses say what to run."""
    label = "process"

    def __init__(self, project_dir: Path, log_path: Path):
        self.project_dir = Path(project_dir)
        self.log_path = Path(log_path)
        self.proc: subprocess.Popen | None = None
        self.error = ""                  # why the last start failed (e.g. program not found)
        self._job_error = ""
        try:
            self._job = _make_job()      # lives as long as this object; closing it kills the child
        except Exception as exc:
            self._job = None
            self._job_error = f"{type(exc).__name__}: {exc}"
        self._log = None

    # -- subclass hooks --
    def _command(self, **opts) -> list[str]:
        raise NotImplementedError

    def _banner(self, **opts) -> str:
        return ""

    # -- state --
    @property
    def running(self) -> bool:
        return self.proc is not None and self.proc.poll() is None

    @property
    def exit_code(self) -> int | None:
        return None if self.proc is None else self.proc.poll()

    # -- control --
    def start(self, **opts) -> None:
        if self.running:
            return
        self.error = ""
        if not self._job:
            detail = f" ({self._job_error})" if self._job_error else ""
            self.error = "Windows could not create the child job object" + detail + "; the child was not started."
            return
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self._close_log()                # the last child may have exited by itself, leaving its log open
        self._log = open(self.log_path, "ab")
        self._log.write(f"\n--- starting {self.label} {self._banner(**opts)}---\n".encode())
        self._log.flush()
        try:
            self.proc = subprocess.Popen(
                self._command(**opts), cwd=self.project_dir, stdin=subprocess.DEVNULL, stdout=self._log,
                stderr=subprocess.STDOUT, creationflags=CREATE_NO_WINDOW,
                env={**os.environ, "PYTHONUNBUFFERED": "1"})
        except OSError as e:
            self.error = str(e)
            self._log.write(f"could not start: {e}\n".encode())
            self._close_log()
            self.proc = None
            return
        try:
            assigned = ctypes.windll.kernel32.AssignProcessToJobObject(self._job, int(self.proc._handle))
        except Exception as e:
            assigned = False
            detail = f"{type(e).__name__}: {e}"
        else:
            detail = "Windows refused to attach the process to its kill-on-close job"
        if not assigned:
            self.error = f"Child was stopped because it could not be tied to the parent's lifetime ({detail})."
            self._log.write(f"could not contain child: {self.error}\n".encode())
            _stop_child(self.proc)
            self.proc = None
            self._close_log()

    def stop(self) -> None:
        if self.proc is not None:
            _stop_child(self.proc)
        self.proc = None
        self._close_log()

    def restart(self, **opts) -> None:
        self.stop()
        self.start(**opts)

    def _close_log(self) -> None:
        if self._log:
            self._log.close()
            self._log = None


class ServerProcess(ChildProcess):
    """`python -m pcbridge serve [--dry-run]` as a hidden child."""
    label = "pcbridge server"

    def __init__(self, project_dir: Path, data_dir: Path):
        super().__init__(project_dir, Path(data_dir) / "server.log")

    def _banner(self, dry_run=True, browser=False, **_) -> str:
        return f"({'dry-run' if dry_run else 'REAL desktop'}{', browser' if browser else ''}) "

    def _command(self, dry_run=True, browser=False, **_) -> list[str]:
        return ([console_python(), "-m", "pcbridge", "serve"] + (["--dry-run"] if dry_run else [])
                + (["--browser"] if browser else []))

    def start(self, dry_run: bool = True, browser: bool = False) -> None:
        super().start(dry_run=dry_run, browser=browser)

    def restart(self, dry_run: bool = True, browser: bool = False) -> None:
        super().restart(dry_run=dry_run, browser=browser)


class TunnelProcess(ChildProcess):
    """Any tunnel program from `[tunnel] command` in pcbridge.toml (ngrok, cloudflared, ...) as a hidden child."""
    label = "tunnel"

    def __init__(self, project_dir: Path, data_dir: Path, command: list[str]):
        super().__init__(project_dir, Path(data_dir) / "tunnel.log")
        self.command = [str(c) for c in command]

    def _banner(self, **_) -> str:
        return f"({self.command[0] if self.command else '?'}) "

    def _command(self, **_) -> list[str]:
        return self.command
