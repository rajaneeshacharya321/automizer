"""Projects for the phone: the same Markdown the PC's Projects page reads, plus small careful edits
(tick a step, set a task's status, add a task). One line changes at a time; line endings are kept."""
import os
import pathlib
import re
import shutil
import time
from collections import Counter

from pcbridge.overlay import projects as board

STATUS_WORDS = {"Not started": "todo", "In progress": "in progress", "In review": "review", "Done": "done",
                "Blocked": "blocked"}
CHANGED = "The plan changed on the PC. Refresh and try again."
TRASH = pathlib.Path.home() / ".automizer" / "trash"     # deleted tasks are copied here first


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
             "group": t["group"], "file": t["file"], "why": t.get("why", ""), "steps": t["steps"],
             "wait": t.get("wait", "")} for t in tasks]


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


def _later_file(project: str) -> pathlib.Path:
    """The PC's list of tasks saved for launch: one "T-001 you|live|polish" per line."""
    return pathlib.Path(board.__file__).with_name(f"later_{project}.txt")


def _set_wait(project: str, task_id: str, wait: str | None) -> None:
    """Save a task for launch (wait: you, live or polish), or take it off that list (None)."""
    path = _later_file(project)
    text = _read(path) if path.is_file() else ""
    newline = "\r\n" if "\r\n" in text else "\n"
    lines = [line for line in text.splitlines() if line.strip()]
    kept = [line for line in lines if line.split()[0] != task_id]
    if wait:
        kept.append(f"{task_id} {wait}")
    if kept != lines:
        _write(path, "".join(line + newline for line in kept))


def _row(lines: list[str], task_id: str) -> int:
    for n, line in enumerate(lines):
        cells = line.split("|")
        if len(cells) >= 5 and cells[1].strip() == task_id:
            return n
    raise ValueError(CHANGED)


def set_status(project: str, file: str, task_id: str, group: str, wait: str = "") -> None:
    if group == "At launch":
        if file != "BACKLOG.md":
            raise ValueError("Only a project with a BACKLOG.md table can save tasks for launch.")
        if wait and wait not in board.WAITS:
            raise ValueError("Unknown reason")
        path = _task_file(project, file)
        lines = _read(path).splitlines(keepends=True)
        cells = lines[_row(lines, task_id)].split("|")
        if "done" in cells[2].lower():                     # a finished task never shows as saved for launch
            set_status(project, file, task_id, "Not started")
        return _set_wait(project, task_id, wait or "polish")
    word = STATUS_WORDS.get(group)
    if not word:
        raise ValueError("Unknown status")
    path = _task_file(project, file)
    text = _read(path)
    if path.name == "BACKLOG.md":
        lines = text.splitlines(keepends=True)
        n = _row(lines, task_id)
        cells = lines[n].split("|")
        cells[2] = f" {word} "
        lines[n] = "|".join(cells)
        _write(path, "".join(lines))
        return _set_wait(project, task_id, None)
    new, count = re.subn(r"(?m)^(status:[ \t]*)[^\r\n]*", lambda m: m.group(1) + word, text, count=1)
    if not count:
        raise ValueError("This file has no status line. Tick its steps instead.")
    _write(path, new)


def delete(project: str, file: str, task_id: str) -> None:
    """A table row is removed; a task that is a whole file is moved away. Both are copied to TRASH."""
    path = _task_file(project, file)
    TRASH.mkdir(parents=True, exist_ok=True)
    stamp = f"{time.strftime('%Y%m%d-%H%M%S')}-{project}"
    if path.name != "BACKLOG.md":
        shutil.move(str(path), str(TRASH / f"{stamp}-{path.name}"))
        return
    lines = _read(path).splitlines(keepends=True)
    row = lines.pop(_row(lines, task_id))
    with open(TRASH / f"{stamp}-rows.md", "ab") as bin_file:
        bin_file.write((row.rstrip("\r\n") + "\n").encode("utf-8"))
    _write(path, "".join(lines))
    _set_wait(project, task_id, None)


def move_row(project: str, file: str, task_id: str, before: str = "", after: str = "") -> None:
    """Drag and drop inside a BACKLOG.md table. Task files have no order of their own, so they stay put."""
    if file != "BACKLOG.md" or not (before or after) or task_id in (before, after):
        return
    path = _task_file(project, file)
    lines = _read(path).splitlines(keepends=True)
    newline = "\r\n" if any(line.endswith("\r\n") for line in lines) else "\n"
    lines = [line if line.endswith("\n") else line + newline for line in lines]
    row = lines.pop(_row(lines, task_id))
    at = _row(lines, before) if before else _row(lines, after) + 1
    lines.insert(at, row)
    _write(path, "".join(lines))


def retitle(project: str, file: str, task_id: str, title: str, heading: str = "") -> None:
    title = " ".join(title.split()).replace("|", "/")[:500]
    heading = " ".join(heading.split())[:160]
    if len(title) < 3:
        raise ValueError("Write at least 3 characters.")
    path = _task_file(project, file)
    text = _read(path)
    if path.name == "BACKLOG.md":
        lines = text.splitlines(keepends=True)
        n = _row(lines, task_id)
        cells = lines[n].split("|")
        cells[3] = f" {title} "
        lines[n] = "|".join(cells)
        _write(path, "".join(lines))
        names = pathlib.Path(board.__file__).with_name(f"headings_{project}.txt")
        if heading and names.is_file():                    # the short name shown in lists
            short = _read(names)
            short, count = re.subn(rf"(?m)^{re.escape(task_id)} [^\r\n]*", lambda m: f"{task_id} {heading}", short)
            if count:
                _write(names, short)
        return
    new, count = re.subn(r"(?m)^(title:[ \t]*)[^\r\n]*", lambda m: m.group(1) + title, text, count=1)
    if not count:
        new, count = re.subn(r"(?m)^(#[ \t]+)[^\r\n]*", lambda m: m.group(1) + title, text, count=1)
    if not count:
        raise ValueError("This file has no title line to change.")
    _write(path, new)


def edit(project: str, c: dict) -> None:
    """One request from the phone: delete, status, move or retitle, for one task or several."""
    op, items = c.get("op"), c.get("items") or []
    if not items:
        raise ValueError("Pick a task first.")
    for item in items:
        file, task_id = item.get("file", ""), item.get("id", "")
        if op == "delete":
            delete(project, file, task_id)
        elif op == "status":
            set_status(project, file, task_id, c.get("group", ""), c.get("wait", ""))
        elif op == "move":
            if c.get("group"):
                set_status(project, file, task_id, c["group"], c.get("wait", ""))
            move_row(project, file, task_id, c.get("before", ""), c.get("after", ""))
        elif op == "title":
            retitle(project, file, task_id, c.get("title", ""), c.get("heading", ""))
        else:
            raise ValueError("Unknown change")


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
