"""Read-only look at the open AI chat pages: what Automizer can see through UI Automation.

    .venv\\Scripts\\python.exe scripts\\wake_probe.py

It types and clicks nothing. It prints no chat text and no chat titles: only the profile name, the page address, the
chat box, and buttons whose names are on a fixed word list.
"""
from __future__ import annotations

import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pcbridge import automation as a  # noqa: E402
from pcbridge import chrome_profiles  # noqa: E402
from pcbridge.backends import winapi  # noqa: E402

WORDS = re.compile(r"\b(send|stop|continue|retry|new chat|close|dismiss|got it|not now|maybe later|no thanks|skip|"
                   r"allow|approve|upgrade)\b", re.I)
NOTICE = re.compile(r"usage limit|message limit|out of (free )?messages|limit (will )?reset|verify (that )?you|"
                    r"are you human|captcha|log ?in to|sign in to|taking longer|something went wrong", re.I)


def short(name) -> str:
    return " ".join(str(name or "").split())[:48]


def page_report(chrome, doc, url) -> None:
    kind = "open chat" if a.on_page(url, a.CHAT_PAGES) else "new chat or other page"
    print(f"  page: {url.split('?')[0].split('#')[0]}  ({kind})")
    edits = chrome.find(doc, a.CONTROL_TYPE, a.EDIT)
    other = 0
    for e in edits:
        name, ident = e.CurrentName or "", e.CurrentAutomationId or ""
        if a.COMPOSER.search(name) or ident == "prompt-textarea":
            text = chrome.text(e)
            print(f"    text box: name={short(name)!r} id={ident!r} enabled={bool(e.CurrentIsEnabled)} "
                  f"characters in it={len(text.strip())}")
        else:
            other += 1
    print(f"    other text boxes: {other}")
    buttons = chrome.buttons(doc)
    seen: dict = {}
    for _, name, enabled in buttons:
        if len(name) <= 40 and WORDS.search(name):
            key = (name, enabled)
            seen[key] = seen.get(key, 0) + 1
    listed = ", ".join(f"'{n}'{'' if e else ' (off)'}{f' x{c}' if c > 1 else ''}" for (n, e), c in seen.items())
    print(f"    buttons: {len(buttons)} in all; of interest: {listed or 'none'}")
    dialogs = chrome.dialogs(doc)
    print(f"    dialogs: {len(dialogs)}")
    for dialog in dialogs:
        names = ", ".join(repr(short(n)) for _, n, _ in chrome.buttons(dialog) if n)
        print(f"      {short(dialog.CurrentName)!r} buttons: {names or 'none'}; "
              f"safe to close: {a.safe_to_close(chrome.words(dialog))}")
    notices = set()
    for t in chrome.find(doc, a.CONTROL_TYPE, a.TEXT_TYPE):
        words = t.CurrentName or ""
        if len(words) < 200:
            match = NOTICE.search(words)
            if match:
                notices.add(match.group(0).lower())
    print(f"    notice words (may come from chat text): {', '.join(sorted(notices)) or 'none'}")


def main() -> int:
    chrome = a.Chrome()
    windows = [w for w in winapi.enum_windows() if w[2] == "Chrome_WidgetWin_1"]
    with chrome.com():
        for w in windows:
            chrome.documents(w[0])                  # the first look switches Chrome's accessibility on
        time.sleep(2)
        for number, (hwnd, _, _, minimized, _) in enumerate(windows, 1):
            started = time.time()
            profile = chrome_profiles.profile_from_window_name(chrome.window_name(hwnd))
            pages = chrome.documents(hwnd)
            if profile is None and not pages:
                continue                            # another app built on Chromium, with no AI page
            owner = "another app" if profile is None else f"Chrome, profile '{profile or '(only one)'}'"
            print(f"window {number}: {owner}{', minimized' if minimized else ''}")
            if not pages:
                print("  no AI page on its visible tab")
            for doc, url in pages:
                try:
                    page_report(chrome, doc, url)
                except Exception as exc:
                    print(f"  could not read the page: {type(exc).__name__}: {exc}"[:200])
            print(f"  read in {time.time() - started:.1f} s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
