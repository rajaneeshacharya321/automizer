"""Emergency-stop keys: the config strings and what the keyboard hook does with them (no real keyboard involved)."""
from types import SimpleNamespace

import pytest

from pcbridge.hotkey_spec import MEDIA_VKS, check_pair, parse, pretty, resolve
from pcbridge.hotkeys import LLKHF_INJECTED, WM_KEYDOWN, WM_KEYUP, WM_SYSKEYDOWN, WM_SYSKEYUP, Hotkeys

CTRL, ALT, SHIFT = 0xA2, 0xA4, 0xA0
INSERT, BREAK, SPACE, F9, PLAYPAUSE = 0x2D, 0x03, 0x20, 0x78, 0xB3


class _Swallowed(Exception):
    """What pynput's suppress_event() does inside the real hook: it raises to stop the event for every program."""


class FakeListener:
    def suppress_event(self):
        raise _Swallowed


class Keyboard:
    """Feeds physical key events into Hotkeys._filter the way the Windows hook would."""

    def __init__(self, hk):
        self.hk = hk
        self.held: set[int] = set()
        hk.listener = FakeListener()

    def _event(self, vk, down, injected=False) -> bool:
        sys_key = ALT in self.held                       # with Alt held Windows sends the SYS variants
        msg = (WM_SYSKEYDOWN if sys_key else WM_KEYDOWN) if down else (WM_SYSKEYUP if sys_key else WM_KEYUP)
        data = SimpleNamespace(vkCode=vk, flags=LLKHF_INJECTED if injected else 0)
        (self.held.add if down else self.held.discard)(vk)
        try:
            self.hk._filter(msg, data)
        except _Swallowed:
            return True
        return False

    def press(self, *vks, injected=False) -> bool:
        """True when the last key went nowhere (swallowed for every program)."""
        out = False
        for vk in vks:
            out = self._event(vk, True, injected)
        return out

    def release(self, *vks) -> bool:
        out = False
        for vk in vks:
            out = self._event(vk, False)
        return out


def make(env, panic=None, reset=None):
    cfg, _, _, ctx = env
    if panic:
        cfg.hotkeys.panic = panic
    if reset:
        cfg.hotkeys.reset = reset
    return Hotkeys(cfg, ctx), ctx


# ---- the strings ---------------------------------------------------------------------------------------------------

def test_parse_reads_modifiers_and_keys():
    c = parse("Ctrl + Alt + Insert")
    assert c.mods == ("ctrl", "alt") and c.vks == {0x2D} and c.text == "ctrl+alt+insert"
    assert parse("alt+ctrl+f12").text == "ctrl+alt+f12"          # modifiers are put in a fixed order
    assert parse("win+shift+f23").vks == {0x86}
    assert parse("ctrl+alt+7").vks == {ord("7")} and parse("ctrl+alt+Q").vks == {ord("Q")}
    assert parse("ctrl+alt+pause").vks == {0x13, 0x03}           # Windows reports Ctrl+Pause as Break
    assert parse("ctrl+alt+playpause").vks <= MEDIA_VKS


@pytest.mark.parametrize("bad", ["", None, "insert", "ctrl+alt", "ctrl+alt+nonsense", "ctrl+ctrl+insert",
                                 "ctrl+a+b", "ctrl++a", "ctrl+f25", "ctrl+f0"])
def test_parse_rejects_what_cannot_work(bad):
    with pytest.raises(ValueError):
        parse(bad)


def test_reset_must_not_shadow_panic():
    panic = parse("ctrl+alt+insert")
    check_pair(panic, parse("ctrl+alt+shift+insert"))            # same key, one more modifier: fine
    check_pair(panic, parse("ctrl+alt+delete"))                  # another key: fine
    for reset in ("ctrl+alt+insert", "ctrl+insert", "alt+shift+insert"):
        with pytest.raises(ValueError):
            check_pair(panic, parse(reset))


def test_resolve_falls_back_to_the_defaults_with_a_reason():
    ok = resolve(SimpleNamespace(panic="ctrl+shift+f9", reset="ctrl+shift+alt+f9"))
    assert [ok[0].text, ok[1].text, ok[2]] == ["ctrl+shift+f9", "ctrl+alt+shift+f9", ""]
    for broken in (SimpleNamespace(panic="oops", reset="ctrl+alt+shift+insert"),
                   SimpleNamespace(panic="ctrl+alt+insert", reset="ctrl+insert")):
        panic, reset, problem = resolve(broken)
        assert (panic.text, reset.text) == ("ctrl+alt+insert", "ctrl+alt+shift+insert") and problem
    assert resolve(SimpleNamespace())[2] == ""                   # nothing configured: defaults, no complaint


