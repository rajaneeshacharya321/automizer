import argparse
import asyncio
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

from . import admin, config

COMMANDS = {
    "init": "write pcbridge.toml with a fresh URL secret (--host HOST to set the tunnel hostname)",
    "serve": "run the MCP server (--dry-run = fake desktop)",
    "url": "print the connector URL to paste into Claude (contains the secret)",
    "set-host": "set the tunnel hostname: set-host my-bridge.ngrok-free.dev [--ngrok]",
    "rotate-secret": "new URL secret (the old connector URL stops working)",
    "doctor": "check config, tunnel and the live server",
    "log": "show the last actions Claude took (-n 30)",
    "scout-token": "print the token to paste into the Manga Scout extension's popup (creates it once)",
    "vscode-install": "build and install the VS Code bridge extension (editor, problems, hover/definition/references)",
}


def use_project_python(root: Path | None = None) -> None:
    """`python -m pcbridge ...` typed with a Python that lacks pcbridge's packages (the system one, which has no `mcp`) runs
    the same command with the project's own .venv Python instead, so it does not matter which `python` was typed.
    Nothing happens when the packages are there, when there is no .venv, or when we were already started that way."""
    if importlib.util.find_spec("mcp") is not None or os.environ.get("PCBRIDGE_NO_HOP"):
        return
    root = root or Path(__file__).resolve().parents[1]
    for exe in (root / ".venv" / "Scripts" / "python.exe", root / ".venv" / "bin" / "python"):
        if exe.is_file():
            print(f"(this Python has no pcbridge packages, so the project's own one runs it: {exe})", file=sys.stderr)
            raise SystemExit(subprocess.call([str(exe), "-m", "pcbridge", *sys.argv[1:]],
                                             env={**os.environ, "PCBRIDGE_NO_HOP": "1"}))


def main():
    use_project_python()
    p = argparse.ArgumentParser(prog="pcbridge", formatter_class=argparse.RawDescriptionHelpFormatter,
                                epilog="commands:\n" + "\n".join(f"  {k:14} {v}" for k, v in COMMANDS.items()))
    p.add_argument("command", choices=list(COMMANDS), metavar="command")
    p.add_argument("value", nargs="?", help="hostname for set-host")
    p.add_argument("--config", default="pcbridge.toml")
    p.add_argument("--dry-run", action="store_true", help="fake desktop, works on any OS")
    p.add_argument("--browser", action="store_true", help="serve: enable the automation browser (same as [browser] enabled = true)")
    p.add_argument("--host", default="", help="init: tunnel hostname")
    p.add_argument("--ngrok", action="store_true", help="set-host: also write an ngrok [tunnel] command")
    p.add_argument("-n", type=int, default=30, help="log: how many lines")
    a = p.parse_args()
    path = Path(a.config)

    if a.command == "init":
        admin.init(path, a.host)
    elif a.command == "url":
        admin.show_url(path)
    elif a.command == "set-host":
        if not a.value:
            raise SystemExit("usage: python -m pcbridge set-host my-bridge.example.com [--ngrok]")
        admin.set_host(path, a.value, a.ngrok)
    elif a.command == "rotate-secret":
        admin.rotate_secret(path)
    elif a.command == "doctor":
        raise SystemExit(admin.doctor(path))
    elif a.command == "log":
        admin.show_log(config.load(path), a.n)
    elif a.command == "scout-token":
        from .scout import load_token
        print(load_token(config.load(path)))
    elif a.command == "vscode-install":
        from . import vscode_install
        vscode_install.run()
    else:
        cfg = config.load(path)
        if a.browser:
            cfg.browser.enabled = True
        from .server import serve
        if not a.dry_run:
            from . import phone_keeper
            phone_keeper.start()
        try:
            asyncio.run(serve(cfg, a.dry_run))
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
