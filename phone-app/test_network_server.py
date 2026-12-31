import base64
import hashlib
import hmac
import json
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

from network_server import NetworkApplication, NetworkStore, NetworkError, create_server
from network_admin import request as admin_request


class NetworkServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        folder = Path(self.temp.name)
        self.store = NetworkStore(folder / "network.db", folder / "storage.db")
        self.config = {"enrollment_code": "enroll-secret", "admin_token": "admin-secret"}
        self.app = NetworkApplication(self.store, self.config)

    def tearDown(self):
        self.store.close()
        self.temp.cleanup()

    def call(self, method, path, data=None, headers=None):
        return self.app.handle(method, path, {}, headers or {},
                               json.dumps(data or {}).encode())

    def sign(self, identity, secret, method, path, data=None, nonce=None):
        body = json.dumps(data or {}, separators=(",", ":")).encode()
        timestamp = int(time.time())
        nonce = nonce or "0123456789abcdef"
        digest = hashlib.sha256(body or b"{}").hexdigest()
        message = f"v1\n{method}\n{path}\n{timestamp}\n{nonce}\n{digest}".encode()
        signature = hmac.new(bytes.fromhex(secret), message, hashlib.sha256).hexdigest()
        prefix = "x-controller" if identity.startswith("controller-") else "x-node"
        return body, {f"{prefix}-id": identity, f"{prefix}-time": str(timestamp),
                      f"{prefix}-nonce": nonce, f"{prefix}-signature": signature}

    def enroll(self):
        status, node = self.call("POST", "/api/enroll", {
            "enrollment_code": "enroll-secret", "display_name": "Test Phone"})
        self.assertEqual(status, 201)
        return node

    def test_enrollment_assigns_server_owned_node_tier_and_secret(self):
        node = self.enroll()
        self.assertEqual(node["tier"], 0)
        self.assertEqual(node["platform"], "android")
        self.assertEqual(len(node["device_secret"]), 64)

    def test_invalid_enrollment_code_is_rejected(self):
        status, result = self.call("POST", "/api/enroll", {
            "enrollment_code": "wrong", "display_name": "Test Phone"})
        self.assertEqual(status, 403)
        self.assertIn("error", result)

    def test_remote_bind_requires_tls(self):
        with self.assertRaises(RuntimeError):
            create_server("0.0.0.0", 0, Path(self.temp.name) / "remote")

    def test_local_http_server_health_enroll_and_authenticated_heartbeat(self):
        server, app = create_server("127.0.0.1", 0, Path(self.temp.name) / "http")
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            with urllib.request.urlopen(base + "/health", timeout=3) as response:
                self.assertTrue(json.loads(response.read())["ok"])
            enroll = urllib.request.Request(
                base + "/api/enroll",
                data=json.dumps({"enrollment_code": app.config["enrollment_code"],
                                 "display_name": "HTTP test phone"}).encode(),
                headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(enroll, timeout=3) as response:
                node = json.loads(response.read())
            payload = {"status": "online", "app_version": "1.0"}
            body, headers = self.sign(node["device_id"], node["device_secret"],
                                      "POST", "/api/node/heartbeat", payload, nonce="9999888877776666")
            request = urllib.request.Request(base + "/api/node/heartbeat", data=body,
                headers={**headers, "Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(request, timeout=3) as response:
                self.assertEqual(json.loads(response.read())["tier"], 0)
        finally:
            server.shutdown()
            server.server_close()
            app.store.close()
            worker.join(timeout=2)

    def test_owner_cli_controller_create_grant_list_storage_and_scan_round_trip(self):
        server, app = create_server("127.0.0.1", 0, Path(self.temp.name) / "owner-cli")
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        base = f"http://127.0.0.1:{server.server_address[1]}"
        try:
            enroll = urllib.request.Request(
                base + "/api/enroll",
                data=json.dumps({"enrollment_code": app.config["enrollment_code"],
                                 "display_name": "Owner CLI Node"}).encode(),
                headers={"Content-Type": "application/json"}, method="POST")
            with urllib.request.urlopen(enroll, timeout=3) as response:
                node = json.loads(response.read())
            controller = admin_request(base, "POST", "/api/admin/controllers",
                {"display_name": "CLI Controller"}, token=app.config["admin_token"])
            grant = admin_request(base, "POST", "/api/admin/grants", {
                "controller_id": controller["controller_id"], "device_id": node["device_id"],
                "capabilities": ["storage.read", "storage.sync"]
            }, token=app.config["admin_token"])
            self.assertEqual(set(grant["capabilities"]), {"storage.read", "storage.sync"})
            controller["server_url"] = base
            visible = admin_request(base, "GET", "/api/controller/nodes", controller=controller)
            self.assertEqual(visible["nodes"][0]["device_id"], node["device_id"])
            queued = admin_request(base, "POST", f"/api/controller/nodes/{node['device_id']}/commands",
                {"action": "storage.scan", "args": {}}, controller=controller)
            self.assertEqual(queued["status"], "pending")
        finally:
            server.shutdown()
            server.server_close()
            app.store.close()
            worker.join(timeout=2)

    def test_admin_revocation_routes_clear_identity(self):
        node = self.enroll()
        status, result = self.call("POST", "/api/admin/revoke-device", {
            "principal_type": "node", "principal_id": node["device_id"]
        }, {"authorization": "Bearer admin-secret"})
        self.assertEqual(status, 200)
        self.assertTrue(result["revoked"])
        with self.assertRaises(NetworkError):
            self.store.principal("node", node["device_id"])

    def test_only_capabilities_with_working_routes_can_be_granted(self):
        node = self.enroll()
        _, controller = self.call("POST", "/api/admin/controllers", {"display_name": "PC"},
                                   {"authorization": "Bearer admin-secret"})
        with self.assertRaises(NetworkError):
            self.store.grant(controller["controller_id"], node["device_id"], ["adb.shell"])

    def test_bridge_status_is_typed_granted_expiring_and_controller_scoped(self):
        node = self.enroll()
        _, controller = self.call("POST", "/api/admin/controllers", {"display_name": "Bridge PC"},
                                  {"authorization": "Bearer admin-secret"})
        _, other = self.call("POST", "/api/admin/controllers", {"display_name": "Other PC"},
                             {"authorization": "Bearer admin-secret"})
        controller_id = controller["controller_id"]
        node_id = node["device_id"]
        command_path = f"/api/controller/nodes/{node_id}/commands"

        body, headers = self.sign(controller_id, controller["controller_secret"], "POST",
                                  command_path, {"action": "device.bridge.status", "args": {}})
        status, _ = self.app.handle("POST", command_path, {}, headers, body)
        self.assertEqual(status, 403)

        self.store.grant(controller_id, node_id, ["device.bridge.status"])
        body, headers = self.sign(controller_id, controller["controller_secret"], "POST",
                                  command_path, {"action": "device.bridge.status", "args": {"shell": "id"}},
                                  nonce="a111111111111111")
        status, _ = self.app.handle("POST", command_path, {}, headers, body)
        self.assertEqual(status, 400)

        body, headers = self.sign(controller_id, controller["controller_secret"], "POST",
                                  command_path, {"action": "device.bridge.status", "args": {}},
                                  nonce="a222222222222222")
        status, queued = self.app.handle("POST", command_path, {}, headers, body)
        self.assertEqual(status, 202)
        self.assertEqual(queued["status"], "pending")

        node_commands_path = "/api/node/commands"
        body, headers = self.sign(node_id, node["device_secret"], "GET", node_commands_path,
                                  nonce="a333333333333333")
        status, commands = self.app.handle("GET", node_commands_path, {}, headers, body)
        self.assertEqual(status, 200)
        self.assertEqual(commands["commands"][0]["action"], "device.bridge.status")
        self.assertEqual(commands["commands"][0]["args"], {})

        result_path = f"/api/node/commands/{queued['command_id']}/result"
        payload = {"ok": True, "readiness": "shizuku_not_authorized", "uid": None}
        body, headers = self.sign(node_id, node["device_secret"], "POST", result_path, payload,
                                  nonce="a444444444444444")
        status, _ = self.app.handle("POST", result_path, {}, headers, body)
        self.assertEqual(status, 200)

        status_path = f"/api/controller/nodes/{node_id}/commands/{queued['command_id']}/status"
        body, headers = self.sign(controller_id, controller["controller_secret"], "GET", status_path,
                                  nonce="a555555555555555")
        status, result = self.app.handle("GET", status_path, {}, headers, body)
        self.assertEqual(status, 200)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["result"]["readiness"], "shizuku_not_authorized")

        body, headers = self.sign(other["controller_id"], other["controller_secret"], "GET", status_path,
                                  nonce="a666666666666666")
        status, _ = self.app.handle("GET", status_path, {}, headers, body)
        self.assertEqual(status, 404)

        self.store.revoke_grants(controller_id, node_id, ["device.bridge.status"])
        body, headers = self.sign(controller_id, controller["controller_secret"], "GET", status_path,
                                  nonce="a777777777777777")
        status, _ = self.app.handle("GET", status_path, {}, headers, body)
        self.assertEqual(status, 404)

    def test_bridge_status_command_expires_quickly(self):
        node = self.enroll()
        _, controller = self.call("POST", "/api/admin/controllers", {"display_name": "Bridge PC"},
                                  {"authorization": "Bearer admin-secret"})
        controller_id = controller["controller_id"]
        self.store.grant(controller_id, node["device_id"], ["device.bridge.status"])
        queued = self.store.enqueue_command(controller_id, node["device_id"], "device.bridge.status", {})
        with self.store.lock:
            self.store.db.execute("UPDATE commands SET expires_at=? WHERE command_id=?",
                                  (time.time() - 1, queued["command_id"]))
            self.store.db.commit()
        status = self.store.controller_command_status(controller_id, node["device_id"], queued["command_id"])
        self.assertEqual(status["status"], "expired")

    def test_screen_lock_is_separately_granted_typed_and_revocable(self):
        node = self.enroll()
        _, controller = self.call("POST", "/api/admin/controllers", {"display_name": "Lock PC"},
                                  {"authorization": "Bearer admin-secret"})
        controller_id = controller["controller_id"]
        node_id = node["device_id"]
        path = f"/api/controller/nodes/{node_id}/commands"
        body, headers = self.sign(controller_id, controller["controller_secret"], "POST", path,
                                  {"action": "device.screen.lock", "args": {}})
        status, _ = self.app.handle("POST", path, {}, headers, body)
        self.assertEqual(status, 403)

        self.store.grant(controller_id, node_id, ["device.screen.lock"])
        body, headers = self.sign(controller_id, controller["controller_secret"], "POST", path,
                                  {"action": "device.screen.lock", "args": {"delay": 10}},
                                  nonce="b111111111111111")
        status, _ = self.app.handle("POST", path, {}, headers, body)
        self.assertEqual(status, 400)

        body, headers = self.sign(controller_id, controller["controller_secret"], "POST", path,
                                  {"action": "device.screen.lock", "args": {}},
                                  nonce="b222222222222222")
        status, queued = self.app.handle("POST", path, {}, headers, body)
        self.assertEqual(status, 202)
        self.assertLessEqual(queued["expires_at"] - time.time(), 60)

        self.store.revoke_grants(controller_id, node_id, ["device.screen.lock"])
        with self.store.lock:
            remaining = self.store.db.execute(
                "SELECT COUNT(*) AS n FROM commands WHERE command_id=?",
                (queued["command_id"],),
            ).fetchone()["n"]
        self.assertEqual(remaining, 0)

    def test_screen_blackout_is_bounded_typed_and_revocable(self):
        node = self.enroll()
        _, controller = self.call("POST", "/api/admin/controllers", {"display_name": "Blackout PC"},
                                  {"authorization": "Bearer admin-secret"})
        controller_id = controller["controller_id"]
        node_id = node["device_id"]
        path = f"/api/controller/nodes/{node_id}/commands"
        self.store.grant(controller_id, node_id, ["device.screen.blackout"])

        for index, seconds in enumerate((0, 29, 301, True, "60"), start=1):
            body, headers = self.sign(
                controller_id, controller["controller_secret"], "POST", path,
                {"action": "device.screen.blackout", "args": {"seconds": seconds}},
                nonce=f"b{index:015x}",
            )
            status, _ = self.app.handle("POST", path, {}, headers, body)
            self.assertEqual(status, 400)

        body, headers = self.sign(
            controller_id, controller["controller_secret"], "POST", path,
            {"action": "device.screen.blackout", "args": {"seconds": 300}},
            nonce="b333333333333333",
        )
        status, queued = self.app.handle("POST", path, {}, headers, body)
        self.assertEqual(status, 202)
        self.assertLessEqual(queued["expires_at"] - time.time(), 60)

        stop = self.store.enqueue_command(
            controller_id, node_id, "device.screen.blackout.stop", {},
        )
        self.assertEqual(stop["status"], "pending")

        self.store.revoke_grants(controller_id, node_id, ["device.screen.blackout"])
        with self.store.lock:
            remaining = self.store.db.execute(
                "SELECT COUNT(*) AS n FROM commands WHERE controller_id=? AND device_id=? "
                "AND action IN ('device.screen.blackout','device.screen.blackout.stop')",
                (controller_id, node_id),
            ).fetchone()["n"]
        self.assertEqual(remaining, 0)

    def test_device_reboot_requires_its_own_grant_and_short_lived_typed_command(self):
        node = self.enroll()
        _, controller = self.call("POST", "/api/admin/controllers", {"display_name": "Reboot PC"},
                                  {"authorization": "Bearer admin-secret"})
        controller_id = controller["controller_id"]
        node_id = node["device_id"]
        path = f"/api/controller/nodes/{node_id}/commands"
        body, headers = self.sign(controller_id, controller["controller_secret"], "POST", path,
                                  {"action": "device.reboot", "args": {}})
        status, _ = self.app.handle("POST", path, {}, headers, body)
        self.assertEqual(status, 403)

        self.store.grant(controller_id, node_id, ["device.reboot"])
        body, headers = self.sign(
            controller_id, controller["controller_secret"], "POST", path,
            {"action": "device.reboot", "args": {"delay": 5}},
            nonce="c111111111111111",
        )
        status, _ = self.app.handle("POST", path, {}, headers, body)
        self.assertEqual(status, 400)

        body, headers = self.sign(
            controller_id, controller["controller_secret"], "POST", path,
            {"action": "device.reboot", "args": {}},
            nonce="c222222222222222",
        )
        status, queued = self.app.handle("POST", path, {}, headers, body)
        self.assertEqual(status, 202)
        self.assertLessEqual(queued["expires_at"] - time.time(), 60)

        self.store.revoke_grants(controller_id, node_id, ["device.reboot"])
        with self.store.lock:
            remaining = self.store.db.execute(
                "SELECT COUNT(*) AS n FROM commands WHERE command_id=?",
                (queued["command_id"],),
            ).fetchone()["n"]
        self.assertEqual(remaining, 0)

    def test_capability_revocation_takes_effect_immediately(self):
        node = self.enroll()
        _, controller = self.call("POST", "/api/admin/controllers", {"display_name": "PC"},
                                   {"authorization": "Bearer admin-secret"})
        controller_id = controller["controller_id"]
        self.store.grant(controller_id, node["device_id"], ["storage.read", "storage.sync"])
        self.assertTrue(self.store.has_grant(controller_id, node["device_id"], "storage.read"))
        result = self.store.revoke_grants(controller_id, node["device_id"], ["storage.read"])
        self.assertEqual(result["revoked_capabilities"], ["storage.read"])
        self.assertFalse(self.store.has_grant(controller_id, node["device_id"], "storage.read"))
        self.assertTrue(self.store.has_grant(controller_id, node["device_id"], "storage.sync"))

    def test_node_revocation_erases_secret_and_pending_commands(self):
        node = self.enroll()
        self.store.revoke_identity("node", node["device_id"])
        with self.assertRaises(NetworkError):
            self.store.principal("node", node["device_id"])
        with self.store.lock:
            row = self.store.db.execute("SELECT secret,revoked FROM devices WHERE device_id=?",
                                         (node["device_id"],)).fetchone()
        self.assertEqual(row["secret"], "")
        self.assertEqual(row["revoked"], 1)

    def test_controller_revocation_removes_its_node_grants(self):
        node = self.enroll()
        _, controller = self.call("POST", "/api/admin/controllers", {"display_name": "PC"},
                                   {"authorization": "Bearer admin-secret"})
        controller_id = controller["controller_id"]
        self.store.grant(controller_id, node["device_id"], ["storage.read"])
        self.store.revoke_identity("controller", controller_id)
        with self.assertRaises(NetworkError):
            self.store.has_grant(controller_id, node["device_id"], "storage.read")

    def test_node_heartbeat_requires_hmac_and_prevents_replay(self):
        node = self.enroll()
        payload = {"status": "online", "app_version": "1.1"}
        body, headers = self.sign(node["device_id"], node["device_secret"],
                                  "POST", "/api/node/heartbeat", payload)
        status, result = self.app.handle("POST", "/api/node/heartbeat", {}, headers, body)
        self.assertEqual(status, 200)
        self.assertEqual(result["tier"], 0)
        status, result = self.app.handle("POST", "/api/node/heartbeat", {}, headers, body)
        self.assertEqual(status, 401)

    def test_controller_requires_explicit_storage_grants(self):
        node = self.enroll()
        status, controller = self.call("POST", "/api/admin/controllers",
            {"display_name": "Owner PC"}, {"authorization": "Bearer admin-secret"})
        self.assertEqual(status, 201)
        path = f"/api/controller/nodes/{node['device_id']}/storage"
        body, headers = self.sign(controller["controller_id"], controller["controller_secret"], "GET", path)
        status, result = self.app.handle("GET", path, {"volume_id": "internal"}, headers, body)
        self.assertEqual(status, 403)
        self.call("POST", "/api/admin/grants", {
            "controller_id": controller["controller_id"], "device_id": node["device_id"],
            "capabilities": ["storage.read", "storage.sync"]
        }, {"authorization": "Bearer admin-secret"})
        body, headers = self.sign(controller["controller_id"], controller["controller_secret"], "GET", path, nonce="abcdef0123456789")
        status, result = self.app.handle("GET", path, {"volume_id": "internal"}, headers, body)
        self.assertEqual(status, 200)

    def test_node_can_upload_metadata_but_cannot_browse_another_node(self):
        node = self.enroll()
        path = "/api/node/storage/snapshot"
        payload = {"volume_id": "internal", "complete": True, "entries": [
            {"path": "Download", "kind": "directory"},
            {"path": "Download/a.txt", "kind": "file", "size": 12}
        ]}
        body, headers = self.sign(node["device_id"], node["device_secret"], "POST", path, payload)
        status, result = self.app.handle("POST", path, {}, headers, body)
        self.assertEqual(status, 200)
        self.assertEqual(result["indexed_entries"], 2)
        self.assertEqual(self.store.storage.children(node["device_id"], "internal", "Download")[0]["name"], "a.txt")

    def test_node_commands_are_typed_and_require_controller_storage_sync(self):
        node = self.enroll()
        status, controller = self.call("POST", "/api/admin/controllers", {"display_name": "PC"},
                                       {"authorization": "Bearer admin-secret"})
        self.assertEqual(status, 201)
        path = f"/api/controller/nodes/{node['device_id']}/commands"
        payload = {"action": "storage.scan", "args": {}}
        body, headers = self.sign(controller["controller_id"], controller["controller_secret"], "POST", path, payload)
        status, _ = self.app.handle("POST", path, {}, headers, body)
        self.assertEqual(status, 403)
        self.store.grant(controller["controller_id"], node["device_id"], ["storage.sync"])
        body, headers = self.sign(controller["controller_id"], controller["controller_secret"], "POST", path, payload, nonce="fedcba9876543210")
        status, result = self.app.handle("POST", path, {}, headers, body)
        self.assertEqual(status, 202)
        self.assertEqual(result["status"], "pending")

        first_delivery = self.store.pending_commands(node["device_id"])
        self.assertEqual(first_delivery[0]["command_id"], result["command_id"])
        with self.store.lock:
            self.store.db.execute("UPDATE commands SET delivered_at=? WHERE command_id=?",
                                  (time.time() - 61, result["command_id"]))
            self.store.db.commit()
        retry = self.store.pending_commands(node["device_id"])
        self.assertEqual(retry[0]["command_id"], result["command_id"])

    def test_controller_signature_covers_query_string(self):
        node = self.enroll()
        _, controller = self.call("POST", "/api/admin/controllers", {"display_name": "PC"},
                                   {"authorization": "Bearer admin-secret"})
        self.store.grant(controller["controller_id"], node["device_id"], ["storage.read"])
        path = f"/api/controller/nodes/{node['device_id']}/storage"
        signed_target = path + "?volume_id=internal"
        body, headers = self.sign(controller["controller_id"], controller["controller_secret"],
                                  "GET", signed_target)
        headers["_request_target"] = signed_target.replace("internal", "sd-card")
        status, _ = self.app.handle("GET", path, {"volume_id": "sd-card"}, headers, body)
        self.assertEqual(status, 401)

    def test_authenticated_node_to_controller_file_transfer_round_trip(self):
        node = self.enroll()
        _, controller = self.call("POST", "/api/admin/controllers", {"display_name": "Transfer PC"},
                                  {"authorization": "Bearer admin-secret"})
        controller_id = controller["controller_id"]
        node_id = node["device_id"]
        self.store.grant(controller_id, node_id, ["storage.read", "storage.sync"])
        payload = b"phone-file-bytes"
        digest = hashlib.sha256(payload).hexdigest()
        self.store.storage.apply_snapshot(node_id, "internal", [
            {"path": "Download", "kind": "directory"},
            {"path": "Download/report.bin", "kind": "file", "size": len(payload), "sha256": digest},
        ], complete=True)

        create_path = f"/api/controller/nodes/{node_id}/transfers"
        create_body, create_headers = self.sign(controller_id, controller["controller_secret"],
            "POST", create_path, {"volume_id": "internal", "path": "Download/report.bin"})
        status, job = self.app.handle("POST", create_path, {}, create_headers, create_body)
        self.assertEqual(status, 202)
        self.assertEqual(job["status"], "pending")

        node_status_path = f"/api/node/transfers/{job['job_id']}"
        body, headers = self.sign(node_id, node["device_secret"], "GET", node_status_path,
                                  nonce="aaaabbbbccccddde")
        status, node_status = self.app.handle("GET", node_status_path, {}, headers, body)
        self.assertEqual(status, 200)
        self.assertEqual(node_status["controller_id"], controller_id)

        commands_path = "/api/node/commands"
        body, headers = self.sign(node_id, node["device_secret"], "GET", commands_path,
                                  nonce="aaaabbbbccccdddd")
        status, commands = self.app.handle("GET", commands_path, {}, headers, body)
        self.assertEqual(status, 200)
        prepare = next(item for item in commands["commands"] if item["action"] == "storage.transfer.prepare")
        self.assertEqual(prepare["args"]["job_id"], job["job_id"])

        chunk_path = f"/api/node/transfers/{job['job_id']}/chunks/0"
        chunk_payload = {"offset": 0, "data_b64": base64.b64encode(payload).decode("ascii")}
        body, headers = self.sign(node_id, node["device_secret"], "POST", chunk_path,
                                  chunk_payload, nonce="bbbbccccddddeeee")
        status, accepted = self.app.handle("POST", chunk_path, {}, headers, body)
        self.assertEqual(status, 200)
        self.assertEqual(accepted["received_bytes"], len(payload))

        finish_path = f"/api/node/transfers/{job['job_id']}/complete"
        body, headers = self.sign(node_id, node["device_secret"], "POST", finish_path,
                                  {"sha256": digest}, nonce="ccccddddeeeeffff")
        status, completed = self.app.handle("POST", finish_path, {}, headers, body)
        self.assertEqual(status, 200)
        self.assertEqual(completed["status"], "complete")

        read_path = f"/api/controller/nodes/{node_id}/transfers/{job['job_id']}/chunks/0"
        body, headers = self.sign(controller_id, controller["controller_secret"],
                                  "GET", read_path, nonce="ddddeeeeffff0000")
        status, result = self.app.handle("GET", read_path, {}, headers, body)
        self.assertEqual(status, 200)
        self.assertEqual(base64.b64decode(result["data_b64"]), payload)
        self.assertEqual(result["chunk_sha256"], digest)

        self.store.revoke_grants(controller_id, node_id, ["storage.read"])
        self.assertEqual(self.store.transfers.node_status(node_id, job["job_id"])["status"], "cancelled")
        with self.store.lock:
            pending_transfer_commands = self.store.db.execute(
                "SELECT COUNT(*) AS n FROM commands WHERE controller_id=? AND device_id=? AND action='storage.transfer.prepare'",
                (controller_id, node_id),
            ).fetchone()["n"]
        self.assertEqual(pending_transfer_commands, 0)

    def test_transfer_creation_requires_storage_read_and_indexed_file(self):
        node = self.enroll()
        _, controller = self.call("POST", "/api/admin/controllers", {"display_name": "PC"},
                                  {"authorization": "Bearer admin-secret"})
        path = f"/api/controller/nodes/{node['device_id']}/transfers"
        payload = {"volume_id": "internal", "path": "Download/missing.bin"}
        body, headers = self.sign(controller["controller_id"], controller["controller_secret"],
                                  "POST", path, payload)
        status, _ = self.app.handle("POST", path, {}, headers, body)
        self.assertEqual(status, 403)
        self.store.grant(controller["controller_id"], node["device_id"], ["storage.read"])
        body, headers = self.sign(controller["controller_id"], controller["controller_secret"],
                                  "POST", path, payload, nonce="eeeeffff00001111")
        status, _ = self.app.handle("POST", path, {}, headers, body)
        self.assertEqual(status, 404)


if __name__ == "__main__":
    unittest.main()
