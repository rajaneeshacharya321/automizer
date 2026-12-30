"""The phone app's two Auralis calls, passed on to the controller API of the Auralis server on this PC.

Contract: S:\\auralis\\docs\\integration\\PLAN.md. The controller token stays on the PC: it is read from Auralis's access
config on every call, sent only to a loopback address, and never put in an answer or an error message."""
from __future__ import annotations

import http.client
import json
import pathlib
import re
import time
from datetime import datetime
from urllib.parse import urlsplit

COMMANDS = ("RING", "RING_STOP", "STATUS_NOW", "BLACKOUT_STOP")  # stop-only safety action; no remote blackout start
WAITING = COMMANDS + ("STOP_RECOVERY",)                             # what can be shown as still waiting for the phone
ACTOR = "automizer-phone"
DEFAULT_URL = "http://127.0.0.1:8787"
API = "/auralis/controller/v1/"
TIMEOUT = 5.0
MAX_ANSWER = 64 * 1024
LOOPBACK = ("127.0.0.1", "localhost", "::1")
TOKEN = re.compile(r"[\x20-\x7e]{32,}")               # nothing that could break out of the header
UNREADABLE = "Auralis sent an answer that could not be read."


class Problem(Exception):
    """A message for the phone and the status it gets. Never 403: the app takes that as a wrong pairing code."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


def target(section, base: pathlib.Path) -> tuple[str, int, str]:
    """(host, port, token) from the [auralis] section of pcbridge.toml. A relative config_file starts at base."""
    if not isinstance(section, dict) or not section.get("config_file"):
        raise Problem("Auralis is not set up on the PC: add [auralis] url and config_file to pcbridge.toml.", 503)
    try:
        url = urlsplit(str(section.get("url") or DEFAULT_URL).strip())
        port = url.port or 8787
        ours = url.scheme == "http" and url.hostname in LOOPBACK and url.path in ("", "/") and not url.username
    except ValueError:
        ours = False
    if not ours:                                       # the token must not leave this PC
        raise Problem("The [auralis] url in pcbridge.toml must be this PC, like http://127.0.0.1:8787.", 503)
    try:
        token = json.loads((base / str(section["config_file"])).read_text(encoding="utf-8-sig")).get("controllerToken")
    except (OSError, ValueError, AttributeError):
        raise Problem("The Auralis access config named in pcbridge.toml cannot be read.", 503) from None
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        raise Problem("Set controllerToken (32 or more characters) in the Auralis access config.", 503)
    return url.hostname, port, token


def call(section, base: pathlib.Path, method: str, name: str, body: dict | None = None) -> dict:
    """One request to the controller API: the answer as a dict, or a Problem."""
    host, port, token = target(section, base)
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json"}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    link = http.client.HTTPConnection(host, port, timeout=TIMEOUT)    # uses no proxy and follows no redirect
    try:
        link.request(method, API + name, data, headers)
        reply = link.getresponse()
        status, raw = reply.status, reply.read(MAX_ANSWER + 1)
    except TimeoutError:
        raise Problem("Auralis did not answer in time.", 504) from None
    except (http.client.HTTPException, ValueError):
        raise Problem(UNREADABLE) from None
    except OSError:
        raise Problem("The Auralis server is not running on this PC.") from None
    finally:
        link.close()

    try:
        answer = json.loads(raw) if len(raw) <= MAX_ANSWER else None
    except (ValueError, RecursionError):
        answer = None
    if status == 200:
        if isinstance(answer, dict):
            return answer
        raise Problem(UNREADABLE)
    if status in (401, 403):
        raise Problem("Auralis refused the controller token. If you changed controllerToken, restart Auralis.")
    if status == 404:
        raise Problem("Auralis has no controller API: set controllerToken in its access config, then restart it.")
    if status == 429:
        raise Problem("Wait a few seconds between commands.", 429)
    error = answer.get("error") if isinstance(answer, dict) else None
    reason = f": {str(error).replace(token, '***')[:200]}" if error else "."
    raise Problem(f"Auralis answered {status}{reason}")


def _number(value, low: float = -1e15, high: float = 1e15):
    """value if it is a number inside the bounds (which also rules out NaN and infinity), else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if low <= value <= high else None


def _millis(value):
    """Unix ms from a number or an ISO 8601 time, or None."""
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value).timestamp() * 1000
        except (ValueError, OverflowError, OSError):
            return None
    value = _number(value, 1, 1e14)
    return None if value is None else int(value)


def _object(value) -> dict:
    return value if isinstance(value, dict) else {}


def _text(value) -> str:
    return value[:40] if isinstance(value, str) else ""


def status(section, base: pathlib.Path) -> dict:
    """What the Find phone screen shows: only these fields go on to the phone."""
    data = call(section, base, "GET", "status")
    battery, network, location = (_object(data.get(k)) for k in ("battery", "network", "location"))
    seen = _millis(data.get("lastContactAt"))
    pending = data.get("pendingCommand")
    if isinstance(pending, dict):
        pending = pending.get("command")
    latitude, longitude = _number(location.get("latitude"), -90, 90), _number(location.get("longitude"), -180, 180)
    available = location.get("available") is True and latitude is not None and longitude is not None
    connected = network.get("connected")
    return {
        "lastContactAt": seen,
        # the age is worked out here, so a phone with a wrong clock still shows the right "2 min ago"
        "secondsSinceContact": None if seen is None else max(0, int(time.time() - seen / 1000)),
        "recoveryActive": data.get("recoveryActive") is True,
        "ringActive": data.get("ringActive") is True,
        "battery": {"percent": _number(battery.get("percent"), 0, 100)},
        "network": {"value": _text(network.get("value")),
                    "connected": connected if isinstance(connected, bool) else None},
        "location": {"available": available, "latitude": latitude if available else None,
                     "longitude": longitude if available else None,
                     "accuracyMeters": _number(location.get("accuracyMeters"), 0) if available else None,
                     "freshness": _text(location.get("freshness"))},
        "pendingCommand": pending if pending in WAITING else "",
    }


def command(section, base: pathlib.Path, name) -> dict:
    if name not in COMMANDS:
        raise Problem("The app can only send Ring, Stop ring and Refresh.", 400)
    data = call(section, base, "POST", "command", {"command": name, "actor": ACTOR})
    if data.get("queued") is not True:
        raise Problem("Auralis did not queue the command.")
    return {"queued": True, "command": name, "expiresAt": _millis(data.get("expires_at"))}
