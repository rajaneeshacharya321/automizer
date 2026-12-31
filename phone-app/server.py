"""Automizer on the phone: the PC side of the Android app. Run: python server.py  (Ctrl+C stops it).

Every call needs the pairing code over HTTPS, and the app pins this PC's certificate. Chat messages and queue tasks go
through the running Automizer server (the same local socket the overlay uses), so nothing is written behind its back."""
import ctypes
import hashlib
import hmac
import io
import json
import mimetypes
import os
import pathlib
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import threading
import time
import tomllib
import uuid
import winreg
from ctypes import wintypes
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from PIL import Image, ImageGrab

HERE = pathlib.Path(__file__).resolve().parent
PCBRIDGE = HERE.parent / "pcbridge"
sys.path[:0] = [str(HERE), str(PCBRIDGE)]

from pcbridge import automation, wake_all, watch   # noqa: E402
from pcbridge.continue_campaigns import CampaignStore  # noqa: E402
from pcbridge.agents import AgentHub               # noqa: E402
from pcbridge.tools import phone_unlock as phone_unlock_flow  # noqa: E402

import base64
import auralis_proxy                               # noqa: E402
import blackout                                    # noqa: E402
import remote_control                              # noqa: E402

try:
    import project_edit
except Exception as exc:                           # the projects page is optional: the rest must still work
    project_edit, PROJECT_ERROR = None, str(exc)

PORT = 8790
HOME = pathlib.Path.home() / ".automizer"
HOME.mkdir(exist_ok=True)
CERT, KEY, CODE_FILE = HOME / "tls.crt", HOME / "tls.key", HOME / "pair.txt"
user = ctypes.windll.user32
user.SetProcessDPIAware()
bad_codes = [0]
REMOTE_CONTROL = remote_control.RemoteControlStore()


def settings() -> dict:
    try:
        return tomllib.loads((PCBRIDGE / "pcbridge.toml").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}


def data_dir() -> pathlib.Path:
    folder = pathlib.Path(settings().get("data_dir", "pcbridge_data"))
    return folder if folder.is_absolute() else PCBRIDGE / folder


def overlay_port() -> int:
    return int(settings().get("server", {}).get("overlay_port", 8766))


# ---- the running Automizer server ---------------------------------------------------------------
def hub(message: dict, expect: str) -> dict:
    """Send one owner command to Automizer and return its reply."""
    from websockets.sync.client import connect
    request = uuid.uuid4().hex
    try:
        sock = connect(f"ws://127.0.0.1:{overlay_port()}/overlay", max_size=20 * 1024 * 1024, open_timeout=3, close_timeout=1)
    except OSError:
        raise ValueError("Automizer is not running on the PC.") from None
    with sock as ws:
        ws.send(json.dumps({**message, "request_id": request}))
        end = time.time() + 8
        while True:
            reply = json.loads(ws.recv(timeout=max(0.1, end - time.time())))
            if reply.get("type") == "chat_error":
                raise ValueError(reply.get("message") or "Automizer refused that.")
            if reply.get("type") == expect and reply.get("request_id") in (None, request):
                return reply


def running() -> bool:
    try:
        socket.create_connection(("127.0.0.1", overlay_port()), 0.3).close()
        return True
    except OSError:
        return False


