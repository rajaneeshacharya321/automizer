import asyncio
from types import SimpleNamespace

from pcbridge import chats, watch
from pcbridge.tools import automation as automation_tools


class FakeServer:
    def __init__(self):
        self.tools = {}

    def tool(self):
        def register(fn):
            self.tools[fn.__name__] = fn
            return fn
        return register


def test_chats_status_is_read_only_text_and_passes_watch_snapshot(tmp_path, monkeypatch):
    report = {
        "email": "ann@example.com",
        "site": "claude",
        "url": "https://claude.ai/chat/abc",
        "state": "quiet",
        "seen": 1000,
        "context": "private transcript must never be returned",
    }

    class FakeStore:
        def __init__(self, path):
            self.chats = {"ann": report}

        def live(self):
            return [report]

    monkeypatch.setattr(watch, "Store", FakeStore)
    seen = {}

    def fake_look(roster, watch_rows):
        seen["roster"] = roster
        seen["watch_rows"] = watch_rows
        return "Ann: claude.ai, idle"

    monkeypatch.setattr(chats, "look", fake_look)
    server = FakeServer()
    ctx = SimpleNamespace(
        cfg=SimpleNamespace(data_dir=tmp_path),
        agents=SimpleNamespace(roster=lambda: [{
            "username": "Ann", "chrome_email": "ann@example.com", "provider": "anthropic"
        }]),
        limit_switch=SimpleNamespace(excluded=[]),
        safety=SimpleNamespace(panicked=False),
    )
    automation_tools.register(server, ctx)

    result = asyncio.run(server.tools["chats_status"]())
    assert seen["watch_rows"] == [report]
    assert "Ann: claude.ai, idle" in result
    assert "From Agent Watch (every tab):" in result
    assert "private transcript must never be returned" not in result
