from pcbridge import automation, wake_all


class Ops:
    """A page that takes the paste, then either cannot be read or keeps the text after Enter."""

    def __init__(self, readable_after):
        self.text, self.enters, self.readable_after = "", 0, readable_after

    def composer(self, hwnd):
        return None if self.enters and not self.readable_after else "box"

    def box_text(self, box):
        return self.text

    def send_ready(self, hwnd):
        return bool(self.text)

    def foreground(self, hwnd):
        return True

    def foreground_window(self):
        return 1

    def focus_box(self, box):
        pass

    def set_clipboard(self, text):
        self.clip = text

    def paste(self):
        self.text = self.clip

    def enter(self):
        self.enters += 1


def outcome(ops):
    steps = wake_all._send_checked(ops, 1, "box", "hello agent")
    try:
        while True:
            next(steps)
    except StopIteration as done:
        return done.value


def test_unreadable_page_is_not_reported_as_started():
    ops = Ops(readable_after=False)
    assert outcome(ops).startswith("not sure")
    assert ops.enters == 1


def test_third_enter_only_when_switched_on(monkeypatch):
    for on, enters in ((False, 2), (True, 3)):
        monkeypatch.setattr(automation, "load_modes", lambda: {"extra_enter": on, "resend": False})
        ops = Ops(readable_after=True)
        assert "did not send" in outcome(ops)
        assert ops.enters == enters


def test_resend_is_capped(monkeypatch):
    monkeypatch.setattr(automation, "load_modes", lambda: {"extra_enter": False, "resend": True})
    ops = Ops(readable_after=True)
    assert "after 3 more tries" in outcome(ops)
    assert ops.enters == 5


def test_resend_leaves_a_limit_screen_alone(monkeypatch):
    monkeypatch.setattr(automation, "load_modes", lambda: {"extra_enter": False, "resend": True})
    ops = Ops(readable_after=True)
    ops.blocked = lambda hwnd: "limit"
    assert "limit screen" in outcome(ops)
    assert ops.enters == 2
