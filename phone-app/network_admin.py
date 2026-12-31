"""Small owner/Controller CLI for Automizer Network Server.

Examples:
  python network_admin.py --server https://network.example create-controller --name "Main PC"
  python network_admin.py --server https://network.example grant --controller-file <file> --node-id <id> --capabilities storage.read storage.sync
  python network_admin.py --server https://network.example nodes --controller-file <file>
  python network_admin.py --server https://network.example storage --controller-file <file> --node-id <id>
  python network_admin.py --server https://network.example scan --controller-file <file> --node-id <id>
  python network_admin.py --server https://network.example bridge-status --controller-file <file> --node-id <id>
  python network_admin.py --server https://network.example screen-lock --controller-file <file> --node-id <id>
  python network_admin.py --server https://network.example device-reboot --controller-file <file> --node-id <id>
  python network_admin.py --server https://network.example screen-blackout --controller-file <file> --node-id <id> --seconds 300
  python network_admin.py --server https://network.example screen-wake --controller-file <file> --node-id <id>
  python network_admin.py --server https://network.example remove-grant --controller-file <file> --node-id <id> --capabilities storage.read
  python network_admin.py --server https://network.example revoke-node --node-id <id>
  python network_admin.py --server https://network.example revoke-controller --controller-id <id>
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import hmac
import json
import os
import re
import tempfile
import secrets
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

DEFAULT_HOME = Path.home() / ".automizer-network"


def admin_token() -> str:
    token = os.environ.get("AUTOMIZER_NETWORK_ADMIN_TOKEN", "")
    if token:
        return token
    config = json.loads((DEFAULT_HOME / "server.json").read_text(encoding="utf-8"))
    return str(config.get("admin_token") or "")


def request(server: str, method: str, target: str, data: dict | None = None,
            *, token: str = "", controller: dict | None = None) -> dict:
    base = server.rstrip("/")
    parsed = urllib.parse.urlsplit(base)
    if parsed.scheme != "https" and not (
        parsed.scheme == "http" and parsed.hostname in {"127.0.0.1", "localhost", "::1"}
    ):
        raise ValueError("Use HTTPS for a Network Server outside localhost.")
    body = json.dumps(data or {}, separators=(",", ":"), ensure_ascii=False).encode()
    headers = {"Accept": "application/json", "User-Agent": "Automizer-Network-Admin"}
    if token:
        headers["Authorization"] = "Bearer " + token
    if controller:
        timestamp = int(time.time())
        nonce = secrets.token_hex(16)
        digest = hashlib.sha256(body or b"{}").hexdigest()
        canonical = f"v1\n{method}\n{target}\n{timestamp}\n{nonce}\n{digest}".encode()
        signature = hmac.new(bytes.fromhex(controller["controller_secret"]), canonical, hashlib.sha256).hexdigest()
        headers.update({
            "X-Controller-ID": controller["controller_id"],
            "X-Controller-Time": str(timestamp),
            "X-Controller-Nonce": nonce,
            "X-Controller-Signature": signature,
        })
    if method == "POST":
        headers["Content-Type"] = "application/json"
    url = base + target
    req = urllib.request.Request(url, data=body if method == "POST" else None,
                                 headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=25, context=ssl.create_default_context()) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        try:
            detail = json.loads(raw).get("error", str(exc))
        except Exception:
            detail = str(exc)
        raise RuntimeError(f"Network Server rejected the request ({exc.code}): {detail}") from None
    return json.loads(raw) if raw else {}


def load_controller(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not all(data.get(k) for k in ("server_url", "controller_id", "controller_secret")):
        raise ValueError("Controller credential file is incomplete.")
    return data


def save_controller(data: dict) -> Path:
    folder = DEFAULT_HOME / "controllers"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (data["controller_id"] + ".json")
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    try:
        os.chmod(temp, 0o600)
    except OSError:
        pass
    temp.replace(path)
    return path


def request_typed_device_command(server: str, credentials: dict, node_id: str,
                                  action: str, args: dict | None = None, timeout: int = 90,
                                  poll_interval: float = 1.5) -> dict:
    allowed = {"device.bridge.status", "device.screen.lock", "device.reboot",
               "device.screen.blackout", "device.screen.blackout.stop"}
    if action not in allowed:
        raise ValueError("Unsupported typed device operation.")
    payload_args = args or {}
    if action == "device.screen.blackout" and (
        set(payload_args) != {"seconds"} or isinstance(payload_args.get("seconds"), bool)
        or not isinstance(payload_args.get("seconds"), int)
        or payload_args["seconds"] not in range(30, 301)
    ):
        raise ValueError("Screen blackout duration must be an integer from 30 to 300 seconds.")
    if action != "device.screen.blackout" and payload_args:
        raise ValueError("This typed device operation accepts no arguments.")
    node = urllib.parse.quote(node_id, safe="")
    command_path = f"/api/controller/nodes/{node}/commands"
    queued = request(server, "POST", command_path,
                     {"action": action, "args": payload_args}, controller=credentials)
    command_id = queued["command_id"]
    status_path = f"/api/controller/nodes/{node}/commands/{command_id}/status"
    deadline = time.monotonic() + max(1, min(timeout, 110))
    while True:
        result = request(server, "GET", status_path, controller=credentials)
        if result.get("status") in {"completed", "expired"}:
            return result
        if time.monotonic() >= deadline:
            return {**result, "status": "pending",
                    "message": f"Node has not replied yet; command {command_id} expires shortly."}
        time.sleep(poll_interval)


def request_bridge_status(server: str, credentials: dict, node_id: str,
                          timeout: int = 90, poll_interval: float = 1.5) -> dict:
    return request_typed_device_command(
        server, credentials, node_id, "device.bridge.status",
        timeout=timeout, poll_interval=poll_interval,
    )


def request_screen_lock(server: str, credentials: dict, node_id: str,
                        timeout: int = 30, poll_interval: float = 1.5) -> dict:
    return request_typed_device_command(
        server, credentials, node_id, "device.screen.lock",
        timeout=timeout, poll_interval=poll_interval,
    )


def request_device_reboot(server: str, credentials: dict, node_id: str,
                         timeout: int = 30, poll_interval: float = 1.5) -> dict:
    return request_typed_device_command(
        server, credentials, node_id, "device.reboot",
        timeout=timeout, poll_interval=poll_interval,
    )


def request_screen_blackout(server: str, credentials: dict, node_id: str,
                            seconds: int = 300, timeout: int = 30,
                            poll_interval: float = 1.5) -> dict:
    return request_typed_device_command(
        server, credentials, node_id, "device.screen.blackout",
        args={"seconds": seconds}, timeout=timeout, poll_interval=poll_interval,
    )


def request_screen_wake(server: str, credentials: dict, node_id: str,
                        timeout: int = 30, poll_interval: float = 1.5) -> dict:
    return request_typed_device_command(
        server, credentials, node_id, "device.screen.blackout.stop",
        timeout=timeout, poll_interval=poll_interval,
    )


def download_node_file(server: str, credentials: dict, node_id: str, volume_id: str,
                      source_path: str, destination_root: Path,
                      relative_destination: str, timeout: int = 1800,
                      overwrite: bool = False, job_id: str = "") -> dict:
    if not isinstance(source_path, str) or not source_path or source_path.startswith("/") or "\\" in source_path:
        raise ValueError("Source path must be relative to the indexed Node volume.")
    if any(part in {"", ".", ".."} for part in source_path.split("/")):
        raise ValueError("Source path contains an unsafe component.")
    if not isinstance(relative_destination, str) or not relative_destination or "\\" in relative_destination:
        raise ValueError("Destination must be a relative path beneath --destination-root.")
    parts = relative_destination.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError("Destination path contains an unsafe component.")

    root = destination_root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    parent = root
    for part in parts[:-1]:
        parent = parent / part
        if parent.exists() and parent.is_symlink():
            raise ValueError("Destination path cannot traverse a symbolic link.")
        parent.mkdir(exist_ok=True)
        if not parent.resolve().is_relative_to(root):
            raise ValueError("Destination escaped the selected root.")
    target = parent / parts[-1]
    if target.is_symlink():
        raise ValueError("Destination file cannot be a symbolic link.")
    if target.exists() and not overwrite:
        raise FileExistsError("Destination already exists; pass --overwrite to replace it.")

    device = urllib.parse.quote(node_id, safe="")
    base = f"/api/controller/nodes/{device}"
    if job_id:
        if not re.fullmatch(r"[0-9a-f]{32}", job_id):
            raise ValueError("Transfer job ID is invalid.")
        job = request(server, "GET", f"{base}/transfers/{job_id}", controller=credentials)
        if job.get("path") != source_path or job.get("volume_id") != volume_id:
            raise ValueError("The supplied transfer job belongs to a different file or volume.")
    else:
        job = request(server, "POST", base + "/transfers",
                      {"volume_id": volume_id, "path": source_path}, controller=credentials)
        job_id = job["job_id"]
    deadline = time.monotonic() + max(1, min(timeout, 24 * 60 * 60))
    while job.get("status") != "complete":
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Transfer {job_id} is still {job.get('status', 'pending')}; resume with --job-id {job_id}.")
        time.sleep(2)
        job = request(server, "GET", f"{base}/transfers/{job_id}", controller=credentials)
        if job.get("status") in {"cancelled", "expired", "failed"}:
            raise RuntimeError(f"Node transfer ended with status {job['status']}.")

    size = int(job["size"])
    chunk_size = int(job["chunk_size"])
    if not 1 <= chunk_size <= 1024 * 1024 or not 0 <= size <= 512 * 1024 * 1024:
        raise ValueError("Server transfer manifest exceeds the Controller's limits.")
    digest = hashlib.sha256()
    fd, temp_name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".part", dir=parent)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "wb") as output:
            count = (size + chunk_size - 1) // chunk_size
            for index in range(count):
                chunk = request(server, "GET",
                    f"{base}/transfers/{job_id}/chunks/{index}", controller=credentials)
                data = base64.b64decode(chunk.get("data_b64", ""), validate=True)
                offset = index * chunk_size
                expected = min(chunk_size, size - offset)
                if chunk.get("offset") != offset or len(data) != expected:
                    raise ValueError("Server returned an incomplete or out-of-order file chunk.")
                if hashlib.sha256(data).hexdigest() != chunk.get("chunk_sha256"):
                    raise ValueError("Downloaded chunk failed its SHA-256 check.")
                output.write(data)
                digest.update(data)
            output.flush()
            os.fsync(output.fileno())
        actual = digest.hexdigest()
        if actual != job.get("sha256"):
            raise ValueError("Downloaded file failed its final SHA-256 check.")
        if target.exists() and not overwrite:
            raise FileExistsError("Destination appeared during transfer; refusing to overwrite it.")
        os.replace(temp_path, target)
    finally:
        temp_path.unlink(missing_ok=True)
    return {"job_id": job_id, "path": str(target), "size": size, "sha256": actual}


def main() -> int:
    parser = argparse.ArgumentParser(description="Owner tools for Automizer Network Server")
    parser.add_argument("--server", required=True, help="Base URL, for example https://network.example")
    sub = parser.add_subparsers(dest="action", required=True)

    create = sub.add_parser("create-controller")
    create.add_argument("--name", required=True)

    grant = sub.add_parser("grant")
    grant.add_argument("--controller-file", type=Path, required=True)
    grant.add_argument("--node-id", required=True)
    grant.add_argument("--capabilities", nargs="+", required=True)

    nodes = sub.add_parser("nodes")
    nodes.add_argument("--controller-file", type=Path, required=True)

    storage = sub.add_parser("storage")
    storage.add_argument("--controller-file", type=Path, required=True)
    storage.add_argument("--node-id", required=True)
    storage.add_argument("--volume", default="selected-folder")
    storage.add_argument("--parent", default="")
    storage.add_argument("--limit", type=int, default=200)

    scan = sub.add_parser("scan")
    scan.add_argument("--controller-file", type=Path, required=True)
    scan.add_argument("--node-id", required=True)

    bridge = sub.add_parser("bridge-status")
    bridge.add_argument("--controller-file", type=Path, required=True)
    bridge.add_argument("--node-id", required=True)
    bridge.add_argument("--timeout", type=int, default=90)

    lock = sub.add_parser("screen-lock")
    lock.add_argument("--controller-file", type=Path, required=True)
    lock.add_argument("--node-id", required=True)
    lock.add_argument("--timeout", type=int, default=30)

    reboot = sub.add_parser("device-reboot")
    reboot.add_argument("--controller-file", type=Path, required=True)
    reboot.add_argument("--node-id", required=True)
    reboot.add_argument("--timeout", type=int, default=30)

    blackout = sub.add_parser("screen-blackout")
    blackout.add_argument("--controller-file", type=Path, required=True)
    blackout.add_argument("--node-id", required=True)
    blackout.add_argument("--seconds", type=int, default=300)
    blackout.add_argument("--timeout", type=int, default=30)

    wake = sub.add_parser("screen-wake")
    wake.add_argument("--controller-file", type=Path, required=True)
    wake.add_argument("--node-id", required=True)
    wake.add_argument("--timeout", type=int, default=30)

    download = sub.add_parser("download")
    download.add_argument("--controller-file", type=Path, required=True)
    download.add_argument("--node-id", required=True)
    download.add_argument("--volume", default="selected-folder")
    download.add_argument("--path", required=True, help="Relative path inside the Node's selected folder")
    download.add_argument("--destination-root", type=Path, required=True)
    download.add_argument("--destination", required=True, help="Relative destination beneath --destination-root")
    download.add_argument("--timeout", type=int, default=1800)
    download.add_argument("--overwrite", action="store_true")
    download.add_argument("--job-id", default="", help="Resume or retrieve an existing transfer job")

    remove = sub.add_parser("remove-grant")
    remove.add_argument("--controller-file", type=Path, required=True)
    remove.add_argument("--node-id", required=True)
    remove.add_argument("--capabilities", nargs="+", required=True)

    revoke_node = sub.add_parser("revoke-node")
    revoke_node.add_argument("--node-id", required=True)

    revoke_controller = sub.add_parser("revoke-controller")
    revoke_controller.add_argument("--controller-id", required=True)

    args = parser.parse_args()
    if args.action == "create-controller":
        result = request(args.server, "POST", "/api/admin/controllers",
                         {"display_name": args.name}, token=admin_token())
        result["server_url"] = args.server.rstrip("/")
        output = save_controller(result)
        print(json.dumps({"controller_id": result["controller_id"], "credential_file": str(output)}, indent=2))
        print("Keep the credential file private. It grants the Controller the identity it was issued.")
        return 0

    if args.action in {"revoke-node", "revoke-controller"}:
        principal_type = "node" if args.action == "revoke-node" else "controller"
        principal_id = args.node_id if principal_type == "node" else args.controller_id
        result = request(args.server, "POST", "/api/admin/revoke-device", {
            "principal_type": principal_type, "principal_id": principal_id,
        }, token=admin_token())
    else:
        credentials = load_controller(args.controller_file)
        if credentials["server_url"].rstrip("/") != args.server.rstrip("/"):
            raise ValueError("Controller credential file belongs to a different server URL.")
        if args.action == "grant":
            result = request(args.server, "POST", "/api/admin/grants", {
                "controller_id": credentials["controller_id"],
                "device_id": args.node_id,
                "capabilities": args.capabilities,
            }, token=admin_token())
        elif args.action == "remove-grant":
            result = request(args.server, "POST", "/api/admin/revoke-grants", {
                "controller_id": credentials["controller_id"],
                "device_id": args.node_id,
                "capabilities": args.capabilities,
            }, token=admin_token())
        elif args.action == "nodes":
            result = request(args.server, "GET", "/api/controller/nodes", controller=credentials)
        elif args.action == "storage":
            query = urllib.parse.urlencode({
                "volume_id": args.volume, "parent": args.parent, "limit": str(args.limit)
            })
            result = request(args.server, "GET",
                             f"/api/controller/nodes/{urllib.parse.quote(args.node_id, safe='')}/storage?{query}",
                             controller=credentials)
        elif args.action == "download":
            result = download_node_file(
                args.server, credentials, args.node_id, args.volume, args.path,
                args.destination_root, args.destination, args.timeout, args.overwrite, args.job_id,
            )
        elif args.action == "bridge-status":
            result = request_bridge_status(args.server, credentials, args.node_id, args.timeout)
        elif args.action == "screen-lock":
            result = request_screen_lock(args.server, credentials, args.node_id, args.timeout)
        elif args.action == "device-reboot":
            result = request_device_reboot(args.server, credentials, args.node_id, args.timeout)
        elif args.action == "screen-blackout":
            result = request_screen_blackout(args.server, credentials, args.node_id, args.seconds, args.timeout)
        elif args.action == "screen-wake":
            result = request_screen_wake(args.server, credentials, args.node_id, args.timeout)
        else:
            target = f"/api/controller/nodes/{urllib.parse.quote(args.node_id, safe='')}/commands"
            result = request(args.server, "POST", target,
                             {"action": "storage.scan", "args": {}}, controller=credentials)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
