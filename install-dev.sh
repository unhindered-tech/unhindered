#!/bin/bash
# Set up unhindered from this checkout: Python environment (.venv, via uv), the face model,
# a launcher at ~/.local/bin/unhindered, a menu entry and ~/.config/unhindered/config.toml.
# Re-run after moving the folder. Network is only used here (packages + model), never at runtime.
set -e
here="$(cd "$(dirname "$0")" && pwd)"
MODEL_URL=https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task
MODEL_SHA=64184e229b263107bc2b804c6625db1341ff2bb731874b0bcc2fe6544e0bc9ff
GESTURE_URL=https://storage.googleapis.com/mediapipe-models/gesture_recognizer/gesture_recognizer/float16/1/gesture_recognizer.task
GESTURE_SHA=97952348cf6a6a4915c2ea1496b4b37ebabc50cbbf80571435643c455f2b0482
# body pose (33 points incl. heels and toes): feet in your own recordings
POSE_URL=https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task
POSE_SHA=59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a

[ -x "$here/.venv/bin/python" ] || uv venv -q "$here/.venv" --python 3.12
uv pip install -q --python "$here/.venv/bin/python" -r "$here/requirements.txt"
# word commands: Vosk's speech recogniser (Apache-2.0). Only its library is used (wordcommands.py loads libvosk with
# ctypes); its Python part's own needs (requests, tqdm, srt, websockets: model downloading) are not installed
uv pip install -q --python "$here/.venv/bin/python" --no-deps vosk==0.3.45

mkdir -p "$here/models"
if ! echo "$MODEL_SHA  $here/models/face_landmarker.task" | sha256sum -c --status 2>/dev/null; then
  curl -fsSL -o "$here/models/face_landmarker.task" "$MODEL_URL"
  echo "$MODEL_SHA  $here/models/face_landmarker.task" | sha256sum -c --quiet
fi
if ! echo "$GESTURE_SHA  $here/models/gesture_recognizer.task" | sha256sum -c --status 2>/dev/null; then
  curl -fsSL -o "$here/models/gesture_recognizer.task" "$GESTURE_URL"
  echo "$GESTURE_SHA  $here/models/gesture_recognizer.task" | sha256sum -c --quiet
fi
if ! echo "$POSE_SHA  $here/models/pose_landmarker_lite.task" | sha256sum -c --status 2>/dev/null; then
  curl -fsSL -o "$here/models/pose_landmarker_lite.task" "$POSE_URL"
  echo "$POSE_SHA  $here/models/pose_landmarker_lite.task" | sha256sum -c --quiet
