$ErrorActionPreference = "Stop"; Set-Location $PSScriptRoot
$sdk = "$env:LOCALAPPDATA\Android\Sdk"; $bt = "$sdk\build-tools\36.0.0"; $jar = "$sdk\platforms\android-34\android.jar"
$jdk = Split-Path (Get-ChildItem "C:\Program Files\Java\*\bin\javac.exe" | Select-Object -Last 1).FullName
function ok { if ($LASTEXITCODE) { throw "build step failed" } }
# The signing key lives outside the project. Keep it: updates only install over the app if signed with it.
$h = "$env:USERPROFILE\.automizer"; New-Item $h -ItemType Directory -Force | Out-Null
if (!(Test-Path "$h\release.jks")) {
  [IO.File]::WriteAllText("$h\release.pass", [guid]::NewGuid().ToString("N"))
  $pw = Get-Content "$h\release.pass"
  cmd /c "`"$jdk\keytool.exe`" -genkeypair -keystore `"$h\release.jks`" -storepass $pw -keypass $pw -alias automizer -keyalg RSA -keysize 2048 -validity 10000 -dname CN=Automizer 2>&1"; ok
}
if (Test-Path build) { Remove-Item build -Recurse -Force }; New-Item build\obj -ItemType Directory | Out-Null
Set-Content .gitignore "build/"
@'
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="com.rajaneesh.automizer">
<uses-permission android:name="android.permission.INTERNET"/>
<uses-permission android:name="android.permission.REQUEST_INSTALL_PACKAGES"/><uses-permission android:name="android.permission.UPDATE_PACKAGES_WITHOUT_USER_ACTION"/>
<application android:label="Automizer" android:allowBackup="false" android:theme="@android:style/Theme.Material.NoActionBar">
<activity android:launchMode="singleTop" android:name=".Main" android:exported="true"><intent-filter><action android:name="android.intent.action.MAIN"/><category android:name="android.intent.category.LAUNCHER"/></intent-filter></activity>
</application></manifest>
'@ | Set-Content build\AndroidManifest.xml
$n = [int](git rev-list --count HEAD)  # version number goes up with each commit
& "$bt\aapt2.exe" link -o build\base.apk --manifest build\AndroidManifest.xml -I $jar --min-sdk-version 26 --target-sdk-version 34 --version-code $n --version-name "0.1.$n"; ok
& "$jdk\javac.exe" -nowarn --release 8 -cp $jar -d build\obj Main.java; ok
& "$bt\d8.bat" --lib $jar --min-api 26 --output build (Get-ChildItem build\obj -Recurse -Filter *.class).FullName; ok
Add-Type -A System.IO.Compression.FileSystem
$z = [IO.Compression.ZipFile]::Open("$PWD\build\base.apk", "Update")
[IO.Compression.ZipFileExtensions]::CreateEntryFromFile($z, "$PWD\build\classes.dex", "classes.dex") | Out-Null; $z.Dispose()
& "$bt\zipalign.exe" -f 4 build\base.apk build\aligned.apk; ok
& "$bt\apksigner.bat" sign --ks "$h\release.jks" --ks-pass "file:$h\release.pass" --out build\automizer.apk build\aligned.apk; ok
"built build\automizer.apk version 0.1.$n"
