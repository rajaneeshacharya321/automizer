"""Packs vscode-extension/ into a .vsix and installs it with VS Code's `code` command (python -m pcbridge vscode-install).

A .vsix is just a zip file, so building it here needs no Node tooling (vsce). The extension's test/ folder is not shipped.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from xml.sax.saxutils import escape

SOURCE = Path(__file__).resolve().parents[1] / "vscode-extension"
NOT_SHIPPED = {"test", "dist", "node_modules"}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

CONTENT_TYPES = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension=".json" ContentType="application/json"/>
  <Default Extension=".js" ContentType="application/javascript"/>
  <Default Extension=".md" ContentType="text/markdown"/>
  <Default Extension=".vsixmanifest" ContentType="text/xml"/>
</Types>
"""

MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011" xmlns:d="http://schemas.microsoft.com/developer/vsx-schema-design/2011">
  <Metadata>
    <Identity Language="en-US" Id="{name}" Version="{version}" Publisher="{publisher}"/>
    <DisplayName>{display}</DisplayName>
    <Description xml:space="preserve">{description}</Description>
    <Categories>Other</Categories>
    <GalleryFlags>Public</GalleryFlags>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value="{engine}"/>
      <Property Id="Microsoft.VisualStudio.Code.ExecutesCode" Value="true"/>
    </Properties>
  </Metadata>
  <Installation>
    <InstallationTarget Id="Microsoft.VisualStudio.Code"/>
  </Installation>
  <Dependencies/>
  <Assets>
    <Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/>
  </Assets>
</PackageManifest>
"""


def _attr(value: str) -> str:
    return escape(str(value), {'"': "&quot;"})


def build_vsix(source: Path = SOURCE, out: Path | None = None) -> Path:
    """Zip the extension into a .vsix (default: the temp folder) and return its path."""
    pkg = json.loads((source / "package.json").read_text(encoding="utf-8"))
    out = Path(out) if out else Path(tempfile.gettempdir()) / f"{pkg['name']}-{pkg['version']}.vsix"
    manifest = MANIFEST.format(
        name=_attr(pkg["name"]), version=_attr(pkg["version"]), publisher=_attr(pkg["publisher"]),
        display=escape(pkg.get("displayName", pkg["name"])), description=escape(pkg.get("description", "")),
        engine=_attr(pkg.get("engines", {}).get("vscode", "*")))
    files = [f for f in sorted(source.rglob("*")) if f.is_file() and f.relative_to(source).parts[0] not in NOT_SHIPPED]
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", CONTENT_TYPES)
        z.writestr("extension.vsixmanifest", manifest)
        for f in files:
            z.write(f, "extension/" + f.relative_to(source).as_posix())
    return out


def find_code() -> str | None:
    """VS Code's command-line launcher: on PATH, or in its usual install folders."""
    found = shutil.which("code")
    if found:
        return found
    for base in (os.environ.get("LOCALAPPDATA", ""), os.environ.get("ProgramFiles", "")):
        if base:
            for sub in (("Programs", "Microsoft VS Code"), ("Microsoft VS Code",)):
                candidate = Path(base).joinpath(*sub, "bin", "code.cmd")
                if candidate.is_file():
                    return str(candidate)
    return None


def install(vsix: Path, code: str | None = None, extensions_dir: str = "", user_data_dir: str = "") -> str:
    """Install the .vsix with `code --install-extension`. extensions_dir / user_data_dir point it at a throwaway profile (tests)."""
    code = code or find_code()
    if not code:
        raise SystemExit("The `code` command was not found. In VS Code run 'Shell Command: Install code command in PATH', "
                         f"or install {vsix} by hand (Extensions view > ... > Install from VSIX).")
    argv = [code]
    if extensions_dir:
        argv += ["--extensions-dir", extensions_dir]
    if user_data_dir:
        argv += ["--user-data-dir", user_data_dir]
    argv += ["--install-extension", str(vsix), "--force"]
    try:
        r = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180,
                           creationflags=NO_WINDOW, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise SystemExit("code --install-extension did not finish in 3 minutes.")
    out = (r.stdout + r.stderr).strip()
    if r.returncode != 0:
        raise SystemExit(f"code --install-extension failed ({r.returncode}):\n{out[:800]}")
    return out


def run() -> None:
    vsix = build_vsix()
    print(f"Built {vsix}")
    print(install(vsix))
    print("Now reload every VS Code window (Ctrl+Shift+P, 'Developer: Reload Window') so the extension starts,\n"
          "then run `python -m pcbridge doctor` to see that pcbridge can reach it.")
