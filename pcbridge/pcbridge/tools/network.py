"""Opt-in network extras that LocalBridge does not have: git push / pull / merge and HTTP requests to other hosts.

Both groups are OFF by default (`[network] git = true` / `http = true` in pcbridge.toml); with a switch off, its tools are not even
registered. Every call asks for approval in the overlay, showing the exact action, and is refused when no overlay answers: the tool names are
in Safety.ALWAYS_ASK, so a shortened `safety.require_approval` cannot switch the prompt off. Every use lands in the audit log.

git_push / git_pull / git_merge: only remotes that are already configured in the repository (a name, never a URL or an option), never a force
push, pull is --ff-only, and nothing that looks secret travels: commits that would be pushed, or that a pull or merge would bring in, are
refused when they touch a blocked file (pcbridge.toml, .env, keys ...) or pcbridge_data. The repository must lie inside a workspace folder.

http_request_remote: the browser module's URL guard (http/https only, anthropic.com always refused, plus the configured hosts and
pcbridge's own tunnel host), no user:password in the URL, this PC and (unless allowed) your own network refused, the connection goes to the
address that was checked, every redirect is checked again, the response is capped, the whole call has a time limit, and neither the connector
secret nor a file that looks secret is ever sent.
"""
import http.client
import ipaddress
import os
import re
import socket
import ssl
import subprocess
import time
import urllib.parse
from pathlib import Path

from ..browser import check_url, effective_blocked_hosts, host_blocked
from ..safety import Blocked
from .dev import NO_WINDOW, _git, kill_tree
from .system import READ_METHODS, WRITE_METHODS

GIT_TOOLS = ("git_push", "git_pull", "git_merge")
HTTP_TOOL = "http_request_remote"
NAME_RE = re.compile(r"[A-Za-z0-9_][\w.-]*")             # a remote's NAME: never a URL, a path or an option
REF_RE = re.compile(r"[A-Za-z0-9_][\w./-]*")             # a branch (feature/x) or remote-tracking branch (origin/main), never an option
CRED_RE = re.compile(r"(?<=://)[^/@\s]+@")               # user:password@ inside a URL that git prints
HEADER_NAME = re.compile(r"[A-Za-z0-9!#$%&'*+.^_`|~-]+")
SHOW_CHARS = 1500
MAX_URL = 2000
MAX_REQUEST_BYTES = 256 * 1024
MAX_SHOWN_HEADERS = 40
REDIRECTS = (301, 302, 303, 307, 308)
SET_BY_PCBRIDGE = {"host", "content-length", "transfer-encoding", "connection", "upgrade", "expect", "te",
                   "proxy-authorization", "proxy-connection"}
SENSITIVE_ACROSS_ORIGINS = (
    "authorization", "auth", "cookie", "token", "secret", "credential", "session", "signature",
    "apikey", "password", "passwd", "bearer", "jwt",
)
SECRET_MSG = "{what} contains pcbridge's connector secret. It is never sent anywhere."


def sensitive_header_across_origins(name: str) -> bool:
    """Conservatively identify credential-bearing custom headers before a cross-origin redirect."""
    compact = re.sub(r"[^a-z0-9]", "", str(name).casefold())
    return any(part in compact for part in SENSITIVE_ACROSS_ORIGINS) or compact.endswith("key")


def mask(text: str) -> str:
    """Hide user:password@ in the URLs that git prints."""
    return CRED_RE.sub("***@", text)


def brief(out: str) -> str:
    return mask(out.strip())[-SHOW_CHARS:]


