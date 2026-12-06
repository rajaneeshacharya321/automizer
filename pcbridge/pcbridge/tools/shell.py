import asyncio
import shlex


def register(server, ctx):
    cfg = ctx.cfg.shell
    if not cfg.enabled:
        return   # tool is not even advertised unless you turn it on in the config

    @server.tool()
    async def shell_run(command: str, cwd: str = "") -> str:
        """Run an allowlisted command (approval in the overlay). cwd is optional and must be inside a workspace folder."""
        try:
            argv = shlex.split(command, posix=False)
        except ValueError as e:
            return f"bad command: {e}"
        if not argv or argv[0].lower() not in [c.lower() for c in cfg.allowed_commands]:
            return f"'{argv[0] if argv else ''}' is not in the allowlist"
        workdir = None
        if cwd:
            ws = getattr(ctx, "workspace", None)
            if ws is None:
                return "cwd needs at least one folder under [workspace] roots"
            workdir = str(ws.resolve(cwd, must_exist=True))
        async with ctx.action("shell_run", detail={"command": command, "cwd": workdir or ""}, approval=f"Run: {command}"):
            proc = await asyncio.create_subprocess_exec(
                *argv, cwd=workdir, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
            try:
                out, _ = await asyncio.wait_for(proc.communicate(), cfg.timeout_s)
            except asyncio.TimeoutError:
                proc.kill()
                return f"timed out after {cfg.timeout_s}s"
        return out.decode(errors="replace")[-8000:] + f"\n[exit {proc.returncode}]"