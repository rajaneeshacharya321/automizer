"""What is installed and running: environment report, ports opened by our background processes, HTTP to this PC.

Registered after ops (it reads ctx.processes). http_request only reaches loopback addresses, never follows redirects,
never touches pcbridge's own ports or the tunnel's inspector (which would show the secret URL).
"""
import http.client
import platform
import shutil
import ssl
import subprocess
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from ..safety import Blocked
from .dev import NO_WINDOW, package_manager
from .ops import mentions_secret, project_kind

RUNTIMES = (("git", "--version"), ("node", "--version"), ("npm", "--version"), ("pnpm", "--version"),
            ("yarn", "--version"), ("bun", "--version"), ("python", "--version"), ("py", "--version"),
            ("cargo", "--version"), ("go", "version"), ("java", "-version"), ("dotnet", "--version"),
            ("docker", "--version"), ("code", "--version"))
LOCAL_HOSTS = ("localhost", "127.0.0.1", "::1")
READ_METHODS = ("GET", "HEAD", "OPTIONS")
WRITE_METHODS = ("POST", "PUT", "PATCH", "DELETE")
TUNNEL_PORTS = range(4040, 4050)          # ngrok's local inspector lists requests, secret path included
MAX_BODY = 20000


def _run(argv, timeout: float = 10):
    try:
        return subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None


def version_of(name: str, flag: str) -> str:
    exe = shutil.which(name)
    r = _run([exe, flag]) if exe else None
    if r is None or r.returncode != 0:
        return ""
    lines = (r.stdout.strip() or r.stderr.strip()).splitlines()
    return lines[0][:80] if lines else ""


def environment_report(roots) -> str:
    rows = [f"OS: {platform.system()} {platform.release()} ({platform.version()}), {platform.machine()}",
            f"pcbridge runs on Python {platform.python_version()}",
            "shells: " + ", ".join(s for s in ("powershell", "pwsh", "cmd") if shutil.which(s)),
            "runtimes:"]
    with ThreadPoolExecutor(6) as pool:
        for (name, _), version in zip(RUNTIMES, pool.map(lambda r: version_of(*r), RUNTIMES)):
            rows.append(f"  {name}: {version or 'not found'}")
    rows.append("workspace folders: " + ", ".join(str(r) for r in roots))
    rows += [f"  {r.name}: project type {project_kind(r)}, package manager {package_manager(r) or 'none'}" for r in roots]
    return "\n".join(rows)


def parse_netstat(text: str) -> list[tuple[str, int, int]]:
    """(address, port, pid) of each listening TCP socket in `netstat -ano` output. Listening sockets are the ones whose
    remote address ends in ':0', which does not depend on the Windows display language."""
    out = []
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 4 and parts[0].upper() == "TCP" and parts[2].endswith(":0") and parts[-1].isdigit():
            host, _, port = parts[1].rpartition(":")
            if port.isdigit():
                out.append((host.strip("[]"), int(port), int(parts[-1])))
    return out


def descendants(table: list[tuple[int, int]], root: int) -> set[int]:
    """root plus every process under it. table holds (pid, parent pid) pairs."""
    children: dict[int, list[int]] = {}
    for pid, parent in table:
        children.setdefault(parent, []).append(pid)
    seen, todo = {root}, [root]
    while todo:
        for child in children.get(todo.pop(), []):
            if child not in seen:
                seen.add(child)
                todo.append(child)
    return seen


def process_table() -> list[tuple[int, int]]:
    r = _run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
              "Get-CimInstance Win32_Process | ForEach-Object { '{0} {1}' -f $_.ProcessId, $_.ParentProcessId }"], 30)
    pairs = (line.split() for line in (r.stdout.splitlines() if r else []))
    return [(int(p[0]), int(p[1])) for p in pairs if len(p) == 2 and p[0].isdigit() and p[1].isdigit()]


