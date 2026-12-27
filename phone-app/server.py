"""Control this PC from the phone app. Run: python server.py  (Ctrl+C stops it)."""
import ctypes, hmac, io, json, pathlib, secrets, socket, ssl, subprocess, shutil
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading, time
from PIL import Image, ImageGrab
import sys
sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "pcbridge"))

HERE = pathlib.Path(__file__).parent
HOME = pathlib.Path.home() / ".automizer"
HOME.mkdir(exist_ok=True)
cert, key, codef = HOME / "tls.crt", HOME / "tls.key", HOME / "pair.txt"
if not cert.exists():
    exe = shutil.which("openssl") or r"C:\Program Files\Git\usr\bin\openssl.exe"
    subprocess.run([exe, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "3650", "-subj", "/CN=automizer",
                    "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True)
if not codef.exists():
    codef.write_text(secrets.token_hex(5))
CODE, bad = codef.read_text().strip(), [0]
user = ctypes.windll.user32
user.SetProcessDPIAware()

def do(c):
    k = c["k"]
    if k == "move": user.mouse_event(1, int(c["x"]), int(c["y"]), 0, 0)
    elif k in ("left", "right"):
        d, up = (2, 4) if k == "left" else (8, 16)
        user.mouse_event(d, 0, 0, 0, 0); user.mouse_event(up, 0, 0, 0, 0)
    elif k == "scroll": user.mouse_event(0x800, 0, 0, int(c["y"]), 0)
    elif k == "text":
        b = c["t"].encode("utf-16-le")
        for n in range(0, len(b), 2):
            u = int.from_bytes(b[n:n + 2], "little")
            user.keybd_event(0xE7, u, 4, 0); user.keybd_event(0xE7, u, 6, 0)
    elif k == "key":
        vk = {"enter": 13, "back": 8, "esc": 27, "win": 91}[c["t"]]
        user.keybd_event(vk, 0, 0, 0); user.keybd_event(vk, 0, 2, 0)

# Auto-click: looks for pictures you saved and clicks them. No AI involved.
POP, AUTO = HOME / "popups", threading.Event()
POP.mkdir(exist_ok=True)

def find(screen, tpl):
    """Centre of an exact copy of tpl on screen (both greyscale), or None."""
    S, T, (W, H_), (w, h) = screen.tobytes(), tpl.tobytes(), screen.size, tpl.size
    mid = h // 2
    at = S.find(T[mid * w:(mid + 1) * w])
    while at >= 0:
        y, x = divmod(at, W)
        top = y - mid
        if x + w <= W and 0 <= top <= H_ - h and all(S[(top + r) * W + x:(top + r) * W + x + w] == T[r * w:(r + 1) * w] for r in range(h)):
            return x + w // 2, top + h // 2
        at = S.find(T[mid * w:(mid + 1) * w], at + 1)

def watch():
    while True:
        time.sleep(3)
        if not AUTO.is_set(): continue
        try:
            screen = ImageGrab.grab().convert("L")
            for f in POP.glob("*.png"):
                p = find(screen, Image.open(f))
                if p and AUTO.is_set():
                    user.SetCursorPos(*p); do({"k": "left"}); time.sleep(8); break
        except Exception as e:
            print("auto-click:", e)

def teach(fx, fy):
    img = ImageGrab.grab().convert("L")
    x, y = int(fx * img.width), int(fy * img.height)
    img.crop((x - 50, y - 14, x + 50, y + 14)).save(POP / f"{int(time.time())}.png")

class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def out(self, status, kind="text/plain", body=b""):
        self.send_response(status); self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def allowed(self):
        if bad[0] >= 20: return False  # restart the server to unlock
        ok = hmac.compare_digest(self.headers.get("X-Code", "").encode(), CODE.encode())
        if not ok: bad[0] += 1
        return ok
    def do_GET(self):
        apk = HERE / "build" / "automizer.apk"
        if self.path == "/": self.out(200, "text/html; charset=utf-8", (HERE / "page.html").read_bytes())
        elif self.path == "/app.apk" and apk.exists(): self.out(200, "application/vnd.android.package-archive", apk.read_bytes())
        elif self.path == "/info" and self.allowed():
            try:
                from pcbridge.overlay.projects import find_projects
                projects = find_projects()
            except Exception as e:
                projects = {"Could not load projects": [str(e)]}
            self.out(200, "application/json", json.dumps({"projects": projects, "auto": AUTO.is_set(), "saved": len(list(POP.glob("*.png")))}, default=str).encode())
        elif self.path == "/shot" and self.allowed():
            img = ImageGrab.grab(); img.thumbnail((1280, 1280)); buf = io.BytesIO()
            img.convert("RGB").save(buf, "JPEG", quality=55)
            self.out(200, "image/jpeg", buf.getvalue())
        else: self.out(403)
    def do_POST(self):
        if not self.allowed(): return self.out(403)
        c = json.loads(self.rfile.read(min(int(self.headers["Content-Length"]), 4000)))
        if c["k"] == "auto": AUTO.set() if c["on"] else AUTO.clear()
        elif c["k"] == "teach": teach(c["x"], c["y"])
        elif c["k"] == "forget":
            for f in POP.glob("*.png"): f.unlink()
        else: do(c)
        self.out(200)

s = ThreadingHTTPServer(("0.0.0.0", 8790), H)
ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); ctx.load_cert_chain(cert, key)
s.socket = ctx.wrap_socket(s.socket, server_side=True)
q = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); q.connect(("10.255.255.255", 1))
print(f"Phone address: {q.getsockname()[0]}:8790   Pairing code: {CODE}", flush=True)
threading.Thread(target=watch, daemon=True).start()
s.serve_forever()
