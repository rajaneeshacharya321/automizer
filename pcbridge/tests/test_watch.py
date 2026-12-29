"""Agent Watch: reset times, stored chat states, matching to agents and the automatic limit mark."""
import json
import os
import re
import time
from datetime import datetime
from types import SimpleNamespace

import pytest

from pcbridge import wake_all, watch
from pcbridge.watch import Store, WatchHub, owners, reset_time

SEEN = datetime(2026, 12, 27, 23, 50)       # a Sunday
URL = "https://claude.ai/chat/abc"
NEW = "https://claude.ai/new"


def agent(name, email, provider="anthropic", status="busy"):
    return {"username": name, "chrome_email": email, "provider": provider, "status": status, "reset_at": None}


def test_reset_time():
    assert reset_time("out of free messages until tomorrow at 12:15 AM", SEEN) == "2026-12-28T00:15"
    assert reset_time("usage returns at 11:55 PM", SEEN) == "2026-12-27T23:55"
    assert reset_time("Paused: Your free usage returns at 1:25 PM. Continue then.",
                      datetime(2026, 12, 28, 10, 20, 30)) == "2026-12-28T13:25"
    assert reset_time("limit resets in 2 hr 15 min", SEEN) == "2026-12-28T02:05"
    assert reset_time("Your limit resets Thursday at 3 PM", SEEN) == "2026-12-31T15:00"
    assert reset_time("limit resets 3 AM", SEEN) == "2026-12-28T03:00"
    assert reset_time("limit resets at 3 PM", SEEN) == "2026-12-27T15:00"      # more than 12 h ahead: already past
    assert reset_time("you reached your usage limit", SEEN) == ""
    monday = datetime(2026, 12, 28, 10, 0)
    assert reset_time("You're out of extra usage, resets 3pm", monday) == "2026-12-28T15:00"
    assert reset_time("Resets on Monday at 9 AM", monday) == "2027-01-04T09:00"
    assert reset_time("Resets Jan 3 at 5 PM", monday) == "2027-01-03T17:00"
    assert reset_time("limit resets 3 Jan, 17:00", monday) == "2027-01-03T17:00"
    assert reset_time("resets at 21:40", monday) == "2026-12-28T21:40"
    assert reset_time("resets 3/1 at 5 PM", monday) == ""


def test_exact_reset_must_agree_with_the_screen():
    now = datetime(2026, 12, 28, 18, 0)
    ms = lambda *a: datetime(*a).timestamp() * 1000
    hits = [["$.resetsAt", ms(2026, 12, 28, 20, 35)], ["$.limits_progress.0.reset_after", ms(2026, 12, 29, 9, 0)]]
    assert watch.exact_reset(hits, "2026-12-28T20:35", now.timestamp()) == "2026-12-28T20:35"
    assert watch.exact_reset(hits, "", now.timestamp()) == "2026-12-28T20:35"
    assert watch.exact_reset(hits, "2026-12-28T23:00", now.timestamp()) == ""
    assert watch.exact_reset("junk", "", now.timestamp()) == ""


def test_live_banner_already_on_screen_marks_the_agent(tmp_path):
    hub, calls = hub_for(tmp_path)
    hub.report({**HIT, "notice": "Your free usage returns at 1:25 AM. Continue then."}, SEEN.timestamp())
    assert calls == [("A-Claude", "limited", "Agent Watch")]


def test_new_limit_without_reset_time_still_marks_the_agent(tmp_path):
    hub, calls = hub_for(tmp_path)
    t = SEEN.timestamp()
    no_time = {**CLEAN, "state": "limited", "notice": "Your usage limit has been reached."}
    hub.report(CLEAN, t)
    hub.report(CLEAN, t + 30)
    hub.report(no_time, t + 35)
    assert calls == [("A-Claude", "limited", "Agent Watch")]


def test_store_keeps_first_reset_time_and_marks_stale(tmp_path):
    store = Store(tmp_path / "w.json")
    report = {"url": URL, "state": "limited", "notice": "until tomorrow at 12:15 AM"}
    assert store.report(report, SEEN.timestamp())["reset_at"] == "2026-12-28T00:15"
    assert store.report(report, SEEN.timestamp() + 60) is None           # nothing changed
    store.report(report, SEEN.timestamp() + 3600)        # after midnight: the date must not move
    chat = next(iter(Store(tmp_path / "w.json").chats.values()))
    assert chat["reset_at"] == "2026-12-28T00:15"
    assert chat["state"] == "quiet"                      # the time has passed
    assert store.lines(SEEN.timestamp() + 9999)[0].startswith("unknown (last: quiet)")


