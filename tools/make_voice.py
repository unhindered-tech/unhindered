"""A Piper voice (<name>.onnx + <name>.onnx.json) -> a folder sherpa-onnx can use: the model with the metadata
sherpa-onnx reads added, and tokens.txt. The metadata is appended to the file (an ONNX file is a protobuf message:
repeated fields may follow each other), so nothing but Python is needed.

Voices trained with Piper 1.5 have one token for a diphthong ("a\u026a"), and sherpa-onnx only knows tokens of one
character. So the diphthongs get a digit in tokens.txt, and the copy of espeak-ng's data these voices share writes
that digit too (its phoneme table names a phoneme "aI"; names of digits stay as they are in the IPA output).

Usage: python tools/make_voice.py <voice.onnx> <voice.onnx.json> <folder>
       python tools/make_voice.py espeak <espeak-ng-data of another voice> <folder>"""
import json
import shutil
import sys
from pathlib import Path

DIPHTHONGS = {"aI": ("a\u026a", "1"), "aU": ("a\u028a", "2"), "OI": ("\u0254\u026a", "5"), "eI": ("e\u026a", "6"),
              "oU": ("o\u028a", "7")}      # espeak's name: (the voice's token, the digit used instead)
METADATA_PROPS = 14             # ModelProto.metadata_props: repeated {1: key, 2: value}


def varint(n):
    out = bytearray()
    while n > 127:
        out.append(n & 127 | 128)
        n >>= 7
    out.append(n)
    return bytes(out)


def field(number, data):
    return varint(number << 3 | 2) + varint(len(data)) + data


def metadata(config):
    """What sherpa-onnx needs to know about a Piper voice."""
    return {"model_type": "vits", "comment": "piper", "language": config.get("language", {}).get("name_english", ""),
            "voice": config["espeak"]["voice"], "has_espeak": 1, "n_speakers": config["num_speakers"],
            "sample_rate": config["audio"]["sample_rate"]}


def convert(model, config, folder):
    model, folder = Path(model), Path(folder)
    config = json.loads(Path(config).read_text(encoding="utf-8"))
    folder.mkdir(parents=True, exist_ok=True)
    ids = {s: i[0] for s, i in config["phoneme_id_map"].items()}
    for token, digit in DIPHTHONGS.values():
        if token in ids:
            ids[digit] = ids.pop(token)
    tokens = "".join("%s %d\n" % x for x in ids.items())
    out = folder / model.name
    shutil.copyfile(model, out)
    with open(out, "ab") as f:
        for k, v in metadata(config).items():
            f.write(field(METADATA_PROPS, field(1, k.encode()) + field(2, str(v).encode())))
    (folder / "tokens.txt").write_text(tokens, encoding="utf-8")       # (last: its presence means "installed")


def espeak_data(source, folder):
    """A copy of espeak-ng's data whose phoneme tables call the diphthongs by their digit. phontab: 4 bytes (the first
    one = how many tables), per table 4 bytes (the first one = how many phonemes) and 32 bytes of name, then 16 bytes
    per phoneme, its name in the first 4."""
    source, folder = Path(source), Path(folder)
    new = folder.with_name(folder.name + ".new")
    shutil.rmtree(new, ignore_errors=True)
    shutil.copytree(source, new)
    b = bytearray((new / "phontab").read_bytes())
    pos = 4
    for _ in range(b[0]):
        count = b[pos]
        pos += 36
        for _ in range(count):
            name = short = bytes(b[pos:pos + 4]).rstrip(b"\0").decode("latin1")
            for d, (_, digit) in DIPHTHONGS.items():
                short = short.replace(d, digit)
            b[pos:pos + 4] = short.encode("latin1").ljust(4, b"\0") if short != name else b[pos:pos + 4]
            pos += 16
    if pos != len(b):
        raise SystemExit("phontab: not the format expected (%d of %d bytes read)" % (pos, len(b)))
    (new / "phontab").write_bytes(b)
    shutil.rmtree(folder, ignore_errors=True)
    new.rename(folder)


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    if sys.argv[1] == "espeak":
        espeak_data(*sys.argv[2:])
    else:
        convert(*sys.argv[1:])
