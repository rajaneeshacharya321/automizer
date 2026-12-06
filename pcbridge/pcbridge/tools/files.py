"""Workspace tools: read, search and edit files inside `[workspace] roots` (the LocalBridge replacement part).

Only registered when at least one root is configured. Paths may be absolute or relative to the first root.
"""
import os
import shutil
import stat
import sys

from .. import patching
from ..safety import Blocked
from ..workspace import Workspace


def _clear_read_only(func, path, _error):
    """rmtree helper: git marks its object files read-only on Windows."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


def remove_tree(path) -> None:
    shutil.rmtree(path, **{"onexc" if sys.version_info >= (3, 12) else "onerror": _clear_read_only})


def register(server, ctx):
    if not [r for r in ctx.cfg.workspace.roots if str(r).strip()]:
        return
    ws = ctx.workspace = Workspace(ctx.cfg)

    def roots_text() -> str:
        return "\n".join(f"{i}. {r}{'' if r in ws.fixed else '  (added with fs_add_root)'}" for i, r in enumerate(ws.roots, 1))

    @server.tool()
    async def fs_roots() -> str:
        """The folders you may work in. Relative paths in the other fs_* tools start from the first one; use full paths for
        the others. fs_add_root asks the user for one more folder."""
        return roots_text()

    @server.tool()
    async def fs_add_root(path: str) -> str:
        """Ask the user to let you work in one more project folder (full path of an existing folder; like opening another folder
        in VS Code). The user has to approve it in the overlay. Afterwards the fs_*, git_*, run_command, run_tests, process and
        lsp tools accept paths inside it (use full paths: relative ones still start from the first folder). A whole drive, the
        user profile folder, Windows/program folders and credential folders are refused."""
        p = await ctx.sync(ws.vet_new_root, path)
        async with ctx.action("fs_add_root", detail={"path": str(p)},
                              approval=f"Let Claude read, edit and run commands in this folder?\n{p}"):
            await ctx.sync(ws.add_root, p)
        return f"added {p}\n{roots_text()}"

    @server.tool()
    async def fs_remove_root(path: str) -> str:
        """Stop working in a folder that was added with fs_add_root (folders from pcbridge.toml stay). Needs no approval:
        it only takes access away."""
        async with ctx.action("fs_remove_root", detail={"path": (path or "")[:200]}):
            p = await ctx.sync(ws.remove_root, path)
        return f"removed {p}\n{roots_text()}"

    @server.tool()
    async def fs_list(path: str = "", pattern: str = "*", max_results: int = 200) -> str:
        """List files under a folder, newest first. pattern is a glob: '*.py' (any depth), 'src/*' (direct children),
        'src/**/*.{ts,tsx}'. Folders like .git, node_modules and .venv are skipped."""
        base = ws.resolve(path or str(ws.roots[0]), must_exist=True)
        async with ctx.action("fs_list", detail={"path": ws.rel(base)}):
            if base.is_file():
                return ws.rel(base)
            files = await ctx.sync(ws.walk, base, pattern, max(1, min(int(max_results), 1000)))
        if not files:
            return "No matching files."
        return "\n".join(f"{ws.rel(f)}  ({f.stat().st_size} bytes)" for f in files)

    @server.tool()
    async def fs_read(path: str, offset: int = 1, limit: int = 2000) -> str:
        """Read a text file with line numbers. offset is the first line (1-based), limit the number of lines."""
        p = ws.resolve(path, must_exist=True)
        async with ctx.action("fs_read", detail={"path": ws.rel(p)}):
            text = await ctx.sync(ws.read_text, p)
        lines = text.splitlines()
        start = max(1, int(offset))
        chunk = lines[start - 1:start - 1 + max(1, int(limit))]
        body = "\n".join(f"{n}\t{line}" for n, line in enumerate(chunk, start))
        cut = ""
        if len(body) > ws.max_read_chars:
            body, cut = body[:ws.max_read_chars], "\n(cut off: read a smaller range with offset/limit)"
        end = start + len(chunk) - 1
        return f"{ws.rel(p)} (lines {start}-{end} of {len(lines)})\n{body}{cut}"

    @server.tool()
    async def fs_search(query: str, path: str = "", regex: bool = False, case_sensitive: bool = True,
                        include: str = "*", max_results: int = 200) -> str:
        """Search file contents. include filters files by glob ('*.py', 'src/**/*.ts'). Returns 'file:line: text'."""
        base = ws.resolve(path or str(ws.roots[0]), must_exist=True)
        async with ctx.action("fs_search", detail={"path": ws.rel(base), "query": query[:80]}):
            hits = await ctx.sync(ws.search, base, query, regex, case_sensitive, include,
                                  max(1, min(int(max_results), 1000)))
        return "\n".join(hits) if hits else "No matches."

    @server.tool()
    async def fs_write(path: str, content: str) -> str:
        """Create a file or replace its whole content. Prefer fs_edit for small changes. fs_undo reverts it."""
        p = ws.resolve(path)
        existed = p.exists()
        async with ctx.action("fs_write", detail={"path": ws.rel(p), "chars": len(content)}):
            await ctx.sync(ws.write, p, content)
        return f"{'replaced' if existed else 'created'} {ws.rel(p)} ({len(content)} chars)"

    @server.tool()
    async def fs_edit(path: str, old_string: str, new_string: str, replace_all: bool = False) -> str:
        """Replace exact text in a file. old_string must match exactly once (include a few surrounding lines),
        unless replace_all is true. fs_undo reverts it."""
        p = ws.resolve(path, must_exist=True)
        async with ctx.action("fs_edit", detail={"path": ws.rel(p)}):
            n = await ctx.sync(ws.edit, p, old_string, new_string, replace_all)
        return f"edited {ws.rel(p)} ({n} replacement{'s' if n != 1 else ''})"

    # ---- multi-file patch -------------------------------------------------------------
    def plan_patch(ops) -> list[tuple]:
        """[(path, new content or None to delete)] for every file the patch touches. Raises before anything changes."""
        plan = []
        for op in ops:
            if op.kind == "add":
                p = ws.resolve(op.path)
                if p.exists():
                    raise Blocked(f"Add File: {ws.rel(p)} already exists (use Update File).")
                plan.append((p, op.content))
                continue
            p = ws.resolve(op.path, must_exist=True)
            if not p.is_file():
                raise Blocked(f"{ws.rel(p)} is not a file.")
            if op.kind == "delete":
                plan.append((p, None))
                continue
            text = ws.read_exact(p)
            if op.hunks:
                try:
                    text = patching.apply(text, op.hunks, ws.rel(p))
                except patching.PatchError as e:
                    raise Blocked(str(e))
            if op.move_to:
                dest = ws.resolve(op.move_to)
                if dest.exists():
                    raise Blocked(f"Move to: {ws.rel(dest)} already exists.")
                plan += [(dest, text), (p, None)]
            else:
                plan.append((p, text))
        if len({p for p, _ in plan}) != len(plan):
            raise Blocked("The patch names one file twice. Merge those sections.")
        return plan

    def apply_plan(plan) -> None:
        done = []
        try:
            for p, text in plan:
                ws.snapshot(p)
                done.append(p)
                if text is None:
                    p.unlink()
                else:
                    ws.put(p, text)
        except Exception:
            for p in reversed(done):          # all or nothing
                try:
                    ws.undo(p)
                except Exception:
                    pass
            raise

    @server.tool()
    async def fs_patch(patch_text: str) -> str:
        """Apply a multi-file patch in '*** Begin Patch' / '*** End Patch' format: '*** Update File: path' with '@@' hunks
        of ' ', '-', '+' lines, '*** Add File: path', '*** Delete File: path', '*** Move to: path'. All or nothing.
        Deleting a file needs the user's approval in the overlay. fs_undo reverts it file by file."""
        try:
            ops = patching.parse(patch_text)
        except patching.PatchError as e:
            raise Blocked(str(e))
        plan = await ctx.sync(plan_patch, ops)              # fail early, before any approval
        gone = [ws.rel(ws.resolve(op.path)) for op in ops if op.kind == "delete"]
        name = "fs_delete" if gone else "fs_patch"
        approval = f"Patch deletes: {', '.join(gone)}" if gone else None
        async with ctx.action(name, detail={"files": [ws.rel(p) for p, _ in plan][:10]}, approval=approval):
            plan = await ctx.sync(plan_patch, ops)          # again: files may have changed while the user decided
            await ctx.sync(apply_plan, plan)
        return "patched:\n" + "\n".join(f"  {'deleted' if text is None else 'wrote'} {ws.rel(p)}" for p, text in plan)

    # ---- undo, folders, delete --------------------------------------------------------
    @server.tool()
    async def fs_undo(path: str = "") -> str:
        """Undo the last fs_write/fs_edit/fs_patch/fs_delete on this file (up to 20 steps back). With no path: the most
        recent change to any file."""
        p = ws.resolve(path) if path else ws.resolve(str(ws.latest_change()))
        async with ctx.action("fs_undo", detail={"path": ws.rel(p)}):
            result = await ctx.sync(ws.undo, p)
        return f"{ws.rel(p)}: {result}"

    @server.tool()
    async def fs_mkdir(path: str) -> str:
        """Create a folder (and any missing parent folders)."""
        p = ws.resolve(path)
        if p.is_file():
            raise Blocked(f"{ws.rel(p)} is a file.")
        if p.is_dir():
            return f"{ws.rel(p)} already exists"
        async with ctx.action("fs_mkdir", detail={"path": ws.rel(p)}):
            await ctx.sync(p.mkdir, parents=True, exist_ok=True)
        return f"created folder {ws.rel(p)}"

    @server.tool()
    async def fs_delete(path: str) -> str:
        """Delete one file (the user approves it in the overlay). fs_undo brings it back."""
        p = ws.resolve(path, must_exist=True)
        async with ctx.action("fs_delete", detail={"path": ws.rel(p)}, approval=f"Delete {ws.rel(p)}"):
            await ctx.sync(ws.delete, p)
        return f"deleted {ws.rel(p)} (fs_undo restores it)"

    @server.tool()
    async def fs_rmdir(path: str) -> str:
        """Delete a folder and everything in it. Always needs the user's approval in the overlay. Cannot be undone."""
        p = ws.resolve(path, must_exist=True)
        count = await ctx.sync(ws.check_removable, path, p)
        summary = f"Delete folder {ws.rel(p)} and everything in it ({count} files). This cannot be undone."
        async with ctx.action("fs_delete", detail={"folder": ws.rel(p), "files": count}, approval=summary):
            await ctx.sync(remove_tree, p)
        return f"deleted folder {ws.rel(p)} ({count} files)"