def test_store_keeps_each_profile_apart_and_ignores_other_sites(tmp_path):
    store = Store(tmp_path / "w.json")
    store.report({"url": "https://example.com/", "state": "quiet"})
    assert not store.chats
    store.report({"url": NEW, "state": "quiet", "email": "a@x.com"})
    store.report({"url": NEW, "state": "replying", "email": "B@x.com"})
    assert sorted(c["state"] for c in store.live()) == ["quiet", "replying"]


def test_owners_need_the_same_profile_and_provider():
    rows = [agent("A-Claude", "a@x.com"), agent("A-ChatGPT", "A@x.com", "openai"), agent("B-Claude", "b@x.com")]
    assert owners({"email": "a@x.com", "site": "claude"}, rows) == ["A-Claude"]
    assert owners({"email": "a@x.com", "site": "chatgpt"}, rows) == ["A-ChatGPT"]
    assert owners({"email": "", "site": "claude"}, rows) == []


def test_replying_and_summary(tmp_path):
    cfg = SimpleNamespace(data_dir=tmp_path)
    Store(tmp_path / "watch.json").report({"url": URL, "state": "replying", "email": "a@x.com", "notice": ""})
    rows = [agent("A-Claude", "a@x.com")]
    assert watch.replying(cfg, rows) == {"A-Claude"}
    assert watch.replying(None, rows) == set()
    assert watch.summary(cfg, rows) == "A-Claude: claude, replying"


def hub_for(tmp_path):
    rows, calls = [agent("A-Claude", "a@x.com")], []

    def mark(name, status, reset_at, note, by):
        calls.append((name, status, by))
        rows[0].update(status=status, reset_at=reset_at)

    hub = WatchHub.__new__(WatchHub)
    hub.store, hub.audit = Store(tmp_path / "w.json"), lambda *a, **k: None
    hub.agents = SimpleNamespace(roster=lambda: rows, owner_set_status=mark)
    return hub, calls


CLEAN = {"url": URL, "state": "quiet", "email": "a@x.com", "notice": ""}
HIT = {**CLEAN, "state": "limited", "notice": "usage limit resets in 2 hr 10 min"}


def test_only_a_limit_that_arrives_while_watched_marks_the_agent_once(tmp_path):
    hub, calls = hub_for(tmp_path)
    t = SEEN.timestamp()
    hub.report({**HIT, "url": NEW}, t)          # already there when first seen: may be old
    assert calls == []
    hub.report(CLEAN, t)
    hub.report(CLEAN, t + 30)
    for i in range(3):
        hub.report(HIT, t + 35 + 5 * i)
    assert calls == [("A-Claude", "limited", "Agent Watch")]


def test_busy_sibling_tab_reload_and_countdown(tmp_path):
    hub, calls = hub_for(tmp_path)
    t = SEEN.timestamp()
    hub.report(CLEAN, t)
    hub.report(CLEAN, t + 30)
    hub.report({**CLEAN, "url": NEW, "state": "replying"}, t + 30)
    hub.report(HIT, t + 35)
    assert calls == []                          # another tab of the account is still writing
    key = f"a@x.com {URL}"
    first = hub.store.chats[key]["reset_at"]
    hub.report(CLEAN, t + 40)                   # a reload, then the countdown has moved on
    hub.report({**HIT, "notice": "usage limit resets in 2 hr 9 min"}, t + 100)
    assert hub.store.chats[key]["reset_at"] == first


def test_wake_skips_replying_and_offers_limits_that_have_reset():
    base = {"provider": "anthropic", "chrome_profile_dir": "Profile 1"}
    rows = [{**base, "username": "busy"}, {**base, "username": "back", "limited": True, "limit_reset_passed": True},
            {**base, "username": "out", "limited": True}]
    targets, _ = wake_all.plan_wake(rows, working=["Busy"])
    assert {t["username"]: t["checked"] for t in targets} == {"busy": False, "back": True, "out": False}


