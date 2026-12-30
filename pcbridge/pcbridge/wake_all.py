"""Wake every registered AI at once.

The owner copies a prompt and chooses agents. Automizer reuses each agent's newest archived conversation when its exact provider URL is available and the chat is idle; otherwise it opens a fresh chat in that agent's bound Chrome profile. A context-limited conversation is left intact and continued in a fresh chat with the archived link/transcript.

Safety rules (all enforced here and covered by tests/test_wake_all.py):
  * A saved chat is resolved by the target agent's provider + bound profile email and an exact provider chat URL.
  * A saved chat is reused only after checking the exact page, composer, blocked-screen state and idle state.
  * Working chats and drafts are never overwritten. Account limits, login and verification screens are hard stops.
  * A provider context limit is not an account limit: the old chat is left intact and a new chat receives its archived link/transcript.
  * A paste/send is attempted only with the verified target window in the foreground; lost focus means skip/report.
  * The owner confirms the list of agents (and sees the prompt) before anything starts, and can stop a run at any time.
  * The prompt goes through the clipboard and the clipboard is put back afterwards.

`plan_wake` and `wake_steps` are pure (no Qt, no Windows calls): `wake_steps` is a generator that yields wait intervals so
the overlay can drive it with a timer and tests can drive it instantly.
"""
from __future__ import annotations

import contextlib
import json
import re
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from . import chrome_profiles, input_lock, limit_switch

PROVIDER_MODE_CHOICES = {
    "claude": {"auto", "low", "medium", "high", "extra", "max"},
    "chatgpt": {"auto", "think", "standard"},
}


