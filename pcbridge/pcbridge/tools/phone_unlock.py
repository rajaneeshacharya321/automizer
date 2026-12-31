"""Masked local password setup and user-scoped DPAPI storage for phone unlocking."""
from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path

PASSWORD_KEY = "phone_unlock_password"
MIN_PASSWORD_LENGTH = 4
MAX_PASSWORD_LENGTH = 128
WAKEUP_KEYCODE = 224
ENTER_KEYCODE = 66
SPACE_KEYCODE = 62
CREDENTIAL_PATH = Path.home() / ".automizer" / "phone_unlock_password.dpapi"


class PhoneUnlockError(ValueError):
    """The phone is not in a supported, verifiable unlock state."""


def validate_password(password: str) -> str:
    value = str(password or "")
    if not MIN_PASSWORD_LENGTH <= len(value) <= MAX_PASSWORD_LENGTH:
        raise PhoneUnlockError("Phone password must contain 4 to 128 characters.")
    if not value.isascii() or any(ord(char) < 32 or ord(char) > 126 for char in value):
        raise PhoneUnlockError("Use printable ASCII characters for this Android ADB password-entry method.")
    return value


def shell_input_commands(password: str) -> tuple[str, ...]:
    """Build one input command per character; percent/space escaping cannot merge characters."""
    import shlex

    value = validate_password(password)
    commands = []
    for char in value:
        if char == " ":
            commands.append("input keyevent 62")
        else:
            commands.append(f"input text {shlex.quote(char)}")
    commands.append("input keyevent 66")
    return tuple(commands)


def keyguard_showing(dumpsys_window: str) -> bool:
    """Read the secure keyguard state; fail closed if the OEM format is unknown."""
    text = str(dumpsys_window or "")
    for pattern in (
        r"\bisKeyguardShowing\s*=\s*(true|false)\b",
        r"\bmShowingLockscreen\s*=\s*(true|false)\b",
    ):
        match = re.search(pattern, text, flags=re.IGNORECASE)
        if match:
            return match.group(1).lower() == "true"
    raise PhoneUnlockError(
        "Could not verify whether Android is showing its lock screen; no password was sent."
    )


def _dpapi():
    if os.name != "nt":
        raise PhoneUnlockError("Phone unlock password storage requires Windows DPAPI.")
    try:
        import win32crypt
    except ImportError:
        raise PhoneUnlockError("Windows DPAPI support is unavailable in this PCBridge environment.") from None
    return win32crypt


def save_password(password: str, path: str | os.PathLike | None = None) -> None:
    """Encrypt and atomically save the phone password for this Windows user only."""
    value = validate_password(password)
    api = _dpapi()
    encrypted = api.CryptProtectData(
        value.encode("utf-8"),
        "Automizer phone unlock password",
        None,
        None,
        None,
        0,
    )
    destination = Path(path) if path is not None else CREDENTIAL_PATH
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix="phone-unlock-", suffix=".tmp", dir=str(destination.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(b"AUP1" + encrypted)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, destination)
    finally:
        try:
            os.unlink(temp_name)
        except FileNotFoundError:
            pass


def load_password(path: str | os.PathLike | None = None) -> str | None:
    """Decrypt the separately named phone credential; never falls back to a PC password."""
    source = Path(path) if path is not None else CREDENTIAL_PATH
    try:
        payload = source.read_bytes()
    except FileNotFoundError:
        return None
    except OSError:
        raise PhoneUnlockError("Could not read the protected phone password setting.") from None
    if not payload.startswith(b"AUP1") or len(payload) <= 4:
        raise PhoneUnlockError("The protected phone password setting is invalid; update it locally.")
    try:
        _description, clear = _dpapi().CryptUnprotectData(payload[4:], None, None, None, 0)
        value = clear.decode("utf-8")
    except Exception:
        raise PhoneUnlockError("Windows could not decrypt the saved phone password for this user.") from None
    return validate_password(value)


