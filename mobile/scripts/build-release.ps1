# Clean release build of the Android app bundle (AAB).
#
#   powershell -ExecutionPolicy Bypass -File mobile\scripts\build-release.ps1
#
# Deletes the Gradle build folders first: the autolinking cache in android\build is only refreshed when
# package.json / package-lock.json change, so a cache written before `npm install` silently leaves native
# modules out of every later build (that is how react-native-get-random-values went missing and the app
# could not log in). Then builds bundleRelease and fails if that module is not linked.
# Run `npm install` in mobile\ before this script.

$ErrorActionPreference = 'Stop'
$mobile = Split-Path -Parent $PSScriptRoot
$android = Join-Path $mobile 'android'

foreach ($dir in @('build', 'app\build', 'app\.cxx')) {
    $path = Join-Path $android $dir
    if (Test-Path $path) {
        Write-Host "Deleting $path"
        Remove-Item -Recurse -Force $path
    }
}

Push-Location $android
try {
    & .\gradlew.bat bundleRelease
    if ($LASTEXITCODE -ne 0) { throw "gradlew bundleRelease failed (exit code $LASTEXITCODE)." }
} finally {
    Pop-Location
}

$packageList = Get-ChildItem -Path (Join-Path $android 'app\build\generated') -Recurse -Filter 'PackageList.java' |
    Select-Object -First 1
if (-not $packageList) { throw 'PackageList.java was not generated; autolinking did not run.' }
if (-not (Select-String -Path $packageList.FullName -Pattern 'RNGetRandomValuesPackage' -SimpleMatch -Quiet)) {
    throw "RNGetRandomValuesPackage is missing from $($packageList.FullName): secure login would fail on phones. Run npm install in mobile\ and build again."
}

$aab = Join-Path $android 'app\build\outputs\bundle\release\app-release.aab'
if (-not (Test-Path $aab)) { throw "Build finished but $aab was not found." }
Write-Host "OK: RNGetRandomValuesPackage is linked."
Write-Host ("AAB: {0} ({1:N1} MB)" -f $aab, ((Get-Item $aab).Length / 1MB))
