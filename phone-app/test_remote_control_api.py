import base64
import http.client
import json
import secrets
import tempfile
from pathlib import Path
from io import BytesIO

from PIL import Image
import threading
import time
import unittest
from unittest import mock

import server
from remote_control import RemoteControlStore, sign_request, _DPAPI_PREFIX


PAIR_CODE = "test-pairing-code"


class RemoteControlHttpApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.previous_store = server.REMOTE_CONTROL
        self.previous_code = getattr(server, "CODE", None)
        server.REMOTE_CONTROL = RemoteControlStore(f"{self.temp.name}/control.db")
        server.CODE = PAIR_CODE
        self.httpd = server.Server(("127.0.0.1", 0), server.Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.httpd.server_address[1]

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        server.REMOTE_CONTROL.close()
        server.REMOTE_CONTROL = self.previous_store
        if self.previous_code is not None:
            server.CODE = self.previous_code
        self.temp.cleanup()

    def request(self, path, body=None, *, pair_code=None, secret=None, device_id=None, method="POST"):
        raw = json.dumps(body or {}, ensure_ascii=False, separators=(",", ":")).encode()
        headers = {"Content-Type": "application/json"}
        if pair_code is not None:
            headers["X-Code"] = pair_code
        if secret is not None and device_id is not None:
            timestamp = int(time.time() * 1000)
            nonce = secrets.token_hex(16)
            headers["X-Control-Time"] = str(timestamp)
            headers["X-Control-Nonce"] = nonce
            headers["X-Control-Signature"] = sign_request(secret, method, path, timestamp, nonce, raw)
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        try:
            connection.request(method, path, body=raw, headers=headers)
            response = connection.getresponse()
            payload = response.read()
            try:
                parsed = json.loads(payload or b"{}")
            except json.JSONDecodeError:
                parsed = {}
            return response.status, parsed
        finally:
            connection.close()

    def enroll(self):
        status, payload = self.request("/api/remote-control/enroll", pair_code=PAIR_CODE)
        self.assertEqual(status, 200, payload)
        return payload["device_id"], bytes.fromhex(payload["secret"])

    def signed(self, path, body, device_id, secret):
        return self.request(path, body, secret=secret, device_id=device_id)

    def test_phone_adb_action_requires_one_authorized_selected_device(self):
        with mock.patch.object(server, "adb_phone_devices", return_value=[
            {"serial": "usb-phone", "state": "device", "details": ""},
            {"serial": "offline-phone", "state": "offline", "details": ""},
        ]), mock.patch.object(server.shutil, "which", return_value="C:/Android/adb.exe"), mock.patch.object(
            server.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="", stderr="")
        ) as run:
            result = server.phone_adb_action("screen_off", "usb-phone")
        self.assertEqual(result, {"action": "screen_off", "serial": "usb-phone", "requested": True})
        self.assertEqual(run.call_args.args[0], ["C:/Android/adb.exe", "-s", "usb-phone", "shell", "input", "keyevent", "223"])

    def test_phone_adb_action_refuses_ambiguous_or_unauthorized_device(self):
        with mock.patch.object(server, "adb_phone_devices", return_value=[
            {"serial": "usb-phone", "state": "device", "details": ""},
            {"serial": "wifi-phone", "state": "device", "details": ""},
        ]):
            with self.assertRaisesRegex(ValueError, "Select one authorized"):
                server.phone_adb_action("restart", "")
            with self.assertRaisesRegex(ValueError, "not currently connected"):
                server.phone_adb_action("restart", "other-phone")

    def test_phone_adb_route_requires_pairing_code(self):
        with mock.patch.object(server, "phone_adb_action", return_value={"requested": True}) as action:
            status, _ = self.request("/api/phone-adb", {"action": "screen_wake", "serial": "usb-phone"})
            self.assertEqual(status, 403)
            status, reply = self.request(
                "/api/phone-adb", {"action": "screen_wake", "serial": "usb-phone"}, pair_code=PAIR_CODE
            )
        self.assertEqual(status, 200, reply)
        action.assert_called_once_with("screen_wake", "usb-phone")

    def test_enrollment_requires_existing_pairing_code(self):
        status, _ = self.request("/api/remote-control/enroll", pair_code="wrong")
        self.assertEqual(status, 403)
        status, payload = self.request("/api/remote-control/enroll", pair_code=PAIR_CODE)
        self.assertEqual(status, 200)
        self.assertEqual(len(bytes.fromhex(payload["secret"])), 32)

    def test_start_poll_result_and_stop_round_trip(self):
        device_id, secret = self.enroll()
        status, session = self.signed("/api/remote-control/start", {
            "device_id": device_id, "owner": "owner", "duration_seconds": 300
        }, device_id, secret)
        self.assertEqual(status, 200, session)
        sid = session["session_id"]
        status, state = self.signed("/api/remote-control/state", {
            "device_id": device_id, "session_id": sid
        }, device_id, secret)
        self.assertEqual(status, 200)
        self.assertEqual(state["state"], "active")

        queued = server.REMOTE_CONTROL.enqueue(
            sid, "TAP", {"x": 0.5, "y": 0.25}, "local Automizer PC"
        )
        status, reply = self.signed("/api/remote-control/poll", {
            "device_id": device_id, "session_id": sid
        }, device_id, secret)
        self.assertEqual(status, 200, reply)
        self.assertEqual(reply["command"]["command_id"], queued["command_id"])
        self.assertEqual(reply["command"]["args"], {"x": 0.5, "y": 0.25})

        status, ack = self.signed("/api/remote-control/result", {
            "device_id": device_id, "session_id": sid, "command_id": queued["command_id"],
            "ok": True, "message": "tap dispatched"
        }, device_id, secret)
        self.assertEqual(status, 200, ack)
        self.assertTrue(ack["acknowledged"])

        status, stopped = self.signed("/api/remote-control/stop", {
            "device_id": device_id, "session_id": sid
        }, device_id, secret)
        self.assertEqual(status, 200, stopped)
        self.assertEqual(stopped["state"], "stopped")

    def test_screenshot_frame_upload_requires_an_outstanding_screenshot_command(self):
        device_id, secret = self.enroll()
        status, session = self.signed("/api/remote-control/start", {
            "device_id": device_id, "owner": "owner", "duration_seconds": 300
        }, device_id, secret)
        self.assertEqual(status, 200)
        sid = session["session_id"]
        command = server.REMOTE_CONTROL.enqueue(sid, "SCREENSHOT", {"width": 320}, "local PC")
        delivered = server.REMOTE_CONTROL.fetch_next(sid, device_id)
        self.assertEqual(delivered["command_id"], command["command_id"])

        output = BytesIO()
        Image.new("RGB", (320, 180), (30, 70, 120)).save(output, format="JPEG")
        payload = {
            "device_id": device_id,
            "session_id": sid,
            "command_id": command["command_id"],
            "image_base64": base64.b64encode(output.getvalue()).decode("ascii"),
        }
        status, reply = self.signed("/api/remote-control/frame", payload, device_id, secret)
        self.assertEqual(status, 200, reply)
        self.assertTrue(reply["received"])
        stored_path = server.REMOTE_CONTROL._db.execute(
            "SELECT file_path FROM frames WHERE command_id=?", (command["command_id"],)
        ).fetchone()["file_path"]
        stored_frame = Path(stored_path).read_bytes()
        self.assertTrue(stored_frame.startswith(_DPAPI_PREFIX))
        self.assertNotEqual(stored_frame, output.getvalue())
        frame = server.REMOTE_CONTROL.frame_bytes(sid, command["command_id"])
        self.assertIsNotNone(frame)
        self.assertTrue(frame.startswith(bytes.fromhex("ffd8")))
        self.assertIsNone(server.REMOTE_CONTROL.frame_bytes(sid, command["command_id"]))

    def test_frame_upload_rejects_wrong_command_type_and_device(self):
        device_id, secret = self.enroll()
        other_id, other_secret = server.REMOTE_CONTROL.enroll_device()
        session = server.REMOTE_CONTROL.start_session(device_id, "owner", 300)
        command = server.REMOTE_CONTROL.enqueue(session["session_id"], "TAP", {"x": 0.5, "y": 0.5}, "PC")
        server.REMOTE_CONTROL.fetch_next(session["session_id"], device_id)
        output = BytesIO()
        Image.new("RGB", (100, 100)).save(output, format="JPEG")
        payload = {
            "device_id": other_id,
            "session_id": session["session_id"],
            "command_id": command["command_id"],
            "image_base64": base64.b64encode(output.getvalue()).decode("ascii"),
        }
        status, _ = self.signed("/api/remote-control/frame", payload, other_id, other_secret)
        self.assertEqual(status, 400)

    def test_remote_session_state_is_bound_to_the_calling_device(self):
        device_id, secret = self.enroll()
        other_id, other_secret = self.enroll()
        session = server.REMOTE_CONTROL.start_session(device_id, "owner", 300)
        status, _ = self.signed("/api/remote-control/state", {
            "device_id": other_id, "session_id": session["session_id"]
        }, other_id, other_secret)
        self.assertEqual(status, 400)

    def test_remote_auth_is_required_and_does_not_create_a_public_enqueue_route(self):
        device_id, secret = self.enroll()
        status, _ = self.request("/api/remote-control/start", {
            "device_id": device_id, "owner": "owner"
        })
        self.assertEqual(status, 401)
        status, _ = self.signed("/api/remote-control/command", {
            "device_id": device_id, "action": "TAP", "args": {"x": 0.5, "y": 0.5}
        }, device_id, secret)
        self.assertEqual(status, 401)
        self.assertEqual(server.REMOTE_CONTROL.active_sessions(), [])

    def test_wrong_device_key_cannot_start_session(self):
        device_id, _ = self.enroll()
        status, _ = self.signed("/api/remote-control/start", {
            "device_id": device_id, "owner": "owner"
        }, device_id, b"x" * 32)
        self.assertEqual(status, 401)
        self.assertEqual(server.REMOTE_CONTROL.active_sessions(), [])


if __name__ == "__main__":
    unittest.main()
