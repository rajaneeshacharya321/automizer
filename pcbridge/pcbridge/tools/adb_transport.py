"""Owner-controlled Android Wireless Debugging over private networks.

This adapter intentionally supports only Android's modern paired TLS transport.
It does not implement legacy `adb tcpip 5555` or accept public endpoints.
"""
from __future__ import annotations

import ipaddress
import os
import re
import shutil
import subprocess
from typing import Callable

PRIVATE_NETWORKS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("100.64.0.0/10"),  # Tailscale IPv4 CGNAT range
    ipaddress.ip_network("fc00::/7"),       # private IPv6 ULA (including Tailscale ULA)
)
LEGACY_ADB_PORT = 5555


class WirelessAdbError(ValueError):
    """The private Wireless Debugging transport could not be used safely."""


def validate_endpoint(host: str, port: int) -> str:
    """Return a canonical private IP endpoint; reject hostnames and public addresses."""
    raw_host = str(host or "").strip()
    if not raw_host or "%" in raw_host or any(ch in raw_host for ch in "/\\\\\r\n\t"):
        raise WirelessAdbError("Use the phone's private-network IP address, not a URL or hostname.")
    try:
        address = ipaddress.ip_address(raw_host.strip("[]"))
    except ValueError:
        raise WirelessAdbError("Only a literal private IPv4/IPv6 address is accepted.") from None

    if address.is_loopback or address.is_link_local or address.is_multicast or address.is_unspecified:
        raise WirelessAdbError("Loopback, link-local, multicast and unspecified addresses are not allowed.")
    if not any(address in network for network in PRIVATE_NETWORKS):
        raise WirelessAdbError("ADB endpoints must be on a private LAN or the Tailscale CGNAT/ULA range.")
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise WirelessAdbError("Port must be an integer between 1 and 65535.")
    if port == LEGACY_ADB_PORT:
        raise WirelessAdbError("Port 5555 is reserved here for rejecting legacy adb tcpip; use the current Wireless Debugging TLS port.")
    rendered_host = f"[{address.compressed}]" if address.version == 6 else address.compressed
    return f"{rendered_host}:{port}"


def validate_pairing_code(code: str) -> str:
    value = str(code or "").strip()
    if not re.fullmatch(r"\d{6}", value):
        raise WirelessAdbError("Android Wireless Debugging pairing code must contain exactly six digits.")
    return value


