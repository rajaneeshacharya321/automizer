import json
import time
from contextlib import nullcontext

import pytest
from PIL import Image, ImageDraw, ImageGrab

from pcbridge import automation, wake_all
from pcbridge.server import CONNECTOR_HINT, WAKE_HINT


def test_server_agent_hint_prefers_text_status_and_documents_wake_safety():
    assert "chats_status first" in WAKE_HINT
    assert "wake_status" in WAKE_HINT and "new chat" in WAKE_HINT
    assert "newest archived conversation" in WAKE_HINT
    assert "idle with no draft" in WAKE_HINT
    assert "account usage limits" in WAKE_HINT
    assert "Never send a test prompt to a real agent" in WAKE_HINT


def test_connector_server_hint_is_dry_run_first_and_warns_about_legacy_replacement():
    assert "connector_maintenance_status" in CONNECTOR_HINT
    assert "dry_run=true" in CONNECTOR_HINT
    assert "removes and recreates connectors" in CONNECTOR_HINT
    assert "auto-approve" in CONNECTOR_HINT


def test_only_harmless_popups_are_closed():
    assert automation.safe_to_close("What's new: try the new editor. Got it")
    for risky in ("Allow Automizer to run a command?", "We updated our terms", "Delete this chat?", "Upgrade to Pro"):
        assert not automation.safe_to_close(risky)
    assert not {"allow", "accept", "approve", "continue"} & automation.DIALOG_CLOSE


def test_pages_are_matched_by_host():
    assert automation.on_page("https://claude.ai/chat/1", automation.CHAT_PAGES)
    assert not automation.on_page("https://claude.ai/new", automation.CHAT_PAGES)
    assert not automation.on_page("https://evil.example/claude.ai/chat/", automation.AI_PAGES)


def test_modes_are_off_by_default_and_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(automation, "MODES_FILE", tmp_path / "modes.json")
    assert not any(automation.load_modes()[k] for k in ("continue", "popups", "nudge"))
    saved = automation.save_modes({"continue": True, "nudge_minutes": 999, "popups": "yes", "unknown": 1})
    assert saved["continue"] is True and saved["popups"] is False and saved["nudge_minutes"] == 60
    assert automation.save_modes({"nudge_max": 0})["nudge_max"] == 0  # unlimited response cycles
    assert automation.load_modes()["nudge_max"] == 0


def test_watcher_runs_for_campaigns_even_when_legacy_modes_are_off():
    assert not automation.watcher_should_run(automation.DEFAULTS, campaigns_enabled=False)
    assert automation.watcher_should_run(automation.DEFAULTS, campaigns_enabled=True)
    assert automation.watcher_should_run({**automation.DEFAULTS, "popups": True}, campaigns_enabled=False)


def test_taught_picture_is_found_even_with_a_small_change():
    screen = Image.new("L", (400, 300), 30)
    draw = ImageDraw.Draw(screen)
    draw.rectangle((200, 100, 279, 125), fill=220)
    draw.line((205, 105, 270, 120), fill=40, width=2)
    template = screen.crop((200, 100, 280, 126))
    assert automation.find_picture(screen, template) == (240, 113)
    screen.putpixel((210, 110), 0)
    assert automation.find_picture(screen, template) == (240, 113)
    assert automation.find_picture(Image.new("L", (400, 300), 30), template) is None


class Buttons:
    close_dialog = automation.Chrome.close_dialog       # the real rule, run against this fake page

    def __init__(self, names, dialog_words="", why="", profile=""):
        self.names, self.words_, self.pressed = names, dialog_words, []
        self.why, self.profile = why, profile

    def blocked(self, doc, url):
        return self.why

    def window_name(self, hwnd):
        return f"Chat - Claude - Google Chrome - {self.profile}"

    def dialogs(self, doc):
        return ["dialog"] if self.words_ else []

    def buttons(self, element):
        if element == "dialog":
            return [("d-allow", "allow", True), ("d-close", "close", True)]
        return [(n, n, True) for n in self.names] + [("d-allow", "allow", True), ("d-close", "close", True)]

    def words(self, element):
        return self.words_

    def key(self, element):
        return element

    def press(self, element):
        self.pressed.append(element)
        return True


def page(chrome, **modes):
    watcher = automation.Watcher(chrome=chrome, windows=lambda: [])
    watcher.page(1, "doc", "https://claude.ai/chat/1", {**automation.DEFAULTS, **modes})
    watcher.page(1, "doc", "https://claude.ai/chat/1", {**automation.DEFAULTS, **modes})
    return chrome.pressed