def local_target(url: str, blocked_ports: set[int]) -> tuple[str, str, int, str]:
    try:
        u = urllib.parse.urlsplit((url or "").strip())
        host, port = (u.hostname or "").lower(), u.port
    except ValueError as e:
        raise Blocked(f"Bad URL: {e}")
    if u.scheme not in ("http", "https"):
        raise Blocked("The URL must start with http:// or https://.")
    if u.username or u.password or host not in LOCAL_HOSTS:
        raise Blocked("Only this PC is allowed: localhost, 127.0.0.1 or ::1.")
    port = port or (443 if u.scheme == "https" else 80)
    if port in blocked_ports:
        raise Blocked(f"Port {port} belongs to pcbridge or the tunnel and is off limits.")
    target = (u.path or "/") + (f"?{u.query}" if u.query else "")
    # http.client refuses spaces and non-ASCII letters: encode them as a browser would, leaving existing %xx alone
    return u.scheme, host, port, urllib.parse.quote(target, safe="!#$%&'()*+,/:;=?@[]~")


def fetch(scheme, host, port, method, target, body, headers, timeout) -> str:
    if scheme == "https":     # dev servers use self-signed certificates, and this never leaves the machine
        conn = http.client.HTTPSConnection(host, port, timeout=timeout, context=ssl._create_unverified_context())
    else:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
    try:
        conn.request(method, target, body=body.encode("utf-8") if body else None, headers=headers)
        r = conn.getresponse()
        data = r.read(MAX_BODY * 4 + 1)
        status, head = f"HTTP {r.status} {r.reason}", "\n".join(f"{k}: {v}" for k, v in r.getheaders())
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise Blocked(f"Request failed: {e}")
    finally:
        conn.close()
    if b"\x00" in data[:2000]:
        text = f"(binary data, at least {len(data)} bytes)"
    else:
        text = data.decode("utf-8", errors="replace")
        if len(text) > MAX_BODY:
            text = text[:MAX_BODY] + "\n(cut off)"
    return f"{status}\n{head}\n\n{text}"


def register(server, ctx):
    ws = getattr(ctx, "workspace", None)
    if ws is None:
        return

    @server.tool()
    async def get_environment() -> str:
        """Operating system, shells, installed runtimes with versions (git, node, npm, python, docker ...), the workspace
        folders with their project type and package manager. No environment variables."""
        async with ctx.action("get_environment"):
            return await ctx.sync(environment_report, ws.roots)

    @server.tool()
    async def list_local_servers() -> str:
        """Ports that background processes from start_process (or their children) are listening on."""
        async with ctx.action("list_local_servers"):
            def work():
                running = [p for p in ctx.processes.items.values() if p.p.poll() is None]
                if not running:
                    return "No running background processes."
                netstat = _run(["netstat", "-ano"], 30)
                listening, table, rows = parse_netstat(netstat.stdout if netstat else ""), process_table(), []
                for proc in running:
                    pids = descendants(table, proc.p.pid)
                    ports: dict[int, set[str]] = {}
                    for host, port, pid in listening:
                        if pid in pids:
                            ports.setdefault(port, set()).add(host)
                    rows += [f"{proc.name}  port {port}  on {', '.join(sorted(hosts))}  ({proc.command[:60]})"
                             for port, hosts in sorted(ports.items())]
                return "\n".join(rows) or "None of the background processes is listening on a port."
            return await ctx.sync(work)

    @server.tool()
    async def http_request(method: str, url: str, headers: dict[str, str] | None = None, body: str = "",
                           timeout_ms: int = 15000) -> str:
        """HTTP to a server on this PC only (localhost, 127.0.0.1, ::1), for testing dev servers. Redirects are not
        followed. GET/HEAD/OPTIONS run right away; POST/PUT/PATCH/DELETE need the user's approval in the overlay."""
        verb = method.strip().upper()
        if verb not in READ_METHODS + WRITE_METHODS:
            raise Blocked(f"Unsupported method '{method}'.")
        blocked = {ctx.cfg.server.port, ctx.cfg.server.overlay_port, *TUNNEL_PORTS}
        scheme, host, port, target = local_target(url, blocked)
        secret = mentions_secret(urllib.parse.unquote(target), ws.blocked)
        if secret:
            raise Blocked(f"The URL mentions '{secret}', which looks like a secret file. Not allowed.")
        write = verb in WRITE_METHODS
        name = "run_command_risky" if write else "http_request"
        approval = f"HTTP {verb} {url[:200]}\n{body[:200]}" if write else None
        timeout = max(1.0, min(timeout_ms / 1000, 60.0))
        async with ctx.action(name, detail={"method": verb, "url": url[:200]}, approval=approval):
            return await ctx.sync(fetch, scheme, host, port, verb, target, body, headers or {}, timeout)
