# Text from the screen (OCR) on Windows: Tesseract 5 with English and Dutch in models\ocr (bin\tesseract.exe and its
# DLLs, tessdata\), as install-dev.sh does on Linux. From the Tesseract project's own Windows release (Apache-2.0;
# NOTICE) and the official tessdata_fast Dutch data (the same file Linux uses). Both are checked against fixed SHA-256
# sums. The installer is run silently into a temporary folder; only what the app needs is copied, then that folder is
# removed again (its uninstaller). The network is used only here.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$ocr = Join-Path $root "models\ocr"
if (Test-Path (Join-Path $ocr "bin\tesseract.exe")) { Write-Output "models\ocr is there already"; exit 0 }

$setupUrl = "https://github.com/tesseract-ocr/tesseract/releases/download/5.5.3/tesseract-ocr-w64-setup-5.5.3.20260724.exe"
$setupSha = "bee9e3434bd94fd65387d9be28cd467a41f61b1275383b55b0f59a1331270ae4"
$nldUrl = "https://github.com/tesseract-ocr/tessdata_fast/raw/4.1.0/nld.traineddata"
$nldSha = "ced0e5e046a84c908a6aa7accbef9a232c4a5d9a8276691b81c6ee64d02963f6"

# the DLLs tesseract.exe loads (its import table and theirs, read from 5.5.3); the release has 22 more for its
# training tools (Pango, Cairo, GLib ...) that are left out. A newer release may need others: the --version run at
# the end fails then.
$dlls = @("libarchive-13.dll", "libb2-1.dll", "libbrotlicommon.dll", "libbrotlidec.dll", "libbz2-1.dll",
  "libcurl-4.dll", "libdeflate.dll", "libexpat-1.dll", "libgcc_s_seh-1.dll", "libgif-7.dll", "libiconv-2.dll",
  "libidn2-0.dll", "libintl-8.dll", "libjbig-0.dll", "libjpeg-8.dll", "libleptonica-6.dll", "libLerc.dll",
  "liblz4.dll", "liblzma-5.dll", "libopenjp2-7.dll", "libpng16-16.dll", "libpsl-5.dll", "libsharpyuv-0.dll",
  "libssh2-1.dll", "libstdc++-6.dll", "libtesseract-5.dll", "libtiff-6.dll", "libunistring-5.dll", "libwebp-7.dll",
  "libwebpmux-3.dll", "libwinpthread-1.dll", "libzstd.dll", "zlib1.dll")

function Get-Checked($url, $sha, $path) {
  Invoke-WebRequest -Uri $url -OutFile $path -UseBasicParsing
  $got = (Get-FileHash -Algorithm SHA256 $path).Hash.ToLower()
  if ($got -ne $sha) { Remove-Item $path; throw "checksum mismatch for $url ($got)" }
}

$tmp = Join-Path $env:TEMP ("unhindered-tesseract-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory $tmp | Out-Null
try {
  $setup = Join-Path $tmp "setup.exe"
  Get-Checked $setupUrl $setupSha $setup
  $inst = Join-Path $tmp "install"
  $p = Start-Process -FilePath $setup -ArgumentList "/S", "/D=$inst" -Wait -PassThru
  if ($p.ExitCode -ne 0 -or -not (Test-Path (Join-Path $inst "tesseract.exe"))) { throw "the Tesseract installer failed" }
  New-Item -ItemType Directory -Force (Join-Path $ocr "bin"), (Join-Path $ocr "tessdata") | Out-Null
  Copy-Item (Join-Path $inst "tesseract.exe") (Join-Path $ocr "bin")
  foreach ($d in $dlls) { Copy-Item (Join-Path $inst $d) (Join-Path $ocr "bin") }
  foreach ($f in "eng.traineddata", "osd.traineddata") { Copy-Item (Join-Path $inst "tessdata\$f") (Join-Path $ocr "tessdata") }
  Copy-Item -Recurse (Join-Path $inst "tessdata\configs") (Join-Path $ocr "tessdata")
  Get-Checked $nldUrl $nldSha (Join-Path $ocr "tessdata\nld.traineddata")
  Copy-Item -Recurse (Join-Path $PSScriptRoot "licences") (Join-Path $ocr "licences")     # (GPL / LGPL texts)
  $un = Join-Path $inst "tesseract-uninstall.exe"
  if (Test-Path $un) {                  # (it removes its files and registry entries, then may wait on a dialog nobody
    $u = Start-Process -FilePath $un -ArgumentList "/S" -PassThru     # sees in a session without a desktop: ended)
    $u | Wait-Process -Timeout 60 -ErrorAction SilentlyContinue
    Get-Process -Name "tesseract-uninstall", "Un_*" -ErrorAction SilentlyContinue | Stop-Process -Force
  }
} finally {
  Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
}
& (Join-Path $ocr "bin\tesseract.exe") --version | Select-Object -First 1
Write-Output "Tesseract with English and Dutch in $ocr"