def delete_password(path: str | os.PathLike | None = None) -> bool:
    """Remove the encrypted phone-specific credential."""
    source = Path(path) if path is not None else CREDENTIAL_PATH
    try:
        source.unlink()
        return True
    except FileNotFoundError:
        return False
    except OSError:
        raise PhoneUnlockError("Could not remove the protected phone password setting.") from None


def prompt_password_setup() -> str | None:
    """Collect and confirm a password in a masked local PC dialog; never returns it to chat."""
    try:
        import tkinter as tk
    except Exception:
        raise PhoneUnlockError("A local desktop password prompt is unavailable on this PC.") from None

    root = tk.Tk()
    root.withdraw()
    dialog = tk.Toplevel(root)
    dialog.title("Automizer — Set phone password")
    dialog.resizable(False, False)
    dialog.attributes("-topmost", True)
    dialog.transient(root)
    result: list[str | None] = [None]

    outer = tk.Frame(dialog, padx=18, pady=16)
    outer.pack(fill="both", expand=True)
    tk.Label(
        outer,
        text="Set the phone's lock-screen password",
        font=("Segoe UI", 11, "bold"),
        anchor="w",
    ).pack(fill="x")
    tk.Label(
        outer,
        text=(
            "You may enter the same password you use to sign in to Windows. "
            "Automizer cannot read the Windows password automatically.\n"
            "This creates a separate phone_unlock_password setting, encrypted for "
            "your Windows user. You can change it later without changing your PC password."
        ),
        justify="left",
        wraplength=420,
        anchor="w",
    ).pack(fill="x", pady=(8, 12))

    valid = root.register(
        lambda proposed: len(proposed) <= MAX_PASSWORD_LENGTH
        and all(32 <= ord(char) <= 126 for char in proposed)
    )
    tk.Label(outer, text="Phone password", anchor="w").pack(fill="x")
    first = tk.Entry(
        outer,
        show="*",
        width=36,
        validate="key",
        validatecommand=(valid, "%P"),
    )
    first.pack(fill="x", pady=(3, 9))
    tk.Label(outer, text="Confirm phone password", anchor="w").pack(fill="x")
    second = tk.Entry(
        outer,
        show="*",
        width=36,
        validate="key",
        validatecommand=(valid, "%P"),
    )
    second.pack(fill="x", pady=(3, 4))
    first.focus_set()

    error = tk.Label(outer, text="", fg="#b42318", anchor="w")
    error.pack(fill="x", pady=(4, 0))

    buttons = tk.Frame(outer)
    buttons.pack(fill="x", pady=(12, 0))

    def cancel():
        result[0] = None
        try:
            dialog.destroy()
        except Exception:
            pass

    def submit():
        password = first.get()
        confirmation = second.get()
        try:
            validate_password(password)
        except PhoneUnlockError as exc:
            error.configure(text=str(exc))
            return
        if password != confirmation:
            error.configure(text="The two entries do not match.")
            return
        result[0] = password
        first.delete(0, "end")
        second.delete(0, "end")
        dialog.destroy()

    for widget in (first, second):
        for sequence in ("<Control-c>", "<Control-C>", "<Control-v>", "<Control-V>",
                         "<Control-x>", "<Control-X>", "<<Copy>>", "<<Paste>>", "<<Cut>>"):
            widget.bind(sequence, lambda _event: "break")
        widget.bind("<Return>", lambda _event: submit())

    tk.Button(buttons, text="Cancel", command=cancel, width=12).pack(side="right")
    tk.Button(buttons, text="Save password", command=submit, width=14).pack(side="right", padx=(0, 8))

    dialog.update_idletasks()
    width, height = dialog.winfo_width(), dialog.winfo_height()
    x = max(0, (dialog.winfo_screenwidth() - width) // 2)
    y = max(0, (dialog.winfo_screenheight() - height) // 2)
    dialog.geometry(f"+{x}+{y}")
    dialog.grab_set()
    root.wait_window(dialog)
    root.destroy()
    return result[0]