def test_continue_is_pressed_once_then_waits():
    assert page(Buttons(["continue"]), **{"continue": True}) == ["continue"]
    assert page(Buttons(["continue"])) == []                          # mode off: nothing happens


def test_permission_dialogs_are_left_alone():
    assert page(Buttons([], "Allow this tool to run?"), popups=True) == []
    assert "d-allow" not in page(Buttons(["got it"], "New feature"), popups=True)


class SlowPage:
    """The chat box shows up late and the first paste goes nowhere, like a slow site."""

    def __init__(self):
        self.polls, self.pastes, self.text, self.sent, self.clip = 0, 0, "", [], ""

    def chrome_windows(self):
        return {1, 2} if self.polls >= 0 and hasattr(self, "launched") else {1}

    def launch(self, profile, url):
        self.launched = True

    def pick_new(self, new):
        return max(new)

    def foreground(self, hwnd):
        return True

    def foreground_window(self):
        return 2

    def composer(self, hwnd):
        self.polls += 1
        return "box" if self.polls > 5 else None

    def box_text(self, box):
        return self.text

    def send_ready(self, hwnd):
        return bool(self.text)

    def focus_box(self, box):
        pass

    def set_clipboard(self, text):
        self.clip = text

    def paste(self):
        self.pastes += 1
        if self.pastes > 1:
            self.text = self.clip

    def enter(self):
        self.sent.append(self.text)
        self.text = ""


def test_waking_waits_for_a_slow_page_and_retries_a_lost_paste():
    ops, results = SlowPage(), []
    list(wake_all.wake_steps([dict(username="Ann", profile_dir="P", url="u")], "Hi {agent}", ops, results))
    assert results == [("Ann", "started")] and ops.sent == ["Hi Ann"] and ops.pastes == 2


class Restored(SlowPage):
    """Chrome brings back an old chat (window 2) next to the new-chat window (3), which has a popup."""

    def __init__(self, urls, draft=False):
        super().__init__()
        self.urls, self.draft, self.closed, self.asked = urls, draft, [], set()

    def chrome_windows(self):
        return {1, *self.urls} if hasattr(self, "launched") else {1}

    def page_url(self, hwnd):
        return self.urls.get(hwnd, "")

    def close_popup(self, hwnd):
        self.closed.append(hwnd)

    def composer(self, hwnd):
        self.asked.add(hwnd)
        return super().composer(hwnd)

    def foreground_window(self):
        return 3

    def send_ready(self, hwnd):
        return self.draft or super().send_ready(hwnd)


def wake_one(ops):
    results = []
    list(wake_all.wake_steps([dict(username="Ann", profile_dir="P", url="https://claude.ai/new")], "Hi {agent}",
                             ops, results, ready_wait=10))
    return results[0][1]


def test_only_the_new_chat_window_is_typed_into():
    ops = Restored({2: "https://claude.ai/chat/abc", 3: "https://claude.ai/new?q=1"})
    assert wake_one(ops) == "started" and ops.sent == ["Hi Ann"]
    assert ops.asked == {3} and set(ops.closed) == {3}


def test_no_new_chat_page_or_an_unsent_draft_means_nothing_is_pasted():
    old = Restored({2: "https://claude.ai/chat/abc"})
    assert "no new-chat page" in wake_one(old) and old.pastes == 0
    draft = Restored({3: "https://claude.ai/new"}, draft=True)
    assert "unsent draft" in wake_one(draft) and draft.pastes == 0


def test_new_chat_pages_are_recognised():
    for url in ("https://claude.ai/new", "https://chatgpt.com/", "https://gemini.google.com/app"):
        assert wake_all.is_new_chat(url)
    for url in ("https://claude.ai/chat/1", "https://chatgpt.com/c/1", "https://claude.ai/login", ""):
        assert not wake_all.is_new_chat(url)


CHAT = "https://claude.ai/chat/1"
EVENING = time.struct_time((2026, 12, 27, 19, 20, 0, 6, 361, -1))


