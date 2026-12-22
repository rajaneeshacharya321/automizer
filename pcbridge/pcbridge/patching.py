"""The '*** Begin Patch' format LocalBridge's apply_patch uses: parsing it and applying it to text. No file access here."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

BEGIN, END = "*** Begin Patch", "*** End Patch"
_UNIFIED = re.compile(r"^-\d+(,\d+)? \+\d+(,\d+)? @@")      # line numbers of a unified diff header: ignored


class PatchError(ValueError):
    pass


@dataclass
class Hunk:
    anchors: list[str] = field(default_factory=list)             # '@@ def f():' lines that narrow where to look
    lines: list[tuple[str, str]] = field(default_factory=list)   # (' ' | '-' | '+', text)
    at_end: bool = False


@dataclass
class FileOp:
    kind: str                      # add | update | delete
    path: str
    move_to: str = ""
    content: str = ""
    hunks: list[Hunk] = field(default_factory=list)


def parse(text: str) -> list[FileOp]:
    rows = (text or "").replace("\r\n", "\n").split("\n")
    while rows and not rows[0].strip():
        rows.pop(0)
    while rows and not rows[-1].strip():
        rows.pop()
    if len(rows) < 2 or rows[0].strip() != BEGIN or rows[-1].strip() != END:
        raise PatchError(f"A patch starts with '{BEGIN}' and ends with '{END}'.")
    rows, ops, i = rows[1:-1], [], 0
    while i < len(rows):
        row = rows[i]
        head, _, path = row.partition(": ")
        path = path.strip()
        i += 1
        if head == "*** Add File" and path:
            body = []
            while i < len(rows) and not rows[i].startswith("*** "):
                if _spacer(rows, i):
                    i += 1
                    continue
                if not rows[i].startswith("+"):
                    raise PatchError(f"Add File {path}: every line must start with '+'.")
                body.append(rows[i][1:] + "\n")
                i += 1
            ops.append(FileOp("add", path, content="".join(body)))
        elif head == "*** Delete File" and path:
            ops.append(FileOp("delete", path))
        elif head == "*** Update File" and path:
            op = FileOp("update", path)
            if i < len(rows) and rows[i].startswith("*** Move to: "):
                op.move_to = rows[i].partition(": ")[2].strip()
                i += 1
            i = _parse_hunks(rows, i, op)
            if not op.hunks and not op.move_to:
                raise PatchError(f"Update File {path}: no changes given.")
            ops.append(op)
        elif row.strip():
            raise PatchError(f"Unexpected line in patch: {row[:80]!r}")
    if not ops:
        raise PatchError("The patch changes nothing.")
    return ops


def _spacer(rows: list[str], i: int) -> bool:
    """A blank line that only separates two file sections. Before '*** End of File' it is a line of the hunk."""
    if rows[i]:
        return False
    if i + 1 >= len(rows):
        return True
    return rows[i + 1].startswith("*** ") and rows[i + 1].strip() != "*** End of File"


def _parse_hunks(rows: list[str], i: int, op: FileOp) -> int:
    hunk = None
    while i < len(rows):
        row = rows[i]
        if row.startswith("*** ") and row.strip() != "*** End of File":
            break
        if _spacer(rows, i):
            i += 1
            continue
        if row.startswith("@@"):
            if hunk is None or hunk.lines:
                hunk = Hunk()
                op.hunks.append(hunk)
            anchor = row[2:].strip()
            if anchor and not _UNIFIED.match(anchor):
                hunk.anchors.append(anchor)
        elif row.strip() == "*** End of File":
            if hunk:
                hunk.at_end = True
        else:
            if hunk is None:
                hunk = Hunk()
                op.hunks.append(hunk)
            tag, rest = (row[0], row[1:]) if row else (" ", "")
            if tag not in " -+":
                raise PatchError(f"Update File {op.path}: line {row[:60]!r} must start with ' ', '-', '+' or '@@'.")
            hunk.lines.append((tag, rest))
        i += 1
    op.hunks = [h for h in op.hunks if h.lines]
    return i


def _locate(lines: list[str], block: list[str], start: int, at_end: bool) -> int:
    last = len(lines) - len(block)
    for same in (lambda a, b: a == b, lambda a, b: a.rstrip() == b.rstrip()):
        for i in ([last] if at_end else range(max(start, 0), last + 1)):
            if i >= 0 and all(same(lines[i + k], block[k]) for k in range(len(block))):
                return i
    return -1


def apply(text: str, hunks: list[Hunk], name: str) -> str:
    """The new content of a file. Keeps its BOM, line-ending style and trailing newline."""
    bom = "\ufeff" if text.startswith("\ufeff") else ""
    body = text[len(bom):]
    crlf = body.count("\r\n") * 2 > body.count("\n")
    body = body.replace("\r\n", "\n")
    newline_at_end = body.endswith("\n") or not body
    lines = body.split("\n")
    if newline_at_end:
        lines.pop()
    pos = 0
    for number, h in enumerate(hunks, 1):
        for anchor in h.anchors:
            found = next((i for i in range(pos, len(lines)) if lines[i].strip() == anchor), None)
            if found is None:
                found = next((i for i in range(pos, len(lines)) if anchor in lines[i]), None)
            if found is None:
                raise PatchError(f"{name}: hunk {number}: '@@ {anchor}' was not found.")
            pos = found + 1
        old = [t for tag, t in h.lines if tag != "+"]
        if old:
            at = _locate(lines, old, pos, h.at_end)
            if at < 0 and h.anchors:                    # the context may start with the anchor line itself
                at = _locate(lines, old, pos - 1, h.at_end)
            if at < 0:
                raise PatchError(f"{name}: hunk {number}: the lines to change were not found. Read the file and try again.")
        else:
            at = pos if h.anchors and not h.at_end else len(lines)
        new, k = [], at
        for tag, t in h.lines:
            if tag == "+":
                new.append(t)
            else:
                if tag == " ":
                    new.append(lines[k])                # keep the file's own line (only trailing spaces may differ)
                k += 1
        lines[at:at + len(old)] = new
        pos = at + len(new)
    out = "\n".join(lines) + ("\n" if lines and newline_at_end else "")
    return bom + (out.replace("\n", "\r\n") if crlf else out)
