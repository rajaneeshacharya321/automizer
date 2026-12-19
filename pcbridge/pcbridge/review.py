"""Bridge to the Review Scout extension (the site recorder in the CMAT project): same port and token as Manga Scout, path `/review`.

Besides answering commands, this extension PUSHES its files over the socket and pcbridge writes them, so nothing goes through
Chrome's downloads (whose "Ask where to save each file" setting opens a dialog for every file). Only four kinds of name are
accepted, always inside <review_dir>/<site>/: summary.md, pages.ndjson, api.json and html/<slug>.html.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path

from .scout import ScoutHub

SITE_RE = re.compile(r"[a-z0-9](?:[a-z0-9.-]{0,251}[a-z0-9])?")
NAME_RE = re.compile(r"summary\.md|pages\.ndjson|api\.json|html/[A-Za-z0-9_-]{1,60}\.html")


def review_dir(cfg) -> Path:
    set_to = str(getattr(cfg.scout, "review_dir", "") or "").strip()
    return Path(set_to).expanduser() if set_to else Path.home() / "Downloads" / "QuizScout"


def save_file(base: Path, site: str, name: str, text: str) -> Path:
    if not (isinstance(site, str) and SITE_RE.fullmatch(site)):
        raise ValueError("bad site name")
    if not (isinstance(name, str) and NAME_RE.fullmatch(name)):
        raise ValueError("bad file name")
    if not isinstance(text, str):
        raise ValueError("no text")
    folder = base / site
    target = folder / name
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.resolve().is_relative_to(base.resolve()):        # a link planted inside the folder
        raise ValueError("outside the review folder")
    tmp = target.with_name(target.name + ".tmp")
    tmp.write_bytes(text.encode("utf-8", errors="replace"))
    os.replace(tmp, target)
    return target


class ReviewHub(ScoutHub):
    title = "Review Scout"
    kind = "review"
    path = "/review"
    pin_setting = "review_extension_id"
    max_text = 12_000_000

    async def handle(self, sock, m: dict) -> bool:
        if m.get("type") != "file":
            return False
        out = {"type": "saved", "seq": m.get("seq")}
        try:
            target = await asyncio.to_thread(save_file, review_dir(self.cfg), m.get("site"), m.get("name"), m.get("text"))
            out.update(ok=True, path=str(target))
            self.audit("review_saved", site=m.get("site"), name=m.get("name"), chars=len(m.get("text")))
        except (ValueError, OSError) as e:
            out.update(ok=False, error=str(e)[:200])
            self.audit("review_save_refused", reason=str(e)[:200])
        await sock.send_text(json.dumps(out))
        return True