# ---- git ------------------------------------------------------------------------------------
def git_run(cwd, args: list[str], timeout: float) -> tuple[int, str]:
    """A git command that may take a while: no prompts of its own, stopped with its children at the time limit.
    The `ext::` transport (it runs commands) is switched off."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_MERGE_AUTOEDIT": "no"}
    argv = ["git", "--no-pager", "-c", "protocol.ext.allow=never", *args]
    try:
        p = subprocess.Popen(argv, cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             env=env, creationflags=NO_WINDOW)
    except FileNotFoundError:
        raise Blocked("git is not installed or not on PATH.")
    try:
        out, _ = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_tree(p.pid)
        p.communicate()
        raise Blocked(f"git took longer than {int(timeout)}s and was stopped (a login prompt, or a slow remote?).")
    return p.returncode, out.decode("utf-8", errors="replace")


# ---- HTTP: checks that need no network -------------------------------------------------------
def is_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def address_problem(ip: str, allow_private: bool) -> str | None:
    """Why this address may not be contacted, or None. Loopback and friends are this PC (http_request is for that);
    private ranges are your own network."""
    try:
        addr = ipaddress.ip_address(ip.split("%")[0])
    except ValueError:
        return f"'{ip}' is not an IP address"
    if addr.version == 6 and addr.ipv4_mapped:
        addr = addr.ipv4_mapped
    if addr.is_loopback or addr.is_unspecified:
        return "that address is this PC (http_request reaches your own dev servers)"
    if addr.is_multicast or addr.is_link_local or addr.is_reserved:
        return "that address is not an ordinary internet host (multicast, link-local or reserved)"
    if not addr.is_global and not allow_private:
        return "that address is on a private network (network.http_allow_private = true in pcbridge.toml allows your own network)"
    return None


def clean_url(url: str, blocked_hosts, secret: str) -> tuple[str, str, str, int, str]:
    """Everything about a URL that can be checked without touching the network.
    Returns (URL as it will be used, scheme, ASCII host, port, request target)."""
    raw = (url or "").strip()
    if len(raw) > MAX_URL or re.search(r"[\s\x00-\x1f\x7f]", raw):
        raise Blocked("The URL is too long or contains spaces or control characters.")
    try:
        clean = check_url(raw, blocked_hosts)           # the browser module's guard: http(s) only, anthropic.com and configured hosts refused
    except Blocked as e:
        raise Blocked(str(e).replace("the browser tools", "pcbridge's network tools"))
    parts = urllib.parse.urlsplit(clean)
    if "@" in parts.netloc:
        raise Blocked("URLs with a user name or password in them are not allowed: put credentials in a header.")
    host = (parts.hostname or "").lower()
    if not host.isascii():
        try:
            host = host.encode("idna").decode("ascii")
        except UnicodeError:
            raise Blocked("That host name is not valid.")
        if host_blocked(f"{parts.scheme}://{host}/", blocked_hosts):
            raise Blocked(f"Refused: {host} is off limits for pcbridge's network tools.")
    if secret and (secret in clean or secret in urllib.parse.unquote(clean)):
        raise Blocked(SECRET_MSG.format(what="The URL"))
    default = 443 if parts.scheme == "https" else 80
    port = parts.port or default
    target = urllib.parse.quote(parts.path or "/", safe="/%:@!$&'()*+,;=~-._")
    if parts.query:
        target += "?" + urllib.parse.quote(parts.query, safe="%:@!$&'()*+,;=/?~-._")
    hostpart = f"[{host}]" if ":" in host else host
    portpart = "" if port == default else f":{port}"
    return f"{parts.scheme}://{hostpart}{portpart}{target}", parts.scheme, host, port, target


def clean_headers(headers, secret: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for k, v in (headers or {}).items():
        name, value = str(k).strip(), str(v)
        if not HEADER_NAME.fullmatch(name):
            raise Blocked(f"'{name[:40]}' is not a valid header name.")
        if name.lower() in SET_BY_PCBRIDGE:
            raise Blocked(f"The header '{name}' is set by pcbridge itself and cannot be given.")
        if re.search(r"[\r\n\x00]", value):
            raise Blocked(f"The value of the header '{name}' contains a line break.")
        if secret and secret in value:
            raise Blocked(SECRET_MSG.format(what=f"The header '{name}'"))
        out[name] = value
    if len(out) > 40:
        raise Blocked("At most 40 headers.")
    return out


def request_body(ws, body: str, body_file: str, secret: str) -> tuple[bytes, str]:
    """The request body as bytes, plus how to describe it. A file comes through the workspace jail: files outside the allowed folders,
    secret files and pcbridge_data are refused there; .git folders are refused here."""
    if body and body_file:
        raise Blocked("Give body or body_file, not both.")
    if body_file:
        p = ws.resolve(body_file, must_exist=True)
        if not p.is_file():
            raise Blocked(f"'{p.name}' is not a file.")
        if ".git" in {x.lower() for x in p.parts}:
            raise Blocked("Files inside a .git folder are never sent.")
        if p.stat().st_size > MAX_REQUEST_BYTES:
            raise Blocked(f"body_file is larger than {MAX_REQUEST_BYTES // 1024} KB.")
        data, desc = p.read_bytes(), f"file {ws.rel(p)}"
    else:
        data, desc = body.encode("utf-8"), "text"
    if len(data) > MAX_REQUEST_BYTES:
        raise Blocked(f"The body is larger than {MAX_REQUEST_BYTES // 1024} KB.")
    if secret and secret.encode("utf-8") in data:
        raise Blocked(SECRET_MSG.format(what="The body"))
    return data, desc


# ---- HTTP: talking to the network ------------------------------------------------------------
def resolve(host: str, port: int) -> list[str]:
    """The addresses a host name stands for (an IP address stands for itself)."""
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError) as e:
        raise Blocked(f"Cannot look up '{host}': {e}")
    ips = list(dict.fromkeys(info[4][0] for info in infos))
    if not ips:
        raise Blocked(f"Cannot look up '{host}'.")
    return ips


def open_socket(ips: list[str], port: int, timeout: float):
    error = None
    for ip in ips:
        try:
            return socket.create_connection((ip, port), timeout)
        except OSError as e:
            error = e
    raise error or OSError("no address to connect to")


class Pinned(http.client.HTTPConnection):
    """Connects to the addresses that were checked instead of looking the name up a second time (no DNS rebinding)."""

    def __init__(self, host, port, ips, timeout):
        super().__init__(host, port, timeout=timeout)
        self.ips = ips

    def connect(self):
        self.sock = open_socket(self.ips, self.port, self.timeout)


class PinnedTLS(http.client.HTTPSConnection):
    """Same, with the certificate checked against the host name."""

    def __init__(self, host, port, ips, timeout, context):
        super().__init__(host, port, timeout=timeout, context=context)
        self.ips = ips

    def connect(self):
        self.sock = self._context.wrap_socket(open_socket(self.ips, self.port, self.timeout), server_hostname=self.host)


def header(headers, name: str) -> str:
    for k, v in headers:
        if k.lower() == name:
            return v
    return ""


def request_once(scheme, host, port, ips, method, target, headers, data, deadline, max_bytes):
    remaining = deadline - time.monotonic()
    if remaining <= 0.05:
        raise Blocked("The time limit for this request was reached.")
    conn = (PinnedTLS(host, port, ips, remaining, ssl.create_default_context()) if scheme == "https"
            else Pinned(host, port, ips, remaining))
    try:
        conn.request(method, target, body=data or None, headers=headers)
        sock = conn.sock                                   # kept: http.client lets go of it when the server closes the connection
        resp = conn.getresponse()
        body = b""
        while len(body) <= max_bytes:                      # one byte more than allowed tells us the answer was cut
            if resp.isclosed():                            # http.client closes the socket itself once the whole body has been read
                break
            left = deadline - time.monotonic()
            if left <= 0:
                raise Blocked("The time limit for this request was reached while the answer was coming in.")
            if sock is not None:
                try:
                    sock.settimeout(left)
                except OSError:
                    break
            chunk = resp.read(min(8192, max_bytes + 1 - len(body)))
            if not chunk:
                break
            body += chunk
        return resp.status, resp.reason, resp.getheaders(), body[:max_bytes], len(body) > max_bytes
    except Blocked:
        raise
    except TimeoutError:
        raise Blocked("The request timed out.")
    except (OSError, ValueError, http.client.HTTPException) as e:
        raise Blocked(f"Request failed: {e}")
    finally:
        conn.close()


def format_response(status, reason, headers, body, cut, max_bytes, chain, note="") -> str:
    lines = [f"HTTP {status} {reason}".rstrip()]
    if len(chain) > 1:
        lines.append(f"(followed {len(chain) - 1} redirect(s); final URL: {chain[-1]})")
    lines += [f"{k}: {v[:300]}" for k, v in headers[:MAX_SHOWN_HEADERS]]
    if note:
        lines.append(f"[{note}]")
    if b"\x00" in body[:2000]:
        text = f"(binary data, {'at least ' if cut else ''}{len(body)} bytes)"
    else:
        text = body.decode("utf-8", errors="replace")
        if cut:
            text += f"\n(cut off at {max_bytes} bytes; network.http_max_bytes in pcbridge.toml raises the limit)"
    return "\n".join(lines) + "\n\n" + text


def run_http(url, method, headers, data, *, blocked, secret, allow_private, max_bytes, max_redirects, timeout):
    """The whole request, redirects included. Every URL (the first one and each redirect) goes through the same checks, and the
    connection goes to the addresses that passed them."""
    deadline = time.monotonic() + timeout
    headers = dict(headers)
    if not any(k.lower() == "user-agent" for k in headers):
        headers["User-Agent"] = "pcbridge"
    headers["Connection"] = "close"
    chain, note = [], ""
    for hop in range(max_redirects + 1):
        try:
            shown, scheme, host, port, target = clean_url(url, blocked, secret)
            ips = resolve(host, port)
            for ip in ips:
                problem = address_problem(ip, allow_private)
                if problem:
                    raise Blocked(f"{host} -> {ip}: {problem}")
        except Blocked as e:
            if hop == 0:
                raise
            raise Blocked(f"Redirect to {url[:200]} refused: {e}")
        chain.append(shown)
        status, reason, rheaders, body, cut = request_once(scheme, host, port, ips, method, target, headers, data, deadline, max_bytes)
        location = header(rheaders, "location")
        if status not in REDIRECTS or not location:
            break
        if hop == max_redirects:
            raise Blocked(f"More than {max_redirects} redirects (last stop: {shown[:200]}).")
        try:
            nxt = urllib.parse.urljoin(shown, location)
            n = urllib.parse.urlsplit(nxt)
            nport = n.port or (443 if n.scheme == "https" else 80)
        except ValueError:
            raise Blocked("The server sent a redirect to an address that is not valid.")
        same_host = (n.hostname or "").lower() == host
        upgrade = same_host and scheme == "http" and n.scheme == "https" and port == 80 and nport == 443
        same_origin = same_host and n.scheme == scheme and nport == port
        same_origin_or_upgrade = same_origin or upgrade
        if status == 303 and method != "HEAD" or status in (301, 302) and method == "POST":
            method, data = "GET", b""                       # what browsers do: the body is not repeated
            headers = {k: v for k, v in headers.items() if k.lower() not in ("content-type", "content-length")}
        if not same_origin_or_upgrade:
            if data or method not in READ_METHODS:
                note = (f"Not followed: the redirect to {nxt[:200]} would send a body or a write to a place you did not approve. "
                        "Call again with that URL if you want it (it needs approval too).")
                break
            headers = {k: v for k, v in headers.items() if not sensitive_header_across_origins(k)}
        url = nxt
    text = format_response(status, reason, rheaders, body, cut, max_bytes, chain, note)
    return text, {"status": status, "bytes": len(body), "redirects": len(chain) - 1, "final_host": host}


# ---- registration ---------------------------------------------------------------------------
def register(server, ctx):
    ws = getattr(ctx, "workspace", None)
    net = getattr(ctx.cfg, "network", None)
    if ws is None or net is None:
        return

    async def vetted(tool: str, info: dict, work, *args):
        """The read-only checks that come before the approval prompt. A refusal is audited like any other blocked action."""
        try:
            return await ctx.sync(work, *args)
        except Blocked as e:
            ctx.safety.audit("blocked", tool=tool, reason=str(e)[:300], **info)
            ctx.bus.publish("blocked", tool=tool, reason=str(e))
            raise

    if net.git:
        register_git(server, ctx, ws, net, vetted)
    if net.http:
        register_http(server, ctx, ws, net, vetted)


def register_git(server, ctx, ws, net, vetted):
    timeout = max(10, min(int(net.git_timeout_s), 600))

    def folder(path: str) -> Path:
        p = ws.resolve(path or str(ws.roots[0]), must_exist=True)
        return p if p.is_dir() else p.parent

    def repo(path: str) -> tuple[Path, str]:
        """(top folder of the repository, current branch or '' when HEAD is detached). The repository must lie inside a workspace folder."""
        cwd = folder(path)
        top = Path(_git(ws, cwd, ["rev-parse", "--show-toplevel"]).strip()).resolve()
        if not any(top == r or top.is_relative_to(r) for r in ws.roots):
            raise Blocked(f"The git repository around '{ws.rel(cwd)}' reaches outside the allowed folders ({top}). Not allowed.")
        try:
            cur = _git(ws, top, ["symbolic-ref", "--short", "-q", "HEAD"]).strip()
        except Blocked:
            cur = ""
        return top, cur

    def remote_of(top: Path, remote: str) -> tuple[str, str]:
        name = (remote or "").strip()
        if not NAME_RE.fullmatch(name):
            raise Blocked("Give the NAME of a remote that is already configured (for example origin), not a URL, a path or an option.")
        names = _git(ws, top, ["remote"]).split()
        if name not in names:
            raise Blocked(f"'{name}' is not a remote of this repository (configured: {', '.join(names) or 'none'}). "
                          "Only configured remotes can be used; URLs are not accepted.")
        return name, mask(_git(ws, top, ["remote", "get-url", name]).strip())

    def push_urls(top: Path, remote: str) -> list[str]:
        """The effective destinations git push will use, including every configured pushurl."""
        urls = [mask(url.strip()) for url in _git(ws, top, ["remote", "get-url", "--push", "--all", remote]).splitlines()
                if url.strip()]
        if not urls:
            raise Blocked(f"Remote '{remote}' has no effective push destination.")
        return urls

    def has_ref(top: Path, ref: str) -> bool:
        try:
            _git(ws, top, ["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"])
            return True
        except Blocked:
            return False

    def branch_of(top: Path, branch: str, cur: str) -> str:
        b = (branch or cur or "").strip()
        if not b:
            raise Blocked("HEAD is detached: name the branch.")
        if not REF_RE.fullmatch(b) or ".." in b:
            raise Blocked("Bad branch name.")
        try:
            _git(ws, top, ["check-ref-format", "--branch", b])
        except Blocked:
            raise Blocked(f"'{b}' is not a valid branch name.")
        return b

    def secret_files(top: Path, *revs: str) -> list[str]:
        """Files of the commits in revs that look secret (blocked_files patterns, pcbridge_data)."""
        rc, out = git_run(top, ["log", "-m", "--name-only", "--pretty=format:", "-z", "--no-renames", *revs], 60)
        if rc != 0:
            raise Blocked(f"git could not list the files of those commits:\n{brief(out)}")
        found: list[str] = []
        for n in re.split(r"[\0\n]+", out):
            n = n.strip()
            parts = [x.lower() for x in n.replace("\\", "/").split("/")]
            if n and n not in found and (ws.is_secret(Path(n)) or "pcbridge_data" in parts):
                found.append(n)
        return found

    def refuse_secrets(found: list[str], what: str) -> None:
        if found:
            more = f" (+{len(found) - 5} more)" if len(found) > 5 else ""
            raise Blocked(f"{what} files that look secret: {', '.join(found[:5])}{more}. Secret files never travel through these tools. "
                          "The user has to deal with that commit themselves.")

    def identity(top: Path) -> list[str]:
        out: list[str] = []
        for key, fallback in (("user.name", "pcbridge"), ("user.email", "pcbridge@localhost")):
            try:
                has = _git(ws, top, ["config", key]).strip()
            except Blocked:
                has = ""
            if not has:
                out += ["-c", f"{key}={fallback}"]
        return out

    # ---- git_push ----
    def plan_push(remote: str, branch: str, path: str):
        top, cur = repo(path)
        rname, _fetch_url = remote_of(top, remote)
        destinations = push_urls(top, rname)
        b = branch_of(top, branch, cur)
        if not has_ref(top, f"refs/heads/{b}"):
            raise Blocked(f"There is no local branch '{b}'.")
        refuse_secrets(secret_files(top, f"refs/heads/{b}", "--not", f"--remotes={rname}"), "Not pushed: the commits to push contain")
        ahead = int(_git(ws, top, ["rev-list", "--count", f"refs/heads/{b}", "--not", f"--remotes={rname}"]).strip() or 0)
        return top, rname, destinations, b, ahead, not has_ref(top, f"refs/remotes/{rname}/{b}")

    @server.tool()
    async def git_push(remote: str = "origin", branch: str = "", path: str = "") -> str:
        """Push a local branch (default: the current one) to a remote that is already configured in the repository, by name:
        URLs are never accepted. Never a force push. Needs the user's approval in the overlay every time and is refused when no overlay
        answers. Commits that contain secret-looking files are refused."""
        info = {"remote": (remote or "")[:40], "branch": (branch or "")[:80]}
        top, rname, destinations, b, ahead, new = await vetted("git_push", info, plan_push, remote, branch, path)
        info.update(repo=ws.rel(top), remote=rname, branch=b, commits=ahead)
        shown_destinations = "\n".join(f"  {url}" for url in destinations)
        summary = (f"Repository: {ws.rel(top)}\nRemote: {rname}\nPush destination(s):\n{shown_destinations}\n"
                   f"Branch: {b} -> {rname}/{b} ({ahead} commit(s) not on the remote yet{'; a new branch there' if new else ''})\n"
                   "No force push.")
        async with ctx.action("git_push", detail=info, approval=summary):
            rc, out = await ctx.sync(git_run, top, ["push", "--recurse-submodules=no", rname, f"refs/heads/{b}:refs/heads/{b}"], timeout)
            info["exit"] = rc
            if rc != 0:
                raise Blocked(f"git push failed (exit {rc}); nothing was forced:\n{brief(out)}")
        return f"pushed {b} to {rname} ({ahead} commit(s)).\n{brief(out)}".strip()

    # ---- git_pull ----
    def plan_pull(remote: str, branch: str, path: str):
        top, cur = repo(path)
        if not cur:
            raise Blocked("HEAD is detached: check out a branch first.")
        rname, url = remote_of(top, remote)
        return top, cur, rname, url, branch_of(top, branch, cur)

    def do_pull(top: Path, rname: str, b: str) -> str:
        rc, out = git_run(top, ["fetch", "--no-tags", "--no-recurse-submodules", rname, f"refs/heads/{b}"], timeout)
        if rc != 0:
            raise Blocked(f"git fetch failed:\n{brief(out)}")
        refuse_secrets(secret_files(top, "HEAD..FETCH_HEAD"), "Not updated: the incoming commits contain")
        rc, out = git_run(top, ["merge", "--ff-only", "--no-edit", "FETCH_HEAD"], 120)
        if rc != 0:
            hint = " The histories have diverged: nothing was changed. git_merge or the user has to resolve that." if "fast-forward" in out.lower() else ""
            raise Blocked(f"Not updated.{hint}\n{brief(out)}")
        return brief(out)

    @server.tool()
    async def git_pull(remote: str = "origin", branch: str = "", path: str = "") -> str:
        """Fetch a branch (default: the current one) from a remote that is already configured, by name, and fast-forward the current
        branch to it (git pull --ff-only: nothing is merged or rewritten, diverged history is refused). Needs the user's approval in the
        overlay every time and is refused when no overlay answers. Incoming commits that contain secret-looking files are refused."""
        info = {"remote": (remote or "")[:40], "branch": (branch or "")[:80]}
        top, cur, rname, url, b = await vetted("git_pull", info, plan_pull, remote, branch, path)
        info.update(repo=ws.rel(top), remote=rname, branch=b)
        summary = (f"Repository: {ws.rel(top)}\nRemote: {rname} ({url})\n"
                   f"Fetch '{b}' and fast-forward the current branch '{cur}' to it (git pull --ff-only). "
                   "Nothing is merged or rewritten; if the histories diverged, nothing changes.")
        async with ctx.action("git_pull", detail=info, approval=summary):
            result = await ctx.sync(do_pull, top, rname, b)
        return result

    # ---- git_merge ----
    def plan_merge(branch: str, abort: bool, path: str):
        top, cur = repo(path)
        if abort:
            return top, cur, "", "", 0
        if not cur:
            raise Blocked("HEAD is detached: check out a branch first.")
        b = (branch or "").strip()
        if not REF_RE.fullmatch(b) or ".." in b:
            raise Blocked("Give a local branch (feature) or a remote-tracking branch (origin/main). Options and revisions are not accepted.")
        if b == cur:
            raise Blocked(f"'{b}' is the current branch.")
        ref = next((r for r in (f"refs/heads/{b}", f"refs/remotes/{b}") if has_ref(top, r)), "")
        if not ref:
            raise Blocked(f"There is no local or remote-tracking branch '{b}' (git_branch lists the local ones).")
        refuse_secrets(secret_files(top, f"HEAD..{ref}"), "Not merged: the incoming commits contain")
        incoming = int(_git(ws, top, ["rev-list", "--count", f"HEAD..{ref}"]).strip() or 0)
        return top, cur, b, ref, incoming

    def do_merge(top: Path, ref: str, abort: bool) -> tuple[str, str]:
        if abort:
            rc, out = git_run(top, ["merge", "--abort"], 60)
            if rc != 0:
                raise Blocked(f"Nothing to abort:\n{brief(out)}")
            return "merge aborted; the working tree is back to how it was before the merge.", "aborted"
        rc, out = git_run(top, [*identity(top), "merge", "--no-edit", ref], 120)
        if rc == 0:
            return brief(out), "merged"
        try:
            conflicts = _git(ws, top, ["diff", "--name-only", "--diff-filter=U"]).split()
        except Blocked:
            conflicts = []
        if not conflicts:
            raise Blocked(f"Not merged:\n{brief(out)}")
        return (f"The merge stopped with conflicts in: {', '.join(conflicts)}. The files contain conflict markers. Edit them, then git_add "
                "and git_commit, or call git_merge with abort=true to undo the merge."), "conflicts"

    @server.tool()
    async def git_merge(branch: str = "", abort: bool = False, path: str = "") -> str:
        """Merge a local branch (feature) or remote-tracking branch (origin/main) into the current branch: a fast-forward when possible,
        else a merge commit. Conflicts are left in the working tree. abort=true undoes an unfinished merge. Needs the user's approval in
        the overlay every time and is refused when no overlay answers. Incoming commits that contain secret-looking files are refused."""
        info = {"branch": (branch or "")[:80], "abort": bool(abort)}
        top, cur, b, ref, incoming = await vetted("git_merge", info, plan_merge, branch, bool(abort), path)
        info.update(repo=ws.rel(top))
        if abort:
            summary = f"Repository: {ws.rel(top)}\nAbort the unfinished merge on '{cur}' (git merge --abort)."
        else:
            summary = (f"Repository: {ws.rel(top)}\nMerge '{b}' ({incoming} new commit(s)) into the current branch '{cur}'. "
                       "A merge commit is made unless a fast-forward is possible; conflicts stay in the working tree.")
        async with ctx.action("git_merge", detail=info, approval=summary):
            result, state = await ctx.sync(do_merge, top, ref, bool(abort))
            info["result"] = state
        return result


def register_http(server, ctx, ws, net, vetted):
    @server.tool()
    async def http_request_remote(method: str, url: str, headers: dict[str, str] | None = None, body: str = "",
                                  body_file: str = "", timeout_ms: int = 15000) -> str:
        """HTTP request to a host on the internet (http_request is for this PC). Needs the user's approval in the overlay every time, showing
        the method and the exact URL, and is refused when no overlay answers. anthropic.com is always refused; so are this PC,
        your own network, URLs with a user name or password in them, and the connector secret anywhere in the request. Redirects are followed
        a few times after the same checks (a body or a write is never sent on to another host). The answer is cut at a size limit.
        body_file sends a file from the workspace as the body (secret files are refused)."""
        cfg = ctx.cfg
        verb = (method or "").strip().upper()
        secret = cfg.server.secret or ""
        info: dict = {"method": verb}

        def plan():
            if verb not in READ_METHODS + WRITE_METHODS:
                raise Blocked(f"Unsupported method '{method}'.")
            blocked = effective_blocked_hosts([*cfg.browser.blocked_hosts, *net.blocked_hosts, cfg.server.public_host])
            shown, _scheme, host, _port, _target = clean_url(url, blocked, secret)
            info.update(host=host, path=urllib.parse.urlsplit(shown).path[:120])
            if is_ip(host):
                problem = address_problem(host, bool(net.http_allow_private))
                if problem:
                    raise Blocked(f"{host}: {problem}")
            hdrs = clean_headers(headers, secret)
            data, desc = request_body(ws, body, body_file, secret)
            if data and verb in ("GET", "HEAD", "OPTIONS"):
                raise Blocked(f"{verb} requests take no body.")
            return shown, hdrs, data, desc, blocked

        shown, hdrs, data, desc, blocked = await vetted(HTTP_TOOL, info, plan)
        max_bytes = max(1000, int(net.http_max_bytes))
        max_redirects = max(0, min(int(net.http_max_redirects), 10))
        timeout = max(1.0, min(int(timeout_ms) / 1000, float(net.http_timeout_s)))
        if desc.startswith("file "):
            body_line = f"Body: {desc} ({len(data)} bytes)"
        elif data:
            body_line = f"Body ({len(data)} bytes): " + data.decode("utf-8", errors="replace")[:200].replace("\n", " ")
        else:
            body_line = "Body: none"
        summary = (f"{verb} {shown}\nHeaders sent (names only): {', '.join(hdrs) or 'none'}\n{body_line}\n"
                   f"Up to {max_redirects} redirect(s) are followed after the same checks; the answer is cut at {max_bytes} bytes.")
        async with ctx.action(HTTP_TOOL, detail=info, approval=summary):
            text, result = await ctx.sync(run_http, shown, verb, hdrs, data, blocked=blocked, secret=secret,
                                          allow_private=bool(net.http_allow_private), max_bytes=max_bytes,
                                          max_redirects=max_redirects, timeout=timeout)
            info.update(result)
        return text
