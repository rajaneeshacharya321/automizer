import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from pcbridge.vscode_bridge import NotAvailable, VSCodeBridge


class Stranger(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"[]")

    def log_message(self, *args):
        pass


def test_a_stranger_on_a_stale_port_means_not_connected(tmp_path):
    server = HTTPServer(("127.0.0.1", 0), Stranger)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        (tmp_path / "w.json").write_text(json.dumps(
            {"port": server.server_port, "token": "t", "folders": [str(tmp_path)]}), encoding="utf-8")
        with pytest.raises(NotAvailable):
            VSCodeBridge(str(tmp_path), [tmp_path]).call("activeEditor")
    finally:
        server.shutdown()
        server.server_close()
