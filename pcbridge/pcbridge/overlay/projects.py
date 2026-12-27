"""Projects window: how far each project is, in plain words. Reads Markdown only, never writes."""
from __future__ import annotations

import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[4]          # the folder that holds Automizer and the other projects
BOX = re.compile(r"^\s*(?:[-*]|\d+\.)\s*\[([ xX])\]\s*(?:#\d+\s+)?(.+)$", re.M)
GROUPS = ("Blocked", "In progress", "In review", "Not started", "At launch", "Done", "Progress not recorded")
WAITS = {"you": "You", "live": "Live site", "polish": "Polish"}    # why a task is saved for launch


def parse(path: Path) -> dict:
    text = path.read_text(encoding="utf-8", errors="replace")
    steps = [(mark.lower() == "x", label.strip()) for mark, label in BOX.findall(text)]
    title = re.search(r"^title:\s*(.+)$", text, re.M) or re.search(r"^#\s+(.+)$", text, re.M)
    status = re.search(r"^status:\s*(.+)$", text, re.M)
    status = status.group(1).strip(" '\"").lower() if status else ""
    done = sum(d for d, _ in steps)
    if "review" in status:
        group = "In review"
    elif status == "done" or (not status and steps and done == len(steps)):
        group = "Done"
    elif "progress" in status or (not status and done):
        group = "In progress"
    elif steps or status:
        group = "Not started"
    else:
        group = "Progress not recorded"
    return {"title": title.group(1).strip(" '\"") if title else path.stem, "steps": steps,
            "done": done, "group": group, "file": path.name}


def parse_table(path: Path) -> list[dict]:
    """Rows like | T-001 | done | Task | Size | Needs | Done when |."""
    tasks = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        cells = [c.strip() for c in line.split("|")[1:-1]]
        if len(cells) < 3 or not re.match(r"T-\d+", cells[0]):
            continue
        status = cells[1].lower()
        words = (("block", "Blocked"), ("review", "In review"), ("progress", "In progress"),
                 ("doing", "In progress"), ("done", "Done"), ("todo", "Not started"))
        group = next((g for w, g in words if w in status), "Progress not recorded")
        tasks.append({"id": cells[0], "title": cells[2], "steps": [], "done": 0, "group": group,
                      "file": path.name, "why": cells[5] if len(cells) > 5 else ""})
    return tasks


def find_projects(root: Path = ROOT) -> dict[str, list[dict]]:
    found = {}
    for folder in sorted(p for p in root.iterdir() if p.is_dir() and not p.name.endswith('-check')):
        try:
            table = folder / "BACKLOG.md"
            rows = parse_table(table) if table.is_file() else []
            if rows:
                short = Path(__file__).with_name(f"headings_{folder.name}.txt")
                if short.is_file():
                    names = dict(l.split(" ", 1) for l in short.read_text(encoding="utf-8").splitlines() if " " in l)
                    for row in rows:
                        row["heading"] = names.get(row["id"], "")
                later = Path(__file__).with_name(f"later_{folder.name}.txt")
                if later.is_file():
                    waits = dict(l.split() for l in later.read_text(encoding="utf-8").splitlines() if l.strip())
                    for row in rows:
                        if row["group"] != "Done" and row["id"] in waits:    # finished work stays finished
                            row["group"], row["wait"] = "At launch", waits[row["id"]]
                    rows.sort(key=lambda r: list(WAITS).index(r["wait"]) if "wait" in r else 0)
                found[folder.name] = rows
                continue
            files = sorted(folder.glob("backlog/tasks/*.md")) or sorted(folder.glob("PLAN*.md"))
            tasks = [parse(f) for f in files]
        except OSError:
            continue
        if tasks:
            found[folder.name] = tasks
    return found
