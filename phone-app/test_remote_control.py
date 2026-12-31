import json
import tempfile
import unittest
from pathlib import Path

from remote_control import (
    CLOCK_SKEW_MS,
    DEFAULT_COMMAND_TTL_SECONDS,
    MAX_PENDING_COMMANDS,
    RemoteControlError,
    RemoteControlStore,
    sign_request,
    validate_action,
)


class Clock:
    def __init__(self, now=1_800_000_000.0):
        self.value = now

    def __call__(self):
        return self.value

    def advance(self, seconds):
        self.value += seconds


class RemoteControlStoreTests(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.temp = tempfile.TemporaryDirectory()
        self.store = RemoteControlStore(
            ":memory:", clock=self.clock, frame_dir=Path(self.temp.name) / "frames"
        )
        self.device_id, self.secret = self.store.enroll_device()

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def start(self, duration=600):
        return self.store.start_session(self.device_id, "owner", duration)

    def test_enrollment_has_a_bounded_device_count_and_revocation_frees_a_slot(self):
        for _ in range(4):
            self.store.enroll_device()
        with self.assertRaisesRegex(RemoteControlError, "device limit"):
            self.store.enroll_device()
        self.store.revoke_device(self.device_id)
        replacement, _ = self.store.enroll_device()
        self.assertNotEqual(replacement, self.device_id)

    def test_database_stores_dpapi_ciphertext_not_the_raw_device_key(self):
        from remote_control import _DPAPI_PREFIX, _unprotect_secret

        row = self.store._db.execute(
            "SELECT secret FROM devices WHERE device_id=?", (self.device_id,)
        ).fetchone()
        stored = bytes(row["secret"])
        self.assertTrue(stored.startswith(_DPAPI_PREFIX))
        self.assertNotEqual(stored, self.secret)
        self.assertEqual(_unprotect_secret(stored), self.secret)

    def test_authentication_validates_hmac_timestamp_and_nonce(self):
        body = b'{"action":"STATUS"}'
        timestamp = int(self.clock() * 1000)
        nonce = "a" * 32
        signature = sign_request(self.secret, "POST", "/api/remote-control/poll", timestamp, nonce, body)

        self.assertTrue(self.store.authenticate(
            self.device_id, "POST", "/api/remote-control/poll", timestamp, nonce, body, signature
        ))
        with self.assertRaisesRegex(RemoteControlError, "already been used"):
            self.store.authenticate(
                self.device_id, "POST", "/api/remote-control/poll", timestamp, nonce, body, signature
            )

    def test_authentication_rejects_wrong_key_and_expired_timestamp(self):
        now = int(self.clock() * 1000)
        nonce = "b" * 32
        with self.assertRaisesRegex(RemoteControlError, "authentication failed"):
            self.store.authenticate(self.device_id, "POST", "/api/remote-control/poll", now, nonce, b"", "0" * 64)
        stale = now - CLOCK_SKEW_MS - 1
        signature = sign_request(self.secret, "POST", "/api/remote-control/poll", stale, "c" * 32, b"")
        with self.assertRaisesRegex(RemoteControlError, "timestamp has expired"):
            self.store.authenticate(
                self.device_id, "POST", "/api/remote-control/poll", stale, "c" * 32, b"", signature
            )

    def test_authentication_rejects_wrong_api_path_and_oversized_body(self):
        now = int(self.clock() * 1000)
        with self.assertRaisesRegex(RemoteControlError, "outside the remote-control API"):
            self.store.authenticate(self.device_id, "POST", "/api/act", now, "e" * 32, b"", "0" * 64)
        with self.assertRaisesRegex(RemoteControlError, "body is too large"):
            self.store.authenticate(
                self.device_id, "POST", "/api/remote-control/poll", now, "f" * 32,
                b"x" * 65537, "0" * 64
            )

    def test_revocation_erases_key_and_stops_active_session(self):
        session = self.start()
        queued = self.store.enqueue(session["session_id"], "BACK", {}, "owner")
        self.store.revoke_device(self.device_id)
        row = self.store._db.execute(
            "SELECT secret, revoked FROM devices WHERE device_id=?", (self.device_id,)
        ).fetchone()
        self.assertEqual(bytes(row["secret"]), bytes(32))
        self.assertEqual(row["revoked"], 1)
        self.assertEqual(self.store.session_status(session["session_id"])["state"], "stopped")
        self.assertEqual(self.store.command_status(queued["command_id"])["status"], "cancelled")
        listed = self.store.enrolled_devices()
        self.assertTrue(any(item["device_id"] == self.device_id and item["revoked"] for item in listed))

    def test_authentication_rejects_revoked_device(self):
        self.store.revoke_device(self.device_id)
        now = int(self.clock() * 1000)
        nonce = "d" * 32
        signature = sign_request(self.secret, "POST", "/api/remote-control/poll", now, nonce)
        with self.assertRaisesRegex(RemoteControlError, "not authorized"):
            self.store.authenticate(
                self.device_id, "POST", "/api/remote-control/poll", now, nonce, b"", signature
            )

    def test_session_is_bounded_and_only_one_can_be_active(self):
        with self.assertRaisesRegex(RemoteControlError, "between 60 and"):
            self.store.start_session(self.device_id, "owner", 0)
        started = self.start(120)
        self.assertEqual(started["state"], "active")
        self.assertEqual(started["expires_at"] - started["started_at"], 120)
        with self.assertRaisesRegex(RemoteControlError, "already active"):
            self.start()
        self.clock.advance(121)
        self.assertEqual(self.store.session_status(started["session_id"])["state"], "expired")
        self.assertEqual(self.start()["state"], "active")

    def test_commands_are_typed_bounded_and_queued_in_order(self):
        session = self.start()
        session_id = session["session_id"]
        first = self.store.enqueue(session_id, "TAP", {"x": 0.25, "y": 0.75}, "PC owner")
        second = self.store.enqueue(session_id, "TYPE_TEXT", {"text": "hello"}, "PC owner")
        delivered1 = self.store.fetch_next(session_id, self.device_id)
        delivered2 = self.store.fetch_next(session_id, self.device_id)
        self.assertEqual(delivered1["command_id"], first["command_id"])
        self.assertEqual(delivered1["args"], {"x": 0.25, "y": 0.75})
        self.assertEqual(delivered2["command_id"], second["command_id"])
        self.assertIsNone(self.store.fetch_next(session_id, self.device_id))

    def test_unknown_actions_and_unbounded_arguments_are_rejected(self):
        session = self.start()
        sid = session["session_id"]
        for action, args in [
            ("SHELL", {"command": "whoami"}),
            ("TAP", {"x": 2, "y": 0.5}),
            ("SWIPE", {"x1": 0, "y1": 0, "x2": 1, "y2": 1, "duration_ms": 5000}),
            ("TYPE_TEXT", {"text": "x" * 513}),
            ("HOME", {"package": "com.example.app"}),
        ]:
            with self.subTest(action=action, args=args):
                with self.assertRaises(RemoteControlError):
                    self.store.enqueue(sid, action, args, "owner")

    def test_queue_depth_is_bounded(self):
        sid = self.start()["session_id"]
        for index in range(MAX_PENDING_COMMANDS):
            self.store.enqueue(sid, "BACK", {}, "owner")
        with self.assertRaisesRegex(RemoteControlError, "queue is full"):
            self.store.enqueue(sid, "BACK", {}, "owner")

    def test_expired_command_is_never_delivered(self):
        sid = self.start()["session_id"]
        command = self.store.enqueue(sid, "BACK", {}, "owner", ttl_seconds=1)
        self.clock.advance(2)
        self.assertIsNone(self.store.fetch_next(sid, self.device_id))
        self.assertEqual(self.store.command_status(command["command_id"])["status"], "expired")

    def test_heartbeat_loss_expires_session_and_cancels_queued_commands(self):
        sid = self.start()["session_id"]
        queued = self.store.enqueue(sid, "BACK", {}, "owner")
        self.clock.advance(61)
        with self.assertRaisesRegex(RemoteControlError, "not active"):
            self.store.enqueue(sid, "HOME", {}, "owner")
        self.assertEqual(self.store.session_status(sid)["state"], "expired")
        self.assertEqual(self.store.command_status(queued["command_id"])["status"], "cancelled")

    def test_phone_poll_renews_the_session_heartbeat(self):
        sid = self.start()["session_id"]
        self.clock.advance(55)
        self.assertIsNone(self.store.fetch_next(sid, self.device_id))
        self.clock.advance(55)
        self.assertIsNone(self.store.fetch_next(sid, self.device_id))
        self.assertEqual(self.store.session_status(sid)["state"], "active")

    def test_stop_cancels_pending_and_blocks_new_commands(self):
        session = self.start()
        sid = session["session_id"]
        command = self.store.enqueue(sid, "BACK", {}, "owner")
        stopped = self.store.stop_session(sid)
        self.assertEqual(stopped["state"], "stopped")
        self.assertEqual(self.store.command_status(command["command_id"])["status"], "cancelled")
        with self.assertRaisesRegex(RemoteControlError, "not active"):
            self.store.enqueue(sid, "BACK", {}, "owner")

    def test_other_enrolled_device_cannot_read_stop_or_ack_session(self):
        session = self.start()
        sid = session["session_id"]
        other_id, _ = self.store.enroll_device()
        command = self.store.enqueue(sid, "BACK", {}, "owner")
        self.store.fetch_next(sid, self.device_id)
        with self.assertRaisesRegex(RemoteControlError, "not owned by this device"):
            self.store.session_status(sid, other_id)
        with self.assertRaisesRegex(RemoteControlError, "not owned by this device"):
            self.store.stop_session(sid, other_id)
        with self.assertRaisesRegex(RemoteControlError, "not owned by this device"):
            self.store.acknowledge(sid, command["command_id"], True, "ok", other_id)
        self.assertEqual(self.store.session_status(sid)["state"], "active")

    def test_wrong_device_cannot_poll_session(self):
        session = self.start()
        other_id, _ = self.store.enroll_device()
        with self.assertRaisesRegex(RemoteControlError, "not active for this device"):
            self.store.fetch_next(session["session_id"], other_id)

    def test_acknowledgement_is_idempotent_and_erases_text_payload(self):
        sid = self.start()["session_id"]
        command = self.store.enqueue(sid, "TYPE_TEXT", {"text": "sample text"}, "owner")
        self.store.fetch_next(sid, self.device_id)
        first = self.store.acknowledge(sid, command["command_id"], True, "sent")
        second = self.store.acknowledge(sid, command["command_id"], True, "sent")
        self.assertEqual(first, {"acknowledged": True, "duplicate": False})
        self.assertEqual(second, {"acknowledged": True, "duplicate": True})
        row = self.store._db.execute(
            "SELECT args_json FROM commands WHERE command_id=?", (command["command_id"],)
        ).fetchone()
        self.assertEqual(json.loads(row["args_json"]), {})
        with self.assertRaisesRegex(RemoteControlError, "different result"):
            self.store.acknowledge(sid, command["command_id"], False, "different")

    def test_session_stop_is_idempotent(self):
        sid = self.start()["session_id"]
        self.assertEqual(self.store.stop_session(sid)["state"], "stopped")
        self.assertEqual(self.store.stop_session(sid)["state"], "stopped")

    def test_frame_is_deleted_after_sixty_seconds_or_session_stop(self):
        sid = self.start()["session_id"]
        command = self.store.enqueue(sid, "SCREENSHOT", {"width": 320}, "owner")
        self.store.fetch_next(sid, self.device_id)
        self.store.record_frame(sid, self.device_id, command["command_id"], b"jpeg-bytes", 320, 180)
        row = self.store._db.execute(
            "SELECT file_path FROM frames WHERE command_id=?", (command["command_id"],)
        ).fetchone()
        path = Path(row["file_path"])
        self.assertTrue(path.exists())
        self.clock.advance(61)
        self.assertIsNone(self.store.frame_bytes(sid, command["command_id"]))
        self.assertFalse(path.exists())

    def test_unclaimed_frame_is_purged_after_five_minutes(self):
        sid = self.start()["session_id"]
        command = self.store.enqueue(sid, "SCREENSHOT", {"width": 320}, "owner")
        self.store.fetch_next(sid, self.device_id)
        self.store.record_frame(sid, self.device_id, command["command_id"], b"jpeg-bytes", 320, 180)
        row = self.store._db.execute(
            "SELECT file_path FROM frames WHERE command_id=?", (command["command_id"],)
        ).fetchone()
        path = Path(row["file_path"])
        self.clock.advance(301)
        self.assertEqual(self.store.purge_old_frames(), 1)
        self.assertFalse(path.exists())
        self.assertIsNone(self.store.frame_bytes(sid, command["command_id"]))

    def test_command_audit_records_the_local_issuer(self):
        sid = self.start()["session_id"]
        command = self.store.enqueue(sid, "BACK", {}, "Automizer PC")
        self.assertEqual(self.store.command_status(command["command_id"])["issued_by"], "Automizer PC")

    def test_sqlite_file_is_shared_between_pc_and_server_process_instances(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "remote-control.db"
            pc = RemoteControlStore(path, clock=self.clock)
            phone_server = RemoteControlStore(path, clock=self.clock)
            try:
                device_id, _ = pc.enroll_device()
                session = pc.start_session(device_id, "owner", 300)
                command = pc.enqueue(session["session_id"], "TAP", {"x": 0.2, "y": 0.8}, "local PC")
                received = phone_server.fetch_next(session["session_id"], device_id)
                self.assertEqual(received["command_id"], command["command_id"])
                self.assertEqual(received["args"], {"x": 0.2, "y": 0.8})
            finally:
                pc.close()
                phone_server.close()


class ActionValidationTests(unittest.TestCase):
    def test_allowed_action_contract(self):
        self.assertEqual(validate_action("SCREENSHOT", {"width": 800}), {"width": 800})
        self.assertEqual(validate_action("SWIPE", {
            "x1": 0, "y1": 0, "x2": 1, "y2": 1, "duration_ms": 250
        })["duration_ms"], 250)
        self.assertEqual(validate_action("RECENTS", {}), {})

    def test_requires_exact_fields_and_rejects_nan(self):
        with self.assertRaises(RemoteControlError):
            validate_action("BACK", {"extra": True})
        with self.assertRaises(RemoteControlError):
            validate_action("TAP", {"x": float("nan"), "y": 0.5})
        with self.assertRaises(RemoteControlError):
            validate_action("SCREENSHOT", {"width": True})


if __name__ == "__main__":
    unittest.main()
