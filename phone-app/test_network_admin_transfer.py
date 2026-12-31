import base64
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from network_admin import download_node_file


class ControllerDownloadTests(unittest.TestCase):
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
