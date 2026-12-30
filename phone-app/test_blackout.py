import pathlib
import sys
import time

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).parent))

import blackout
import server


class FakeDisplay:
    def __init__(self):
        self.awake = []
        self.monitor = []

    def keep_awake(self, active):
        self.awake.append(active)
        return True

    def monitor_power(self, on):
        self.monitor.append(on)
        return True


def test_start_keeps_windows_awake_and_powers_off_only_the_display():
    display = FakeDisplay()
    controller = blackout.BlackoutController(display)

    state = controller.start(30)

    assert state["active"] is True
    assert state["localWakeAvailable"] is True
    assert display.awake == [True]
    assert display.monitor == [False]
    controller.stop()


def test_stop_wakes_display_and_releases_keep_awake():
    display = FakeDisplay()
    controller = blackout.BlackoutController(display)
    controller.start(30)

    state = controller.stop()

    assert state["active"] is False
    assert display.monitor[-1] is True
    assert display.awake[-1] is False


def test_watchdog_wakes_display_when_session_expires(monkeypatch):
    monkeypatch.setattr(blackout, "MIN_SECONDS", 1)
    monkeypatch.setattr(blackout, "MAX_SECONDS", 1)
    display = FakeDisplay()
    controller = blackout.BlackoutController(display)

    controller.start(1)
    time.sleep(1.2)

    assert controller.status()["active"] is False
    assert display.monitor[-1] is True
    assert display.awake[-1] is False


@pytest.mark.parametrize("seconds", [0, -1, 301, True, 5.5, "30", None])
def test_start_rejects_invalid_or_unbounded_durations(seconds):
    controller = blackout.BlackoutController(FakeDisplay())

    with pytest.raises(ValueError, match="duration"):
        controller.start(seconds)


def test_server_api_exposes_status_and_only_start_or_stop(monkeypatch):
    class FakeController:
        MAX_SECONDS = blackout.MAX_SECONDS

        def __init__(self):
            self.calls = []

        def status(self):
            return {"active": False}

        def start(self, seconds):
            self.calls.append(("start", seconds))
            return {"active": True}

        def stop(self):
            self.calls.append(("stop",))
            return {"active": False}

    fake = FakeController()
    monkeypatch.setattr(server, "blackout", fake)
    monkeypatch.setattr(server.automation, "note", lambda *_: None)

    assert server.get("/api/blackout", {}) == {"active": False}
    assert server.post("/api/blackout", {"action": "start", "seconds": 120}) == {"active": True}
    assert server.post("/api/blackout", {"action": "stop"}) == {"active": False}
    assert fake.calls == [("start", 120), ("stop",)]

    with pytest.raises(ValueError, match="start or stop"):
        server.post("/api/blackout", {"action": "shell"})