def test_notice_patterns():
    src = (watch.EXTENSION / "content.js").read_text(encoding="utf-8")
    limit, warning = (re.compile(re.search(rf"const {n} = /(.*)/i;", src)[1], re.I) for n in ("LIMIT", "WARNING"))

    def blocked(text):
        return bool(limit.search(text)) and not warning.search(text)

    assert blocked("5-hour limit reached \u2219 resets 3pm")
    assert blocked("You've reached the Plus plan limit. Your limit resets after 3:00 PM.")
    assert blocked("Your usage limit has been reached. Try again after 3:00 PM.")
    assert blocked("You've run out of free messages. Messages return at 3 PM.")
    assert blocked("You're out of extra usage \u00b7 resets 3pm")
    # Claude renders "messages" as an inline support link, splitting DOM text nodes.
    split_link_notice = "You are out of free " + "messages" + " until tomorrow at 12:15 AM"
    assert blocked(split_link_notice)
    assert 'location.hostname === "claude.ai"' in src
    assert 'document.querySelectorAll("p, span, div, [role=\'alert\'], [role=\'dialog\']")' in src
    assert "(el.innerText || \"\")" in src
    assert not blocked("You've used 90% of your limit. Your limit will reset at 3 PM")
    assert not blocked("5 messages left until your limit resets at 3 PM")
    assert not blocked("You've reached your file upload limit. Resets at 3 PM")
    assert '[data-message-author-role="user"]' in src
    # ChatGPT's current DOM uses prompt bubbles/search keys and DIL response IDs.
    assert '[data-user-message-bubble="true"]' in src
    assert '[data-dil-message-id][data-dil-response]' in src
    assert 'data-content-search-unit-key' in src
    assert 'compareDocumentPosition' in src
    assert ').slice(0, 100);' in src  # archive 100 sidebar links per profile/provider


def test_chatgpt_specific_limit_parser_patterns_and_scope():
    src = (watch.EXTENSION / "content.js").read_text(encoding="utf-8")
    pattern = re.search(r"const CHATGPT_LIMIT = /(.*)/i;", src)[1]
    limit = re.compile(pattern, re.I)
    warning_pattern = re.search(r"const WARNING = /(.*)/i;", src)[1]
    warning = re.compile(warning_pattern, re.I)
    for notice in (
        "You've reached the GPT-5.6 limit",
        "You’ve reached the GPT-5.6 limit. Try again after 3:00 PM.",
        "You've reached the free plan limit. Your limit resets at 3 PM.",
        "Your GPT-5.6 usage limit has been reached",
        "You've run out of messages. Try again after 3:00 PM.",
        "You have reached your message limit",
    ):
        assert limit.search(notice) and not warning.search(notice), notice
    for non_limit in (
        "You've used 90% of your GPT-5.6 limit",
        "You have 5 messages left",
        "You've reached your file upload limit",
        "You've reached the daily image generation limit",
    ):
        assert not limit.search(non_limit) or warning.search(non_limit), non_limit
    assert "[role=\"alert\"]" in src and "[role=\"dialog\"]" in src
    assert "location.hostname === \"chatgpt.com\"" in src
    assert '[data-message-author-role="assistant"]' in src
    assert '[data-message-author-role="user"]' in src


def test_chatgpt_reset_hook_recognizes_model_named_limit_notice():
    src = (watch.EXTENSION / "reset_hook.js").read_text(encoding="utf-8")
    notice = re.search(r"const NOTICE = /(.*)/i;", src)[1]
    assert re.search(notice, "You've reached the GPT-5.6 limit. Resets at 3 PM", re.I)


def test_annotate_and_check(tmp_path):
    path = tmp_path / "watch.json"
    rows = [dict(agent("a", "a@x.com"), chrome_profile_dir="P1", activity="job")]
    now = [1000.0]
    closed = []

    class Ops:
        opened = set()

        def windows(self):
            return set(self.opened)

        def launch(self, profile_dir, url):
            self.opened = {7}

        def close(self, hwnd):
            closed.append(hwnd)

    def sleep(seconds):
        now[0] += 10
        Store(path).report({"url": URL, "email": "a@x.com", "state": "quiet", "last": "done"}, now[0])

    plan = watch.check_plan(Store(path), rows)
    assert plan[0]["url"] == "https://claude.ai/new" and plan[0]["chat"] is None
    text = watch.check(plan, path, Ops(), clock=lambda: now[0], sleep=sleep)
    assert "a: quiet" in text and "last reply: done" in text and closed == [7]
    Store(path).report({"url": URL, "email": "a@x.com", "state": "replying"})
    annotated = watch.annotate(rows, tmp_path)[0]
    assert annotated["activity"] == "job"
    assert annotated["open_chat"] and annotated["chat_state"] == "replying"


