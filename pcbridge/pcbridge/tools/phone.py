"""Android phone tools over adb (USB or wireless debugging). Nothing is installed on the phone."""
import os
import shlex
import shutil
import subprocess
import sys
import json
import asyncio
import time
from pathlib import Path

from mcp.server.mcpserver import Image
from . import adb_transport, phone_unlock as phone_unlock_flow

# The authenticated remote-control protocol is shared with the phone HTTPS service.
_PHONE_APP = Path(__file__).resolve().parents[3] / "phone-app"
if str(_PHONE_APP) not in sys.path:
    sys.path.insert(0, str(_PHONE_APP))
import remote_control
from mcp.server.mcpserver.exceptions import ToolError

_REMOTE_STORE = None


def _remote_store():
    global _REMOTE_STORE
    if _REMOTE_STORE is None:
        _REMOTE_STORE = remote_control.RemoteControlStore()
    return _REMOTE_STORE

KEYS = {"home": 3, "back": 4, "recents": 187, "enter": 66, "delete": 67, "power": 26, "volume_up": 24, "volume_down": 25}


async def _unlock_delay(seconds: float):
    await asyncio.sleep(seconds)


def adb(*args, binary=False, serial=None, input_data=None):
    exe = shutil.which("adb") or os.path.expandvars(r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe")
    command = [exe]
    if serial:
        command.extend(["-s", str(serial)])
    command.extend(args)
    r = subprocess.run(
        command,
        capture_output=True,
        input=input_data,
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if r.returncode:
        raise RuntimeError(r.stderr.decode(errors="replace").strip() or "adb failed: is the phone connected and USB debugging allowed?")
    return r.stdout if binary else r.stdout.decode(errors="replace").strip()


def register(server, ctx):
    async def act(name, *args, device_serial="", **detail):
        dry_run = type(ctx.backend).__name__.lower().startswith("dry")
        selected = str(device_serial or "").strip()
        if not dry_run:
            devices = await ctx.sync(adb, "devices", "-l")
            try:
                selected = adb_transport.resolve_device_serial(selected, devices)
            except adb_transport.WirelessAdbError as error:
                raise ToolError(str(error)) from None
        action_detail = {**detail}
        if selected:
            action_detail["device_serial"] = selected
        async with ctx.action(name, detail=action_detail):
            if dry_run:
                return "dry-run: nothing sent to the phone"
            return await ctx.sync(adb, "shell", *args, serial=selected)

    @server.tool()
    async def phone_status() -> str:
        """Phones that adb can see."""
        async with ctx.action("phone_status"):
            return await ctx.sync(adb, "devices", "-l")

    @server.tool()
    async def phone_screenshot(device_serial: str = "") -> Image:
        """Picture of the phone screen. phone_tap and phone_swipe use its pixels."""
        if type(ctx.backend).__name__.lower().startswith("dry"):
            async with ctx.action("phone_screenshot"):
                raise ToolError("dry-run: no screenshot was requested from the phone")
        devices = await ctx.sync(adb, "devices", "-l")
        try:
            selected = adb_transport.resolve_device_serial(device_serial, devices)
        except adb_transport.WirelessAdbError as error:
            raise ToolError(str(error)) from None
        async with ctx.action("phone_screenshot", detail={"device_serial": selected}):
            return Image(data=await ctx.sync(adb, "exec-out", "screencap", "-p", binary=True, serial=selected), format="png")

    @server.tool()
    async def phone_tap(x: int, y: int, device_serial: str = "") -> str:
        """Tap the phone screen."""
        return await act("phone_tap", "input", "tap", str(x), str(y), device_serial=device_serial, x=x, y=y) or "tapped"

    @server.tool()
    async def phone_swipe(x1: int, y1: int, x2: int, y2: int, ms: int = 300, device_serial: str = "") -> str:
        """Swipe on the phone screen."""
        return await act("phone_swipe", "input", "swipe", *map(str, (x1, y1, x2, y2, ms)), device_serial=device_serial) or "swiped"

    @server.tool()
    async def phone_type(text: str, device_serial: str = "") -> str:
        """Type plain ASCII text into the focused field on the phone."""
        if not text.isascii() or "\n" in text:
            raise ValueError("adb can only type one line of ASCII text")
        return await act("phone_type", "input", "text", shlex.quote(text.replace(" ", "%s")), device_serial=device_serial, chars=len(text)) or "typed"

    @server.tool()
    async def phone_key(key: str, device_serial: str = "") -> str:
        """Press home, back, recents, enter, delete, power, volume_up or volume_down."""
        return await act("phone_key", "input", "keyevent", str(KEYS[key.lower()]), device_serial=device_serial, key=key) or "pressed"

    @server.tool()
    async def phone_unlock(device_serial: str = "", change_password: bool = False) -> str:
        """Wake and unlock the selected Android phone using its separately stored password.

        The first use opens a masked local setup prompt. You may enter the same password as your
        Windows sign-in, but Windows does not reveal that password to apps. It is saved as the
        separate phone_unlock_password setting, encrypted with Windows DPAPI for this user.
        Set change_password=True to replace it later. No password is an MCP argument or chat value.
        Android verifies the credential itself; the tool makes one attempt and never retries.
        """
        dry_run = type(ctx.backend).__name__.lower().startswith("dry")
        selected = str(device_serial or "").strip()
        if dry_run:
            async with ctx.action("phone_unlock", detail={"device_serial": selected}):
                return "dry-run: no wake event, password prompt or unlock input was sent"

        devices = await ctx.sync(adb, "devices", "-l")
        try:
            selected = adb_transport.resolve_device_serial(selected, devices)
        except adb_transport.WirelessAdbError as error:
            raise ToolError(str(error)) from None

        approval = (
            f"Allow Automizer to {'change the stored phone password' if change_password else 'wake and unlock'} "
            f"the phone {selected}? The phone password is stored separately using Windows DPAPI."
        )
        async with ctx.action(
            "phone_unlock",
            detail={"device_serial": selected, "method": "separate DPAPI phone password via paired ADB",
                    "change_password": bool(change_password)},
            approval=approval,
        ):
            ctx.safety.pause("local phone password entry/unlock is active")
            password = None
            payload = None
            try:
                if change_password:
                    password = await ctx.sync(phone_unlock_flow.prompt_password_setup)
                    if password is None:
                        return json.dumps({"password_updated": False, "cancelled": True})
                    await ctx.sync(phone_unlock_flow.save_password, password)
                    password = None
                    return json.dumps({"password_updated": True, "credential": phone_unlock_flow.PASSWORD_KEY})

                await ctx.sync(
                    adb, "shell", "input", "keyevent",
                    str(phone_unlock_flow.WAKEUP_KEYCODE), serial=selected
                )
                await _unlock_delay(0.7)
                before = await ctx.sync(adb, "shell", "dumpsys", "window", serial=selected)
                if not phone_unlock_flow.keyguard_showing(before):
                    return json.dumps({"unlocked": True, "already_unlocked": True, "attempts": 0})

                password = await ctx.sync(phone_unlock_flow.load_password)
                if password is None:
                    password = await ctx.sync(phone_unlock_flow.prompt_password_setup)
                    if password is None:
                        return json.dumps({"unlocked": False, "cancelled": True, "attempts": 0})
                    await ctx.sync(phone_unlock_flow.save_password, password)

                commands = phone_unlock_flow.shell_input_commands(password)
                password = None
                script = ("\n".join(commands) + "\nexit\n").encode("ascii")
                payload = bytearray(script)
                script = None

                # adb.exe is launched only as adb -s SERIAL shell -T. The password
                # travels through stdin, never the Windows process command line.
                # Each character is a separate Android input operation so Android's
                # special %s space escape cannot alter a literal percent+s.
                try:
                    await ctx.sync(
                        adb, "shell", "-T", serial=selected, input_data=bytes(payload)
                    )
                finally:
                    for index in range(len(payload)):
                        payload[index] = 0
                    payload = None

                await _unlock_delay(0.8)
                after = await ctx.sync(adb, "shell", "dumpsys", "window", serial=selected)
                unlocked = not phone_unlock_flow.keyguard_showing(after)
                return json.dumps({
                    "unlocked": unlocked,
                    "already_unlocked": False,
                    "attempts": 1,
                    "message": "Android dismissed the keyguard." if unlocked else
                               "Android still reports the lock screen. No second attempt was sent.",
                })
            except phone_unlock_flow.PhoneUnlockError as error:
                raise ToolError(str(error)) from None
            finally:
                password = None
                if payload is not None:
                    for index in range(len(payload)):
                        payload[index] = 0
                ctx.safety.resume()

    # Direct phone power commands always target an explicit, currently connected ADB device.
    ctx.safety.ALWAYS_ASK = ctx.safety.ALWAYS_ASK | {"phone_restart", "phone_screen_off"}

    async def selected_device(device_serial: str) -> tuple[bool, str]:
        dry_run = type(ctx.backend).__name__.lower().startswith("dry")
        selected = str(device_serial or "").strip()
        if not dry_run:
            devices = await ctx.sync(adb, "devices", "-l")
            try:
                selected = adb_transport.resolve_device_serial(selected, devices)
            except adb_transport.WirelessAdbError as error:
                raise ToolError(str(error)) from None
        return dry_run, selected

    @server.tool()
    async def phone_restart(device_serial: str = "") -> str:
        """Restart one explicitly selected Android phone over its already-paired USB/Wireless ADB connection.
        Requires owner approval. This reboots the phone; unsaved work may be lost."""
        dry_run, selected = await selected_device(device_serial)
        approval = f"Restart Android phone {selected or '(the explicitly selected paired device)'} now?"
        async with ctx.action(
            "phone_restart",
            detail={"device_serial": selected, "effect": "reboot"},
            approval=approval,
        ):
            if dry_run:
                return "dry-run: no phone restart was sent"
            await ctx.sync(adb, "reboot", serial=selected)
            return json.dumps({"restart_requested": True, "device_serial": selected})

    @server.tool()
    async def phone_screen_off(device_serial: str = "") -> str:
        """Turn off the display of one explicitly selected Android phone (KEYCODE_SLEEP).
        Requires owner approval. The phone remains powered on and can be woken with phone_screen_wake
        or its physical power button. The lock screen may appear when it wakes."""
        dry_run, selected = await selected_device(device_serial)
        approval = f"Turn off the display of Android phone {selected or '(the explicitly selected paired device)'}?"
        async with ctx.action(
            "phone_screen_off",
            detail={"device_serial": selected, "effect": "screen_off"},
            approval=approval,
        ):
            if dry_run:
                return "dry-run: no screen-off event was sent"
            await ctx.sync(adb, "shell", "input", "keyevent", "223", serial=selected)
            return json.dumps({"screen_off": True, "device_serial": selected})

    @server.tool()
    async def phone_screen_wake(device_serial: str = "") -> str:
        """Wake the display of one explicitly selected paired Android phone (KEYCODE_WAKEUP).
        This is a recovery-only action; it does not bypass the phone's lock-screen authentication."""
        dry_run, selected = await selected_device(device_serial)
        async with ctx.action(
            "phone_screen_wake",
            detail={"device_serial": selected, "effect": "wake_display"},
        ):
            if dry_run:
                return "dry-run: no wake event was sent"
            await ctx.sync(adb, "shell", "input", "keyevent", "224", serial=selected)
            return json.dumps({"wake_requested": True, "device_serial": selected})
    # Modern Android Wireless Debugging only: pairing and connecting are limited
    # to literal private IP addresses and non-legacy TLS ports. Pair/connect are
    # always approval-gated, independently of a shortened pcbridge.toml policy.
    ctx.safety.ALWAYS_ASK = ctx.safety.ALWAYS_ASK | {
        "phone_adb_wireless_pair", "phone_adb_wireless_connect",
        "remote_phone_command", "remote_phone_screenshot", "remote_phone_revoke"
    }

    @server.tool()
    async def phone_adb_wireless_status() -> str:
        """List connected ADB devices and their exact serials for explicit phone targeting."""
        async with ctx.action("phone_adb_wireless_status"):
            output = await ctx.sync(adb, "devices", "-l")
            return json.dumps(adb_transport.parse_devices(output), ensure_ascii=False)

    @server.tool()
    async def phone_adb_wireless_pair(host: str, pairing_port: int, pairing_code: str) -> str:
        """Pair this PC to the temporary Android Wireless Debugging TLS pairing endpoint.
        On the phone open Developer options > Wireless debugging > Pair device with pairing code.
        Supply the displayed private IP, pairing port and six-digit code. The code is passed via stdin and not logged."""
        endpoint = adb_transport.validate_endpoint(host, pairing_port)
        adb_transport.validate_pairing_code(pairing_code)
        prompt = f"Pair this PC with Android Wireless Debugging at {endpoint}? Confirm the pairing dialog is open on your phone."
        async with ctx.action("phone_adb_wireless_pair", detail={"endpoint": endpoint}, approval=prompt):
            if type(ctx.backend).__name__.lower().startswith("dry"):
                return "dry-run: no ADB pairing was attempted"
            try:
                return await ctx.sync(adb_transport.pair, host, pairing_port, pairing_code)
            except adb_transport.WirelessAdbError as error:
                raise ToolError(str(error)) from None

    @server.tool()
    async def phone_adb_wireless_connect(host: str, connect_port: int) -> str:
        """Connect to the separate TLS connect port shown by Android Wireless Debugging over a private LAN/tailnet."""
        endpoint = adb_transport.validate_endpoint(host, connect_port)
        prompt = f"Connect this PC to your paired Android phone at {endpoint} using Wireless Debugging TLS?"
        async with ctx.action("phone_adb_wireless_connect", detail={"endpoint": endpoint}, approval=prompt):
            if type(ctx.backend).__name__.lower().startswith("dry"):
                return "dry-run: no ADB connection was attempted"
            try:
                return await ctx.sync(adb_transport.connect, host, connect_port)
            except adb_transport.WirelessAdbError as error:
                raise ToolError(str(error)) from None

    @server.tool()
    async def phone_adb_wireless_disconnect(host: str, connect_port: int) -> str:
        """Disconnect only the specified private Wireless Debugging endpoint; this is release-only."""
        endpoint = adb_transport.validate_endpoint(host, connect_port)
        async with ctx.action("phone_adb_wireless_disconnect", detail={"endpoint": endpoint}):
            if type(ctx.backend).__name__.lower().startswith("dry"):
                return "dry-run: no ADB disconnect was attempted"
            try:
                return await ctx.sync(adb_transport.disconnect, host, connect_port)
            except adb_transport.WirelessAdbError as error:
                raise ToolError(str(error)) from None

    def actor_name(token: str) -> str:
        try:
            return str(ctx.agents.profile(token)["username"])
        except ValueError as error:
            raise ToolError(str(error)) from None

    @server.tool()
    async def remote_phone_status(token: str) -> str:
        """List active Automizer remote-control sessions. Start a visible 10-minute session on the phone first."""
        actor = actor_name(token)
        async with ctx.action("remote_phone_status", detail={"actor": actor}):
            sessions = await ctx.sync(_remote_store().active_sessions)
            devices = await ctx.sync(_remote_store().enrolled_devices)
            return json.dumps({
                "devices": devices,
                "active_sessions": sessions,
            }, ensure_ascii=False)

    @server.tool()
    async def remote_phone_revoke(token: str, device_id: str) -> str:
        """Revoke an enrolled phone from the local PC. Requires owner approval; clears its stored key and cancels sessions."""
        actor = actor_name(token)
        prompt = f"Revoke Automizer remote-control access for device {device_id}? Its key will be erased and active sessions stopped."
        async with ctx.action(
            "remote_phone_revoke",
            detail={"device_id": device_id, "actor": actor},
            approval=prompt,
        ):
            try:
                await ctx.sync(_remote_store().revoke_device, device_id)
            except remote_control.RemoteControlError as error:
                raise ToolError(str(error)) from None
            return json.dumps({
                "revoked": True,
                "device_id": device_id,
                "actor": actor,
            }, ensure_ascii=False)

    @server.tool()
    async def remote_phone_stop(token: str, session_id: str) -> str:
        """Stop an active remote phone session from the PC. This is a release-only action and does not require approval.
        The phone stops accepting commands at its next poll; its local notification Stop remains available offline."""
        actor = actor_name(token)
        async with ctx.action("remote_phone_stop", detail={"session_id": session_id, "actor": actor}):
            try:
                stopped = await ctx.sync(_remote_store().stop_session, session_id)
            except remote_control.RemoteControlError as error:
                raise ToolError(str(error)) from None
            return json.dumps({
                "stopped": stopped["state"] == "stopped",
                "session_id": session_id,
                "actor": actor,
            }, ensure_ascii=False)

    @server.tool()
    async def remote_phone_command(token: str, session_id: str, action: str, arguments: dict) -> str:
        """Queue one approved typed action for a phone in an active Automizer session.
        Allowed actions: STATUS, TAP, SWIPE, TYPE_TEXT, BACK, HOME, RECENTS. Coordinates are normalized 0..1.
        Use remote_phone_screenshot for a separately approved one-time screen capture. Every action asks
        the owner for approval; the phone itself must already show its active-session notification."""
        actor = actor_name(token)
        action = str(action).strip().upper()
        if action == "SCREENSHOT":
            raise ToolError("Use remote_phone_screenshot for a separately approved capture and frame return.")
        try:
            normalized = remote_control.validate_action(action, arguments)
        except remote_control.RemoteControlError as error:
            raise ToolError(str(error)) from None
        detail = {"session_id": session_id, "action": action, "actor": actor}
        prompt = f"Allow {actor} to send {action} to your phone in the active Automizer remote-control session?"
        async with ctx.action("remote_phone_command", detail=detail, approval=prompt):
            if type(ctx.backend).__name__.lower().startswith("dry"):
                return "dry-run: no phone command was queued"
            try:
                queued = await ctx.sync(
                    _remote_store().enqueue, session_id, action, normalized, actor
                )
            except remote_control.RemoteControlError as error:
                raise ToolError(str(error)) from None
            return json.dumps({
                "queued": True,
                "command_id": queued["command_id"],
                "sequence": queued["sequence"],
                "expires_at": queued["expires_at"],
                "action": action,
                "issued_by": actor,
            }, ensure_ascii=False)

    @server.tool()
    async def remote_phone_screenshot(token: str, session_id: str) -> Image:
        """Request a one-time screenshot from the phone in an active, owner-started Automizer session.
        Requires owner approval. Android 11 or newer is required for this capture path.
        Returned frames are size-limited and deleted from local storage after retrieval."""
        actor = actor_name(token)
        prompt = f"Allow {actor} to capture and view the current screen of your paired phone?"
        async with ctx.action(
            "remote_phone_screenshot",
            detail={"session_id": session_id, "actor": actor},
            approval=prompt,
        ):
            if type(ctx.backend).__name__.lower().startswith("dry"):
                raise ToolError("dry-run: no screenshot was requested from the phone")
            try:
                queued = await ctx.sync(
                    _remote_store().enqueue, session_id, "SCREENSHOT", {"width": 1280}, actor
                )
            except remote_control.RemoteControlError as error:
                raise ToolError(str(error)) from None

            deadline = time.monotonic() + 22.0
            store = _remote_store()
            while time.monotonic() < deadline:
                data = await ctx.sync(store.frame_bytes, session_id, queued["command_id"])
                if data:
                    return Image(data=data, format="jpeg")
                status = await ctx.sync(store.command_status, queued["command_id"])
                if status["status"] in {"expired", "cancelled"}:
                    raise ToolError("The phone did not return a screenshot before the command expired.")
                if status["status"] == "acked" and not status["result"].get("ok", False):
                    reason = str(status["result"].get("message") or "The phone refused screenshot capture.")
                    raise ToolError(reason[:200])
                await asyncio.sleep(0.4)
            raise ToolError("The phone did not return a screenshot within 22 seconds. The command will expire automatically.")