def read_json(name: str, fallback):
    try:
        return json.loads((data_dir() / "agents" / name).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return fallback


def roster() -> list[dict]:
    """Read-only view of the agents (writing goes through hub)."""
    accounts = read_json("accounts.json", {})
    rows = [AgentHub._presence(a) for a in accounts.values()]
    watch.annotate(rows, data_dir())
    for row in rows:
        if not row.get("limited"):
            row["limit_reset_passed"] = False      # free again: the installed app would still say "waiting for check-in"
    keys = ("username", "effective_status", "effective_note", "provider", "model", "plan", "activity", "limited",
            "reset_at", "limit_reset_passed", "limit_suspected", "idle_seconds", "chat_state", "open_chat",
            "open_chat_count", "near_limit", "near_percent", "near_reset", "chrome_profile_dir", "chrome_profile_name", "chrome_email")
    return sorted(({k: r.get(k) for k in keys} for r in rows), key=lambda r: str(r["username"]).casefold())


def queue_tasks() -> list[dict]:
    tasks = read_json("tasks.json", [])
    keep = ("id", "title", "details", "priority", "status", "assignee", "updated_at", "created_by", "ranked_by")
    level = {"high": 0, "normal": 1, "low": 2}
    tasks = sorted(tasks, key=lambda t: (level.get(t["priority"], 1), t.get("order", t.get("created_at", 0))))
    rows = [{k: t.get(k) for k in keep} for t in tasks]
    done = sorted((t for t in rows if t["status"] == "done"), key=lambda t: t["updated_at"] or 0, reverse=True)
    return [t for t in rows if t["status"] != "done"] + done[:20]


# ---- waking agents ------------------------------------------------------------------------------
wake = {"running": False, "stop": False, "total": 0, "results": []}
continue_campaigns = CampaignStore()


def wake_plan() -> dict:
    excluded = read_json("limit_switch.json", {}).get("excluded_profiles", [])
    targets, skipped = wake_all.plan_wake(roster(), excluded)
    keys = ("username", "provider", "profile_name", "checked", "note")
    return {"targets": [{k: t[k] for k in keys} for t in targets], "skipped": skipped, "all": targets}


def wake_status() -> dict:
    return {"running": wake["running"], "total": wake["total"], "results": list(wake["results"])}


def wake_start(names: list, message: str) -> None:
    if wake["running"]:
        raise ValueError("A wake run is already going.")
    if not message.strip():
        raise ValueError("Write a message first.")
    wanted = {str(n) for n in names}
    targets = [t for t in wake_plan()["all"] if t["username"] in wanted]
    if not targets:
        raise ValueError("None of these agents can be woken (no Chrome profile bound?).")
    wake.update(running=True, stop=False, total=len(targets), results=[])

    def work():
        try:
            wake_all.run(targets, message, wake["results"], should_stop=lambda: wake["stop"])
        except Exception as exc:
            wake["results"].append(("automizer", f"the run stopped: {type(exc).__name__}: {exc}"[:200]))
        finally:
            wake["running"] = False
            automation.note("wake: " + wake_all.summary(wake["results"]).replace("\n", "; "))

    threading.Thread(target=work, daemon=True).start()


# ---- mouse, keyboard and screen -----------------------------------------------------------------
VK = {"enter": 13, "back": 8, "tab": 9, "esc": 27, "space": 32, "pageup": 33, "pagedown": 34, "end": 35, "home": 36,
      "left": 37, "up": 38, "right": 39, "down": 40, "del": 46, "win": 91, "ctrl": 17, "shift": 16, "alt": 18, "f5": 116}
EXTENDED = {33, 34, 35, 36, 37, 38, 39, 40, 46, 91}


def press(combo: str) -> None:
    keys = [VK[part] if part in VK else ord(part.upper()) for part in combo.lower().split("+") if part]
    for vk in keys:
        user.keybd_event(vk, 0, vk in EXTENDED, 0)
    for vk in reversed(keys):
        user.keybd_event(vk, 0, 2 | (vk in EXTENDED), 0)


def type_text(text: str) -> None:
    for n, line in enumerate(text.replace("\r", "").split("\n")):
        if n:
            press("shift+enter")                   # a new line, not "send"
        data = line.encode("utf-16-le")
        for i in range(0, len(data), 2):
            unit = int.from_bytes(data[i:i + 2], "little")
            user.keybd_event(0xE7, unit, 4, 0)
            user.keybd_event(0xE7, unit, 6, 0)


def move_to(fx: float, fy: float) -> None:
    w, h = user.GetSystemMetrics(0), user.GetSystemMetrics(1)
    user.SetCursorPos(int(min(max(fx, 0), 1) * (w - 1)), int(min(max(fy, 0), 1) * (h - 1)))


def act(c: dict) -> None:
    kind = c["k"]
    if kind == "move":
        user.mouse_event(1, int(c["x"]), int(c["y"]), 0, 0)
    elif kind in ("left", "right", "double"):
        if "x" in c:
            move_to(float(c["x"]), float(c["y"]))
        down, up = (8, 16) if kind == "right" else (2, 4)
        for _ in range(2 if kind == "double" else 1):
            user.mouse_event(down, 0, 0, 0, 0)
            user.mouse_event(up, 0, 0, 0, 0)
    elif kind == "scroll":
        user.mouse_event(0x800, 0, 0, int(c["y"]), 0)
    elif kind == "text":
        type_text(str(c["t"]))
    elif kind == "key":
        press(str(c["t"]))


def screenshot(width: int, quality: int):
    img = ImageGrab.grab()
    point = wintypes.POINT()
    user.GetCursorPos(ctypes.byref(point))
    cursor = f"{point.x / img.width:.4f},{point.y / img.height:.4f}"
    img.thumbnail((width, width), Image.Resampling.BILINEAR)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=quality)
    return buf.getvalue(), cursor


