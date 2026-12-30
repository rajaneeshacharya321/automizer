"""Recoverable Windows display blackout used by the paired Automizer phone app.

This powers down only the display; it does not suspend Windows or block input.
Local keyboard/mouse input wakes the display. A watchdog thread restores it
after at most five minutes and holds a system-required execution state meanwhile.
"""
from __future__ import annotations

import ctypes
import threading
import time


MIN_SECONDS = 5
MAX_SECONDS = 300


class _WindowsDisplay:
    ES_CONTINUOUS = 0x80000000
    ES_SYSTEM_REQUIRED = 0x00000001
    HWND_BROADCAST = 0xFFFF
    WM_SYSCOMMAND = 0x0112
    SC_MONITORPOWER = 0xF170
    SMTO_ABORTIFHUNG = 0x0002

    def keep_awake(self, active: bool) -> bool:
        flags = self.ES_CONTINUOUS | (self.ES_SYSTEM_REQUIRED if active else 0)
        return bool(ctypes.windll.kernel32.SetThreadExecutionState(flags))

    def monitor_power(self, on: bool) -> bool:
        result = ctypes.c_size_t()
        mode = -1 if on else 2
        ok = ctypes.windll.user32.SendMessageTimeoutW(
            self.HWND_BROADCAST,
            self.WM_SYSCOMMAND,
            self.SC_MONITORPOWER,
            mode,
            self.SMTO_ABORTIFHUNG,
            1200,
            ctypes.byref(result),
        )
        return bool(ok)


class BlackoutController:
    def __init__(self, display=None):
        self._display = display or _WindowsDisplay()
        self._lock = threading.RLock()
        self._stop = None
        self._thread = None
        self._active = False
        self._expires_at = 0.0

    def status(self) -> dict:
        with self._lock:
            return {
                "active": self._active,
                "expiresAt": int(self._expires_at * 1000) if self._active else None,
                "maxDurationSeconds": MAX_SECONDS,
                "localWakeAvailable": True,
            }

    def start(self, seconds: int = MAX_SECONDS) -> dict:
        if type(seconds) is not int or not MIN_SECONDS <= seconds <= MAX_SECONDS:
            raise ValueError(f"Blackout duration must be {MIN_SECONDS}–{MAX_SECONDS} seconds.")

        with self._lock:
            previous_running = self._active or (self._thread is not None and self._thread.is_alive())
        if previous_running:
            self.stop()
        stop_event = threading.Event()
        ready = threading.Event()
        failed = []

        def hold_awake():
            try:
                if not self._display.keep_awake(True):
                    failed.append("Windows refused the keep-awake request.")
                    ready.set()
                    return
                ready.set()
                stop_event.wait(seconds)
            except Exception as exc:
                failed.append(f"Windows power request failed: {type(exc).__name__}")
                ready.set()
            finally:
                try:
                    self._display.monitor_power(True)
                finally:
                    self._display.keep_awake(False)
                with self._lock:
                    if self._stop is stop_event:
                        self._active = False
                        self._expires_at = 0.0

        worker = threading.Thread(target=hold_awake, name="AutomizerDisplayWatchdog", daemon=True)
        with self._lock:
            self._stop = stop_event
            self._thread = worker
            self._active = False
            self._expires_at = 0.0
        worker.start()

        if not ready.wait(2.0):
            stop_event.set()
            raise ValueError("The display watchdog did not start; blackout was not activated.")
        if failed:
            stop_event.set()
            worker.join(timeout=2)
            raise ValueError(failed[0])
        if not self._display.monitor_power(False):
            stop_event.set()
            worker.join(timeout=2)
            raise ValueError("Windows did not confirm the display-off request; blackout was not activated.")

        with self._lock:
            if self._stop is stop_event:
                self._active = True
                self._expires_at = time.time() + seconds
        return self.status()

    def stop(self) -> dict:
        with self._lock:
            stop_event, worker = self._stop, self._thread
            if stop_event is not None:
                stop_event.set()
        if worker is not None and worker is not threading.current_thread():
            worker.join(timeout=2.0)
        # Explicit wake is repeated here so a remote release is immediate even
        # if the watchdog thread is just completing its cleanup.
        try:
            self._display.monitor_power(True)
        finally:
            with self._lock:
                self._active = False
                self._expires_at = 0.0
                self._stop = None
                self._thread = None
        return self.status()


_controller = BlackoutController()


def status() -> dict:
    return _controller.status()


def start(seconds: int = MAX_SECONDS) -> dict:
    return _controller.start(seconds)


def stop() -> dict:
    return _controller.stop()
