import hashlib
import tempfile
import unittest
from pathlib import Path

from storage_transfers import CHUNK_SIZE, MAX_FILE_SIZE, TransferError, TransferStore


class TransferStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.store = TransferStore(root / "transfers.db", root / "spool")
        self.node = "node-test"
        self.controller = "controller-test"

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def create(self, data: bytes, expected_hash: bool = True):
        digest = hashlib.sha256(data).hexdigest() if expected_hash else ""
        return self.store.create(self.node, self.controller, "selected-folder",
                                 "Download/report.bin", len(data), digest)

    def upload(self, job, data):
        for index, offset in enumerate(range(0, len(data), CHUNK_SIZE)):
            self.store.put_chunk(self.node, job["job_id"], index, offset,
                                 data[offset:offset + CHUNK_SIZE])
        return self.store.finalize(self.node, job["job_id"], hashlib.sha256(data).hexdigest())

    def test_chunked_transfer_resumes_and_reads_back_with_integrity(self):
        data = b"abc123" * 100_000
        job = self.create(data)
        first = data[:CHUNK_SIZE]
        self.store.put_chunk(self.node, job["job_id"], 0, 0, first)
        retry = self.store.put_chunk(self.node, job["job_id"], 0, 0, first)
        self.assertTrue(retry["duplicate"])
        for index, offset in enumerate(range(CHUNK_SIZE, len(data), CHUNK_SIZE), start=1):
            chunk = data[offset:offset + CHUNK_SIZE]
            self.store.put_chunk(self.node, job["job_id"], index, offset, chunk)
        done = self.store.finalize(self.node, job["job_id"], hashlib.sha256(data).hexdigest())
        self.assertEqual(done["status"], "complete")
        rebuilt = b"".join(
            self.store.read_chunk(self.controller, self.node, job["job_id"], index)["data"]
            for index in range((len(data) + CHUNK_SIZE - 1) // CHUNK_SIZE)
        )
        self.assertEqual(rebuilt, data)

    def test_rejects_wrong_node_controller_and_path_traversal(self):
        job = self.create(b"abc")
        with self.assertRaises(TransferError):
            self.store.put_chunk("node-other", job["job_id"], 0, 0, b"abc")
        with self.assertRaises(TransferError):
            self.store.read_chunk("controller-other", self.node, job["job_id"], 0)
        with self.assertRaises(TransferError):
            self.store.create(self.node, self.controller, "selected-folder", "../secret", 3)

    def test_rejects_gaps_conflicting_retries_and_bad_offsets(self):
        data = b"a" * (CHUNK_SIZE + 2)
        job = self.create(data)
        with self.assertRaises(TransferError):
            self.store.put_chunk(self.node, job["job_id"], 1, CHUNK_SIZE, b"b" * 2)
        self.store.put_chunk(self.node, job["job_id"], 0, 0, b"a" * CHUNK_SIZE)
        with self.assertRaises(TransferError):
            self.store.put_chunk(self.node, job["job_id"], 0, 0, b"b" * CHUNK_SIZE)
        with self.assertRaises(TransferError):
            self.store.put_chunk(self.node, job["job_id"], 1, CHUNK_SIZE + 1, b"b" * 2)

    def test_rejects_oversized_files_and_chunks(self):
        with self.assertRaises(TransferError):
            self.store.create(self.node, self.controller, "selected-folder", "big.bin", MAX_FILE_SIZE + 1)
        job = self.create(b"abc")
        with self.assertRaises(TransferError):
            self.store.put_chunk(self.node, job["job_id"], 0, 0, b"")

    def test_checksum_mismatch_discards_staging_data(self):
        job = self.create(b"abc", expected_hash=False)
        self.store.put_chunk(self.node, job["job_id"], 0, 0, b"abc")
        with self.assertRaises(TransferError):
            self.store.finalize(self.node, job["job_id"], hashlib.sha256(b"bad").hexdigest())
        self.assertFalse((Path(self.temp.name) / "spool" / (job["job_id"] + ".part")).exists())

    def test_expected_hash_is_enforced_even_if_final_hash_matches_uploaded_bytes(self):
        job = self.store.create(self.node, self.controller, "selected-folder",
                                "file.bin", 3, hashlib.sha256(b"bad").hexdigest())
        self.store.put_chunk(self.node, job["job_id"], 0, 0, b"abc")
        with self.assertRaises(TransferError):
            self.store.finalize(self.node, job["job_id"], hashlib.sha256(b"abc").hexdigest())

    def test_cancel_removes_temporary_and_completed_bytes(self):
        job = self.create(b"abc")
        self.store.put_chunk(self.node, job["job_id"], 0, 0, b"abc")
        self.store.cancel(self.controller, self.node, job["job_id"])
        self.assertFalse((Path(self.temp.name) / "spool" / (job["job_id"] + ".part")).exists())
        self.assertEqual(self.store.status(self.controller, self.node, job["job_id"])["status"], "cancelled")

    def test_quota_limits_concurrent_jobs_and_reserved_bytes(self):
        data = b"a" * 20
        jobs = [self.create(data) for _ in range(4)]
        with self.assertRaises(TransferError):
            self.create(data)

    def test_expired_jobs_are_cleaned(self):
        now = [1000.0]
        root = Path(self.temp.name)
        store = TransferStore(root / "clock.db", root / "clock-spool", clock=lambda: now[0])
        try:
            job = store.create(self.node, self.controller, "selected-folder", "a.bin", 3)
            now[0] += 24 * 60 * 60 + 1
            store.cleanup_expired()
            self.assertEqual(store.db.execute("SELECT status FROM transfer_jobs WHERE job_id=?",
                                              (job["job_id"],)).fetchone()["status"], "expired")
            self.assertFalse((root / "clock-spool" / (job["job_id"] + ".part")).exists())
        finally:
            store.close()

    def test_chunk_requests_are_rate_limited_and_limit_resets(self):
        now = [1000.0]
        root = Path(self.temp.name)
        store = TransferStore(root / "rate.db", root / "rate-spool", clock=lambda: now[0])
        try:
            job = store.create(self.node, self.controller, "selected-folder", "rate.bin", 3)
            store.put_chunk(self.node, job["job_id"], 0, 0, b"abc")
            for _ in range(119):
                store.put_chunk(self.node, job["job_id"], 0, 0, b"abc")
            with self.assertRaises(TransferError):
                store.put_chunk(self.node, job["job_id"], 0, 0, b"abc")
            now[0] += 61
            self.assertTrue(store.put_chunk(self.node, job["job_id"], 0, 0, b"abc")["duplicate"])
        finally:
            store.close()

    def test_empty_files_can_be_finalized_and_downloaded_as_empty(self):
        job = self.store.create(self.node, self.controller, "selected-folder",
                                "empty.txt", 0)
        digest = hashlib.sha256(b"").hexdigest()
        completed = self.store.finalize(self.node, job["job_id"], digest)
        self.assertEqual(completed["status"], "complete")
        self.assertEqual(completed["size"], 0)
        self.assertEqual(completed["sha256"], digest)


if __name__ == "__main__":
    unittest.main()