def test_pretty_is_for_humans_and_never_raises():
    assert pretty("ctrl+alt+shift+insert") == "Ctrl+Alt+Shift+Insert"
    assert pretty("ctrl+alt+f12") == "Ctrl+Alt+F12"
    assert pretty("ctrl+alt+playpause") == "Ctrl+Alt+Play/Pause"
    assert pretty("Control+PgUp") == "Ctrl+PageUp"
    assert pretty(None) == "" and pretty("ctrl+++") == "Ctrl"


# ---- the hook ----------------------------------------------------------------------------------------------------------

def test_default_keys_stop_and_reset(env):
    hk, ctx = make(env)
    kb = Keyboard(hk)
    assert kb.press(CTRL, ALT, INSERT) is False                  # an ordinary key is not swallowed
    assert ctx.safety.panicked
    kb.release(INSERT)
    kb.press(SHIFT, INSERT)                                      # the same chord plus Shift
    assert not ctx.safety.panicked


def test_only_the_full_physical_chord_counts(env):
    hk, ctx = make(env)
    kb = Keyboard(hk)
    kb.press(INSERT)
    kb.release(INSERT)                                           # the key alone
    kb.press(CTRL, INSERT)
    kb.release(INSERT)                                           # a modifier missing
    assert not ctx.safety.panicked
    kb.press(ALT)
    kb.press(INSERT, injected=True)                              # keys made by software never count
    assert not ctx.safety.panicked
    kb.press(INSERT)                                             # now it really is Ctrl+Alt+Insert, held for real
    assert ctx.safety.panicked


def test_pause_chord_is_recognised_as_break(env):
    hk, ctx = make(env, panic="ctrl+alt+pause", reset="ctrl+alt+shift+pause")
    Keyboard(hk).press(CTRL, ALT, BREAK)
    assert ctx.safety.panicked


def test_configured_keys_replace_the_defaults(env):
    hk, ctx = make(env, panic="ctrl+shift+f9", reset="ctrl+shift+alt+f9")
    kb = Keyboard(hk)
    kb.press(CTRL, ALT, INSERT)
    kb.release(INSERT, ALT)
    assert not ctx.safety.panicked                               # the default chord does nothing any more
    kb.press(SHIFT, F9)
    assert ctx.safety.panicked
    kb.release(F9)
    kb.press(ALT, F9)
    assert not ctx.safety.panicked


def test_a_media_key_is_swallowed_so_the_player_does_not_toggle(env):
    hk, ctx = make(env, panic="ctrl+alt+playpause", reset="ctrl+alt+shift+playpause")
    kb = Keyboard(hk)
    assert kb.press(CTRL, ALT) is False
    assert kb.press(PLAYPAUSE) is True and ctx.safety.panicked   # key-down swallowed ...
    assert kb.press(PLAYPAUSE) is True                           # ... auto-repeat too ...
    assert kb.release(PLAYPAUSE) is True                         # ... and the key-up
    kb.release(CTRL, ALT)
    assert kb.press(PLAYPAUSE) is False                          # alone it still reaches your player
    assert kb.release(PLAYPAUSE) is False


def test_unusable_setting_falls_back_to_the_defaults_and_says_so(env, monkeypatch):
    monkeypatch.setattr("winsound.Beep", lambda *a: None)
    cfg, _, _, ctx = env
    q = ctx.bus.subscribe()
    cfg.hotkeys.panic = "ctrl+alt+nonsense"
    hk = Hotkeys(cfg, ctx)
    ev = q.get_nowait()
    assert ev["type"] == "error" and "hotkeys.panic" in ev["error"] and "Ctrl+Alt+Insert" in ev["error"]
    assert (hk.panic_combo.text, hk.reset_combo.text) == ("ctrl+alt+insert", "ctrl+alt+shift+insert")
    Keyboard(hk).press(CTRL, ALT, INSERT)
    assert ctx.safety.panicked                                   # there is always a working stop key


def test_panic_beats_a_trigger_on_the_same_chord(env):
    cfg, _, _, ctx = env
    cfg.hotkeys.trigger = "ctrl+alt+space"
    hk, _ = make(env, panic="ctrl+alt+space", reset="ctrl+alt+shift+space")
    Keyboard(hk).press(CTRL, ALT, SPACE)
    assert ctx.safety.panicked and not hk.prompt_mode
