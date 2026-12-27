from PIL import Image, ImageDraw

from pcbridge import automation, wake_all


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
    assert automation.load_modes() == saved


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

    def __init__(self, names, dialog_words=""):
        self.names, self.words_, self.pressed = names, dialog_words, []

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
