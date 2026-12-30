# Runs in the signed-in user's elevated interactive session.
$ErrorActionPreference = "SilentlyContinue"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $Root ".venv\Scripts\pythonw.exe"
$Entry = Join-Path $Root "pcbridge.pyw"
$EntryNeedle = $Entry.ToLowerInvariant()

while ($true) {
    $found = Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe'" |
        Where-Object { $_.CommandLine -and $_.CommandLine.ToLowerInvariant().Contains($EntryNeedle) } |
        Select-Object -First 1

    if (-not $found -and (Test-Path $Python) -and (Test-Path $Entry)) {
        Start-Process -FilePath $Python -ArgumentList @("`"$Entry`"") -WorkingDirectory $Root -WindowStyle Hidden
    }
    Start-Sleep -Seconds 10
}
