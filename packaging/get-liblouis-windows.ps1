# Braille on Windows: liblouis.dll and the tables Unhindered uses, into models\braille (liblouis.dll,
# liblouis\tables\). From liblouis's own Windows release (LGPL-2.1+, NOTICE), checked against a fixed SHA-256 sum.
# The DLL needs only Windows' own msvcrt.dll; its GPL command-line tools are not copied. The network is used only here.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$out = Join-Path $root "models\braille"
if (Test-Path (Join-Path $out "liblouis.dll")) { Write-Output "models\braille is there already"; exit 0 }

$version = "3.40.0"
$zipUrl = "https://github.com/liblouis/liblouis/releases/download/v$version/liblouis-$version-win64.zip"
$zipSha = "3a72c502598f3eff4692a26421754491818b280f6b8f858ef148baaa1d076bb6"
# braille.TABLES (nl-NL-g0, en-ueb-g1, en-ueb-g2) and every table they include
$tables = @("braille-patterns.cti", "en-ueb-chardefs.uti", "en-ueb-g1.ctb", "en-ueb-g2.ctb", "en-ueb-math.ctb",
  "latinLetterDef6Dots.uti", "latinUppercaseComp6.uti", "nl-NL-g0.utb", "nl-chardefs.uti", "nl-print.dis",
  "quotation-marks.uti", "spaces.uti", "text_nabcc.dis", "unicode.dis")

$tmp = Join-Path $env:TEMP ("unhindered-liblouis-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory $tmp | Out-Null
try {
  $zip = Join-Path $tmp "liblouis.zip"
  Invoke-WebRequest -Uri $zipUrl -OutFile $zip -UseBasicParsing
  $got = (Get-FileHash -Algorithm SHA256 $zip).Hash.ToLower()
  if ($got -ne $zipSha) { throw "checksum mismatch for $zipUrl ($got)" }
  Expand-Archive $zip (Join-Path $tmp "x")
  $x = Join-Path $tmp "x"
  New-Item -ItemType Directory -Force (Join-Path $out "liblouis\tables") | Out-Null
  Copy-Item (Join-Path $x "bin\liblouis.dll") $out
  foreach ($t in $tables) { Copy-Item (Join-Path $x "share\liblouis\tables\$t") (Join-Path $out "liblouis\tables") }
  New-Item -ItemType Directory -Force (Join-Path $out "licences") | Out-Null
  Copy-Item (Join-Path $PSScriptRoot "licences\LGPL-2.1.txt") (Join-Path $out "licences")
  Set-Content -Path (Join-Path $out "SOURCE.txt") -Value ("liblouis $version (LGPL-2.1+): source at " +
    "https://github.com/liblouis/liblouis/releases/tag/v$version (liblouis-$version.tar.gz); the DLL is a separate " +
    "file that may be replaced by another build of liblouis.")
} finally {
  Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}
Write-Output "liblouis $version with $($tables.Count) tables in $out"
