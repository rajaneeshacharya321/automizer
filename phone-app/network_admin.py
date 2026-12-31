"""Small owner/Controller CLI for Automizer Network Server.

Examples:
  python network_admin.py --server https://network.example create-controller --name "Main PC"
  python network_admin.py --server https://network.example grant --controller-file <file> --node-id <id> --capabilities storage.read storage.sync
  python network_admin.py --server https://network.example nodes --controller-file <file>
  python network_admin.py --server https://network.example storage --controller-file <file> --node-id <id>
  python network_admin.py --server https://network.example scan --controller-file <file> --node-id <id>
  python network_admin.py --server https://network.example remove-grant --controller-file <file> --node-id <id> --capabilities storage.read
  python network_admin.py --server https://network.example revoke-node --node-id <id>
  python network_admin.py --server https://network.example revoke-controller --controller-id <id>
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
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

    credentials = load_controller(args.controller_file)
    if args.action in {"revoke-node", "revoke-controller"}:
        principal_type = "node" if args.action == "revoke-node" else "controller"
        principal_id = args.node_id if principal_type == "node" else args.controller_id
        result = request(args.server, "POST", "/api/admin/revoke-device", {
            "principal_type": principal_type, "principal_id": principal_id,
        }, token=admin_token())
    else:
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
        else:
            target = f"/api/controller/nodes/{urllib.parse.quote(args.node_id, safe='')}/commands"
            result = request(args.server, "POST", target,
                             {"action": "storage.scan", "args": {}}, controller=credentials)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