def test_annotate_ignores_plugin_tabs_as_open_chats(tmp_path):
    path = tmp_path / "watch.json"
    Store(path).report({"url": "https://claude.ai/plugins", "email": "a@x.com", "state": "quiet"})
    rows = [agent("A-Claude", "a@x.com")]
    annotated = watch.annotate(rows, tmp_path)[0]
    assert annotated["open_chat"] is False
    assert annotated["chat_state"] == ""


def test_chat_history_keeps_recent_links_and_does_not_promote_old_chat(tmp_path):
    path = tmp_path / "watch.json"
    store = Store(path)
    newest = "https://claude.ai/chat/newest"
    older = "https://claude.ai/chat/older"
    t = SEEN.timestamp()
    store.report({"url": newest, "email": "a@x.com", "state": "quiet", "chat_page": True,
                  "title": "Newest", "context": "new conversation", "chat_links": [
                      {"url": newest, "title": "Newest"}, {"url": older, "title": "Older"}]}, t)
    store.report({"url": older, "email": "a@x.com", "state": "quiet", "chat_page": True,
                  "title": "Older", "context": "old conversation", "chat_links": [
                      {"url": newest, "title": "Newest"}, {"url": older, "title": "Older"}]}, t + 300)
    latest = watch.latest_context(tmp_path, agent("A-Claude", "a@x.com"))
    assert latest["url"] == newest
    assert latest["context"] == "new conversation"
    assert [item["url"] for item in latest["recent_links"]] == [newest, older]
    history = Store(path).history["a@x.com claude"]
    assert len(history) == 2
    assert {item["url"] for item in history} == {newest, older}
    # Opening an older conversation captures its transcript without promoting it.
    older_saved = next(item for item in history if item["url"] == older)
    assert older_saved["context"] == "old conversation"


def test_chat_history_preserves_context_when_unchanged_report_is_empty(tmp_path):
    path = tmp_path / "watch.json"
    store = Store(path)
    url = "https://chatgpt.com/c/incremental-context"
    t = SEEN.timestamp()
    base = {"url": url, "email": "a@x.com", "state": "quiet", "chat_page": True,
            "title": "Incremental", "chat_links": [{"url": url, "title": "Incremental"}]}

    store.report({**base, "context": "user: prompt\n\nassistant: response", "context_changed": True}, t)
    # Agent Watch intentionally blanks context on unchanged reports to save bandwidth.
    store.report({**base, "context": "", "context_changed": False}, t + 5)
    history = Store(path).history["a@x.com chatgpt"]
    assert history[0]["context"] == "user: prompt\n\nassistant: response"

    updated = "user: prompt\n\nassistant: revised response"
    store.report({**base, "context": updated, "context_changed": True}, t + 10)
    history = Store(path).history["a@x.com chatgpt"]
    assert history[0]["context"] == updated


