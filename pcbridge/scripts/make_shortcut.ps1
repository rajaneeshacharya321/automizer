# Makes pcbridge.lnk in the project folder: double-click it (or pin it to Start / the taskbar) to start
# the overlay + server with no console window. Run once:  powershell -File scripts\make_shortcut.ps1
$root = Split-Path -Parent $PSScriptRoot
$py = Join-Path $root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $py)) { throw "Missing $py (create the venv first)." }
$ws = New-Object -ComObject WScript.Shell
$lnk = $ws.CreateShortcut((Join-Path $root "pcbridge.lnk"))
$lnk.TargetPath = $py
$lnk.Arguments = '"' + (Join-Path $root "pcbridge.pyw") + '"'
$lnk.WorkingDirectory = $root
$lnk.Description = "pcbridge: overlay + server"
$lnk.Save()
Write-Output "Created $(Join-Path $root 'pcbridge.lnk')"