def test_login_verification_and_limit_screens_are_recognised():
    assert automation.blocked_screen("https://claude.ai/login", "Claude", "") == "login"
    assert automation.blocked_screen("https://chatgpt.com/auth/login?x=1", "ChatGPT", "") == "login"
    assert automation.blocked_screen(CHAT, "Just a moment...", "") == "verification"
    assert automation.blocked_screen(CHAT, "Claude", "Verify you are human") == "verification"
    for words in ("You are out of free  messages  until 11:35 PM", "Your free usage returns at 11:35 PM.",
                  "You've hit the Free plan limit for GPT"):
        assert automation.blocked_screen(CHAT, "Claude", words, EVENING) == "limit"
    assert automation.blocked_screen(CHAT, "Login page design - Claude", "Let's plan the login page") == ""
    assert automation.blocked_screen(CHAT, "ChatGPT", "This conversation is too long to continue. Start a new chat to keep going.") == "context_limit"
    assert automation.blocked_screen(CHAT, "ChatGPT", "You've reached the maximum length for this conversation.") == "context_limit"
    assert automation.blocked_screen(CHAT, "ChatGPT", "You've reached your GPT-5.6 usage limit.") == "limit"
    assert not automation.safe_to_close("You've reached your usage limit. Got it")


def test_a_limit_notice_whose_time_has_passed_is_only_history():
    for when, result in (("7:05 PM", ""), ("11:35 PM", "limit"), ("1:00 AM", "limit")):
        words = f"Paused: Your free usage returns at {when}. Continue then."
        assert automation.blocked_screen(CHAT, "Claude", words, EVENING) == result


def test_nothing_is_pressed_on_a_blocked_screen(monkeypatch):
    monkeypatch.setattr(automation, "note", lambda text: None)
    assert page(Buttons(["continue", "got it"], why="limit"), popups=True, **{"continue": True}) == []


def test_only_chats_in_agent_profiles_are_nudged(monkeypatch):
    sent = []
    monkeypatch.setattr(wake_all, "send_to", lambda hwnd, text: sent.append(hwnd) or "started")
    monkeypatch.setattr(automation, "idle_seconds", lambda: 999)
    monkeypatch.setattr(automation, "note", lambda text: None)
    for hwnd, profile, why in ((1, "Rajaneesh (Work)", ""), (2, "Owner", ""), (3, "Work", "limit")):
        watcher = automation.Watcher(chrome=Buttons([], why=why, profile=profile), windows=lambda: [],
                                     bound=lambda: {"Work"})
        watcher.busy_at[CHAT] = 0  # a response was observed earlier
        watcher.page(hwnd, "doc", CHAT, {**automation.DEFAULTS, "nudge": True})
    assert sent == [1]


def test_idle_chat_is_not_nudged_until_a_response_is_observed(monkeypatch):
    sent = []
    monkeypatch.setattr(wake_all, "send_to", lambda hwnd, text: sent.append(hwnd) or "started")
    monkeypatch.setattr(automation, "idle_seconds", lambda: 999)
    monkeypatch.setattr(automation, "note", lambda text: None)
    watcher = automation.Watcher(chrome=Buttons([], profile="Work"), windows=lambda: [], bound=lambda: {"Work"})
    modes = {**automation.DEFAULTS, "nudge": True, "nudge_minutes": 1}
    watcher.page(1, "doc", CHAT, modes)
    assert sent == [] and CHAT not in watcher.busy_at


def test_one_nudge_per_response_and_unlimited_sequential_responses(monkeypatch):
    sent = []
    now = [1000.0]
    monkeypatch.setattr(automation.time, "time", lambda: now[0])
    monkeypatch.setattr(wake_all, "send_to", lambda hwnd, text: sent.append((hwnd, text)) or "started")
    monkeypatch.setattr(automation, "idle_seconds", lambda: 999)
    monkeypatch.setattr(automation, "note", lambda text: None)
    chrome = Buttons(["stop response"], profile="Work")
    watcher = automation.Watcher(chrome=chrome, windows=lambda: [], bound=lambda: {"Work"})
    modes = {**automation.DEFAULTS, "nudge": True, "nudge_minutes": 1, "nudge_max": 0,
             "nudge_text": "Continue with the next task"}

    watcher.page(1, "doc", CHAT, modes)           # response active
    now[0] += 61
    chrome.names = []
    watcher.page(1, "doc", CHAT, modes)           # response finished -> one prompt
    watcher.page(1, "doc", CHAT, modes)           # same quiet state -> no duplicate
    now[0] += 3600
    watcher.page(1, "doc", CHAT, modes)           # still no duplicate, even after an hour
    assert sent == [(1, "Continue with the next task")]

    chrome.names = ["stop response"]
    watcher.page(1, "doc", CHAT, modes)           # next response observed
    now[0] += 61
    chrome.names = []
    watcher.page(1, "doc", CHAT, modes)           # second response finished -> second prompt
    assert sent == [(1, "Continue with the next task"), (1, "Continue with the next task")]


