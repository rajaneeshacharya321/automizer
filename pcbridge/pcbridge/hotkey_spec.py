"""Hotkey strings such as "ctrl+alt+insert": parsing and display, kept free of pynput so the overlay can use it too.

A combo is one or more modifiers (ctrl, alt, shift, win) plus exactly one key. `parse` turns the text of
`hotkeys.panic` / `hotkeys.reset` into the Windows virtual-key codes the keyboard hook compares against.
"""
from __future__ import annotations

from dataclasses import dataclass

from .config import DEFAULTS

LWIN, RWIN = 0x5B, 0x5C
SHIFT, CTRL, ALT = {0xA0, 0xA1, 0x10}, {0xA2, 0xA3, 0x11}, {0xA4, 0xA5, 0x12}
WIN = {LWIN, RWIN}
MOD_VKS = {"ctrl": CTRL, "alt": ALT, "shift": SHIFT, "win": WIN}
MOD_ORDER = ("ctrl", "alt", "shift", "win")
_MOD_NAMES = {"ctrl": "ctrl", "control": "ctrl", "alt": "alt", "shift": "shift",
              "win": "win", "windows": "win", "super": "win"}

# Ctrl+Pause reaches a keyboard hook as Break (VK_CANCEL, 0x03), not as Pause (0x13): one physical key, two codes.
_KEYS: dict[str, set[int]] = {
    "enter": {0x0D}, "return": {0x0D}, "esc": {0x1B}, "escape": {0x1B}, "space": {0x20}, "tab": {0x09},
    "backspace": {0x08}, "insert": {0x2D}, "ins": {0x2D}, "delete": {0x2E}, "del": {0x2E},
    "home": {0x24}, "end": {0x23}, "pageup": {0x21}, "pgup": {0x21}, "pagedown": {0x22}, "pgdn": {0x22},
    "left": {0x25}, "up": {0x26}, "right": {0x27}, "down": {0x28},
    "pause": {0x13, 0x03}, "break": {0x13, 0x03}, "scrolllock": {0x91}, "printscreen": {0x2C}, "prtsc": {0x2C},
    # media keys (the laptop Fn row): the hook swallows a matched one so the player does not react as well
    "mute": {0xAD}, "volumedown": {0xAE}, "volumeup": {0xAF}, "nexttrack": {0xB0}, "prevtrack": {0xB1},
    "mediastop": {0xB2}, "playpause": {0xB3},
}
MEDIA_VKS = frozenset(range(0xAD, 0xB4))

_DISPLAY = {"control": "Ctrl", "windows": "Win", "esc": "Esc", "escape": "Esc", "ins": "Insert", "del": "Delete",
            "pgup": "PageUp", "pageup": "PageUp", "pgdn": "PageDown", "pagedown": "PageDown",
            "prtsc": "PrintScreen", "printscreen": "PrintScreen", "scrolllock": "ScrollLock",
            "playpause": "Play/Pause", "nexttrack": "NextTrack", "prevtrack": "PrevTrack", "mediastop": "MediaStop",
            "volumeup": "VolumeUp", "volumedown": "VolumeDown"}


@dataclass(frozen=True)
class Combo:
    mods: tuple[str, ...]            # subset of ctrl/alt/shift/win, always in MOD_ORDER
    key: str                         # as written, lower case
    vks: frozenset[int]              # virtual-key codes that count as that key

    @property
    def text(self) -> str:
        return "+".join((*self.mods, self.key))

    def pretty(self) -> str:
        return pretty(self.text)


def key_vks(name: str) -> frozenset[int]:
    if name in _KEYS:
        return frozenset(_KEYS[name])
    if len(name) == 1 and name.isascii() and name.isalnum():
        return frozenset({ord(name.upper())})
    if len(name) > 1 and name[0] == "f" and name[1:].isdigit() and 1 <= int(name[1:]) <= 24:
        return frozenset({0x70 + int(name[1:]) - 1})
    raise ValueError(f"unknown key {name!r}: use a letter, a digit, f1-f24 or one of {', '.join(sorted(_KEYS))}")


def parse(spec) -> Combo:
    """"Ctrl + Alt + Insert" -> Combo. Raises ValueError with a message that says what to fix."""
    text = str(spec or "")
    mods: list[str] = []
    key = ""
    for part in (p.strip().lower() for p in text.split("+")):
        if not part:
            raise ValueError(f"{text!r}: empty part (write it like ctrl+alt+insert)")
        mod = _MOD_NAMES.get(part)
        if mod:
            if mod in mods:
                raise ValueError(f"{text!r}: {mod} appears twice")
            mods.append(mod)
        elif key:
            raise ValueError(f"{text!r}: only one key besides the modifiers ({key!r} and {part!r} were given)")
        else:
            key = part
    if not key:
        raise ValueError(f"{text!r}: there is no key, only modifiers")
    if not mods:
        raise ValueError(f"{text!r}: needs at least one modifier (ctrl, alt, shift or win) so it cannot fire by accident")
    return Combo(tuple(m for m in MOD_ORDER if m in mods), key, key_vks(key))


def check_pair(panic: Combo, reset: Combo) -> None:
    """With the same key, reset must have all of panic's modifiers plus at least one more, or the two would shadow each other."""
    if panic.vks & reset.vks and not set(panic.mods) < set(reset.mods):
        raise ValueError(f"reset ({reset.text}) uses the same key as panic ({panic.text}), so it needs "
                         "all of panic's modifiers plus at least one more")


def resolve(hk_cfg) -> tuple[Combo, Combo, str]:
    """(panic, reset, problem) from the `hotkeys` settings. A setting that does not work falls back to the defaults,
    so there is always a stop key; `problem` says why ("" when everything is fine)."""
    d = DEFAULTS["hotkeys"]
    try:
        panic, reset = parse(getattr(hk_cfg, "panic", d["panic"])), parse(getattr(hk_cfg, "reset", d["reset"]))
        check_pair(panic, reset)
        return panic, reset, ""
    except ValueError as e:
        return parse(d["panic"]), parse(d["reset"]), str(e)


def pretty(spec) -> str:
    """"ctrl+alt+playpause" -> "Ctrl+Alt+Play/Pause". Never raises: it only prettifies the text."""
    out = []
    for part in (p.strip().lower() for p in str(spec or "").split("+")):
        if not part:
            continue
        if part in _DISPLAY:
            out.append(_DISPLAY[part])
        elif len(part) > 1 and part[0] == "f" and part[1:].isdigit():
            out.append(part.upper())
        else:
            out.append(part.capitalize())
    return "+".join(out)