def adb_executable() -> str:
    exe = shutil.which("adb")
    if exe:
        return exe
    fallback = os.path.expandvars(r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe")
    if os.path.isfile(fallback):
        return fallback
    raise WirelessAdbError("adb was not found. Install Android SDK Platform-Tools first.")


def _run_adb(
    args: list[str],
    *,
    input_data: bytes | None = None,
    timeout: float = 20.0,
    runner: Callable = subprocess.run,
    executable: str | None = None,
    redact: str = "",
) -> str:
    try:
        result = runner(
            [executable or adb_executable(), *args],
            capture_output=True,
            input=input_data,
            timeout=timeout,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except subprocess.TimeoutExpired:
        raise WirelessAdbError("ADB timed out. The phone may be offline or its pairing dialog may have expired.") from None
    except OSError as error:
        raise WirelessAdbError(f"Could not start adb: {error}") from None

    stdout = result.stdout.decode(errors="replace") if isinstance(result.stdout, bytes) else str(result.stdout or "")
    stderr = result.stderr.decode(errors="replace") if isinstance(result.stderr, bytes) else str(result.stderr or "")
    output = (stdout + ("\n" + stderr if stderr else "")).strip()
    if redact:
        output = output.replace(redact, "[redacted]")
    if result.returncode:
        raise WirelessAdbError(output[:400] or "ADB command failed.")
    return output[:400]


def pair(
    host: str,
    port: int,
    pairing_code: str,
    *,
    runner: Callable = subprocess.run,
    executable: str | None = None,
) -> str:
    """Pair this PC with the phone's temporary TLS pairing listener.

    The six-digit code is sent through stdin rather than placed in the process
    command line or audit metadata.
    """
    endpoint = validate_endpoint(host, port)
    code = validate_pairing_code(pairing_code)
    output = _run_adb(
        ["pair", endpoint],
        input_data=(code + "\n").encode("ascii"),
        timeout=25,
        runner=runner,
        executable=executable,
        redact=code,
    )
    low = output.lower()
    if "successfully paired" not in low and "already paired" not in low:
        raise WirelessAdbError(output or "ADB did not confirm pairing.")
    return output


def connect(
    host: str,
    port: int,
    *,
    runner: Callable = subprocess.run,
    executable: str | None = None,
) -> str:
    """Connect to the separate TLS ADB endpoint shown by Wireless Debugging."""
    endpoint = validate_endpoint(host, port)
    output = _run_adb(["connect", endpoint], runner=runner, executable=executable)
    low = output.lower()
    if "connected to" not in low and "already connected to" not in low:
        raise WirelessAdbError(output or "ADB did not confirm the connection.")
    return output


def disconnect(
    host: str,
    port: int,
    *,
    runner: Callable = subprocess.run,
    executable: str | None = None,
) -> str:
    """Disconnect only the specified private Wireless Debugging endpoint."""
    endpoint = validate_endpoint(host, port)
    return _run_adb(["disconnect", endpoint], runner=runner, executable=executable)


def parse_devices(output: str) -> list[dict[str, str]]:
    """Parse online/offline transports from `adb devices -l` output."""
    devices = []
    for line in str(output or "").splitlines():
        parts = line.split()
        if len(parts) < 2 or parts[0] in {"List", "*"} or parts[1] not in {"device", "offline", "unauthorized", "recovery", "sideload"}:
            continue
        devices.append({"serial": parts[0], "state": parts[1], "details": " ".join(parts[2:])})
    return devices


def validate_device_serial(serial: str) -> str:
    """Allow USB/emulator serials and private Wireless Debugging IP:port serials only."""
    value = str(serial or "").strip()
    if not value:
        raise WirelessAdbError("An exact ADB device serial is required.")

    # The standard Android emulator serial is a local ADB transport, not a
    # network endpoint. Physical USB serials are opaque and normally contain
    # no colon; preserve both local transport types.
    if value.startswith("emulator-") or ":" not in value:
        return value

    if value.startswith("["):
        closing = value.find("]")
        if closing < 0 or value[closing + 1:closing + 2] != ":":
            raise WirelessAdbError("IPv6 ADB serials must use the [address]:port form.")
        host = value[1:closing]
        port_text = value[closing + 2:]
    else:
        if value.count(":") != 1:
            raise WirelessAdbError("IPv6 ADB serials must use the [address]:port form.")
        host, separator, port_text = value.rpartition(":")
        if not separator:
            raise WirelessAdbError("ADB network serial must be an IP address and port.")

    if not port_text.isdigit():
        raise WirelessAdbError("ADB network serial must include a numeric port.")
    validate_endpoint(host, int(port_text))
    return value


def resolve_device_serial(requested: str, devices_output: str) -> str:
    """Select one safe online device, refusing ambiguous or public network transports."""
    devices = parse_devices(devices_output)
    online = [device["serial"] for device in devices if device["state"] == "device"]
    wanted = str(requested or "").strip()
    if wanted:
        if wanted not in online:
            raise WirelessAdbError("That device serial is not currently connected and authorized. Check phone_status.")
        return validate_device_serial(wanted)

    safe_online = []
    for serial in online:
        try:
            safe_online.append(validate_device_serial(serial))
        except WirelessAdbError:
            continue
    if not safe_online:
        raise WirelessAdbError("No USB or private Wireless Debugging ADB device is connected.")
    if len(safe_online) > 1:
        raise WirelessAdbError("More than one ADB device is connected and safe for control. Supply the exact serial from phone_status.")
    return safe_online[0]
