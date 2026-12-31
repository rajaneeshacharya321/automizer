import tempfile
import unittest
from pathlib import Path

from storage_bridge import StorageBridgeError, StorageIndex, normalize_path


class StorageIndexTests(unittest.TestCase):
    def setUp(self):
        self.index = StorageIndex(":memory:")
        self.device = "android-device-001"
        self.volume = "internal"

    def tearDown(self):
        self.index.close()

    def scan(self, entries, *, complete, inaccessible=()):
        return self.index.apply_snapshot(
            self.device, self.volume, entries, complete=complete,
            inaccessible_prefixes=inaccessible,
        )

    def test_initial_snapshot_and_directory_first_browsing(self):
        self.scan([
            {"path": "Download", "kind": "directory"},
            {"path": "DCIM", "kind": "directory"},
            {"path": "Download/report.pdf", "kind": "file", "size": 1200,
             "modified_ns": 123, "mime_type": "application/pdf"},
            {"path": "DCIM/photo.jpg", "kind": "file", "size": 5000},
        ], complete=True)
        root = self.index.children(self.device, self.volume)
        self.assertEqual([row["name"] for row in root], ["DCIM", "Download"])
        files = self.index.children(self.device, self.volume, "Download")
        self.assertEqual(files[0]["size"], 1200)
        overview = self.index.overview(self.device)
        self.assertEqual(overview["entries"], 4)
        self.assertEqual(overview["indexed_bytes"], 6200)

    def test_incomplete_scan_never_deletes_missing_entries(self):
        self.scan([
            {"path": "DCIM", "kind": "directory"},
            {"path": "DCIM/old.jpg", "kind": "file", "size": 20},
        ], complete=True)
        result = self.scan([{"path": "DCIM", "kind": "directory"}], complete=False)
        self.assertEqual(result["removed"], 0)
        self.assertEqual(len(self.index.children(self.device, self.volume, "DCIM")), 1)

    def test_complete_scan_removes_missing_entries(self):
        self.scan([
            {"path": "Download", "kind": "directory"},
            {"path": "Download/old.txt", "kind": "file", "size": 8},
        ], complete=True)
        result = self.scan([{"path": "Download", "kind": "directory"}], complete=True)
        self.assertEqual(result["removed"], 1)
        self.assertEqual(self.index.children(self.device, self.volume, "Download"), [])

    def test_complete_scan_preserves_inaccessible_subtree(self):
        self.scan([
            {"path": "Android", "kind": "directory"},
            {"path": "Android/data", "kind": "directory"},
            {"path": "Android/data/private", "kind": "directory"},
            {"path": "Download", "kind": "directory"},
        ], complete=True)
        result = self.scan([
            {"path": "Android", "kind": "directory"},
            {"path": "Download", "kind": "directory"},
        ], complete=True, inaccessible=("Android/data",))
        self.assertEqual(result["removed"], 0)
        children = self.index.children(self.device, self.volume, "Android/data")
        self.assertEqual(children[0]["name"], "private")

    def test_devices_and_volumes_are_isolated(self):
        self.scan([{"path": "a.txt", "kind": "file", "size": 5}], complete=True)
        self.index.apply_snapshot("another-device", "internal", [
            {"path": "b.txt", "kind": "file", "size": 8}
        ], complete=True)
        self.assertEqual(self.index.children(self.device, self.volume)[0]["name"], "a.txt")
        self.assertEqual(self.index.children("another-device", self.volume)[0]["name"], "b.txt")
        self.index.apply_snapshot(self.device, "sd-card", [
            {"path": "c.txt", "kind": "file", "size": 12}
        ], complete=True)
        self.assertEqual(self.index.overview(self.device)["files"], 2)

    def test_index_persists_between_store_instances(self):
        with tempfile.TemporaryDirectory() as folder:
            database = Path(folder) / "storage-index.db"
            first = StorageIndex(database)
            try:
                first.apply_snapshot(self.device, self.volume, [
                    {"path": "Pictures", "kind": "directory"},
                    {"path": "Pictures/one.jpg", "kind": "file", "size": 99},
                ], complete=True)
            finally:
                first.close()
            second = StorageIndex(database)
            try:
                rows = second.children(self.device, self.volume, "Pictures")
                self.assertEqual(rows[0]["name"], "one.jpg")
                self.assertEqual(rows[0]["size"], 99)
            finally:
                second.close()

    def test_paths_reject_absolute_traversal_and_backslash_forms(self):
        for path in ("../secret", "a/../../secret", "/absolute", "C:/secret", "a\\b", "a//b", "a/./b"):
            with self.subTest(path=path), self.assertRaises(StorageBridgeError):
                normalize_path(path)

    def test_invalid_entries_and_ambiguous_scan_completeness_are_rejected(self):
        with self.assertRaises(StorageBridgeError):
            self.scan([{"path": "file", "kind": "file", "size": True}], complete=True)
        with self.assertRaises(StorageBridgeError):
            self.scan([{"path": "same", "kind": "directory"},
                       {"path": "same", "kind": "file"}], complete=True)
        with self.assertRaises(StorageBridgeError):
            self.scan([], complete=1)


if __name__ == "__main__":
    unittest.main()
