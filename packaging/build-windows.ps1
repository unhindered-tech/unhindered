# Build the packaged Windows app (build\dist\unhindered\unhindered.exe and everything it needs) and, if Inno Setup
# is installed, the installer build\unhindered-windows-setup.exe (one name for every version: the website links to
# the newest release's file by name). Uses its own build environment (build\venv-win).
# Needs Python 3.12 (py launcher) and the two models in models\. The network is used only here (packages from PyPI).
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
foreach ($m in "face_landmarker", "gesture_recognizer") {
  if (-not (Test-Path "models\$m.task")) { throw "models\$m.task is missing" }
}
if (-not (Test-Path "models\ocr\bin\tesseract.exe")) { & "$PSScriptRoot\get-tesseract-windows.ps1" }    # (OCR)
if (-not (Test-Path "models\braille\liblouis.dll")) { & "$PSScriptRoot\get-liblouis-windows.ps1" }      # (braille)
if (-not (Test-Path "models\viiper\viiper.exe")) { & "$PSScriptRoot\get-viiper-windows.ps1" }       # (controller)
if (-not (Test-Path "build\venv-win\Scripts\python.exe")) { py -3.12 -m venv build\venv-win }
& build\venv-win\Scripts\python.exe -m pip install -q --disable-pip-version-check -r requirements.txt -r packaging\requirements-build.txt
if ($LASTEXITCODE) { throw "pip failed" }
& build\venv-win\Scripts\python.exe -m pip install -q --disable-pip-version-check --no-deps vosk==0.3.45   # (word commands)
if ($LASTEXITCODE) { throw "pip failed (vosk)" }
$vosk = & build\venv-win\Scripts\python.exe -c "import importlib.util as u; print(list(u.find_spec('vosk').submodule_search_locations)[0])"
$voskdlls = Get-ChildItem "$vosk\*.dll" | ForEach-Object { "--add-binary"; "$($_.FullName);vosk" }
$voskmodels = if (Test-Path "models\vosk") { "--add-data"; "$root\models\vosk;models\vosk" } else { @() }
& build\venv-win\Scripts\python.exe -m PyInstaller --noconfirm --clean --log-level WARN `
  --name unhindered --onedir --windowed --distpath build\dist --workpath build\work --specpath build `
  --paths $root `
  --add-data "$root\models\face_landmarker.task;models" `
  --add-data "$root\models\gesture_recognizer.task;models" `
  --add-data "$root\models\pose_landmarker_lite.task;models" `
  --add-data "$root\unhindered\lang;unhindered\lang" `
  --add-data "$root\unhindered\words;unhindered\words" `
  --add-data "$root\unhindered\fonts;unhindered\fonts" `
  --add-data "$root\unhindered\symbols;unhindered\symbols" `
  --add-data "$root\unhindered\benchdata;unhindered\benchdata" `
  --add-data "$root\unhindered\help;unhindered\help" `
  --add-data "$root\unhindered\icons;unhindered\icons" `
  --icon "$root\unhindered\icons\unhindered.ico" `
  --add-data "$root\unhindered\nvdadriver;unhindered\nvdadriver" `
  --add-data "$root\models\voices;models\voices" `
  --add-data "$root\models\asr;models\asr" `
  --add-data "$root\models\denoise;models\denoise" `
  --add-data "$root\models\ocr;models\ocr" `
  --add-data "$root\models\ocr-pp;models\ocr-pp" `
  --add-data "$root\models\braille;models\braille" `
  --add-data "$root\models\viiper;models\viiper" `
  --collect-all sherpa_onnx `
  --collect-all mediapipe --collect-submodules unhindered `
  @voskdlls @voskmodels `
  packaging\entry.py
if ($LASTEXITCODE) { throw "PyInstaller failed" }
# (voices replaced by retrained ones: they can still be in models\voices of an older checkout)
foreach ($v in "nl_NL-ronnie", "nl_BE-nathalie", "en_GB-alba", "en_GB-cori") {
  Get-ChildItem build\dist\unhindered -Recurse -Directory -Filter "vits-piper-$v-medium-int8" | Remove-Item -Recurse -Force
}
# (the uninstaller removes the hosts file line the app may have added: the same script as the app's own)
& build\venv-win\Scripts\python.exe -c "import sys; sys.path.insert(0, '.'); from unhindered import googleblock; open(r'build\dist\unhindered\remove-hosts-line.ps1', 'w').write(googleblock.script(False))"
if ($LASTEXITCODE) { throw "writing remove-hosts-line.ps1 failed" }
Write-Output "Built: $root\build\dist\unhindered\unhindered.exe"
$version = (Select-String -Path pyproject.toml -Pattern '^version = "(.*)"').Matches[0].Groups[1].Value
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") |
  Where-Object { Test-Path $_ } | Select-Object -First 1
if ($iscc) {
  & $iscc /Q "/DVersion=$version" packaging\unhindered.iss
  if ($LASTEXITCODE) { throw "Inno Setup failed" }
  Write-Output "Built: $root\build\unhindered-windows-setup.exe"
} else {
  Write-Output "Inno Setup not found: no installer (winget install JRSoftware.InnoSetup)"
}