def test_failed_send_can_retry_without_waiting_for_another_response(monkeypatch):
    outcomes = iter(["no chat box found", "started"])
    sent = []
    now = [1000.0]
    monkeypatch.setattr(automation.time, "time", lambda: now[0])
    monkeypatch.setattr(wake_all, "send_to", lambda hwnd, text: (sent.append(hwnd), next(outcomes))[1])
    monkeypatch.setattr(automation, "idle_seconds", lambda: 999)
    monkeypatch.setattr(automation, "note", lambda text: None)
    chrome = Buttons(["stop response"], profile="Work")
    watcher = automation.Watcher(chrome=chrome, windows=lambda: [], bound=lambda: {"Work"})
    modes = {**automation.DEFAULTS, "nudge": True, "nudge_minutes": 1}
    watcher.page(1, "doc", CHAT, modes)
    now[0] += 61
    chrome.names = []
    watcher.page(1, "doc", CHAT, modes)
    watcher.page(1, "doc", CHAT, modes)
    assert sent == [1, 1]


def test_bound_profiles_come_from_the_agent_accounts(tmp_path, monkeypatch):
    monkeypatch.setattr(automation, "__file__", str(tmp_path / "pcbridge" / "automation.py"))
    assert automation.bound_profiles() == set()
    (tmp_path / "pcbridge_data" / "agents").mkdir(parents=True)
    rows = {"a": {"chrome_profile_name": "Work"}, "b": {"chrome_profile_name": ""}}
    (tmp_path / "pcbridge_data" / "agents" / "accounts.json").write_text(json.dumps(rows), encoding="utf-8")
    assert automation.bound_profiles() == {"Work"}


class Screen(Buttons):
    """An AI chat page filling (0, 0) to (300, 300) of window 1; `front` is the window showing at any point."""

    def __init__(self, front=1, under=(), why=""):
        super().__init__([], why=why)
        self.front, self.under = front, list(under)

    def com(self):
        return nullcontext()

    def documents(self, hwnd):
        return [("doc", CHAT)] if hwnd == 1 else []

    def area(self, doc):
        return 0, 0, 300, 300

    def window_at(self, x, y):
        return self.front

    def names_at(self, x, y):
        return self.under


def drawn_screen(monkeypatch, tmp_path):
    screen = Image.new("L", (400, 300), 30)
    draw = ImageDraw.Draw(screen)
    draw.rectangle((100, 100, 179, 125), fill=220)
    draw.line((105, 105, 170, 120), fill=40, width=2)
    monkeypatch.setattr(ImageGrab, "grab", lambda: screen)
    monkeypatch.setattr(automation, "POPUPS", tmp_path)
    monkeypatch.setattr(automation, "note", lambda text: None)
    return screen


def test_a_taught_picture_is_clicked_only_in_a_chat_window_and_not_over_and_over(tmp_path, monkeypatch):
    drawn_screen(monkeypatch, tmp_path).crop((100, 100, 180, 126)).save(tmp_path / "1.png")
    clicks = []
    monkeypatch.setattr(automation, "idle_seconds", lambda: 999)
    monkeypatch.setattr(automation, "click", lambda x, y: clicks.append((x, y)))
    monkeypatch.setattr(automation.input_lock, "held", lambda: nullcontext(True))

    def two_rounds(chrome):
        clicks.clear()
        watcher = automation.Watcher(chrome=chrome, windows=lambda: [1], bound=set)
        watcher.pictures()
        watcher.pictures()
        return clicks

    assert two_rounds(Screen()) == [(140, 113)]
    assert two_rounds(Screen(front=2)) == []                    # another window covers that spot
    assert two_rounds(Screen(under=["Allow"])) == []            # a button that is never pressed
    assert two_rounds(Screen(why="verification")) == []


def test_teaching_refuses_risky_buttons_and_other_windows(tmp_path, monkeypatch):
    drawn_screen(monkeypatch, tmp_path)
    box = (0.25, 0.3, 0.45, 0.42)
    for chrome, reason in ((Screen(under=["Accept all"]), "never presses"), (Screen(front=2), "not on an AI chat")):
        with pytest.raises(ValueError, match=reason):
            automation.teach(*box, chrome=chrome)
    assert not list(tmp_path.iterdir())
    assert automation.teach(*box, chrome=Screen(under=["Got it"])).exists()
