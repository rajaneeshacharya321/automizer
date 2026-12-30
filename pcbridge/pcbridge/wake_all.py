"""Wake every registered AI at once.

The owner copies a prompt, clicks "Wake all agents" in the chat window, and for each chosen agent Automizer opens a NEW Chrome
window in that agent's bound profile on its provider's start page, pastes the prompt and presses Enter.

Safety rules (all enforced here and covered by tests/test_wake_all.py):
  * It only OPENS windows. It never closes, moves or types into a window it did not just open.
  * Nothing is pasted unless the window it just opened was found AND is the foreground window right before Ctrl+V.
    A missed window or lost focus means that agent is skipped and reported, never pasted blindly into something else.
  * The owner confirms the list of agents (and sees the prompt) before anything starts, and can stop a run at any time.
  * The prompt goes through the clipboard and the clipboard is put back to the prompt afterwards.

`plan_wake` and `wake_steps` are pure (no Qt, no Windows calls): `wake_steps` is a generator that does one action per step and
yields how many seconds to wait before the next one, so the overlay can drive it with a timer and tests can drive it instantly.

Slow pages: when `ops` can see the page (UI Automation, see automation.Chrome) the run waits until the chat box exists,
checks that the text arrived in it and that it was sent, and retries instead of pasting into a half-loaded page.
"""
from __future__ import annotations

import contextlib
import threading
import time

from . import chrome_profiles, input_lock, limit_switch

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
        elif name.casefold() in busy:
            checked, note = False, "its chat is still replying"
        elif pdir.casefold() in skip_dirs:
            checked, note = False, "profile is on your never-open list"
        targets.append({"username": name, "provider": str(a.get("provider") or ""), "profile_dir": pdir,
                        "profile_name": str(a.get("chrome_profile_name") or pdir), "email": str(a.get("chrome_email") or ""),
                        "url": url, "checked": checked, "note": note})
    return targets, skipped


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
               context_by_agent=None, mode_by_agent=None):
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
        yield from _wake_each(targets, prompt, ops, results, load_wait, should_stop, ready_wait,
                              context_by_agent or {}, mode_by_agent or {})


def _wake_each(targets, prompt, ops, results, load_wait, should_stop, ready_wait, context_by_agent=None,
               mode_by_agent=None):
    context_by_agent = context_by_agent or {}
    mode_by_agent = mode_by_agent or {}
    queue = list(targets)
    # Looked at once, before anything is opened: chats this run starts must not block agents sharing a profile.
    look = getattr(ops, "working_windows", None)
    busy = look() if look else []
    for index, t in enumerate(queue):
        name = t["username"]
        if should_stop():
            results.extend((x["username"], "not started (stopped)") for x in queue[index:])
            return
        if chrome_profiles.windows_in_profile(busy, {"name": t.get("profile_name", "")}):
            results.append((name, "a chat in its Chrome profile is still working; not woken"))
            continue
        before = ops.chrome_windows()
        try:
            ops.launch(t["profile_dir"], t["url"])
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
        if getattr(ops, "composer", None):
            page_url, close_popup = getattr(ops, "page_url", None), getattr(ops, "close_popup", None)
            box, waited = None, 0.0
            while box is None and waited < ready_wait:
                yield 1.0
                waited += 1.0
                if should_stop():
                    results.extend((x["username"], "not started (stopped)") for x in queue[index:])
                    return
                # Chrome may also bring back old windows, so take the new window that shows a new-chat page.
                for candidate in sorted(ops.chrome_windows() - before):
                    if page_url and not is_new_chat(page_url(candidate)):
                        continue
                    if close_popup:
                        close_popup(candidate)
                    box = ops.composer(candidate)
                    if box is not None:
                        hwnd = candidate
                        break
            if box is None:
                results.append((name, f"no new-chat page with a message box after {int(ready_wait)} s (not loaded, signed "
                                      "out or blocked by a popup); nothing was pasted"))
                continue
            yield 1.5                            # the box exists; let the page's scripts finish wiring it up
            mode_result = _apply_requested_mode(ops, hwnd, t, mode_by_agent)
            if mode_result:
                results.append((name, mode_result))
                continue
            if close_popup:
                close_popup(hwnd)                # some popups only appear once the page has settled
            if page_url and not is_new_chat(page_url(hwnd)):
                results.append((name, "its window left the new-chat page; nothing was pasted"))
                continue
            message = prompt_for(prompt, name)
            context = context_by_agent.get(name) or {}
            if context.get("context"):
                message += ("\n\n--- CONTINUATION CONTEXT FROM YOUR PREVIOUS CHAT ---\n"
                            f"Previous chat: {context.get('title') or context.get('url', '')}\n"
                            f"Link: {context.get('url', '')}\n\n{context['context']}\n"
                            "--- END PREVIOUS CHAT CONTEXT ---\n"
                            "Continue from this context, preserving decisions and unfinished work.")
            results.append((name, (yield from _send_checked(ops, hwnd, box, message, should_stop))))
            yield 2.0
            continue
        yield load_wait
        if should_stop():
            results.extend((x["username"], "not started (stopped)") for x in queue[index:])
            return
        if not ops.foreground(hwnd):
            results.append((name, "could not bring its window to the front; nothing was pasted"))
            continue
        mode_result = _apply_requested_mode(ops, hwnd, t, mode_by_agent)
        if mode_result:
            results.append((name, mode_result))
            continue
        message = prompt_for(prompt, name)
        context = context_by_agent.get(name) or {}
        if context.get("context"):
            message += ("\n\n--- CONTINUATION CONTEXT FROM YOUR PREVIOUS CHAT ---\n"
                        f"Previous chat: {context.get('title') or context.get('url', '')}\n"
                        f"Link: {context.get('url', '')}\n\n{context['context']}\n"
                        "--- END PREVIOUS CHAT CONTEXT ---\n"
                        "Continue from this context, preserving decisions and unfinished work.")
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
        try:
            from .automation import Chrome
            chrome = Chrome()
        except Exception:
            return                                    # no UI Automation: the fixed wait is used instead
        self.com, self.composer, self.box_text, self.focus_box = chrome.com, chrome.composer, chrome.text, chrome.focus
        self.page_url, self.close_popup = chrome.page_url, chrome.close_popup
        self.blocked = lambda hwnd: next(filter(None, (chrome.blocked(d, u) for d, u in chrome.documents(hwnd))), "")
        self.send_ready = lambda hwnd: chrome.send_button(hwnd) is not None
        from . import chats
        self.working_windows = lambda: chats.working_windows(chrome, self.chrome_windows())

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


def run(targets, prompt, results, should_stop=lambda: False, mode_by_agent=None):
    """Wake `targets` from a background thread (phone server, MCP tool). The clipboard is put back afterwards."""
    import pyperclip
    before = pyperclip.paste()
    ops = WindowsOps(pyperclip.copy)
    try:
        with ops.com():
            for delay in wake_steps(targets, prompt, ops, results, should_stop=should_stop,
                                    mode_by_agent=mode_by_agent):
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

    def start(self, targets, message, stopped=lambda: False, on_done=None, mode_by_agent=None) -> bool:
        """Wake `targets` in the background. False when a run is already going. `on_done(summary)` is called at the end."""
        if self.busy():
            return False
        self.cancel.clear()
        results = self.results = []
        self.total = len(targets)

        def work():
            try:
                stop = lambda: self.cancel.is_set() or stopped()
                if mode_by_agent is None:
                    run(targets, message, results, should_stop=stop)
                else:
                    run(targets, message, results, should_stop=stop, mode_by_agent=mode_by_agent)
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
