import base64
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from network_admin import (
    download_node_file, request_bridge_status, request_device_reboot,
    request_screen_blackout, request_screen_lock, request_screen_wake,
)


class ControllerDownloadTests(unittest.TestCase):
    def test_bridge_status_cli_uses_typed_command_and_polls_result(self):
        responses = [
            {"command_id": "c" * 32, "status": "pending"},
            {"command_id": "c" * 32, "status": "completed",
             "result": {"ok": True, "readiness": "ready", "uid": 2000}},
        ]
        with patch("network_admin.request", side_effect=responses) as request:
            result = request_bridge_status(
                "https://network.example", {"controller_id": "controller-x"},
                "node-x", timeout=5, poll_interval=0,
            )
        self.assertEqual(result["result"]["readiness"], "ready")
        self.assertEqual(request.call_args_list[0].args[1], "POST")
        self.assertEqual(request.call_args_list[0].args[3],
                         {"action": "device.bridge.status", "args": {}})
        self.assertEqual(request.call_args_list[1].args[1], "GET")

    def test_screen_lock_cli_never_accepts_custom_shell_payload(self):
        responses = [
            {"command_id": "d" * 32, "status": "pending"},
            {"command_id": "d" * 32, "status": "completed",
             "result": {"ok": False, "status": "needs_owner_setup"}},
        ]
        with patch("network_admin.request", side_effect=responses) as request:
            result = request_screen_lock(
                "https://network.example", {"controller_id": "controller-x"},
                "node-x", timeout=5, poll_interval=0,
            )
        self.assertEqual(result["result"]["status"], "needs_owner_setup")
        self.assertEqual(request.call_args_list[0].args[3],
                         {"action": "device.screen.lock", "args": {}})

    def test_screen_blackout_cli_uses_fixed_duration_argument(self):
        responses = [
            {"command_id": "e" * 32, "status": "pending"},
            {"command_id": "e" * 32, "status": "completed",
             "result": {"ok": True, "status": "blackout_active", "local_escape": "tap_anywhere"}},
        ]
        with patch("network_admin.request", side_effect=responses) as request:
            result = request_screen_blackout(
                "https://network.example", {"controller_id": "controller-x"},
                "node-x", seconds=120, timeout=5, poll_interval=0,
            )
        self.assertEqual(result["result"]["local_escape"], "tap_anywhere")
        self.assertEqual(request.call_args_list[0].args[3],
                         {"action": "device.screen.blackout", "args": {"seconds": 120}})

    def test_screen_wake_cli_uses_only_the_stop_action(self):
        responses = [
            {"command_id": "f" * 32, "status": "pending"},
            {"command_id": "f" * 32, "status": "completed",
             "result": {"ok": True, "status": "blackout_stopped"}},
        ]
        with patch("network_admin.request", side_effect=responses) as request:
            result = request_screen_wake(
                "https://network.example", {"controller_id": "controller-x"},
                "node-x", timeout=5, poll_interval=0,
            )
        self.assertEqual(result["result"]["status"], "blackout_stopped")
        self.assertEqual(request.call_args_list[0].args[3],
                         {"action": "device.screen.blackout.stop", "args": {}})

    def test_device_reboot_cli_uses_fixed_no_argument_action(self):
        responses = [
            {"command_id": "9" * 32, "status": "pending"},
            {"command_id": "9" * 32, "status": "completed",
             "result": {"ok": False, "status": "needs_device_owner"}},
        ]
        with patch("network_admin.request", side_effect=responses) as request:
            result = request_device_reboot(
                "https://network.example", {"controller_id": "controller-x"},
                "node-x", timeout=5, poll_interval=0,
            )
        self.assertEqual(result["result"]["status"], "needs_device_owner")
        self.assertEqual(request.call_args_list[0].args[3],
                         {"action": "device.reboot", "args": {}})

    def test_download_writes_only_after_hash_verification(self):
        payload = b"exported phone bytes"
        digest = hashlib.sha256(payload).hexdigest()
        responses = [
            {"job_id": "a" * 32, "status": "complete", "size": len(payload),
             "chunk_size": 262144, "sha256": digest},
            {"offset": 0, "data_b64": base64.b64encode(payload).decode(),
             "chunk_sha256": digest},
        ]
        with tempfile.TemporaryDirectory() as folder:
            with patch("network_admin.request", side_effect=responses):
                result = download_node_file(
                    "https://network.example", {"controller_id": "controller-x"},
                    "node-x", "selected-folder", "Download/file.bin",
                    Path(folder), "received/file.bin",
                )
            target = Path(folder) / "received" / "file.bin"
            self.assertEqual(target.read_bytes(), payload)
            self.assertEqual(result["sha256"], digest)

    def test_existing_job_can_be_resumed_without_creating_a_second_transfer(self):
        payload = b"resume me"
        digest = hashlib.sha256(payload).hexdigest()
        responses = [
            {"job_id": "b" * 32, "status": "complete", "size": len(payload),
             "chunk_size": 262144, "sha256": digest, "path": "Download/file.bin",
             "volume_id": "selected-folder"},
            {"offset": 0, "data_b64": base64.b64encode(payload).decode(),
             "chunk_sha256": digest},
        ]
        with tempfile.TemporaryDirectory() as folder:
            with patch("network_admin.request", side_effect=responses) as request:
                download_node_file(
                    "https://network.example", {"controller_id": "controller-x"},
                    "node-x", "selected-folder", "Download/file.bin",
                    Path(folder), "file.bin", job_id="b" * 32,
                )
            self.assertEqual(request.call_args_list[0].args[1], "GET")
            self.assertIn("/transfers/" + "b" * 32, request.call_args_list[0].args[2])

    def test_rejects_traversal_before_contacting_server(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch("network_admin.request") as request:
                with self.assertRaises(ValueError):
                    download_node_file(
                        "https://network.example", {}, "node-x", "selected-folder",
                        "../private.txt", Path(folder), "out.txt",
                    )
                request.assert_not_called()

    def test_refuses_existing_destination_without_overwrite(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "out.bin"
            target.write_bytes(b"keep")
            with patch("network_admin.request") as request:
                with self.assertRaises(FileExistsError):
                    download_node_file(
                        "https://network.example", {}, "node-x", "selected-folder",
                        "file.bin", Path(folder), "out.bin",
                    )
                request.assert_not_called()


if __name__ == "__main__":
    unittest.main()
