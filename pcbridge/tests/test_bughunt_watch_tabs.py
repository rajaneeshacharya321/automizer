"""Regression tests for Agent Watch reports from multiple tabs in one profile."""
import asyncio
import json
from datetime import datetime

import pytest

from pcbridge.watch import KEEP_S, Store, WatchHub

SEEN = datetime(2026, 12, 27, 23, 50).timestamp()
URL = "https://claude.ai/chat/shared-url"


def report(tab_id=None, **overrides):
    value = {
        "url": URL,
        "email": "same-profile@example.com",
        "state": "quiet",
        "notice": "",
    }
    if tab_id is not None or "tab_id" in overrides:
        value["tab_id"] = tab_id
    value.update(overrides)
    return value


def test_same_profile_and_url_keep_tab_state_notice_and_reset_independent(tmp_path):
    store = Store(tmp_path / "watch.json")
    first = report(101, state="limited", notice="usage limit resets in 1 hr 10 min")
    second = report(202, state="limited", notice="usage limit resets in 2 hr 10 min")

    first_chat = store.report(first, SEEN)
    second_chat = store.report(second, SEEN + 30)

    assert first_chat["reset_at"] == "2026-12-28T01:00"
    assert second_chat["reset_at"] == "2026-12-28T02:00"
    assert first_chat["tab_id"] == 101
    assert second_chat["tab_id"] == 202
    assert len(store.live(SEEN + 30)) == 2

    # A changing countdown in tab 202 must not rewrite tab 101's notice/reset state.
    store.report(report(202, state="limited", notice="usage limit resets in 2 hr 9 min"), SEEN + 60)
    by_tab = {chat["tab_id"]: chat for chat in Store(tmp_path / "watch.json").live(SEEN + 60)}
    assert by_tab[101]["notice"] == first["notice"]
    assert by_tab[101]["reset_at"] == "2026-12-28T01:00"
    assert by_tab[202]["reset_at"] == "2026-12-28T02:00"


def test_legacy_reports_without_tab_id_keep_the_legacy_key_and_do_not_collide(tmp_path):
    path = tmp_path / "watch.json"
    store = Store(path)

    store.report(report(state="quiet"), SEEN)
    store.report(report(303, state="replying"), SEEN + 1)
    store.report(report(state="approval"), SEEN + 2)

    legacy_key = f"same-profile@example.com {URL}"
    tab_key = f"same-profile@example.com {URL} tab:303"
    assert store.chats[legacy_key]["state"] == "approval"
    assert store.chats[tab_key]["state"] == "replying"
    assert "tab_id" not in store.chats[legacy_key]
    assert store.chats[tab_key]["tab_id"] == 303

    reloaded = Store(path)
    assert reloaded.chats[legacy_key]["state"] == "approval"
    assert reloaded.chats[tab_key]["state"] == "replying"


@pytest.mark.parametrize("tab_id", [True, False, -1, 1.5, "303", None, 2_147_483_648])
def test_invalid_explicit_tab_ids_are_rejected_without_falling_back_to_legacy(tmp_path, tab_id):
    store = Store(tmp_path / "watch.json")
    invalid = {
        "url": URL,
        "email": "same-profile@example.com",
        "state": "quiet",
        "tab_id": tab_id,
    }
    assert store.report(invalid, SEEN) is None
    assert store.chats == {}


def test_tab_removal_is_exact_and_expiry_keeps_other_tabs(tmp_path):
    path = tmp_path / "watch.json"
    store = Store(path)
    store.report(report(state="quiet"), SEEN)  # legacy record has no removable tab identity
    store.report(report(401, state="replying"), SEEN + 1)
    store.report(report(402, state="quiet"), SEEN + 2)

    assert store.remove_tab("SAME-PROFILE@example.com", 401) is True
    remaining = list(Store(path).chats.values())
    assert {chat.get("tab_id") for chat in remaining} == {None, 402}

    # Expiring one stale tab must not evict a newer sibling tab on the same URL.
    expiry_store = Store(tmp_path / "expiry.json")
    expiry_store.report(report(501, state="quiet"), SEEN)
    expiry_store.report(report(502, state="replying"), SEEN + KEEP_S + 1)
    current = list(expiry_store.chats.values())
    assert len(current) == 1
    assert current[0]["tab_id"] == 502


def test_invalid_or_unknown_tab_removal_never_removes_legacy_or_sibling_records(tmp_path):
    store = Store(tmp_path / "watch.json")
    store.report(report(state="quiet"), SEEN)
    store.report(report(601, state="replying"), SEEN + 1)

    assert store.remove_tab("same-profile@example.com", True) is False
    assert store.remove_tab("same-profile@example.com", 999) is False
    assert store.remove_tab("", 601) is False
    assert len(store.chats) == 2


def test_websocket_remove_event_routes_to_exact_tab_removal(tmp_path):
    class Socket:
        def __init__(self, messages):
            self.messages = iter(messages)
            self.sent = []

        async def receive(self):
            return next(self.messages)

        async def send_text(self, value):
            self.sent.append(value)

        async def close(self, code):
            self.sent.append(f"closed:{code}")

    hub = WatchHub.__new__(WatchHub)
    hub.token = "test-token"
    hub.store = Store(tmp_path / "watch.json")
    hub.audit = lambda *args, **kwargs: None
    hub.agents = None
    hub.store.report(report(701, state="replying"), SEEN)
    hub.store.report(report(702, state="quiet"), SEEN + 1)
    sock = Socket([
        {"text": json.dumps({"token": "test-token"})},
        {"text": json.dumps({"type": "remove", "email": "same-profile@example.com", "tab_id": 701})},
        {"type": "websocket.disconnect"},
    ])

    asyncio.run(hub.serve_socket(sock))

    assert [chat["tab_id"] for chat in hub.store.live(SEEN + 2)] == [702]
    assert json.loads(sock.sent[0])["type"] == "ready"
