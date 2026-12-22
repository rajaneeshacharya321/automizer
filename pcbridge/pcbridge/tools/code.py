"""Code intelligence for the workspace: active editor, problems, symbols, definition, references, hover.

With the pcbridge VS Code extension running (vscode-extension/) the answers come from VS Code and its language servers,
as with LocalBridge. Without it, diagnostics and symbols fall back to simple checks here and the rest says what is missing.
Contents of files outside the roots, or of secret files, are never shown.
"""
import ast
import json
import re
from pathlib import Path

from ..safety import Blocked
from ..vscode_bridge import NotAvailable, VSCodeBridge

NEEDS_VSCODE = ("VS Code is not connected. Open the project in VS Code with the pcbridge extension installed "
                "(README, 'VS Code bridge').")
MAX_ROWS = 200
MAX_HOVER = 6000


def syntax_check(ws, base: Path) -> tuple[list[str], int]:
    """Fallback diagnostics: syntax errors of .py and .json files."""
    files = [base] if base.is_file() else ws.walk(base, "*.py", 800) + ws.walk(base, "*.json", 200)
    problems, checked = [], 0
    for f in files:
        try:
            text = ws.read_text(f).removeprefix("\ufeff")     # PowerShell 5 writes a BOM; it is not a syntax error
            if f.suffix == ".py":
                compile(text, str(f), "exec")
            elif f.suffix == ".json":
                json.loads(text)
            else:
                continue
            checked += 1
        except SyntaxError as e:
            problems.append(f"{ws.rel(f)}:{e.lineno or 0}: SyntaxError: {e.msg}")
        except ValueError as e:
            problems.append(f"{ws.rel(f)}: invalid JSON: {e}")
        except (OSError, Blocked):
            continue
    return problems, checked


def simple_symbols(path: Path, text: str) -> list[str]:
    """Fallback symbols: Python via ast, other languages by simple patterns."""
    rows: list[str] = []
    if path.suffix == ".py":
        try:
            tree = ast.parse(text.removeprefix("\ufeff"))
        except SyntaxError as e:
            raise Blocked(f"Cannot parse: line {e.lineno}: {e.msg}")

        def walk(node, depth):
            for ch in ast.iter_child_nodes(node):
                if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    kind = "class" if isinstance(ch, ast.ClassDef) else "def"
                    rows.append(f"{'  ' * depth}{kind} {ch.name}  (line {ch.lineno})")
                    walk(ch, depth + 1)
        walk(tree, 0)
    else:
        rx = re.compile(r"^\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?(function|class|def|fn|func)\b\s*\*?\s*(\w+)")
        for n, line in enumerate(text.splitlines(), 1):
            m = rx.match(line)
            if m:
                rows.append(f"{m.group(1)} {m.group(2)}  (line {n})")
    return rows


