# Builds the signed release APK (build\automizer.apk) with the Gradle and libraries already on this PC (offline).
$ErrorActionPreference = "Stop"; Set-Location $PSScriptRoot
$env:ANDROID_HOME = "$env:LOCALAPPDATA\Android\Sdk"
# The signing key lives outside the project. Keep it: updates only install over the app if signed with it.
$h = "$env:USERPROFILE\.automizer"; New-Item $h -ItemType Directory -Force | Out-Null
if (!(Test-Path "$h\release.jks")) {
  $keytool = (Get-ChildItem "C:\Program Files\Java\*\bin\keytool.exe" | Select-Object -Last 1).FullName
  [IO.File]::WriteAllText("$h\release.pass", [guid]::NewGuid().ToString("N"))
  $pw = Get-Content "$h\release.pass"
  cmd /c "`"$keytool`" -genkeypair -keystore `"$h\release.jks`" -storepass $pw -keypass $pw -alias automizer -keyalg RSA -keysize 2048 -validity 10000 -dname CN=Automizer 2>&1"
  if ($LASTEXITCODE) { throw "could not create the signing key" }
}
$gradle = Get-ChildItem "$env:USERPROFILE\.gradle\wrapper\dists\gradle-9.*\*\gradle-9.*\bin\gradle.bat" | Sort-Object FullName | Select-Object -Last 1
if (!$gradle) { throw "Gradle 9 is not on this PC: open any Android Studio project once." }
$ErrorActionPreference = "Continue"   # Gradle writes warnings to stderr; its exit code says whether it failed
& $gradle.FullName --offline --console=plain -q :app:assembleRelease
if ($LASTEXITCODE) { throw "build failed" }
$ErrorActionPreference = "Stop"
New-Item build -ItemType Directory -Force | Out-Null
Copy-Item app\build\outputs\apk\release\app-release.apk build\automizer.apk -Force
"built build\automizer.apk, version code $((Get-Content app\build\outputs\apk\release\output-metadata.json -Raw | ConvertFrom-Json).elements[0].versionCode) (tag the release phone-<this>), $([math]::Round((Get-Item build\automizer.apk).Length / 1MB, 1)) MB"