def test_chat_archive_retains_over_100_conversations_and_supports_search_and_selection(tmp_path):
    path = tmp_path / "watch.json"
    store = Store(path)
    base = SEEN.timestamp()
    email = "archive@example.com"
    row = agent("Archive-Claude", email)
    urls = []
    latest_stamp = base

    for number in range(105):
        url = f"https://claude.ai/chat/archive-{number:03d}"
        stamp = base + number * 86400
        urls.append(url)
        store.report({
            "url": url,
            "email": email,
            "state": "quiet",
            "chat_page": True,
            "title": f"Archive conversation {number:03d}",
            "context": f"user: prompt {number:03d}\\n\\nassistant: unique-evidence-{number:03d}",
            "chat_links": [{"url": url, "title": f"Archive conversation {number:03d}"}],
        }, stamp)
        latest_stamp = stamp

    history = Store(path).history[f"{email} claude"]
    assert len(history) == 105
    assert all(item["context"] for item in history)
    assert {item["url"] for item in history} == set(urls)
    assert (tmp_path / "watch_archive.sqlite3").exists()

    day = datetime.fromtimestamp(latest_stamp).astimezone().date().isoformat()
    index = watch.history_index(
        tmp_path, row, query="unique-evidence-104", from_date=day, to_date=day,
        limit=10, offset=0,
    )
    assert index["total"] == 1
    entry = index["entries"][0]
    assert entry["url"] == urls[104]
    assert entry["has_transcript"] and entry["transcript_chars"] > 0
    assert entry["date_basis"] == "first_seen"
    assert "unique-evidence-104" in entry["snippet"]
    page = watch.history_index(tmp_path, row, limit=10, offset=100)
    assert page["total"] == 105 and page["offset"] == 100 and len(page["entries"]) == 5

    selected = watch.contexts_for(tmp_path, row, [urls[0], urls[5], urls[104]])
    assert [item["url"] for item in selected] == [urls[0], urls[5], urls[104]]
    assert "unique-evidence-000" in selected[0]["context"]
    assert "unique-evidence-005" in selected[1]["context"]
    assert "unique-evidence-104" in selected[2]["context"]

    # A fresh Store reads the entire SQLite archive, not just a bounded JSON cache.
    reloaded = Store(path)
    assert len(reloaded.history[f"{email} claude"]) == 105
    assert watch.history_index(tmp_path, row, query="unique-evidence-000")["total"] == 1


def test_archive_window_is_editable_without_deleting_historical_chats(tmp_path):
    path = tmp_path / "watch.json"
    store = Store(path)
    email = "window@example.com"
    row = agent("Window-Claude", email)
    now = SEEN.timestamp()
    urls = []
    for number in range(25):
        url = f"https://claude.ai/chat/window-{number:03d}"
        urls.append(url)
        store.report({
            "url": url, "email": email, "state": "quiet", "chat_page": True,
            "title": f"Window {number:03d}", "context": f"chat evidence {number:03d}",
            "chat_links": [{"url": url, "title": f"Window {number:03d}"}],
        }, now + number)

    initial = watch.archive_settings(tmp_path, row)
    assert initial["effective_recent_window"] == 100
    smaller = watch.set_archive_window(tmp_path, 10, agent=row)
    assert smaller["profile_override"] == 10
    assert smaller["effective_recent_window"] == 10
    first_page = watch.history_index(tmp_path, row)
    assert first_page["total"] == 25 and first_page["limit"] == 10 and len(first_page["entries"]) == 10

    # Even a deliberately small recent window only affects the default page size.
    assert len(watch.contexts_for(tmp_path, row, [urls[0]])) == 1
    larger = watch.set_archive_window(tmp_path, 250, agent=row)
    assert larger["effective_recent_window"] == 250
    second_page = watch.history_index(tmp_path, row)
    assert second_page["total"] == 25 and second_page["limit"] == 250 and len(second_page["entries"]) == 25

    global_settings = watch.set_archive_window(tmp_path, 500)
    assert global_settings["default_recent_window"] == 500
    assert watch.archive_settings(tmp_path, row)["effective_recent_window"] == 250  # profile override wins
    other = agent("Other-Claude", "other@example.com")
    assert watch.archive_settings(tmp_path, other)["effective_recent_window"] == 500
    with pytest.raises(ValueError):
        watch.set_archive_window(tmp_path, 9, agent=row)


