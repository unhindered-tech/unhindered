# The virtual game controller on Windows: VIIPER (GPL-3.0, github.com/Alia5/VIIPER) into models\viiper\viiper.exe,
# checked against a fixed SHA-256 sum (the release's own digest). It also needs the usbip-win2 driver, which the
# person installs themselves (a driver needs Windows' administrator question; the app says where to get it).
# The network is used only here.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$out = Join-Path $root "models\viiper"
if (Test-Path (Join-Path $out "viiper.exe")) { Write-Output "models\viiper is there already"; exit 0 }

$version = "0.10.1"
$url = "https://github.com/Alia5/VIIPER/releases/download/v$version/viiper-windows-amd64.exe"
$sha = "813509c17016934e0ed9349c4ff03ab1ad8ba23503aa8c3a9c1b4120f4abdd7f"

New-Item -ItemType Directory -Force $out | Out-Null
$exe = Join-Path $out "viiper.exe"
Invoke-WebRequest -Uri $url -OutFile $exe -UseBasicParsing
$got = (Get-FileHash -Algorithm SHA256 $exe).Hash.ToLower()
if ($got -ne $sha) { Remove-Item $exe; throw "checksum mismatch for $url ($got)" }
New-Item -ItemType Directory -Force (Join-Path $out "licences") | Out-Null
Copy-Item (Join-Path $PSScriptRoot "licences\GPL-3.0.txt") (Join-Path $out "licences")
Set-Content -Path (Join-Path $out "SOURCE.txt") -Value ("VIIPER $version (GPL-3.0): source at " +
  "https://github.com/Alia5/VIIPER/releases/tag/v$version; a separate program Unhindered starts and talks to over " +
  "127.0.0.1.")
Write-Output "VIIPER $version in $out"
