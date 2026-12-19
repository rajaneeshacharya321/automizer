param(
    [ValidateSet('menu','status','start','restart','stop','test','logs')]
    [string]$Action = 'menu'
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent $PSScriptRoot
$PythonW = Join-Path $Root '.venv\Scripts\pythonw.exe'
$Entry = Join-Path $Root 'pcbridge.pyw'
$Python = Join-Path $Root '.venv\Scripts\python.exe'

function Get-PcbridgeProcess {
    # Match the actual interpreter under this project, not an exact command-line
    # string: Windows may normalize or shorten the .pyw argument differently.
    Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe'" |
        Where-Object {
            $_.CommandLine -and $_.CommandLine -match '(?i)pcbridge\.pyw' -and
            $_.ExecutablePath -and $_.ExecutablePath.StartsWith($Root, [StringComparison]::OrdinalIgnoreCase)
        }
}

function Show-Status {
    $items = @(Get-PcbridgeProcess)
    if ($items.Count) { Write-Host "Overlay: running ($($items.Count) process(es))" -ForegroundColor Green }
    else { Write-Host 'Overlay: stopped' -ForegroundColor Yellow }
    $ports = @(Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue |
        Where-Object { $_.LocalPort -in 8766, 47821, 62606 } |
        Select-Object LocalAddress, LocalPort, OwningProcess)
    if ($ports.Count) { $ports | Format-Table -AutoSize }
    else { Write-Host 'No known pcbridge listener ports found.' }
}

function Start-Pcbridge {
    if (-not (Test-Path $PythonW) -or -not (Test-Path $Entry)) { throw 'pcbridge virtual environment or entry point is missing.' }
    if (@(Get-PcbridgeProcess).Count) { Write-Host 'pcbridge is already running.'; return }
    Start-Process -FilePath $PythonW -ArgumentList @('"' + $Entry + '"') -WorkingDirectory $Root
    Start-Sleep -Seconds 2
    Show-Status
}

function Stop-Pcbridge {
    $items = @(Get-PcbridgeProcess)
    foreach ($item in $items) { Stop-Process -Id $item.ProcessId -Force }
    if ($items.Count) { Write-Host "Stopped $($items.Count) pcbridge process(es)." }
    else { Write-Host 'pcbridge was already stopped.' }
}

function Restart-Pcbridge {
    # Stopping pcbridge kills whatever launched this script when it was started
    # through the bridge itself, so the start step would never run. Hand the
    # stop+start to a detached PowerShell that survives the server exiting.
    $self = $PSCommandPath
    $helper = "Start-Sleep -Seconds 2; & '$self' -Action stop; Start-Sleep -Seconds 2; & '$self' -Action start"
    Start-Process -FilePath 'powershell.exe' -WindowStyle Hidden -WorkingDirectory $Root `
        -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', $helper)
    Write-Host 'Restart scheduled in a detached helper (stop, then start in ~4s).'
}

function Show-Menu {
    Write-Host "`nPCBRIDGE QUICK CONTROL" -ForegroundColor Cyan
    Write-Host '1  Status'
    Write-Host '2  Start overlay + server'
    Write-Host '3  Restart overlay + server'
    Write-Host '4  Stop overlay + server'
    Write-Host '5  Run tests'
    Write-Host '6  Open logs folder'
    Write-Host 'Q  Quit'
    $choice = Read-Host 'Choose'
    switch ($choice) {
        '1' { Show-Status }
        '2' { Start-Pcbridge }
        '3' { Restart-Pcbridge }
        '4' { Stop-Pcbridge }
        '5' { if (-not (Test-Path $Python)) { throw 'Project Python is missing.' }; & $Python -m pytest (Join-Path $Root 'tests') -q; if ($LASTEXITCODE) { throw "Tests failed (exit $LASTEXITCODE)." } }
        '6' { $folder = Join-Path $Root 'pcbridge_data'; if (Test-Path $folder) { Start-Process explorer.exe $folder } else { Write-Host 'No logs folder yet.' } }
        'Q' { return }
        default { Write-Host 'Unknown choice.' -ForegroundColor Yellow }
    }
}

switch ($Action) {
    'menu' { Show-Menu }
    'status' { Show-Status }
    'start' { Start-Pcbridge }
    'restart' { Restart-Pcbridge }
    'stop' { Stop-Pcbridge }
    'test' { if (-not (Test-Path $Python)) { throw 'Project Python is missing.' }; & $Python -m pytest (Join-Path $Root 'tests') -q; exit $LASTEXITCODE }
    'logs' { $folder = Join-Path $Root 'pcbridge_data'; if (Test-Path $folder) { Start-Process explorer.exe $folder } else { Write-Host 'No logs folder yet.' } }
}
