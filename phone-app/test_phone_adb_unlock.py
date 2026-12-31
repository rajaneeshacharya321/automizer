import subprocess
import unittest
from unittest.mock import patch

import server


class PhoneAdbUnlockTests(unittest.TestCase):
    def setUp(self):
        self.devices = patch.object(
            server, "adb_phone_devices",
            return_value=[{"serial": "192.168.1.50:37123", "state": "device"}],
        )
        self.devices.start()
        self.addCleanup(self.devices.stop)
        self.adb_path = patch.object(server.shutil, "which", return_value="C:\\Android\\adb.exe")
        self.adb_path.start()
        self.addCleanup(self.adb_path.stop)
        self.sleep = patch.object(server.time, "sleep")
        self.sleep.start()
        self.addCleanup(self.sleep.stop)
        self.note = patch.object(server.automation, "note")
        self.note.start()
        self.addCleanup(self.note.stop)

    def test_unlock_uses_dpapi_credential_only_over_stdin_and_verifies_once(self):
        responses = [
            subprocess.CompletedProcess([], 0, b"", b""),  # wake
            subprocess.CompletedProcess([], 0, b"isKeyguardShowing=true", b""),  # before
            subprocess.CompletedProcess([], 0, b"", b""),  # stdin script
            subprocess.CompletedProcess([], 0, b"isKeyguardShowing=false", b""),  # after
        ]
        with patch.object(server.subprocess, "run", side_effect=responses) as run, \
             patch.object(server.phone_unlock_flow, "load_password", return_value="P@ssword") as load, \
             patch.object(server.phone_unlock_flow, "prompt_password_setup") as prompt:
            result = server.phone_adb_action("unlock", "192.168.1.50:37123")

        self.assertTrue(result["unlocked"])
        self.assertEqual(result["attempts"], 1)
        load.assert_called_once_with()
        prompt.assert_not_called()
        self.assertEqual(run.call_count, 4)
        unlock_call = run.call_args_list[2]
        self.assertEqual(unlock_call.args[0][-2:], ["shell", "-T"])
        self.assertIn(b"input text P\ninput text @\ninput text s", unlock_call.kwargs["input"])
        self.assertNotIn("P@ssword", " ".join(unlock_call.args[0]))

    def test_already_unlocked_phone_never_loads_or_sends_password(self):
        responses = [
            subprocess.CompletedProcess([], 0, b"", b""),
            subprocess.CompletedProcess([], 0, b"isKeyguardShowing=false", b""),
        ]
        with patch.object(server.subprocess, "run", side_effect=responses) as run, \
             patch.object(server.phone_unlock_flow, "load_password") as load:
            result = server.phone_adb_action("unlock", "192.168.1.50:37123")
        self.assertTrue(result["already_unlocked"])
        self.assertEqual(result["attempts"], 0)
        load.assert_not_called()
        self.assertEqual(run.call_count, 2)

    def test_cancelled_local_password_prompt_sends_no_unlock_input(self):
        responses = [
            subprocess.CompletedProcess([], 0, b"", b""),
            subprocess.CompletedProcess([], 0, b"isKeyguardShowing=true", b""),
        ]
        with patch.object(server.subprocess, "run", side_effect=responses) as run, \
             patch.object(server.phone_unlock_flow, "load_password", return_value=None), \
             patch.object(server.phone_unlock_flow, "prompt_password_setup", return_value=None):
            result = server.phone_adb_action("unlock", "192.168.1.50:37123")
        self.assertTrue(result["cancelled"])
        self.assertEqual(result["attempts"], 0)
        self.assertEqual(run.call_count, 2)

    def test_failed_unlock_is_not_retried(self):
        responses = [
            subprocess.CompletedProcess([], 0, b"", b""),
            subprocess.CompletedProcess([], 0, b"isKeyguardShowing=true", b""),
            subprocess.CompletedProcess([], 0, b"", b""),
            subprocess.CompletedProcess([], 0, b"isKeyguardShowing=true", b""),
        ]
        with patch.object(server.subprocess, "run", side_effect=responses) as run, \
             patch.object(server.phone_unlock_flow, "load_password", return_value="P@ssword"):
            result = server.phone_adb_action("unlock", "192.168.1.50:37123")
        self.assertFalse(result["unlocked"])
        self.assertEqual(result["attempts"], 1)
        self.assertEqual(run.call_count, 4)


if __name__ == "__main__":
    unittest.main()
