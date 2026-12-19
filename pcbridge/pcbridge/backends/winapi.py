"""Thin ctypes layer over user32 for window control and unicode typing. Windows only."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY, TOKEN_ELEVATION_CLASS = 0x0008, 20

kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.GetCurrentProcess.restype = wt.HANDLE
kernel32.CloseHandle.argtypes = [wt.HANDLE]
advapi32.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
advapi32.GetTokenInformation.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD)]

SW_MAXIMIZE, SW_MINIMIZE, SW_RESTORE = 3, 6, 9
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP, KEYEVENTF_UNICODE = 0x0002, 0x0004
VK_RETURN = 0x0D

user32.GetForegroundWindow.restype = wt.HWND
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.BringWindowToTop.argtypes = [wt.HWND]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.IsIconic.argtypes = [wt.HWND]
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(wt.RECT)]
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
user32.IsWindow.argtypes = [wt.HWND]
WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
user32.EnumWindows.argtypes = [WNDENUMPROC, wt.LPARAM]


def set_dpi_aware():
    """Make coordinates physical pixels so screenshots and clicks line up on scaled displays."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def _text(fn, hwnd) -> str:
    buf = ctypes.create_unicode_buffer(512)
    fn(hwnd, buf, 512)
    return buf.value


def window_info(hwnd):
    r = wt.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return (
        int(hwnd or 0),
        _text(user32.GetWindowTextW, hwnd),
        _text(user32.GetClassNameW, hwnd),
        bool(user32.IsIconic(hwnd)),
        (r.left, r.top, r.right, r.bottom),
    )


def enum_windows():
    found = []

    @WNDENUMPROC
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            info = window_info(hwnd)
            if info[1]:
                found.append(info)
        return True

    user32.EnumWindows(cb, 0)
    return found


def foreground_handle() -> int:
    return int(user32.GetForegroundWindow() or 0)


def focus(hwnd: int):
    if not user32.IsWindow(hwnd):
        raise ValueError("Window no longer exists")
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    # Windows only lets the foreground thread hand over focus, so borrow its input queue briefly.
    cur = kernel32.GetCurrentThreadId()
    fg = user32.GetForegroundWindow()
    fg_thread = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    attached = bool(fg_thread) and fg_thread != cur and user32.AttachThreadInput(cur, fg_thread, True)
    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(cur, fg_thread, False)


def minimize(hwnd: int):
    user32.ShowWindow(hwnd, SW_MINIMIZE)


def restore(hwnd: int):
    user32.ShowWindow(hwnd, SW_RESTORE)


def maximize(hwnd: int) -> bool:
    """Maximize the window (a minimized one comes back maximized). False when it is not maximized afterwards, which
    happens for fixed-size windows such as dialogs."""
    if not user32.IsWindow(hwnd):
        raise ValueError("Window no longer exists")
    user32.ShowWindow(hwnd, SW_MAXIMIZE)
    return bool(user32.IsZoomed(hwnd))


# ---- elevation (read-only: nothing here ever raises our own rights) ---------------
def _token_elevated(process) -> bool | None:
    """Whether this process handle runs elevated; None when Windows will not say."""
    token = wt.HANDLE()
    if not advapi32.OpenProcessToken(process, TOKEN_QUERY, ctypes.byref(token)):
        return None
    try:
        value, size = wt.DWORD(), wt.DWORD()
        if not advapi32.GetTokenInformation(token, TOKEN_ELEVATION_CLASS, ctypes.byref(value), ctypes.sizeof(value),
                                            ctypes.byref(size)):
            return None
        return bool(value.value)
    finally:
        kernel32.CloseHandle(token)


def self_elevated() -> bool | None:
    return _token_elevated(kernel32.GetCurrentProcess())     # a pseudo handle: nothing to close


def window_elevated(hwnd: int) -> bool | None:
    """Whether the process that owns this window runs as administrator; None when that cannot be read."""
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return None
    process = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid.value)
    if not process:
        return None
    try:
        return _token_elevated(process)
    finally:
        kernel32.CloseHandle(process)


# ---- SendInput (unicode typing) -------------------------------------------------
class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class _U(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _U)]


def _send(events):
    arr = (INPUT * len(events))(*events)
    sent = user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))
    if sent != len(events):
        raise OSError(f"SendInput delivered {sent}/{len(events)} events (blocked by a higher-privilege window?)")


def _key(vk=0, scan=0, flags=0):
    i = INPUT(type=INPUT_KEYBOARD)
    i.ki = KEYBDINPUT(vk, scan, flags, 0, 0)
    return i


def type_unicode(text: str):
    """Types any text, emoji included. '\n' presses Enter."""
    events = []
    for ch in text:
        if ch == "\n":
            events += [_key(vk=VK_RETURN), _key(vk=VK_RETURN, flags=KEYEVENTF_KEYUP)]
            continue
        data = ch.encode("utf-16-le")
        for j in range(0, len(data), 2):
            unit = int.from_bytes(data[j:j + 2], "little")
            events += [_key(scan=unit, flags=KEYEVENTF_UNICODE),
                       _key(scan=unit, flags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)]
    for k in range(0, len(events), 200):   # chunk long strings
        _send(events[k:k + 200])