fi
# read-aloud voices (licences in NOTICE), each file checked against its checksum. Two Piper voices as sherpa-onnx packs
# them; the others are Piper's own files, retrained in November 2026 from freely licensed recordings only (the packed
# versions of those voices were trained on top of a voice for research use only): converted by tools/make_voice.py
VOICES="$here/models/voices"
mkdir -p "$VOICES"
PACKED="en_US-kristin:16289d7ee8e6b2311a0a0af6531a55f498f82499644a1bb6fddb991fe6fa950c
en_US-ljspeech:24dc3bd77dd48c291e52c297878d3437c9492f245d823d7f6a06c4bbb67f4b6b"
for entry in $PACKED; do
  v=${entry%%:*}; sha=${entry#*:}; name="vits-piper-$v-medium-int8"
  [ -f "$VOICES/$name/tokens.txt" ] && continue
  tmp=$(mktemp)
  curl -fsSL -o "$tmp" "https://github.com/k2-fsa/sherpa-onnx/releases/download/tts-models/$name.tar.bz2"
  echo "$sha  $tmp" | sha256sum -c --quiet
  tar -xjf "$tmp" -C "$VOICES"
  rm -f "$tmp"
done
[ -f "$VOICES/espeak-ng-data/phontab" ] || python3 "$here/tools/make_voice.py" espeak \
  "$VOICES/vits-piper-en_US-kristin-medium-int8/espeak-ng-data" "$VOICES/espeak-ng-data"
PIPER="https://huggingface.co/rhasspy/piper-voices/resolve/496a42ec36e99a5b544de784a102fbbb35b9967d"
RETRAINED="nl/nl_NL/ronnie:c6b69203247c9ff9aaadf59ec51147fffb16bb2c2892eb92d5b75d2f9d096622:bc75a8810d25fe8e12f44b70f5964913ab7ffbc253cf342d82ed8f112cc527b8
nl/nl_BE/nathalie:2f12aea027806c24a0e9fb00080d2ee4cb0954604cc74e2fcdfe40b5d1015a09:eb3acc456a61317d72c34a5ca97a047e60a6e7b8b31a9b9cb9318d5217374034
nl/nl_NL/pim:1e1ed370c3b60ca734e525bdcd1f05f71b42bfb0a15693f1e89c012d72052d2a:eaf09475a6b62191e2f3045202d63b9eb77d5f9769cf2de2f12d4d3c046bf3ac
nl/nl_BE/rdh:59fcf2d6037e1c12386e3d2cf6721c727f286cfeec9db5617407d3bfb4c32559:83a5719c3cf138cc5fd4a9ad7d6752982a7fb5ccf94b6b6d4a9637bcee1b5d46
en/en_GB/alba:1f9da809b6da1ef4190bb5dd6cce4f4af803274539e9cf9e0693085150bac3d7:ed4b1f015a8aae5eb26d4bdeed7b712c660f5698a0dd954aa6df9c8be60b900b
en/en_GB/cori:2e0a55e140de672aa19b182602b407607bd2e6c35fc6020c0b1516053c02e995:7204f5ead17759278419129290e51ebb414f09f7ac6cd0e567532592956bbbac
en/en_US/joe:abf4b998e34045cbd00eaf050de2de620f81ded6eb8b85a24b022a1c2b3f08d2:9b91a652090ffa8a49e36569afa9acc8ead2b3a22a950e8e6ca11914f3e85d56"
for entry in $RETRAINED; do
  IFS=: read -r path onnx json <<< "$entry"
  file="$(basename "$(dirname "$path")")-$(basename "$path")-medium"
  [ -f "$VOICES/piper-$file/tokens.txt" ] && continue
  tmp=$(mktemp -d)
  for f in "$file.onnx" "$file.onnx.json" MODEL_CARD; do
    curl -fsSL -o "$tmp/$f" "$PIPER/$path/medium/$f"
  done
  printf '%s  %s\n' "$onnx" "$tmp/$file.onnx" "$json" "$tmp/$file.onnx.json" | sha256sum -c --quiet
  python3 "$here/tools/make_voice.py" "$tmp/$file.onnx" "$tmp/$file.onnx.json" "$VOICES/piper-$file"
  cp "$tmp/MODEL_CARD" "$VOICES/piper-$file/"
  rm -rf "$tmp"
done

# dictation models (Whisper small and base for sherpa-onnx, MIT; licences in NOTICE): only the compact (int8) files
# are kept from each archive, which is checked against its checksum first
ASR="small:486a46afbb7ba798507190ffe02fea2dd726049af212e774537efac6afb210a6
base:911b2083efd7c0dca2ac3b358b75222660dc09fb716d64fbfc417ba6c99ff3de"
for entry in $ASR; do
  m=${entry%%:*}; sha=${entry#*:}; name="sherpa-onnx-whisper-$m"
  [ -f "$here/models/asr/$name/$m-tokens.txt" ] && continue
  tmp=$(mktemp)
  curl -fsSL -o "$tmp" "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/$name.tar.bz2"
  echo "$sha  $tmp" | sha256sum -c --quiet
  mkdir -p "$here/models/asr"
  tar -xjf "$tmp" -C "$here/models/asr" "$name/$m-encoder.int8.onnx" "$name/$m-decoder.int8.onnx" "$name/$m-tokens.txt"
  rm -f "$tmp"
done

# word commands: Vosk's small Dutch and English models (Apache-2.0; NOTICE), each checked against its checksum
VOSK="vosk-model-small-nl-0.22:039811c3b829de64e4f123a9f684a53784005b212a346ac0b899dc7efce2ed0a
vosk-model-small-en-us-0.15:30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498"
mkdir -p "$here/models/vosk"
for entry in $VOSK; do
  name=${entry%%:*}; sha=${entry#*:}
  [ -d "$here/models/vosk/$name/am" ] && continue
  tmp=$(mktemp)
  curl -fsSL -o "$tmp" "https://alphacephei.com/vosk/models/$name.zip"
  echo "$sha  $tmp" | sha256sum -c --quiet
  python3 -I -m zipfile -e "$tmp" "$here/models/vosk"
  rm -f "$tmp"
done

# noise-reduced microphone: GTCRN (MIT) and DPDFNet (Apache-2.0) speech enhancement models for sherpa-onnx (NOTICE)
DENOISE="gtcrn_simple:e77603ac0c23dac3227dd2d7135b3a585cbee2679048aecfa886657d3ae1b534
dpdfnet2:ce35d6025fc71df0ef10d1540e1b7916837bbfe5f6896deb744508d2cad487a9"
mkdir -p "$here/models/denoise"
for entry in $DENOISE; do
  name=${entry%%:*}; sha=${entry#*:}; file="$here/models/denoise/$name.onnx"
  echo "$sha  $file" | sha256sum -c --status 2>/dev/null && continue
  curl -fsSL -o "$file" "https://github.com/k2-fsa/sherpa-onnx/releases/download/speech-enhancement-models/$name.onnx"
  echo "$sha  $file" | sha256sum -c --quiet
done

# text from the screen (OCR): PaddleOCR's PP-OCRv6 models (Apache-2.0; NOTICE) as converted to ONNX by the RapidOCR
# project, run by OpenCV (ppocr.py): small for picked parts, tiny for whole screens
PPOCR="det/PP-OCRv6_det_small:090f04abcd9d9a7498bc4ebf677e4cb9bdce1fe4197ddb7e529f1ef44e1ff94f
rec/PP-OCRv6_rec_small:6f327246b50388f3c176ae304bd95767ea6dc0c9ae92153ef8cbe210b3c14884
det/PP-OCRv6_det_tiny:f42c0fbd294d95eac1a550e131b277dac97462c8025fa4b6c3cec1b7894bd3d5
rec/PP-OCRv6_rec_tiny:e16e242de5937ad92609223f19bc2aff3727ee40b095f996907c24749bad251b"
mkdir -p "$here/models/ocr-pp"
for entry in $PPOCR; do
  name=${entry%%:*}; sha=${entry#*:}; file="$here/models/ocr-pp/${name#*/}.onnx"
  echo "$sha  $file" | sha256sum -c --status 2>/dev/null && continue
  curl -fsSL -o "$file" "https://www.modelscope.cn/models/RapidAI/RapidOCR/resolve/v3.10.0/onnx/PP-OCRv6/$name.onnx"
  echo "$sha  $file" | sha256sum -c --quiet
done

# text from the screen (OCR): Tesseract 5 with Dutch and English (Apache-2.0; leptonica BSD-2-Clause; NOTICE), taken
# from the system's own packages (apt checks them against its signed lists) and unpacked into models/ocr: no root
# needed. Skipped when the system has Tesseract already or there is no apt.
if [ ! -x "$here/models/ocr/bin/tesseract" ] && ! command -v tesseract >/dev/null && command -v apt-get >/dev/null; then
  tmp=$(mktemp -d)
  if (cd "$tmp" && apt-get download -q tesseract-ocr libtesseract5 liblept5 tesseract-ocr-eng tesseract-ocr-nld \
        tesseract-ocr-osd >/dev/null); then
    for f in "$tmp"/*.deb; do dpkg -x "$f" "$tmp/root"; done
    o="$here/models/ocr"
    mkdir -p "$o/bin" "$o/lib" "$o/tessdata" "$o/licences"
    cp -a "$tmp/root/usr/bin/tesseract" "$o/bin/"
    cp -a "$tmp"/root/usr/lib/*/liblept.so* "$tmp"/root/usr/lib/*/libtesseract.so* "$o/lib/"
    cp -a "$tmp"/root/usr/share/tesseract-ocr/*/tessdata/{eng,nld,osd}.traineddata \
          "$tmp"/root/usr/share/tesseract-ocr/*/tessdata/configs "$o/tessdata/"
    cp "$tmp/root/usr/share/doc/libtesseract5/copyright" "$o/licences/tesseract.copyright"
    cp "$tmp/root/usr/share/doc/liblept5/copyright" "$o/licences/leptonica.copyright"
  else
    echo "Note: text from the screen (OCR) needs Tesseract: sudo apt install tesseract-ocr tesseract-ocr-nld"
  fi
  rm -rf "$tmp"
fi

# the app (Qt) needs this system library on X11
# (found on a fresh Ubuntu 24.04: sound (read aloud, voice, dictation) needs PortAudio; the calibration overlay and
# the older recording tools need tkinter; the pointer's flat speed needs xinput; Qt's window needs two xcb libraries)
for pkg in libportaudio2 python3-tk xinput libxcb-icccm4 libxcb-keysyms1; do
  if command -v dpkg >/dev/null && ! dpkg -s "$pkg" >/dev/null 2>&1; then
    echo "Note: a system package is missing: sudo apt install $pkg"
  fi
done
if command -v dpkg >/dev/null && ! dpkg -s libxcb-cursor0 >/dev/null 2>&1; then
  echo "Note: the app window needs a system library: sudo apt install libxcb-cursor0"
fi

# the former name's folders (Headtracker) first: settings copied, data moved, once (unhindered/system.py migrate)
"$here/.venv/bin/python" -c "import sys; sys.path.insert(0, '$here'); from unhindered.system import migrate; [print('migrated:', l) for l in migrate()]"
mkdir -p "$HOME/.local/bin" "$HOME/.local/share/applications" "$HOME/.config/unhindered"
cat > "$HOME/.local/bin/unhindered" <<EOS
#!/bin/bash
cd "$here" && exec "$here/.venv/bin/python" -m unhindered "\$@"
EOS
chmod +x "$HOME/.local/bin/unhindered"
[ -f "$HOME/.config/unhindered/config.toml" ] || cp "$here/config.example.toml" "$HOME/.config/unhindered/config.toml"

cp "$here"/unhindered*.desktop "$HOME/.local/share/applications/"
for n in 16 24 32 48 64 128 256 512; do               # the logo for the menu entry (Icon=unhindered)
  install -Dm644 "$here/unhindered/icons/unhindered-$n.png" "$HOME/.local/share/icons/hicolor/${n}x${n}/apps/unhindered.png"
done
install -Dm644 "$here/unhindered/icons/unhindered.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/unhindered.svg"
# the app's former name (Headtracker): remove its launcher and menu entries, only if they are ours
for old in "$HOME/.local/bin/headtracker" "$HOME/.local/share/applications/headtracker.desktop" \
           "$HOME/.local/share/applications/headtracker-stop.desktop" "$HOME/.config/autostart/headtracker.desktop"; do
  if [ -f "$old" ] && grep -q "headtracker" "$old"; then rm -f "$old"; echo "removed the old $old"; fi
done
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true

echo "Installed:"
echo "  launcher : ~/.local/bin/unhindered   (menu: Unhindered)"
echo "  settings : ~/.config/unhindered/config.toml"
