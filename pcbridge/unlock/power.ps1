# Hibernate schedules, restart and unlock for the phone page. Runs as SYSTEM from scheduled tasks.
#   Setup (admin, after unlock.ps1 -Setup):  .\power.ps1 -Setup
param([switch]$Setup, [ValidateSet('request','sleep','wake','boot')][string]$Run = 'request')
$ErrorActionPreference = 'Stop'
$dir = "$env:ProgramFiles\AutomizerUnlock"                 # only admins can write here
$request = "$env:ProgramData\AutomizerPower\request.json"  # written by the phone server
$stateFile = "$dir\state.json"
function Log($m) { Add-Content "$dir\power.log" "$(Get-Date -Format s) $m" }

function New-PowerTask($name, $mode, $trigger, [switch]$Wake) {
    $a = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$dir\power.ps1`" -Run $mode"
    $p = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -RunLevel Highest
    $s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -WakeToRun:$Wake -StartWhenAvailable:$Wake
    $x = @{ TaskName = $name; Action = $a; Principal = $p; Settings = $s; Force = $true }
    if ($trigger) { $x.Trigger = $trigger }
    Register-ScheduledTask @x | Out-Null
}
function Save($sleepAt, $wakeAt, $unlock) {
    @{ sleepAt = $sleepAt; wakeAt = $wakeAt; unlock = [bool]$unlock } | ConvertTo-Json | Set-Content $stateFile
}
function Clear-Schedule {
    'AutomizerSleep','AutomizerWake' | % { Unregister-ScheduledTask $_ -Confirm:$false -ErrorAction SilentlyContinue }
    Save $null $null $false
}
function Unlock { schtasks /run /tn AutomizerUnlock | Out-Null }

if ($Setup) {
    if (-not (Test-Path "$dir\pw.bin")) { throw 'Run unlock.ps1 -Setup first.' }
    Copy-Item $PSCommandPath "$dir\power.ps1" -Force
    New-Item -ItemType Directory -Force (Split-Path $request) | Out-Null
    if (-not (Test-Path $request)) { Set-Content $request '{}' }
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    icacls $request /grant "*${sid}:M" | Out-Null
    New-PowerTask AutomizerPower request $null
    New-PowerTask AutomizerBoot boot (New-ScheduledTaskTrigger -AtStartup)
    $svc = New-Object -ComObject Schedule.Service; $svc.Connect()
    $svc.GetFolder('\').GetTask('AutomizerPower').SetSecurityDescriptor("D:(A;;FA;;;SY)(A;;FA;;;BA)(A;;GRGX;;;$sid)", 0)
    powercfg /hibernate on
    powercfg /setacvalueindex SCHEME_CURRENT SUB_SLEEP RTCWAKE 1
    powercfg /setacvalueindex SCHEME_CURRENT SUB_SLEEP UNATTENDSLEEP 0   # do not doze off 2 min after a timed wake
    powercfg /setdcvalueindex SCHEME_CURRENT SUB_SLEEP RTCWAKE 1         # same on battery
    powercfg /setdcvalueindex SCHEME_CURRENT SUB_SLEEP UNATTENDSLEEP 0
    powercfg /setactive SCHEME_CURRENT
    Save $null $null $false
    'Power setup done.'
    return
}

try {
    $state = Get-Content $stateFile -Raw | ConvertFrom-Json
    switch ($Run) {
        'request' {
            $r = Get-Content $request -Raw | ConvertFrom-Json
            Set-Content $request '{}'
            switch ($r.action) {
                'hibernate' {
                    $m = [int]$r.minutes
                    if ($m -lt 2 -or $m -gt 1440) { throw 'minutes must be 2-1440' }
                    Clear-Schedule
                    $to = (Get-Date).AddMinutes($m)
                    New-PowerTask AutomizerWake wake (New-ScheduledTaskTrigger -Once -At $to) -Wake
                    Save $null $to.ToString('s') $r.unlock
                    Log "hibernate until $to"; Start-Sleep 8; shutdown /h
                }
                'window' {
                    $from = [datetime]::ParseExact($r.from, 'HH:mm', $null)
                    $to = [datetime]::ParseExact($r.to, 'HH:mm', $null)
                    if ($from -le (Get-Date)) { $from = $from.AddDays(1) }
                    $to = $from.Date + $to.TimeOfDay
                    if ($to -le $from) { $to = $to.AddDays(1) }
                    Clear-Schedule
                    New-PowerTask AutomizerSleep sleep (New-ScheduledTaskTrigger -Once -At $from)
                    New-PowerTask AutomizerWake wake (New-ScheduledTaskTrigger -Once -At $to) -Wake
                    Save $from.ToString('s') $to.ToString('s') $r.unlock
                    Log "window $from to $to"
                }
                'cancel'  { Clear-Schedule; Log 'cancelled' }
                'unlock'  { Unlock; Log 'unlock' }
                'restart' {
                    if ($r.unlock) { Set-Content "$dir\unlock-on-boot" (Get-Date -Format s) }
                    Log 'restart'; Start-Sleep 8; shutdown /r /f /t 0
                }
            }
        }
        'sleep' { Log 'scheduled hibernate'; shutdown /h }
        'wake'  {
            # unlock only if this task's timer is what woke the PC, not someone pressing the power button
            $due = [datetime]$state.wakeAt
            Start-Sleep 20
            # Kernel-Boot 27 with boot type 2 = resumed from hibernate (Power-Troubleshooter logs nothing on this PC)
            $resume = (Get-WinEvent -FilterHashtable @{ LogName = 'System'; ProviderName = 'Microsoft-Windows-Kernel-Boot'; Id = 27 } -MaxEvents 10 -ErrorAction SilentlyContinue | Where-Object { $_.Properties[0].Value -eq 2 } | Select-Object -First 1).TimeCreated
            $onTime = $resume -and [math]::Abs(($resume - $due).TotalMinutes) -lt 5
            $u = $state.unlock -and $onTime
            Log "wake task: due $due, last resume $resume, unlock $u"
            Clear-Schedule
            if ($u) { Unlock }
        }
        'boot'  {
            $flag = "$dir\unlock-on-boot"
            if (Test-Path $flag) {
                $age = (Get-Date) - [datetime](Get-Content $flag)
                Remove-Item $flag
                if ($age.TotalMinutes -lt 15) {
                    for ($i = 0; $i -lt 60 -and -not (Get-Process LogonUI -ErrorAction SilentlyContinue); $i++) { Start-Sleep 2 }
                    Start-Sleep 20; Unlock; Log 'unlock after restart'
                }
            }
        }
    }
} catch { Log "Error: $_"; exit 1 }