def test_chat_archive_keeps_link_only_sidebar_entries_until_they_are_opened(tmp_path):
    path = tmp_path / "watch.json"
    store = Store(path)
    current = "https://chatgpt.com/c/current"
    older = "https://chatgpt.com/c/older"
    now = SEEN.timestamp()
    store.report({
        "url": current, "email": "a@x.com", "state": "quiet", "chat_page": True,
        "title": "Current", "context": "user: current prompt",
        "chat_links": [{"url": current, "title": "Current"}, {"url": older, "title": "Older"}],
    }, now)

    index = watch.history_index(tmp_path, agent("A-GPT", "a@x.com", provider="openai"))
    older_entry = next(item for item in index["entries"] if item["url"] == older)
    assert older_entry["has_transcript"] is False
    assert older_entry["first_seen"] is None
    assert older_entry["date_basis"] == "not_observed_yet"

    store.report({
        "url": older, "email": "a@x.com", "state": "quiet", "chat_page": True,
        "title": "Older", "context": "user: historical prompt\\n\\nassistant: historical answer",
        "chat_links": [{"url": current, "title": "Current"}, {"url": older, "title": "Older"}],
    }, now + 60)
    opened = next(item for item in watch.history_index(
        tmp_path, agent("A-GPT", "a@x.com", provider="openai")
    )["entries"] if item["url"] == older)
    assert opened["has_transcript"] is True
    assert opened["first_seen"] is not None
    assert opened["date_basis"] == "first_seen"


def test_legacy_json_history_migrates_into_unbounded_sqlite_archive(tmp_path):
    legacy = {
        "legacy@example.com chatgpt": [{
            "url": "https://chatgpt.com/c/legacy-chat",
            "title": "Legacy conversation",
            "started_at": SEEN.timestamp(),
            "seen": SEEN.timestamp(),
            "context": "user: old prompt\\n\\nassistant: old answer",
            "sidebar_rank": 4,
        }]
    }
    (tmp_path / "watch_history.json").write_text(
        json.dumps(legacy), encoding="utf-8"
    )
    store = Store(tmp_path / "watch.json")
    saved = watch.contexts_for(
        tmp_path,
        agent("Legacy-GPT", "legacy@example.com", provider="openai"),
        ["https://chatgpt.com/c/legacy-chat"],
    )
    assert len(saved) == 1
    assert saved[0]["title"] == "Legacy conversation"
    assert "old answer" in saved[0]["context"]
    assert (tmp_path / "watch_archive.sqlite3").exists()
    # Reopening the store reads from SQLite, even if the legacy JSON is removed.
    (tmp_path / "watch_history.json").unlink()
    reopened = Store(tmp_path / "watch.json")
    assert len(reopened.history["legacy@example.com chatgpt"]) == 1


def test_legacy_json_archive_reimports_when_old_bridge_updates_file(tmp_path):
    path = tmp_path / "watch.json"
    legacy_path = tmp_path / "watch_history.json"
    first = {
        "email@example.com chatgpt": [{
            "url": "https://chatgpt.com/c/first", "title": "First",
            "started_at": 100, "seen": 100, "context": "first saved transcript",
        }]
    }
    legacy_path.write_text(json.dumps(first), encoding="utf-8")
    Store(path)
    old_mtime = legacy_path.stat().st_mtime_ns

    first["email@example.com chatgpt"].append({
        "url": "https://chatgpt.com/c/second", "title": "Second",
        "started_at": 200, "seen": 200, "context": "newer legacy-server transcript",
    })
    legacy_path.write_text(json.dumps(first), encoding="utf-8")
    os.utime(legacy_path, ns=(old_mtime + 2_000_000_000, old_mtime + 2_000_000_000))

    Store(path)  # a bridge upgrade imports newer writes left by the old process
    selected = watch.contexts_for(
        tmp_path,
        agent("Migration-GPT", "email@example.com", provider="openai"),
        ["https://chatgpt.com/c/first", "https://chatgpt.com/c/second"],
    )
    assert len(selected) == 2
    assert selected[1]["context"] == "newer legacy-server transcript"


def test_work_time_tracks_replying_and_resets_at_limit_reset(tmp_path, monkeypatch):
    now = time.time()
    path = tmp_path / "watch.json"
    store = Store(path)
    store.report({"url": URL, "email": "a@x.com", "state": "replying"}, now)
    store.report({"url": URL, "email": "a@x.com", "state": "replying"}, now + 60)
    store.report({"url": URL, "email": "a@x.com", "state": "quiet"}, now + 120)
    monkeypatch.setattr(watch.time, "time", lambda: now + 120)
    row = agent("A-Claude", "a@x.com", status="available")
    measured = watch.annotate([row], tmp_path)[0]
    assert measured["work_seconds_5h"] == 120
    row.update(limited=True, reset_at=datetime.fromtimestamp(now + 600).isoformat())
    measured = watch.annotate([row], tmp_path)[0]
    assert measured["work_seconds_5h"] == 0
