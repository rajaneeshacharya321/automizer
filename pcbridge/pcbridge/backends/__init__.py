import sys


def make_backend(cfg, dry_run: bool = False):
    if dry_run:
        from .dry import DryBackend
        return DryBackend()
    if sys.platform == "win32":
        from .windows import WindowsBackend
        return WindowsBackend(cfg)
    raise SystemExit("Only Windows is implemented so far. Use --dry-run to try the server anywhere.")