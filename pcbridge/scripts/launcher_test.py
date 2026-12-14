"""Tests pcbridge.launcher.ServerProcess on this machine (dry-run server, no real input).
1) start -> server listens -> stop -> port closes
2) parent killed hard -> the server child must die too (job object)"""
import ctypes
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pcbridge import config
from pcbridge.launcher import ServerProcess

cfg = config.load(ROOT / "pcbridge.toml")
PORT = cfg.server.port


def listening():
    with socket.socket() as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def wait_for(cond, secs):
    end = time.time() + secs
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.25)
    return False


def pid_alive(pid):
    h = ctypes.windll.kernel32.OpenProcess(0x00100000, False, pid)      # SYNCHRONIZE
    if not h:
        return False
    alive = ctypes.windll.kernel32.WaitForSingleObject(h, 0) == 0x102   # WAIT_TIMEOUT
    ctypes.windll.kernel32.CloseHandle(h)
    return alive


if len(sys.argv) > 1 and sys.argv[1] == "child":
    sp = ServerProcess(ROOT, cfg.data_dir)
    sp.start(dry_run=True)
    print(sp.proc.pid, flush=True)
    time.sleep(120)
    sys.exit(0)

if listening():
    sys.exit(f"Port {PORT} is already in use (is a pcbridge server running?). Stop it and rerun.")

# 1) normal start / stop
sp = ServerProcess(ROOT, cfg.data_dir)
sp.start(dry_run=True)
up = wait_for(listening, 15)
print(("PASS " if up else "FAIL ") + "server child starts and listens on", PORT)
print(("PASS " if sp.running else "FAIL ") + "reports running")
sp.stop()
print(("PASS " if wait_for(lambda: not listening(), 5) else "FAIL ") + "stop closes the port")

# 2) hard-kill the parent: the job object must take the server with it
parent = subprocess.Popen([sys.executable, __file__, "child"], stdout=subprocess.PIPE, cwd=ROOT, text=True)
server_pid = int(parent.stdout.readline().strip())
print(("PASS " if wait_for(listening, 15) else "FAIL ") + "second server up, pid", server_pid)
parent.kill()
dead = wait_for(lambda: not pid_alive(server_pid), 8)
print(("PASS " if dead else "FAIL ") + "server died with its killed parent (no orphan)")
if not dead:
    subprocess.run(["taskkill", "/F", "/PID", str(server_pid)], capture_output=True)
print("log:", sp.log_path)
