"""Downloads media the extension's sniffer found, with ffmpeg, into Downloads/AgentWeb/media.

ffmpeg reads HLS and DASH itself, so a separate audio track is merged instead of being lost.
Requests arrive over the Agent Watch socket (token-checked, extension origin only)."""
from __future__ import annotations

import asyncio
import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path.home() / "Downloads" / "AgentWeb" / "media"
TIMEOUT_S = 2 * 3600
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_one_at_a_time = asyncio.Semaphore(1)


def safe_name(text: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", str(text))
    name = re.sub(r"\s+", " ", name).strip(" .")[:100].strip(" .") or "media"
    return "_" + name if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)(\..*)?", name) else name


def check_url(url: str) -> str:
    parts = urlsplit(str(url))
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.hostname in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("only web addresses can be downloaded")
    return str(url)


def free_path(stem: str, ext: str, root: Path | None = None) -> Path:
    root = root or ROOT
    path, n = root / f"{stem}{ext}", 1
    while path.exists():
        n += 1
        path = root / f"{stem} ({n}){ext}"
    return path


def command(url: str, out: Path, kind: str, referer: str = "", agent: str = "", limit_s: int = 0, origin: str = "",
            audio_url: str = "") -> list[str]:
    clean = lambda s: re.sub(r"[\r\n]+", " ", str(s))[:2000]
    cmd = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", "-y"]
    headers = "".join(f"{name}: {clean(value)}\r\n" for name, value in (("Referer", referer), ("Origin", origin))
                      if value.startswith(("http://", "https://")))
    for source in [url, audio_url] if audio_url else [url]:      # these options apply to one input at a time
        cmd += ["-protocol_whitelist", "http,https,tcp,tls,crypto"]
        if agent:
            cmd += ["-user_agent", clean(agent)]
        if headers:
            cmd += ["-headers", headers]
        if ".m3u8" in urlsplit(source).path.lower():
            cmd += ["-allowed_extensions", "ALL"]                # some sites name their segments .jpg or .png
        cmd += ["-i", source]
    if audio_url:
        cmd += ["-map", "0:v:0", "-map", "1:a:0"]
    if limit_s:
        cmd += ["-t", str(limit_s)]
    if kind == "mp3":
        cmd += ["-vn", "-sn", "-c:a", "libmp3lame", "-q:a", "2"]
    elif kind == "video":
        cmd += ["-sn", "-c", "copy"]
        if out.suffix == ".mp4":
            cmd += ["-movflags", "+faststart"]
    return cmd + [str(out)]


def run(cmd: list[str]) -> str:
    """'' on success, else the last line ffmpeg said."""
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=TIMEOUT_S, creationflags=NO_WINDOW)
    except FileNotFoundError:
        return "ffmpeg is not installed (winget install ffmpeg)"
    except subprocess.TimeoutExpired:
        return "took more than two hours, stopped"
    if done.returncode == 0:
        return ""
    return (done.stderr.strip().splitlines() or ["ffmpeg failed"])[-1][:300]


def has_stream(path: Path, kind: str) -> bool:
    done = subprocess.run(["ffprobe", "-v", "error", "-select_streams", kind, "-show_entries", "stream=index", "-of", "csv=p=0",
                           str(path)], capture_output=True, text=True, timeout=120, creationflags=NO_WINDOW)
    return bool(done.stdout.strip())


def fetch(msg: dict, limit_s: int = 0) -> str:
    """One request from the extension. Returns what to show the user, raises on failure."""
    kind = msg.get("kind")
    if kind not in ("video", "mp3", "sub"):
        raise ValueError("unknown kind")
    url = check_url(msg.get("url", ""))
    stem = safe_name(msg.get("name", "media"))
    referer, agent = str(msg.get("referer", "")), str(msg.get("ua", ""))
    audio_url = check_url(msg["audioUrl"]) if msg.get("audioUrl") and kind == "video" else ""
    origin = str(msg.get("origin", ""))
    root = ROOT
    if msg.get("folder"):                               # the sniffer's folder, always inside Downloads
        root = Path.home() / "Downloads"
        for part in re.split(r"[\\/]+", str(msg["folder"])):
            if part.strip(" ."):
                root = root / safe_name(part)
    root.mkdir(parents=True, exist_ok=True)
    exts = {"video": [".mp4", ".mkv"], "mp3": [".mp3"], "sub": [".srt"]}[kind]
    error = ""
    for ext in exts:                                    # mkv takes the codecs mp4 refuses
        out = free_path(stem, ext, root)
        error = run(command(url, out, kind, referer, agent, limit_s, origin, audio_url))
        if not error:
            break
        out.unlink(missing_ok=True)
    if error:
        raise RuntimeError(error)
    note = f"Saved {out.name}"
    if kind == "video":
        if not has_stream(out, "a"):
            note += " - this stream has NO AUDIO, try another item in the list"
        elif not has_stream(out, "v"):
            note += " - audio only, try another item for the picture"
        saved = 0
        for i, sub in enumerate(list(msg.get("subs") or [])[:8]):
            try:
                target = free_path(f"{out.stem}.{safe_name(sub.get('label') or i + 1)}", ".srt")
                if not run(command(check_url(sub.get("url", "")), target, "sub", referer, agent, limit_s)):
                    saved += 1
            except (ValueError, AttributeError):
                continue
        if saved:
            note += f" + {saved} subtitle file(s)"
    return note


async def handle(msg: dict, send) -> None:
    async with _one_at_a_time:
        try:
            ok, text = True, await asyncio.to_thread(fetch, msg)
        except Exception as exc:
            ok, text = False, str(exc)[:300]
    try:
        await send({"type": "download_done", "id": msg.get("id"), "ok": ok, "message": text})
    except Exception:
        pass            # the browser went away; the file is still on disk