# ---- start with Windows -------------------------------------------------------------------------
RUN_KEY, RUN_NAME = r"Software\Microsoft\Windows\CurrentVersion\Run", "AutomizerPhone"


def autostart() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, RUN_NAME)
        return True
    except OSError:
        return False


def set_autostart(on: bool) -> None:
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if on:
            python = pathlib.Path(sys.executable).with_name("pythonw.exe")
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, f'"{python}" "{HERE / "server.py"}"')
        elif autostart():
            winreg.DeleteValue(key, RUN_NAME)


def templates() -> int:
    return len(list(automation.POPUPS.glob("*.png")))


# ---- hibernate, restart, unlock (unlock/power.ps1 does the work as SYSTEM) -----------------------
def power_state() -> dict:
    path = pathlib.Path(os.environ["ProgramFiles"]) / "AutomizerUnlock" / "state.json"
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise ValueError("Power controls are not set up on the PC.") from None


def power(c: dict) -> dict:
    if c.get("action") not in ("hibernate", "window", "cancel", "unlock", "restart"):
        raise ValueError("Unknown power action.")
    # power.ps1 runs after we have answered, so reject bad input here or the phone never hears about it
    if c["action"] == "hibernate":
        minutes = c.get("minutes")
        if not isinstance(minutes, (int, float)) or not 2 <= minutes <= 1440:
            raise ValueError("Hibernate time must be between 2 minutes and 24 hours.")
    if c["action"] == "window":
        times = [str(c.get(k, "")) for k in ("from", "to")]
        if not all(re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t) for t in times) or times[0] == times[1]:
            raise ValueError("Pick two different times.")
    request = pathlib.Path(os.environ["ProgramData"]) / "AutomizerPower" / "request.json"
    request.write_text(json.dumps({k: c[k] for k in ("action", "minutes", "from", "to", "unlock") if k in c}), encoding="ascii")
    done = subprocess.run(["schtasks", "/run", "/tn", "AutomizerPower"], capture_output=True, creationflags=0x08000000)
    if done.returncode:
        raise ValueError("The PC could not start the power task.")
    automation.note(f"power: {c['action']} from the phone")
    return {}



# ---- API ----------------------------------------------------------------------------------------
def need_projects():
    if project_edit is None:
        raise ValueError(f"Projects could not load on the PC: {PROJECT_ERROR}")
    return project_edit


def overview() -> dict:
    try:
        projects = need_projects().summaries()
    except Exception as exc:
        automation.note(f"projects: {exc}"[:200])
        projects = []
    return {"pc": socket.gethostname(), "automizer": running(), "agents": roster(), "tasks": queue_tasks(),
            "projects": projects, "modes": automation.load_modes(), "log": automation.recent(8), "wake": wake_status()}


