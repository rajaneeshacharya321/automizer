"""Keep the phone app's server (phone-app/server.py) running for as long as Automizer serves."""
import socket
import subprocess
import sys
import threading
from pathlib import Path

PORT = 8790
SCRIPT = Path(__file__).resolve().parents[2] / "phone-app" / "server.py"


def listening(port: int = PORT) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=1):
            return True
    except OSError:
        return False


def ensure(script: Path = SCRIPT, port: int = PORT) -> bool:
    """Start the phone server if nothing answers on its port. True when it was started."""
    if not script.is_file() or listening(port):
        return False
    python = Path(sys.executable).with_name("pythonw.exe")     # no console window; the server then writes its own log
    subprocess.Popen([str(python if python.is_file() else sys.executable), str(script)], cwd=str(script.parent),
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return True


def start(every: float = 20.0) -> threading.Event:
    """Check now and then every few seconds, so a stopped server comes back. Set the event to stop checking."""
    stop = threading.Event()

    def watch():
        while True:
            try:
                ensure()
            except OSError as exc:
                print(f"Phone server did not start: {exc}", file=sys.stderr)
            if stop.wait(every):
                return

    threading.Thread(target=watch, name="phone-keeper", daemon=True).start()
    return stop