def load_mode_preferences(data_dir) -> dict:
    """Read provider defaults and per-agent overrides saved by the Wake Agents dialog."""
    try:
        saved = json.loads((Path(data_dir) / "provider_modes.json").read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return {"claude": "auto", "chatgpt": "auto"}
    defaults = saved.get("defaults") if isinstance(saved, dict) else {}
    agents = saved.get("agents") if isinstance(saved, dict) else {}
    defaults = defaults if isinstance(defaults, dict) else {}
    agents = agents if isinstance(agents, dict) else {}
    modes = {
        provider: str(defaults.get(provider) or "auto").casefold()
        if str(defaults.get(provider) or "auto").casefold() in allowed else "auto"
        for provider, allowed in PROVIDER_MODE_CHOICES.items()
    }
    for username, mode in agents.items():
        if not isinstance(username, str):
            continue
        value = str(mode or "").casefold()
        if value in PROVIDER_MODE_CHOICES["claude"] | PROVIDER_MODE_CHOICES["chatgpt"]:
            modes[username] = value
    return modes

LOAD_WAIT = 7.0           # seconds the new window gets to load when the page cannot be read
RESENDS, RESEND_WAIT = 3, 8.0
READY_WAIT = 90.0         # how long a chat page may take to show its message box
APPEAR_POLLS = 12         # x 0.5 s to wait for the new Chrome window to show up
SECONDS_PER_AGENT = 12    # rough, for the "this will take about" line


def plan_wake(agents, excluded=(), working=()):
    """(targets, skipped) for a list of agent rows from the roster.

    targets: [{username, provider, profile_dir, profile_name, email, url, checked, note}] in name order. `checked` is the default
    state of the tick box: limited agents (until their reset time passes), agents in `working` (chat still replying) and
    profiles on the never-open list start unticked (the owner can tick them).
    skipped: [(username, reason)] for agents that cannot be woken at all (no Chrome profile bound, unknown provider)."""
    skip_dirs = {str(d).casefold() for d in excluded or ()}
    busy = {str(n).casefold() for n in working}
    targets, skipped = [], []
    for a in sorted(agents, key=lambda x: str(x.get("username", "")).casefold()):
        name = str(a.get("username") or "")
        pdir = str(a.get("chrome_profile_dir") or "")
        url = limit_switch.start_page(a.get("provider") or "")
        if not name:
            continue
        if not pdir:
            skipped.append((name, "no Chrome profile set"))
            continue
        if not url:
            skipped.append((name, "unknown provider, no chat page to open"))
            continue
        note = ""
        checked = True
        if a.get("limited") and not a.get("limit_reset_passed"):
            checked, note = False, "reported a usage limit"
        elif name.casefold() in busy or str(a.get("chat_state") or "").casefold() == "replying":
            checked, note = False, "its chat is still replying"
        elif pdir.casefold() in skip_dirs:
            checked, note = False, "profile is on your never-open list"
        targets.append({"username": name, "provider": str(a.get("provider") or ""), "profile_dir": pdir,
                        "profile_name": str(a.get("chrome_profile_name") or pdir), "email": str(a.get("chrome_email") or ""),
                        "url": url, "checked": checked, "note": note})
    return targets, skipped


def saved_chat_url(provider: str, value: str) -> str:
    """Accept only a direct HTTPS conversation URL for this agent's provider."""
    provider_key = str(provider or "").casefold().replace(" ", "")
    try:
        parts = urlsplit(str(value or "").strip())
        host = (parts.hostname or "").casefold()
        if parts.scheme.casefold() != "https" or parts.username or parts.password or parts.port not in (None, 443):
            return ""
        path = parts.path.rstrip("/")
        if provider_key in {"claude", "anthropic"} and host == "claude.ai" and re.fullmatch(r"/chat/[^/]+", path):
            return urlunsplit(("https", host, path, "", ""))
        if provider_key in {"chatgpt", "openai"} and host == "chatgpt.com" and re.fullmatch(r"/c/[^/]+", path):
            return urlunsplit(("https", host, path, "", ""))
    except (TypeError, ValueError):
        return ""
    return ""


def same_chat_url(provider: str, actual: str, expected: str) -> bool:
    """Compare the provider and exact chat path, ignoring harmless query/fragment suffixes."""
    return bool(saved_chat_url(provider, actual) and
                saved_chat_url(provider, actual) == saved_chat_url(provider, expected))


def history_for_targets(data_dir, targets, agents):
    """Return account-scoped saved chat links and transcripts for selected agent targets."""
    from . import watch

    by_name = {str(row.get("username") or "").casefold(): row for row in agents}
    saved_by_agent, context_by_agent = {}, {}
    if not data_dir:
        return saved_by_agent, context_by_agent
    for target in targets:
        username = str(target.get("username") or "")
        agent = by_name.get(username.casefold())
        if not agent:
            continue
        saved = watch.latest_context(data_dir, agent)
        if not saved:
            continue
        url = saved_chat_url(target.get("provider"), saved.get("url"))
        if not url:
            continue
        saved = dict(saved)
        saved["url"] = url
        saved_by_agent[username] = saved
        if str(saved.get("context") or "").strip():
            context_by_agent[username] = saved
    return saved_by_agent, context_by_agent


def _continuation_message(message, saved, selected_context):
    """On a fresh chat, always carry the prior link and include its transcript when selected."""
    saved = saved or {}
    selected_context = selected_context or {}
    url = str(saved.get("url") or selected_context.get("url") or "")
    transcript = str(selected_context.get("context") or "")
    title = str(selected_context.get("title") or saved.get("title") or url)
    if not url and not transcript:
        return message
    detail = f"Previous chat: {title}\nLink: {url}"
    if transcript:
        detail += f"\n\n{transcript}"
    return (message + "\n\n--- CONTINUATION CONTEXT FROM YOUR PREVIOUS CHAT ---\n" + detail +
            "\n--- END PREVIOUS CHAT CONTEXT ---\nContinue from this context, preserving decisions and unfinished work.")


def prompt_for(prompt: str, username: str) -> str:
    """The prompt for one agent: `{agent}` in the text becomes that agent's username."""
    return prompt.replace("{agent}", username)


def estimate_seconds(count: int) -> int:
    return int(count) * SECONDS_PER_AGENT


def is_new_chat(url) -> bool:
    """True for a provider's empty new-chat page (the only kind of page a wake may type into)."""
    path = str(url).split("://", 1)[-1].split("?")[0].split("#")[0].rstrip("/")
    return path in {page.split("://", 1)[-1].rstrip("/") for page in limit_switch.START_PAGES.values()}


def _squash(text) -> str:
    return "".join(str(text).split()).casefold()


def _send_checked(ops, hwnd, box, text, should_stop=lambda: False):
    """Paste `text` into the chat box of window `hwnd` and press Enter, checking each step. Returns the outcome."""
    mark = _squash(text)[:40]
    for attempt in range(3):
        box = ops.composer(hwnd) or box
        if mark in _squash(ops.box_text(box)):
            break
        had_send = ops.send_ready(hwnd)          # a long paste can become an attachment: the Send button then appears
        if had_send and not attempt:
            return "its chat box already holds an unsent draft; nothing was pasted"
        if not ops.foreground(hwnd):
            return "could not bring its window to the front; nothing was pasted"
        ops.focus_box(box)
        ops.set_clipboard(text)
        yield 0.4
        if ops.foreground_window() != hwnd:
            return "focus moved to another window; nothing was pasted"
        ops.paste()
        yield 1.5
        box = ops.composer(hwnd) or box
        if mark in _squash(ops.box_text(box)) or (not had_send and ops.send_ready(hwnd)):
            break
        yield 2.0                                # the page was not ready for typing yet
    else:
        return "the text did not reach the chat box after 3 tries"
    from .automation import load_modes
    for _ in range(3 if load_modes()["extra_enter"] else 2):
        if ops.foreground_window() != hwnd:
            return "pasted, but focus moved before Enter; press Enter in its window yourself"
        ops.enter()
        unread = False
        for _ in range(8):
            yield 1.0
            now = ops.composer(hwnd)
            unread = now is None
            if not unread and mark not in _squash(ops.box_text(now)) and not ops.send_ready(hwnd):
                return "started"
        if unread:                               # never guess, and never send again blind
            return "not sure it was sent: the page could not be read after Enter; check its window before waking again"
    if load_modes()["resend"]:
        return (yield from _resend(ops, hwnd, mark, should_stop))
    return "pasted, but it did not send; press Send in its window"


def _resend(ops, hwnd, mark, should_stop):
    """Press Enter again, at most RESENDS times, only while our text is provably still in the box."""
    blocked = getattr(ops, "blocked", None)
    for _ in range(RESENDS):
        yield RESEND_WAIT
        if should_stop():
            return "not resent: stopped"
        why = blocked(hwnd) if blocked else ""
        if why:
            return f"not resent: the page shows a {why} screen"
        now = ops.composer(hwnd)
        if now is None:
            return "not sure it was sent: the page could not be read; check its window before waking again"
        if mark not in _squash(ops.box_text(now)):
            if ops.send_ready(hwnd):
                return "not resent: the chat box changed; check its window"
            return "started"
        if ops.foreground_window() != hwnd:
            return "pasted, but focus moved before Enter; press Enter in its window yourself"
        ops.enter()
        yield 2.0
        now = ops.composer(hwnd)
        if now is not None and mark not in _squash(ops.box_text(now)) and not ops.send_ready(hwnd):
            return "started"
    return f"pasted, but it did not send after {RESENDS} more tries; press Send in its window"


def wake_steps(targets, prompt, ops, results, load_wait=LOAD_WAIT, should_stop=lambda: False, ready_wait=READY_WAIT,
               context_by_agent=None, mode_by_agent=None, saved_chat_by_agent=None):
    """Generator that wakes `targets` one after another. Appends (username, outcome) to `results`.

    `ops` provides: chrome_windows() -> set of hwnds, launch(profile_dir, url), pick_new(new_hwnds) -> hwnd,
    foreground(hwnd) -> bool, foreground_window() -> hwnd, set_clipboard(text), paste(), enter().
    Optional, to wait for slow pages and check the result: composer(hwnd) -> box or None, box_text(box) -> str,
    focus_box(box), send_ready(hwnd) -> bool, page_url(hwnd) -> str, close_popup(hwnd), and lock() -> a context
    manager giving False when something else is using the keyboard and mouse, and working_windows() -> [(hwnd, window
    name)] of chats still writing: an agent whose profile has one is left alone."""
    lock = getattr(ops, "lock", None)
    with lock() if lock else contextlib.nullcontext(True) as mine:
        if not mine:
            results.extend((t["username"], input_lock.BUSY) for t in targets)
            return
        yield from _wake_each(targets, prompt, ops, results, should_stop, ready_wait,
                              context_by_agent or {}, mode_by_agent or {}, saved_chat_by_agent or {})


def _open_chat_route(ops, target, url, saved, should_stop, ready_wait):
    """Find an already-open exact saved chat or open its URL, then verify its composer is idle."""
    page_url = getattr(ops, "page_url", None)
    composer = getattr(ops, "composer", None)
    if not callable(composer):
        return None, None, "UI Automation is unavailable"
    if not callable(page_url):
        # Compatibility for older test doubles/backends without URL inspection. The real WindowsOps
        # always exposes page_url, so production saved-chat reuse remains exact-URL checked.
        before = ops.chrome_windows()
        try:
            ops.launch(target["profile_dir"], url)
        except Exception as exc:
            return None, None, f"could not open Chrome: {type(exc).__name__}: {exc}"
        hwnd = None
        for _ in range(APPEAR_POLLS):
            yield 0.5
            if should_stop():
                return None, None, "stopped"
            new = ops.chrome_windows() - before
            if new:
                hwnd = ops.pick_new(new)
                break
        if not hwnd:
            return None, None, "its Chrome window did not appear"
        close_popup = getattr(ops, "close_popup", None)
        waited = 0.0
        while waited <= ready_wait:
            if should_stop():
                return None, None, "stopped"
            if close_popup:
                close_popup(hwnd)
            box = composer(hwnd)
            if box is not None:
                if ops.send_ready(hwnd):
                    return hwnd, None, "unsent draft"
                return hwnd, box, ""
            yield 0.5
            waited += 0.5
        return hwnd, None, f"no verified composer after {int(ready_wait)} s"

    hwnd = None
    if saved:
        finder = getattr(ops, "find_chat", None)
        if callable(finder):
            hwnd = finder(target.get("profile_name", ""), url)

    if hwnd is None:
        before = ops.chrome_windows()
        try:
            ops.launch(target["profile_dir"], url)
        except Exception as exc:
            return None, None, f"could not open Chrome: {type(exc).__name__}: {exc}"
        appeared = False
        for _ in range(APPEAR_POLLS):
            yield 0.5
            if should_stop():
                return None, None, "stopped"
            new = ops.chrome_windows() - before
            if new:
                hwnd = ops.pick_new(new)
                appeared = True
                break
        if not appeared:
            return None, None, "its Chrome window did not appear"

    close_popup = getattr(ops, "close_popup", None)
    blocked = getattr(ops, "blocked", None)
    chat_state = getattr(ops, "chat_state", None)
    waited = 0.0
    while waited <= ready_wait:
        if should_stop():
            return None, None, "stopped"
        current = page_url(hwnd)
        expected = same_chat_url(target.get("provider"), current, url) if saved else is_new_chat(current)
        if expected:
            reason = blocked(hwnd) if callable(blocked) else ""
            if reason:
                return hwnd, None, reason
            state = str(chat_state(hwnd) if callable(chat_state) else "").casefold()
            if state == "context_limit screen":
                return hwnd, None, "context_limit"
            if state and state != "idle":
                return hwnd, None, state
            box = composer(hwnd)
            if box is not None:
                if ops.send_ready(hwnd):
                    return hwnd, None, "unsent draft"
                if close_popup:
                    close_popup(hwnd)
                # Re-read the URL after closing harmless popups and before any prompt is sent.
                current = page_url(hwnd)
                if saved and not same_chat_url(target.get("provider"), current, url):
                    return hwnd, None, "saved chat URL changed while it was being prepared"
                if not saved and not is_new_chat(current):
                    return hwnd, None, "new-chat URL changed while it was being prepared"
                return hwnd, box, ""
        yield 0.5
        waited += 0.5
    return hwnd, None, (f"no saved conversation with an idle composer after {int(ready_wait)} s" if saved else
                         f"no new-chat page with an idle composer after {int(ready_wait)} s")


def _wake_each(targets, prompt, ops, results, should_stop, ready_wait, context_by_agent=None,
               mode_by_agent=None, saved_chat_by_agent=None):
    context_by_agent = context_by_agent or {}
    saved_chat_by_agent = saved_chat_by_agent or {}
    mode_by_agent = mode_by_agent or {}
    queue = list(targets)
    # Check once before opening anything. An active tab in the bound profile means the agent is busy.
    look = getattr(ops, "working_windows", None)
    busy = look() if look else []
    for index, target in enumerate(queue):
        name = target["username"]
        if should_stop():
            results.extend((item["username"], "not started (stopped)") for item in queue[index:])
            return
        if chrome_profiles.windows_in_profile(busy, {"name": target.get("profile_name", "")}):
            results.append((name, "a chat in its Chrome profile is still working; not woken"))
            continue

        saved = saved_chat_by_agent.get(name) or context_by_agent.get(name) or {}
        resume_url = saved_chat_url(target.get("provider"), saved.get("url"))
        requested_mode = mode_by_agent.get(name)
        if requested_mode is None:
            requested_mode = mode_by_agent.get(str(target.get("provider") or "").casefold(), "auto")
        explicit_mode = str(requested_mode or "auto").casefold() not in {"", "auto", "default"}
        # Provider mode controls are only positioned/verified on the fresh-chat layout.
        if explicit_mode:
            resume_url = ""

        use_saved = bool(resume_url and callable(getattr(ops, "composer", None)))
        if use_saved:
            hwnd, box, why = yield from _open_chat_route(
                ops, target, resume_url, True, should_stop, ready_wait
            )
            if why == "context_limit":
                # ChatGPT cannot continue once this conversation's context is exhausted.
                # Keep the old chat and start a new one with its archived context/link.
                use_saved = False
            elif why:
                results.append((name, f"saved chat not reused: {why}; nothing was sent"))
                continue
            elif box is None:
                results.append((name, "saved chat could not be verified; nothing was sent"))
                continue

        if not use_saved:
            if not callable(getattr(ops, "composer", None)):
                # Compatibility path for fixed-wait backends and tests without UI Automation.
                before = ops.chrome_windows()
                try:
                    ops.launch(target["profile_dir"], target["url"])
                except Exception as exc:
                    results.append((name, f"could not open Chrome: {exc}"))
                    continue
                hwnd = None
                for _ in range(APPEAR_POLLS):
                    yield 0.5
                    new = ops.chrome_windows() - before
                    if new:
                        hwnd = ops.pick_new(new)
                        break
                if not hwnd:
                    results.append((name, "its Chrome window did not appear; nothing was pasted"))
                    continue
                yield LOAD_WAIT
                if should_stop():
                    results.extend((item["username"], "not started (stopped)") for item in queue[index:])
                    return
                if not ops.foreground(hwnd):
                    results.append((name, "could not bring its window to the front; nothing was pasted"))
                    continue
                mode_result = _apply_requested_mode(ops, hwnd, target, mode_by_agent)
                if mode_result:
                    results.append((name, mode_result))
                    continue
                message = _continuation_message(prompt_for(prompt, name), saved, context_by_agent.get(name))
                ops.set_clipboard(message)
                yield 0.3
                if ops.foreground_window() != hwnd:
                    results.append((name, "focus moved to another window; nothing was pasted"))
                    continue
                ops.paste()
                yield 1.0
                if ops.foreground_window() != hwnd:
                    results.append((name, "pasted, but focus moved before Enter; press Enter in its window yourself"))
                    continue
                ops.enter()
                results.append((name, "started"))
                yield 2.0
                continue

            hwnd, box, why = yield from _open_chat_route(
                ops, target, target["url"], False, should_stop, ready_wait
            )
            if why or box is None:
                results.append((name, f"new chat not ready: {why or 'no verified composer'}; nothing was sent"))
                continue
            yield 1.5

        if should_stop():
            results.extend((item["username"], "not started (stopped)") for item in queue[index:])
            return
        if ops.foreground_window() != hwnd and not ops.foreground(hwnd):
            results.append((name, "could not bring its verified chat window to the front; nothing was sent"))
            continue
        if not use_saved:
            mode_result = _apply_requested_mode(ops, hwnd, target, mode_by_agent)
            if mode_result:
                results.append((name, mode_result))
                continue
        message = prompt_for(prompt, name)
        if not use_saved:
            message = _continuation_message(message, saved, context_by_agent.get(name))
        outcome = yield from _send_checked(ops, hwnd, box, message, should_stop)
        results.append((name, outcome))
        yield 2.0


def _apply_requested_mode(ops, hwnd, target, mode_by_agent):
    """Apply an explicit provider mode before sending; Auto leaves the provider default untouched.

    `ops.select_mode(hwnd, provider, mode)` must return True only after the live UI confirms the
    requested selection. Missing or unverified controls fail closed: no prompt is sent.
    """
    username = str(target.get("username") or "")
    provider = str(target.get("provider") or "")
    requested = mode_by_agent.get(username)
    if requested is None:
        requested = mode_by_agent.get(provider.casefold(), "auto")
    requested = str(requested or "auto").strip()
    if requested.casefold() in {"", "auto", "default"}:
        return ""
    selector = getattr(ops, "select_mode", None)
    if selector is None:
        return f"requested mode {requested!r} is unsupported; nothing was sent (choose Auto to continue)"
    try:
        selected = selector(hwnd, provider, requested)
    except Exception as exc:
        return f"could not verify requested mode {requested!r}: {type(exc).__name__}; nothing was sent (choose Auto to continue)"
    if selected is True:
        return ""
    detail = str(selected).strip() if selected else "provider control was not found or selection was not confirmed"
    return f"requested mode {requested!r} not applied: {detail}; nothing was sent (choose Auto to continue)"


def summary(results) -> str:
    """Plain-text report of a run for the owner."""
    if not results:
        return "Nothing was started."
    started = [n for n, r in results if r == "started"]
    lines = [f"Started {len(started)} of {len(results)} agent(s)." if started else "No agent was started."]
    lines += [f"  {n}: {r}" for n, r in results if r != "started"]
    return "\n".join(lines)


class WindowsOps:
    """The real thing: Chrome launch plus window focus and keys through user32 (Windows only)."""

    def __init__(self, set_clipboard):
        from .backends import winapi
        self._w = winapi
        self._set_clipboard = set_clipboard           # Qt clipboard setter, called from the main thread
        self.changed_clipboard = False
        self.lock = input_lock.held
        self.com = contextlib.nullcontext
        self.chrome = None
        try:
            from .automation import Chrome
            chrome = Chrome()
        except Exception:
            return                                    # no UI Automation: the fixed wait is used instead
        self.chrome = chrome
        self.com, self.composer, self.box_text, self.focus_box = chrome.com, chrome.composer, chrome.text, chrome.focus
        self.page_url, self.close_popup = chrome.page_url, chrome.close_popup
        self.blocked = lambda hwnd: next(filter(None, (chrome.blocked(d, u) for d, u in chrome.documents(hwnd))), "")
        self.send_ready = lambda hwnd: chrome.send_button(hwnd) is not None
        from . import chats
        self.working_windows = lambda: chats.working_windows(chrome, self.chrome_windows())

    def find_chat(self, profile_name, url):
        """Find the exact saved conversation in the exact Chrome profile, without changing focus."""
        for hwnd in sorted(self.chrome_windows()):
            window = self.chrome.window_name(hwnd)
            if not chrome_profiles.windows_in_profile([(hwnd, window)], {"name": str(profile_name or "")}):
                continue
            pages = self.chrome.documents(hwnd)
            if any(same_chat_url("claude" if "claude.ai" in page_url else "chatgpt", page_url, url)
                   for _, page_url in pages):
                return hwnd
        return None

    def chat_state(self, hwnd):
        """State of the visible provider tab; anything other than idle is unsafe to reuse."""
        from . import chats
        pages = self.chrome.documents(hwnd)
        if len(pages) != 1:
            return "unreadable"
        doc, page_url = pages[0]
        return chats.state_of(self.chrome, doc, page_url)

    def chrome_windows(self):
        return {info[0] for info in self._w.enum_windows() if info[2] == "Chrome_WidgetWin_1"}

    def launch(self, profile_dir, url):
        exe = limit_switch.find_chrome()
        if not exe:
            raise RuntimeError("Chrome was not found")
        limit_switch.launch_window(exe, profile_dir, url)

    def pick_new(self, new):
        fg = self._w.foreground_handle()
        return fg if fg in new else sorted(new)[-1]

    def foreground(self, hwnd):
        for _ in range(3):
            try:
                self._w.focus(hwnd)
            except Exception:
                return False
            if self._w.foreground_handle() == hwnd:
                return True
        return False

    def foreground_window(self):
        return self._w.foreground_handle()

    def set_clipboard(self, text):
        self.changed_clipboard = True
        self._set_clipboard(text)

    def _combo(self, *vks):
        w = self._w
        down = [w._key(vk=v) for v in vks]
        up = [w._key(vk=v, flags=w.KEYEVENTF_KEYUP) for v in reversed(vks)]
        w._send(down + up)

    def paste(self):
        self._combo(0x11, 0x56)       # Ctrl+V

    def enter(self):
        self._combo(0x0D)

    def select_mode(self, hwnd, provider, mode):
        """Select and verify a provider mode on the new chat before the wake prompt is sent.

        Claude's page exposes Effort in its model popover but not through UIA's control tree.
        Use the live model button bounds plus the new-chat popover layout, then verify the
        resulting accessible model label. ChatGPT exposes Think as a UIA toggle with a
        readable ToggleState. Unknown layouts and unverified selections fail closed.
        """
        chrome = self.chrome
        if chrome is None or not hasattr(self, "composer"):
            return "UI Automation is unavailable"
        if self.foreground_window() != hwnd:
            return "target window is not in the foreground"
        docs = chrome.documents(hwnd)
        if len(docs) != 1:
            return "could not identify exactly one provider page"
        doc, url = docs[0]
        if not is_new_chat(url):
            return "mode selection is restricted to a newly opened chat"
        why = chrome.blocked(doc, url)
        if why:
            return f"provider page shows a {why} screen"
        if self.composer(hwnd) is None:
            return "new-chat composer is not ready"

        from .automation import click, physical_pixels, refusal
        physical_pixels()

        def visible_click(x, y):
            left, top, right, bottom = chrome.area(doc)
            x, y = int(x), int(y)
            if not (left <= x < right and top <= y < bottom):
                return "provider control is outside the visible chat page"
            if self.foreground_window() != hwnd:
                return "focus moved before the provider control could be clicked"
            blocked = refusal(chrome, x, y)
            if blocked:
                return blocked
            click(x, y)
            time.sleep(0.25)
            if self.foreground_window() != hwnd:
                return "focus moved during provider mode selection"
            return ""

        provider_key = str(provider or "").strip().casefold().replace(" ", "")
        requested = str(mode or "").strip().casefold()

        if provider_key in {"claude", "anthropic"}:
            if requested not in {"low", "medium", "high", "extra", "max"}:
                return f"unsupported Claude effort {mode!r}"
            def model_button():
                found = [(e, n) for e, n, enabled in chrome.buttons(doc)
                         if enabled and n.startswith("model:")]
                return found[0] if len(found) == 1 else (None, "")
            button, label = model_button()
            if button is None:
                return "Claude model/effort control is not uniquely available"
            if "sonnet 5.6" not in label:
                return f"Claude effort menu layout is unverified for {label!r}"
            current = re.search(r"\b(low|medium|high|extra|max)\s*$", label)
            if current and current.group(1) == requested:
                return True

            rect = button.CurrentBoundingRectangle
            problem = visible_click((rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2)
            if problem:
                return problem
            left, top, right, bottom = chrome.area(doc)
            width, height = right - left, bottom - top
            if width < 1200 or height < 850:
                return "Claude effort popover is not verified at this viewport size"
            # On the new-chat layout the model popover is below the composer:
            # Effort is the bottom row; the submenu opens to its right.
            problem = visible_click(left + 0.625 * width, top + 0.83 * height)
            if problem:
                return problem
            option_y = {"low": 0.685, "medium": 0.722, "high": 0.758, "extra": 0.792, "max": 0.83}[requested]
            problem = visible_click(left + 0.80 * width, top + option_y * height)
            if problem:
                return problem
            deadline = time.monotonic() + 1.5
            expected = f"model: sonnet 5.6 {requested}"
            while time.monotonic() < deadline:
                _button, observed = model_button()
                if observed == expected:
                    return True
                time.sleep(0.1)
            _button, observed = model_button()
            return f"Claude did not confirm {requested!r} effort (now shows {observed or 'no model label'})"

        if provider_key in {"chatgpt", "openai"}:
            if requested not in {"think", "standard", "off", "normal"}:
                return f"unsupported ChatGPT reasoning mode {mode!r}"
            target_state = 1 if requested == "think" else 0
            controls = [(e, n) for e, n, enabled in chrome.buttons(doc) if enabled and n == "think"]
            if len(controls) != 1:
                return "ChatGPT Think toggle is not uniquely available"
            button, _ = controls[0]
            try:
                state = int(button.GetCurrentPropertyValue(30086))  # UIA_ToggleStatePropertyId
            except Exception:
                return "ChatGPT Think toggle state cannot be read"
            if state not in (0, 1):
                return "ChatGPT Think toggle state is unknown"
            if state == target_state:
                return True
            rect = button.CurrentBoundingRectangle
            problem = visible_click((rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2)
            if problem:
                return problem
            deadline = time.monotonic() + 1.5
            while time.monotonic() < deadline:
                controls = [(e, n) for e, n, enabled in chrome.buttons(doc) if enabled and n == "think"]
                if len(controls) == 1:
                    try:
                        if int(controls[0][0].GetCurrentPropertyValue(30086)) == target_state:
                            return True
                    except Exception:
                        pass
                time.sleep(0.1)
            return "ChatGPT did not confirm the requested Think toggle state"

        return f"provider {provider!r} has no verified mode selector"


def run(targets, prompt, results, should_stop=lambda: False, mode_by_agent=None, context_by_agent=None, saved_chat_by_agent=None):
    """Wake `targets` from a background thread (phone server, MCP tool). The clipboard is put back afterwards."""
    import pyperclip
    before = pyperclip.paste()
    ops = WindowsOps(pyperclip.copy)
    try:
        with ops.com():
            for delay in wake_steps(targets, prompt, ops, results, should_stop=should_stop,
                                    mode_by_agent=mode_by_agent, context_by_agent=context_by_agent,
                                    saved_chat_by_agent=saved_chat_by_agent):
                time.sleep(delay)
    finally:
        if ops.changed_clipboard:            # a run that found the keyboard busy must not touch it
            pyperclip.copy(before)


class Runner:
    """This process's one background wake run, shared by the wake_agents tool and the owner's chat commands."""

    def __init__(self):
        self.results: list = []
        self.total = 0
        self.thread = None
        self.cancel = threading.Event()

    def busy(self) -> bool:
        return bool(self.thread and self.thread.is_alive())

    def start(self, targets, message, stopped=lambda: False, on_done=None, mode_by_agent=None,
              context_by_agent=None, saved_chat_by_agent=None) -> bool:
        """Wake `targets` in the background. False when a run is already going. `on_done(summary)` is called at the end."""
        if self.busy():
            return False
        self.cancel.clear()
        results = self.results = []
        self.total = len(targets)

        def work():
            try:
                stop = lambda: self.cancel.is_set() or stopped()
                run(targets, message, results, should_stop=stop, mode_by_agent=mode_by_agent,
                    context_by_agent=context_by_agent, saved_chat_by_agent=saved_chat_by_agent)
            except Exception as exc:
                results.append(("automizer", f"the run stopped: {type(exc).__name__}: {exc}"[:200]))
            if on_done:
                on_done(summary(results))

        self.thread = threading.Thread(target=work, daemon=True)
        self.thread.start()
        return True

    def stop(self) -> bool:
        """Agents not reached yet are skipped. False when nothing is running."""
        if not self.busy():
            return False
        self.cancel.set()
        return True

    def report(self) -> str:
        done = "\n".join(f"{name}: {outcome}" for name, outcome in self.results)
        return f"{'Running' if self.busy() else 'Finished'}: {len(self.results)} of {self.total} done.\n{done}".strip()


def send_to(hwnd, text) -> str:
    """Type `text` into the chat already open in window `hwnd` and send it (used to nudge a chat that stopped)."""
    with input_lock.held() as mine:
        if not mine:
            return input_lock.BUSY
        import pyperclip
        before = pyperclip.paste()
        ops = WindowsOps(pyperclip.copy)
        if not getattr(ops, "composer", None):
            return "the page cannot be read"
        box = ops.composer(hwnd)
        if box is None:
            return "no chat box found"
        steps = _send_checked(ops, hwnd, box, text)
        try:
            while True:
                time.sleep(next(steps))
        except StopIteration as done:
            return done.value
        finally:
            pyperclip.copy(before)