def register(server, ctx):
    ws = getattr(ctx, "workspace", None)
    if ws is None:
        return
    bridge = VSCodeBridge(ctx.cfg.workspace.vscode_dir, ws.roots)

    def shared(file: str) -> Path | None:
        """The path if its contents may be shown: inside a root, not secret, not pcbridge data."""
        if not file:
            return None
        try:
            return ws.resolve(file)
        except (Blocked, OSError, ValueError):
            return None

    def hidden(file: str) -> bool:
        """Inside a root but off limits (secret file, pcbridge data): not even mentioned."""
        p = Path(file).resolve()
        return any(p.is_relative_to(r) for r in ws.roots) and shared(file) is None

    async def ask(method: str, params: dict | None = None, path: Path | None = None):
        try:
            return await ctx.sync(bridge.call, method, params, path)
        except NotAvailable:
            raise Blocked(NEEDS_VSCODE)

    def position(path: str, line: int, character: int) -> tuple[Path, dict]:
        p = ws.resolve(path, must_exist=True)
        if line < 1 or character < 1:
            raise Blocked("line and character are 1-based.")
        return p, {"file": str(p), "line": line, "character": character}

    def location_rows(found) -> list[str]:
        rows, cache = [], {}
        for loc in (found or [])[:MAX_ROWS]:
            file = loc.get("file", "")
            if not file or hidden(file):
                continue
            p = shared(file)
            row = f"{ws.rel(p) if p else file}:{loc.get('line')}:{loc.get('character')}"
            if p and p.is_file():
                if p not in cache:
                    try:
                        cache[p] = ws.read_text(p).splitlines()
                    except (OSError, Blocked):
                        cache[p] = []
                n = loc.get("line", 0) - 1
                if 0 <= n < len(cache[p]):
                    row += f"  {cache[p][n].strip()[:160]}"
            rows.append(row)
        return rows

    @server.tool()
    async def get_active_editor() -> str:
        """The file focused in VS Code, with its language, cursor position and selected text."""
        async with ctx.action("get_active_editor"):
            ed = await ask("activeEditor")
        if not ed:
            return "No file is active in VS Code."
        p = shared(ed.get("file", ""))
        if p is None:
            return "The active file is outside the allowed folders or looks secret, so nothing about it is shared."
        unsaved = ", unsaved changes" if ed.get("isDirty") else ""
        out = f"{ws.rel(p)}  ({ed.get('languageId')}{unsaved})\ncursor: line {ed.get('line')}, column {ed.get('character')}"
        if ed.get("selectedText"):
            out += f"\nselection (lines {ed.get('selStartLine')}-{ed.get('selEndLine')}):\n{ed['selectedText']}"
        return out

    @server.tool()
    async def get_diagnostics(path: str = "", errors_only: bool = False, warnings_only: bool = False) -> str:
        """Errors and warnings from VS Code's language servers (its Problems list) for a file or folder. Without VS Code
        connected it only checks .py and .json syntax."""
        base = ws.resolve(path or str(ws.roots[0]), must_exist=True)
        wanted = {"error"} if errors_only else {"warning"} if warnings_only else {"error", "warning", "info"}
        async with ctx.action("get_diagnostics", detail={"path": ws.rel(base)}):
            try:
                found = await ctx.sync(bridge.call, "diagnostics", {}, base)
            except NotAvailable:
                problems, checked = await ctx.sync(syntax_check, ws, base)
                result = "\n".join(problems) if problems else f"No syntax errors in {checked} file(s)."
                return result + "\n(VS Code is not connected: syntax check only)"
            rows = []
            for d in found or []:
                p = shared(d.get("file", ""))
                if p is None or not p.is_relative_to(base) or d.get("severity") not in wanted:
                    continue
                source = f"  [{d['source']}]" if d.get("source") else ""
                rows.append(f"{ws.rel(p)}:{d.get('line')}:{d.get('character')}: {d['severity']}: {d.get('message')}{source}")
        if not rows:
            return "No problems reported by VS Code (it only analyses files it has loaded)."
        more = f"\n({len(rows) - MAX_ROWS} more)" if len(rows) > MAX_ROWS else ""
        return "\n".join(rows[:MAX_ROWS]) + more

    @server.tool()
    async def file_symbols(path: str) -> str:
        """Functions, classes and other symbols of a file with line numbers (VS Code's language server when connected,
        otherwise Python via ast and simple patterns for other languages)."""
        p = ws.resolve(path, must_exist=True)
        async with ctx.action("file_symbols", detail={"path": ws.rel(p)}):
            try:
                found = await ctx.sync(bridge.call, "documentSymbols", {"file": str(p)}, p)
            except (NotAvailable, Blocked):
                found = None
            if found:
                return "\n".join(f"{'  ' * s['depth']}{str(s['kind']).lower()} {s['name']}  (line {s['line']})"
                                 for s in found)
            text = await ctx.sync(ws.read_text, p)
        return "\n".join(simple_symbols(p, text)) or "No symbols found."

    @server.tool()
    async def lsp_go_to_definition(path: str, line: int, character: int) -> str:
        """Where the symbol at this 1-based line and column is defined (needs VS Code connected)."""
        p, params = position(path, line, character)
        async with ctx.action("lsp_go_to_definition", detail={"path": ws.rel(p), "line": line}):
            found = await ask("definition", params, p)
        return "\n".join(location_rows(found)) or "No definition found."

    @server.tool()
    async def lsp_find_references(path: str, line: int, character: int) -> str:
        """Every workspace reference to the symbol at this 1-based line and column (needs VS Code connected)."""
        p, params = position(path, line, character)
        async with ctx.action("lsp_find_references", detail={"path": ws.rel(p), "line": line}):
            found = await ask("references", params, p)
        return "\n".join(location_rows(found)) or "No references found."

    @server.tool()
    async def lsp_hover(path: str, line: int, character: int) -> str:
        """Type signature and documentation of the symbol at this 1-based line and column (needs VS Code connected)."""
        p, params = position(path, line, character)
        async with ctx.action("lsp_hover", detail={"path": ws.rel(p), "line": line}):
            target = await ask("definition", params, p)
            if any(hidden(loc.get("file", "")) for loc in target or [] if loc.get("file")):
                raise Blocked("That symbol is defined in a secret file.")
            parts = await ask("hover", params, p)
        return "\n\n".join(parts or [])[:MAX_HOVER] or "Nothing to show there."
