"""Live check of the VS Code bridge installer against the REAL `code` command, in a throwaway profile.

Builds the .vsix, installs it with --extensions-dir / --user-data-dir pointing at a temp folder (so your real VS Code
profile is not touched), then lists the extensions of that profile. Run: .venv\\Scripts\\python.exe scripts\\vscode_install_test.py
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pcbridge import vscode_install  # noqa: E402


def main() -> int:
    code = vscode_install.find_code()
    if not code:
        print("SKIP: the `code` command was not found")
        return 0
    pkg = json.loads((vscode_install.SOURCE / "package.json").read_text(encoding="utf-8"))
    ext_id = f"{pkg['publisher']}.{pkg['name']}".lower()
    with tempfile.TemporaryDirectory(prefix="pcbridge_vsc_") as tmp:
        ext_dir, data_dir = str(Path(tmp) / "ext"), str(Path(tmp) / "data")
        vsix = vscode_install.build_vsix(out=Path(tmp) / "pcbridge.vsix")
        print("built", vsix.name, vsix.stat().st_size, "bytes")
        print(vscode_install.install(vsix, code, extensions_dir=ext_dir, user_data_dir=data_dir))
        listed = subprocess.run([code, "--extensions-dir", ext_dir, "--user-data-dir", data_dir, "--list-extensions"],
                                capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL).stdout
        print("extensions in the throwaway profile:", listed.split())
        if ext_id in listed.lower():
            print(f"PASS: {ext_id} installs and is listed")
            return 0
        print(f"FAIL: {ext_id} not listed")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
