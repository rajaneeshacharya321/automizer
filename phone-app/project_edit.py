"""Projects for the phone: the same Markdown the PC's Projects page reads, plus small careful edits
(tick a step, set a task's status, add a task). One line changes at a time; line endings are kept."""
import os
import re
import time
from collections import Counter

from pcbridge.overlay import projects as board

STATUS_WORDS = {"Not started": "todo", "In progress": "in progress", "In review": "review", "Done": "done",
                "Blocked": "blocked"}
CHANGED = "The plan changed on the PC. Refresh and try again."


def summaries() -> list[dict]:
    out = []
    for name, tasks in board.find_projects().items():
        out.append({"name": name, "tasks": len(tasks), "counts": Counter(t["group"] for t in tasks),
                    "steps": sum(len(t["steps"]) for t in tasks), "steps_done": sum(t["done"] for t in tasks)})
    return sorted(out, key=lambda p: -(p["tasks"] - p["counts"].get("Done", 0)))


def detail(project: str) -> list[dict]:
    tasks = board.find_projects().get(project)
    if tasks is None:
        raise ValueError("Unknown project")
    return [{"id": t.get("id", ""), "title": t.get("heading") or t["title"], "about": t["title"] if t.get("heading") else "",
             "group": t["group"], "file": t["file"], "why": t.get("why", ""), "steps": t["steps"]} for t in tasks]


def _folder(project: str):
    folder = (board.ROOT / project).resolve()
    if folder.parent != board.ROOT.resolve() or not folder.is_dir():
        raise ValueError("Unknown project")
    return folder


def _task_file(project: str, name: str):
    folder = _folder(project)
    for path in [folder / "BACKLOG.md", *folder.glob("backlog/tasks/*.md"), *folder.glob("PLAN*.md")]:
        if path.name == name and path.is_file():
            return path
    raise ValueError("Unknown task file")


def _read(path) -> str:
    return path.read_bytes().decode("utf-8")        # strict: never rewrite a file we cannot read exactly


def _write(path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(text.encode("utf-8"))
    os.replace(tmp, path)


def set_step(project: str, file: str, index: int, label: str, done: bool) -> None:
    path = _task_file(project, file)
    text = _read(path)
    boxes = list(board.BOX.finditer(text))
    if not 0 <= index < len(boxes) or boxes[index].group(2).strip() != label:
        raise ValueError(CHANGED)
    at = boxes[index].start(1)
    _write(path, text[:at] + ("x" if done else " ") + text[at + 1:])


def set_status(project: str, file: str, task_id: str, group: str) -> None:
    word = STATUS_WORDS.get(group)
    if not word:
        raise ValueError("Unknown status")
    path = _task_file(project, file)
    text = _read(path)
    if path.name == "BACKLOG.md":
        lines = text.splitlines(keepends=True)
        for n, line in enumerate(lines):
            cells = line.split("|")
            if len(cells) >= 5 and cells[1].strip() == task_id:
                cells[2] = f" {word} "
                lines[n] = "|".join(cells)
                return _write(path, "".join(lines))
        raise ValueError(CHANGED)
    new, count = re.subn(r"(?m)^(status:[ \t]*)[^\r\n]*", lambda m: m.group(1) + word, text, count=1)
    if not count:
        raise ValueError("This file has no status line. Tick its steps instead.")
    _write(path, new)


def add_task(project: str, title: str) -> str:
    title = " ".join(title.split())[:160]
    if len(title) < 3:
        raise ValueError("Write at least 3 characters.")
    folder = _folder(project)
    backlog = folder / "BACKLOG.md"
    if backlog.is_file() and board.parse_table(backlog):
        text = _read(backlog)
        newline = "\r\n" if "\r\n" in text else "\n"
        lines = text.splitlines(keepends=True)
        rows = [n for n, line in enumerate(lines) if re.match(r"\s*\|\s*T-\d+\s*\|", line)]
        ids = [re.match(r"\s*\|\s*T-(\d+)", lines[n]).group(1) for n in rows]
        task_id = f"T-{max(map(int, ids)) + 1:0{len(ids[-1])}d}"
        columns = len(lines[rows[-1]].strip().split("|")) - 2
        cells = [task_id, "todo", title.replace("|", "/")] + ["-"] * max(0, columns - 3)
        if not lines[rows[-1]].endswith("\n"):
            lines[rows[-1]] += newline
        lines.insert(rows[-1] + 1, "| " + " | ".join(cells) + " |" + newline)
        _write(backlog, "".join(lines))
        return task_id
    if list(folder.glob("backlog/tasks/*.md")):
        path = folder / "backlog" / "tasks" / f"phone-{int(time.time())}.md"
        _write(path, f"---\ntitle: {title}\nstatus: todo\n---\n\n- [ ] {title}\n")
        return path.name
    plans = sorted(folder.glob("PLAN*.md"))
    if not plans:
        raise ValueError("This project has no plan file.")
    text = _read(plans[0])
    newline = "\r\n" if "\r\n" in text else "\n"
    heading = "## Added from phone"
    block = "" if heading in text else f"{newline}{heading}{newline}{newline}"
    _write(plans[0], text + ("" if text.endswith("\n") else newline) + block + f"- [ ] {title}{newline}")
    return plans[0].name
