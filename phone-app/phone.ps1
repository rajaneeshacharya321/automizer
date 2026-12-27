# Phone switches from the PC over wireless debugging:  .\phone.ps1 status | .\phone.ps1 data off | .\phone.ps1 location on
param([ValidateSet("status","data","wifi","location")]$What = "status", [ValidateSet("on","off")]$To)
$adb = "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe"
$s = & $adb devices | Where-Object { $_ -match "\tdevice$" -and $_ -notmatch "^emulator-" } | ForEach-Object { ($_ -split "\t")[0] } | Select-Object -First 1
if (!$s) { throw "Phone not found: switch Wireless debugging on, on the same Wi-Fi." }
if ($What -ne "status") {
  if (!$To) { throw "say on or off" }
  if ($What -eq "wifi" -and $To -eq "off") { throw "Turning Wi-Fi off would cut this connection; do that on the phone." }
  if ($What -eq "location") { & $adb -s $s shell cmd location set-location-enabled $(if ($To -eq "on") { "true" } else { "false" }) }
  else { & $adb -s $s shell svc $What $(if ($To -eq "on") { "enable" } else { "disable" }) }
  Start-Sleep 1
}
"mobile data: $(& $adb -s $s shell settings get global mobile_data)  wifi: $(& $adb -s $s shell settings get global wifi_on)  location: $(& $adb -s $s shell cmd location is-location-enabled)"
