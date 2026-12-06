"""Headless test of the overlay's server/tunnel controls (offscreen Qt, dry-run server only, no real input).
Run: .venv\\Scripts\\python.exe scripts\\overlay_launch_test.py"""
import os
import socket
import sys
import time
from pathlib import Path

os.environ["QT_QPA_PLATFORM"] = "offscreen"
ROOT = Path(__file__).resolve().parents[1]
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication

from pcbridge import config
from pcbridge.overlay.app import App

cfg = config.load(ROOT / "pcbridge.toml")
cfg.tunnel.command = [sys.executable, "-c", "import time; time.sleep(120)"]    # stand-in for ngrok
PORT = cfg.server.port
app = QApplication([])
fails = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        fails.append(msg)


def listening():
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def wait_for(cond, secs):
    end = time.time() + secs
    while time.time() < end:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.2)
    return False


if listening():
    sys.exit(f"Port {PORT} is already in use. Stop the running server and rerun.")

ui = App(cfg, serve=False)
ui.settings.values["dry_run"] = True            # in memory only: this test must never start the real backend
ui.refresh()
check(ui.server_item.text() == "Server: stopped", "starts with the server stopped")

ui.start_server()
check(wait_for(listening, 15), "start_server -> server listens")
ui.refresh()
check("running (dry-run)" in ui.server_item.text(), "menu says running (dry-run): " + ui.server_item.text())
check(ui.server_toggle.text() == "Stop server", "toggle label becomes Stop server")

ui.restart_server()
check(wait_for(listening, 15), "restart_server -> listening again")

ui.stop_server()
check(wait_for(lambda: not listening(), 5), "stop_server -> port closes")
check(ui.server_item.text() == "Server: stopped", "menu says stopped")

ui.start_tunnel()
check(ui.tunnel.running, "tunnel stand-in runs")
ui.stop_tunnel()
check(not ui.tunnel.running, "tunnel stops")

ui.tunnel.command = ["definitely-not-a-real-program-xyz"]
ui.start_tunnel()
ui.refresh()
check(bool(ui.tunnel.error) and "could not start" in ui.tunnel_item.text(), "missing tunnel program is reported, no crash")

ui.start_server()
wait_for(listening, 15)
pid = ui.server.proc.pid
ui.shutdown()
check(wait_for(lambda: not listening(), 5), "shutdown stops the server")
check(not ui.server.running, "shutdown leaves no server child")
print("FAILED" if fails else "ALL PASSED")
sys.exit(1 if fails else 0)
