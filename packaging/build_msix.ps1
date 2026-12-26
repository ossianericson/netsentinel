# Builds dist\NetSentinel-<Version>.msix for the Microsoft Store from the folder that
# NetSentinel.spec made (RULE-R5). release.yml runs it, and so does branch-windows.yml, which
# then installs and starts the package: a mistake here has to show before there is a tag.
#
#   packaging\build_msix.ps1 -Version 2.9.2
#
# It leaves the contents of the package in msix-staging\.
param([Parameter(Mandatory)][string]$Version)
$ErrorActionPreference = "Stop"

$stage = "msix-staging"
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Force "$stage\Assets" | Out-Null

Copy-Item "dist\NetSentinel" "$stage\NetSentinel" -Recurse
foreach ($part in "NetSentinel.exe", "app-$Version\python311.dll", "app-$Version\offenders.json") {
  if (-not (Test-Path "$stage\NetSentinel\$part")) { throw "$part is missing in the package" }
}
foreach ($logo in "StoreLogo", "Square44x44Logo", "Square71x71Logo", "Square150x150Logo",
                  "Square310x310Logo", "Wide310x150Logo", "SplashScreen") {
  Copy-Item "assets\icons\$logo.png" "$stage\Assets\"
}
Copy-Item "packaging\AppxManifest.xml" "$stage\AppxManifest.xml"

$makeappx = Get-ChildItem "C:\Program Files (x86)\Windows Kits\10\bin" -Filter "makeappx.exe" -Recurse |
  Where-Object { $_.FullName -match "x64" } |
  Sort-Object FullName -Descending |
  Select-Object -First 1 -ExpandProperty FullName
if (-not $makeappx) { throw "makeappx.exe not found" }

& $makeappx pack /d $stage /p "dist\NetSentinel-$Version.msix" /nv /o
if ($LASTEXITCODE -ne 0) { throw "makeappx failed with exit code $LASTEXITCODE" }
Write-Host "MSIX built: dist\NetSentinel-$Version.msix"