def adb_phone_devices() -> list[dict]:
    """Return only authorized ADB devices; never infer a target when multiple phones are attached."""
    exe = shutil.which("adb") or os.path.expandvars(r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe")
    if not pathlib.Path(exe).is_file() and shutil.which("adb") is None:
        raise ValueError("ADB is not installed on the PC. Install Android SDK Platform-Tools first.")
    done = subprocess.run([exe, "devices", "-l"], capture_output=True, text=True, timeout=10,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if done.returncode:
        raise ValueError(done.stderr.strip() or "Could not query ADB devices.")
    devices = []
    for line in done.stdout.splitlines()[1:]:
        fields = line.split()
        if len(fields) >= 2:
            devices.append({"serial": fields[0], "state": fields[1], "details": " ".join(fields[2:])})
    return devices


def phone_adb_action(action: str, serial: str) -> dict:
    if action not in {"restart", "screen_off", "screen_wake", "unlock"}:
        raise ValueError("Unknown phone ADB action.")
    devices = adb_phone_devices()
    ready = [d for d in devices if d["state"] == "device"]
    if not serial:
        if len(ready) != 1:
            raise ValueError("Select one authorized ADB device first; Automizer will not guess between phones.")
        serial = ready[0]["serial"]
    if serial not in {d["serial"] for d in ready}:
        raise ValueError("That phone is not currently connected and authorized in ADB.")
    exe = shutil.which("adb") or os.path.expandvars(r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe")
    if action == "unlock":
        def adb_run(*parts: str, timeout: int = 10, input_data: bytes | None = None):
            return subprocess.run(
                [exe, "-s", serial, *parts],
                input=input_data,
                capture_output=True,
                timeout=timeout,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )

        wake = adb_run("shell", "input", "keyevent", str(phone_unlock_flow.WAKEUP_KEYCODE))
        if wake.returncode:
            raise ValueError(wake.stderr.decode("utf-8", "replace")[:300] or "Could not wake the phone display.")
        time.sleep(0.7)
        before = adb_run("shell", "dumpsys", "window")
        if before.returncode:
            raise ValueError("Could not verify the phone lock-screen state; no credential was sent.")
        if not phone_unlock_flow.keyguard_showing(before.stdout.decode("utf-8", "replace")):
            automation.note(f"phone ADB unlock already complete for {serial}")
            return {"action": action, "serial": serial, "unlocked": True, "already_unlocked": True, "attempts": 0}

        password = phone_unlock_flow.load_password()
        if password is None:
            password = phone_unlock_flow.prompt_password_setup()
            if password is None:
                return {"action": action, "serial": serial, "unlocked": False, "cancelled": True, "attempts": 0}
            phone_unlock_flow.save_password(password)

        payload = bytearray(("\n".join(phone_unlock_flow.shell_input_commands(password)) + "\nexit\n").encode("ascii"))
        password = None
        try:
            sent = adb_run("shell", "-T", timeout=15, input_data=bytes(payload))
            if sent.returncode:
                raise ValueError(sent.stderr.decode("utf-8", "replace")[:300] or "Android rejected the one-time unlock input.")
        finally:
            for index in range(len(payload)):
                payload[index] = 0
            payload = None

        time.sleep(0.8)
        after = adb_run("shell", "dumpsys", "window")
        if after.returncode:
            raise ValueError("Could not verify the result of the one-time unlock attempt.")
        unlocked = not phone_unlock_flow.keyguard_showing(after.stdout.decode("utf-8", "replace"))
        automation.note(f"phone ADB unlock {'succeeded' if unlocked else 'not confirmed'} for {serial}")
        return {
            "action": action, "serial": serial, "unlocked": unlocked,
            "already_unlocked": False, "attempts": 1,
            "message": "Android dismissed the lock screen." if unlocked else
                       "Android still reports the lock screen. No second attempt was sent.",
        }

    args = [exe, "-s", serial]
    if action == "restart":
        args += ["reboot"]
    else:
        args += ["shell", "input", "keyevent", "223" if action == "screen_off" else "224"]
    done = subprocess.run(args, capture_output=True, text=True, timeout=15,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if done.returncode:
        raise ValueError(done.stderr.strip() or f"ADB {action} failed.")
    automation.note(f"phone ADB {action} requested for {serial}")
    return {"action": action, "serial": serial, "requested": True}


def get(path: str, q: dict):
    if path == "/api/phone-adb":
        return {"devices": adb_phone_devices()}
    if path == "/api/overview":
        return overview()
    if path == "/api/project":
        return {"tasks": need_projects().detail(q.get("name", ""))}
    if path == "/api/chat":
        reply = hub({"type": "chat_snapshot", "channel": q.get("channel", "general")}, "chat_snapshot")
        return {"channels": reply["channels"], "unread": reply["unread"], "messages": reply["messages"][-100:]}
    if path == "/api/profiles":
        return {"profiles": hub({"type": "chat_chrome_profiles"}, "chat_chrome_profiles")["profiles"]}
    if path == "/api/wake":
        plan = wake_plan()
        return {"targets": plan["targets"], "skipped": plan["skipped"], **wake_status()}
    if path == "/api/continue-campaigns":
        return {"campaigns": continue_campaigns.snapshot(), "agents": roster()}
    if path == "/api/settings":
        return {"modes": automation.load_modes(), "pictures": templates(), "autostart": autostart(),
                "log": automation.recent(30)}
    if path == "/api/auralis/status":
        return auralis_proxy.status(settings().get("auralis"), PCBRIDGE)
    if path == "/api/power":
        return power_state()
    if path == "/api/blackout":
        return blackout.status()
    raise KeyError(path)


def post(path: str, c: dict):
    if path == "/api/remote-control/enroll":
        device_id, secret = REMOTE_CONTROL.enroll_device()
        return {"device_id": device_id, "secret": secret.hex()}
    if path == "/api/remote-control/start":
        return REMOTE_CONTROL.start_session(
            str(c.get("device_id") or ""), str(c.get("owner") or "phone owner"),
            c.get("duration_seconds", remote_control.DEFAULT_SESSION_SECONDS),
        )
    if path == "/api/remote-control/state":
        return REMOTE_CONTROL.session_status(
            str(c.get("session_id") or ""), str(c.get("device_id") or "")
        )
    if path == "/api/remote-control/stop":
        return REMOTE_CONTROL.stop_session(
            str(c.get("session_id") or ""), str(c.get("device_id") or "")
        )
    if path == "/api/remote-control/poll":
        device_id = str(c.get("device_id") or "")
        session_id = str(c.get("session_id") or "")
        status = REMOTE_CONTROL.session_status(session_id, device_id)
        command = REMOTE_CONTROL.fetch_next(session_id, device_id) if status["state"] == "active" else None
        return {"session": status, "command": command}
    if path == "/api/remote-control/result":
        return REMOTE_CONTROL.acknowledge(
            str(c.get("session_id") or ""), str(c.get("command_id") or ""),
            c.get("ok"), str(c.get("message") or ""), str(c.get("device_id") or ""),
        )
    if path == "/api/remote-control/frame":
        encoded = c.get("image_base64")
        if not isinstance(encoded, str) or len(encoded) > remote_control.MAX_FRAME_BODY_BYTES:
            raise ValueError("Screenshot data is missing or too large.")
        try:
            raw = base64.b64decode(encoded, validate=True)
        except (ValueError, base64.binascii.Error):
            raise ValueError("Screenshot data is not valid base64.") from None
        if not 0 < len(raw) <= remote_control.MAX_FRAME_BYTES:
            raise ValueError("Screenshot data is empty or too large.")
        try:
            with Image.open(io.BytesIO(raw)) as original:
                if original.format != "JPEG":
                    raise ValueError("Only JPEG screenshots are accepted.")
                width, height = original.size
                if width > remote_control.MAX_FRAME_WIDTH or height > remote_control.MAX_FRAME_HEIGHT or width * height > 6_000_000:
                    raise ValueError("Screenshot dimensions exceed the allowed limit.")
                original.load()
                clean = original.convert("RGB")
                output = io.BytesIO()
                clean.save(output, format="JPEG", quality=78, optimize=True)
                raw = output.getvalue()
        except (OSError, ValueError) as error:
            raise ValueError(str(error) or "Screenshot image is invalid.") from None
        return REMOTE_CONTROL.record_frame(
            str(c.get("session_id") or ""), str(c.get("device_id") or ""),
            str(c.get("command_id") or ""), raw, width, height,
        )
    if path == "/api/phone-adb":
        return phone_adb_action(str(c.get("action") or ""), str(c.get("serial") or ""))
    if path == "/api/blackout":
        action = c.get("action")
        if action == "start":
            result = blackout.start(c.get("seconds", blackout.MAX_SECONDS))
            automation.note("display blackout started from paired phone")
            return result
        if action == "stop":
            result = blackout.stop()
            automation.note("display blackout released from paired phone")
            return result
        raise ValueError("Blackout action must be start or stop.")
    elif path == "/api/power":
        return power(c)
    elif path == "/api/act":
        act(c)
    elif path == "/api/teach":
        automation.teach(c["x0"], c["y0"], c["x1"], c["y1"])
    elif path == "/api/forget":
        for f in automation.POPUPS.glob("*.png"):
            f.unlink()
    elif path == "/api/project/step":
        need_projects().set_step(c["project"], c["file"], int(c["index"]), c["label"], bool(c["done"]))
    elif path == "/api/project/status":
        need_projects().set_status(c["project"], c["file"], c.get("id", ""), c["group"], c.get("wait", ""))
    elif path == "/api/project/task":
        return {"added": need_projects().add_task(c["project"], c["title"])}
    elif path == "/api/project/edit":
        need_projects().edit(c["project"], c)
    elif path == "/api/task":
        if c.get("op"):                          # edit, delete or drag one or more tasks
            try:
                hub({"type": "chat_task_edit", **{k: c[k] for k in ("op", "ids", "title", "details", "priority",
                                                                    "status", "before") if k in c}}, "chat_update")
            except TimeoutError:
                raise ValueError("Restart Automizer on the PC to use this.") from None
            return {}
        if c.get("id"):                          # re-rank an existing task
            hub({"type": "chat_rank_task", "id": c["id"], "priority": c.get("priority", ""),
                 "move": c.get("move", "")}, "chat_update")
            return {}
        hub({"type": "chat_add_task", "title": c["title"], "details": c.get("details", ""),
             "priority": c.get("priority", "normal")}, "chat_update")
    elif path == "/api/chat":
        hub({"type": "chat_send", "channel": c.get("channel", "general"), "message": c.get("message", ""),
             "attachment": c.get("attachment", "")}, "chat_sent")
    elif path == "/api/chat/channel":
        hub({"type": "chat_create_channel", "name": c.get("name", "")}, "chat_update")
    elif path == "/api/chat/upload":
        filename = str(c.get("filename") or "shared-image.jpg")
        data = str(c.get("data") or "")
        if not data or len(data) > 11_200_000:
            raise ValueError("Image must be smaller than 8 MB.")
        reply = hub({"type": "chat_upload", "filename": filename, "data": data}, "chat_uploaded")
        return {"filename": reply.get("filename", filename)}
    elif path == "/api/agent":
        hub({"type": "chat_set_agent_status", "username": c["username"], "status": c["status"]}, "chat_update")
    elif path == "/api/agent/add":
        hub({"type": "chat_register_agent", "username": c["username"], "provider": c.get("provider", "claude"),
             "model": c.get("model", ""), "plan": c.get("plan", "unknown")},
            "chat_agent_registered")
    elif path == "/api/agent/delete":
        hub({"type": "chat_delete_agent", "username": c["username"]}, "chat_agent_deleted")
    elif path == "/api/agent/dm":
        reply = hub({"type": "chat_open_dm", "username": c["username"]}, "chat_dm_opened")
        return {"channel": reply.get("channel", "")}
    elif path == "/api/agent/bind":
        folder = str(c.get("profile_dir") or "")
        hub({"type": "chat_bind_chrome", "username": c["username"], "profile_dir": folder, "clear": not folder},
            "chat_update")
    elif path == "/api/wake":
        wake_start(c.get("agents", []), str(c.get("message", "")))
    elif path == "/api/continue-campaigns":
        operation = str(c.get("op") or "configure")
        if operation == "configure":
            return {"campaigns": continue_campaigns.configure(c.get("targets", {}), c.get("enabled", True))}
        if operation == "start":
            return {"campaigns": continue_campaigns.start(c.get("agents"))}
        if operation == "stop":
            return {"campaigns": continue_campaigns.stop(c.get("agents"))}
        if operation == "pause":
            return {"campaigns": continue_campaigns.pause(str(c.get("agent") or ""), str(c.get("reason") or "paused"))}
        raise ValueError("Unknown continuation campaign operation.")
    elif path == "/api/wake/stop":
        wake["stop"] = True
    elif path == "/api/modes":
        return {"modes": automation.save_modes(c)}
    elif path == "/api/autostart":
        set_autostart(bool(c["on"]))
    elif path == "/api/auralis/command":
        answer = auralis_proxy.command(settings().get("auralis"), PCBRIDGE, c["command"])
        automation.note(f"auralis: {answer['command']} sent from the phone app")
        return answer
    else:
        raise KeyError(path)
    return {}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"                  # keep the connection: the screen is fetched many times a second
    timeout = 60

    def log_message(self, *a):
        pass

    def out(self, status, kind="text/plain", body=b"", headers=None):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def json(self, data, status=200):
        self.out(status, "application/json", json.dumps(data, default=str).encode())

    def allowed(self):
        # No lockout: the server is reachable from the internet (Tailscale Funnel), where a stranger's wrong codes
        # would lock the owner out. The 40-bit random code is what keeps others out.
        code = self.headers.get("X-Code", "")
        ok = hmac.compare_digest(code.encode(), CODE.encode())
        if code and not ok:
            bad_codes[0] += 1
            time.sleep(1)                          # slows this connection only
        return ok

    def answer(self, work):
        try:
            self.json(work())
        except auralis_proxy.Problem as exc:
            self.json({"error": str(exc)}, exc.status)
        except KeyError as exc:
            self.json({"error": f"Missing or unknown: {exc}. Is the app up to date?"}, 404)
        except ValueError as exc:
            self.json({"error": str(exc)}, 400)
        except Exception as exc:
            self.json({"error": f"{type(exc).__name__}: {exc}"[:300]}, 500)

    def do_GET(self):
        url = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        apk = HERE / "build" / "automizer.apk"
        if url.path == "/":
            return self.out(200, "text/html; charset=utf-8", (HERE / "page.html").read_bytes())
        if url.path == "/power":
            return self.out(200, "text/html; charset=utf-8", (HERE / "power.html").read_bytes())
        if url.path == "/app.apk" and apk.exists():
            return self.out(200, "application/vnd.android.package-archive", apk.read_bytes())
        if not self.allowed():
            return self.out(403)
        if url.path in ("/api/shot", "/shot"):
            width = min(max(int(q.get("w", 1280)), 320), 2560)
            data, cursor = screenshot(width, min(max(int(q.get("q", 55)), 20), 90))
            tag = hashlib.md5(data + cursor.encode()).hexdigest()
            headers = {"ETag": tag, "X-Cursor": cursor}
            if self.headers.get("If-None-Match") == tag:
                return self.out(304, headers=headers)
            return self.out(200, "image/jpeg", data, headers)
        if url.path == "/api/attachment":
            name = q.get("name", "")
            if not name or pathlib.Path(name).name != name or name in (".", ".."):
                return self.json({"error": "Invalid attachment name."}, 400)
            path = data_dir() / "agents" / "attachments" / name
            try:
                raw = path.read_bytes()
            except OSError:
                return self.json({"error": "Attachment not found."}, 404)
            if len(raw) > 8 * 1024 * 1024:
                return self.json({"error": "Attachment is too large."}, 413)
            kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
            return self.out(200, kind, raw, {"Cache-Control": "private, max-age=300"})
        if url.path == "/info":                    # the first app's page, until it has updated itself
            names = need_projects().summaries() if project_edit else []
            return self.json({"projects": {p["name"]: [] for p in names},
                              "auto": automation.load_modes()["popups"], "saved": templates()})
        self.answer(lambda: get(url.path, q))

    def do_POST(self):
        path = urlsplit(self.path).path
        size = int(self.headers.get("Content-Length") or 0)
        upload = path == "/api/chat/upload"
        remote_api = path.startswith("/api/remote-control/")
        remote_frame = path == "/api/remote-control/frame"
        limit = 12_000_000 if upload else (
            remote_control.MAX_FRAME_BODY_BYTES if remote_frame else
            remote_control.MAX_AUTH_BODY_BYTES if remote_api else 100_000
        )
        if size < 0 or size > limit:
            self.close_connection = True
            return self.out(413)
        body = self.rfile.read(size)               # read it even when refusing, or the next request breaks
        if remote_api and path != "/api/remote-control/enroll":
            try:
                payload = json.loads(body or b"{}")
                if not isinstance(payload, dict):
                    raise ValueError("body must be an object")
                REMOTE_CONTROL.authenticate(
                    str(payload.get("device_id") or ""), "POST", path,
                    int(self.headers.get("X-Control-Time") or ""),
                    self.headers.get("X-Control-Nonce") or "",
                    body,
                    self.headers.get("X-Control-Signature") or "",
                )
            except Exception:
                return self.json({"error": "Remote-control authentication failed."}, 401)
        elif not self.allowed():
            return self.out(403)

        def work():
            c = json.loads(body or b"{}")
            if path.startswith("/api/"):
                return post(path, c)
            if c["k"] == "auto":                   # the first app's page
                automation.save_modes({"popups": bool(c["on"])})
            elif c["k"] == "teach":
                automation.teach(c["x"], c["y"], c["x"], c["y"])
            else:
                act(c)
            return {}

        self.answer(work)


class Server(ThreadingHTTPServer):
    allow_reuse_address = False                    # on Windows, reuse would let two servers share the port
    daemon_threads = True


def certificate() -> None:
    if not CERT.exists():
        exe = shutil.which("openssl") or r"C:\Program Files\Git\usr\bin\openssl.exe"
        subprocess.run([exe, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "3650", "-subj", "/CN=automizer",
                        "-keyout", str(KEY), "-out", str(CERT)], check=True, capture_output=True)
    if not CODE_FILE.exists():
        CODE_FILE.write_text(secrets.token_hex(5))


if __name__ == "__main__":
    if sys.stdout is None:                         # started by pythonw at sign-in: keep a log instead
        sys.stdout = sys.stderr = open(HOME / "server.log", "a", buffering=1, encoding="utf-8")
    certificate()
    CODE = CODE_FILE.read_text().strip()
    try:
        server = Server(("0.0.0.0", PORT), Handler)
    except OSError:
        sys.exit(f"Port {PORT} is in use: the phone server is already running.")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(CERT, KEY)
    # handshake in each request's own thread, so one slow phone cannot stall the others
    server.socket = context.wrap_socket(server.socket, server_side=True, do_handshake_on_connect=False)
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.connect(("10.255.255.255", 1))
    print(f"Phone address: {probe.getsockname()[0]}:{PORT}   Pairing code: {CODE}", flush=True)
    # The desktop pcbridge server owns the watcher and mirrors pause/panic to watcher.hold.
    # This companion only reads and changes the modes; starting another watcher here races it.
    server.serve_forever()
