#!/bin/bash
# Build the packaged Linux app: build/dist/unhindered/ (the program `unhindered` plus everything it needs: Python,
# the libraries, the models, the language files). Uses its own build environment (build/venv-linux), so the
# development .venv is not touched. Needs uv and the two models in models/ (./install-dev.sh downloads them).
# The network is used only here (packages from PyPI), never by the app.
set -e
root="$(cd "$(dirname "$0")/.." && pwd)"
build="$root/build"
cd "$root"
for m in face_landmarker gesture_recognizer; do
  [ -f "models/$m.task" ] || { echo "models/$m.task is missing: run ./install-dev.sh first"; exit 1; }
done
[ -x "$build/venv-linux/bin/python" ] || uv venv -q "$build/venv-linux" --python 3.12
uv pip install -q --python "$build/venv-linux/bin/python" -r requirements.txt -r packaging/requirements-build.txt
uv pip install -q --python "$build/venv-linux/bin/python" --no-deps vosk==0.3.45     # (word commands: its library only)
vosk="$("$build/venv-linux/bin/python" -c 'import importlib.util as u; print(list(u.find_spec("vosk").submodule_search_locations)[0])')"
"$build/venv-linux/bin/python" -m PyInstaller --noconfirm --clean --log-level WARN \
  --name unhindered --onedir --distpath "$build/dist" --workpath "$build/work" --specpath "$build" \
  --paths "$root" \
  --add-data "$root/models/face_landmarker.task:models" \
  --add-data "$root/models/gesture_recognizer.task:models" \
  --add-data "$root/models/pose_landmarker_lite.task:models" \
  --add-data "$root/unhindered/lang:unhindered/lang" \
  --add-data "$root/unhindered/words:unhindered/words" \
  --add-data "$root/unhindered/fonts:unhindered/fonts" \
  --add-data "$root/unhindered/symbols:unhindered/symbols" \
  --add-data "$root/unhindered/benchdata:unhindered/benchdata" \
  --add-data "$root/unhindered/help:unhindered/help" \
  --add-data "$root/unhindered/icons:unhindered/icons" \
  --add-data "$root/models/voices:models/voices" \
  --add-data "$root/models/asr:models/asr" \
  --add-data "$root/models/denoise:models/denoise" \
  $( [ -d "$root/models/ocr" ] && echo --add-data "$root/models/ocr:models/ocr" ) \
  $( [ -d "$root/models/ocr-pp" ] && echo --add-data "$root/models/ocr-pp:models/ocr-pp" ) \
  $( [ -d "$root/models/vosk" ] && echo --add-data "$root/models/vosk:models/vosk" ) \
  --add-binary "$vosk/libvosk.so:vosk" \
  --collect-all sherpa_onnx \
  --collect-all mediapipe --collect-submodules unhindered \
  "$root/packaging/entry.py"
# (voices replaced by retrained ones: they can still be in models/voices of an older checkout)
for v in nl_NL-ronnie nl_BE-nathalie en_GB-alba en_GB-cori; do
  find "$build/dist/unhindered" -type d -name "vits-piper-$v-medium-int8" -prune -exec rm -rf {} +
done
echo "Built: $build/dist/unhindered/unhindered"
