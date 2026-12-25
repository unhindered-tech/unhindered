"""Text from the screen with PaddleOCR's PP-OCRv6 models (Apache-2.0), run by OpenCV's own network code: no other
package, nothing sent anywhere. A detection model finds the lines of text, a recognition model reads each line;
the words come back in the same form as Tesseract's (ocr.Word), so the paragraph, sentence or word under the
pointer and the column order work the same for both.

Two sizes: "small" (det 9.9 MB + rec 21 MB) for a picked part or a strip around the pointer, "tiny" (1.8 + 4.5 MB)
for a whole screen, where the small one takes 2-3 s. Measured on 148 drawn test pictures (the same set as for
Tesseract): text over photos 0% characters wrong (Tesseract 9%), game-style outlined text 0.1% (Tesseract 31%),
plain screen text 0.05%; a picked part ~0.1 s; a whole 1920 x 1080 screen ~0.7 s with tiny, 98.7% of its words
found (small: 99.6% in 2.6 s; tiny with a 960 px detector picture 93.7%; Tesseract: see check_ocr). One model
for Dutch, English and other Latin-script languages. Files in models/ocr-pp/ (install-dev.sh, the builds)."""
import threading

import numpy as np

FILES = {"small": ("PP-OCRv6_det_small.onnx", "PP-OCRv6_rec_small.onnx"),
         "tiny": ("PP-OCRv6_det_tiny.onnx", "PP-OCRv6_rec_tiny.onnx")}
DET_SIDE = {"small": 960, "tiny": 1440}     # the detector's picture: its longer side at most this (multiples of 32)
WHOLE_PIXELS = 1_200_000        # pictures larger than this (a whole screen) use the tiny models
BIN, BOX_SCORE, UNCLIP = 0.3, 0.5, 1.6      # PP-OCR's own detection post-processing values
REC_H = 48                      # the recogniser reads lines scaled to this height
PAR_GAP = 0.9                   # lines this x a line height apart (or closer), overlapping sideways: one paragraph

_engines = {}
_lock = threading.Lock()


def folder():
    from .system import app_dir
    from pathlib import Path
    return Path(app_dir()) / "models" / "ocr-pp"


def installed(kind="small"):
    return all((folder() / f).exists() for f in FILES[kind])


def _characters(path):
    """The recogniser's characters, kept in the model file's metadata ("character": one per line)."""
    data = path.read_bytes()
    key = b"\n\tcharacter\x12"
    i = data.rfind(key)
    if i < 0:
        raise RuntimeError("no character list in %s" % path.name)
    i += len(key)
    n = shift = 0
    while True:                                 # (protobuf varint: the length of the list)
        b = data[i]
        i += 1
        n |= (b & 0x7F) << shift
        shift += 7
        if b < 0x80:
            break
    return data[i:i + n].decode("utf-8").split("\n")


class Engine:
    def __init__(self, kind):
        import cv2
        det, rec = (folder() / f for f in FILES[kind])
        self.det, self.rec = cv2.dnn.readNet(str(det)), cv2.dnn.readNet(str(rec))
        self.side = DET_SIDE[kind]
        self.chars = ["<blank>"] + _characters(rec) + [" "]

    def lines(self, bgr):
        """The text lines of a picture -> [(text, (x, y, width, height))], top to bottom."""
        out = []
        for box in self._detect(bgr):
            text = self._read(bgr, box)
            if text:
                out.append((text, box))
        out.sort(key=lambda r: (r[1][1], r[1][0]))
        return out

    def _detect(self, bgr):
        import cv2
        h, w = bgr.shape[:2]
        s = self.side / max(h, w) if max(h, w) > self.side else 1.0
        H, W = max(32, int(round(h * s / 32)) * 32), max(32, int(round(w * s / 32)) * 32)
        im = cv2.resize(bgr, (W, H)).astype(np.float32)[:, :, ::-1] / 255.0
        im = (im - (0.485, 0.456, 0.406)) / (0.229, 0.224, 0.225)
        self.det.setInput(im.transpose(2, 0, 1)[None].astype(np.float32))
        prob = self.det.forward().reshape(H, W)
        mask = (prob > BIN).astype(np.uint8)
        contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
        fx, fy = w / W, h / H
        boxes = []
        for c in contours:
            x, y, bw, bh = cv2.boundingRect(c)
            if min(bw, bh) < 3:
                continue
            if float(prob[y:y + bh, x:x + bw][mask[y:y + bh, x:x + bw] > 0].mean()) < BOX_SCORE:
                continue
            d = bw * bh * UNCLIP / (2 * (bw + bh))      # the found core grown back to the whole line
            x0, y0 = max(0, (x - d) * fx), max(0, (y - d) * fy)
            x1, y1 = min(w, (x + bw + d) * fx), min(h, (y + bh + d) * fy)
            boxes.append((x0, y0, x1 - x0, y1 - y0))
        return boxes

    def _read(self, bgr, box):
        import cv2
        x, y, bw, bh = (int(round(v)) for v in box)
        crop = bgr[y:y + bh, x:x + bw]
        if crop.shape[0] < 2 or crop.shape[1] < 2:
            return ""
        width = max(16, int(round(crop.shape[1] * REC_H / crop.shape[0])))
        im = cv2.resize(crop, (width, REC_H)).astype(np.float32)[:, :, ::-1] / 127.5 - 1.0
        self.rec.setInput(im.transpose(2, 0, 1)[None].copy())
        ids = self.rec.forward()[0].argmax(1)
        text, last = [], 0
        for k in ids:                           # (CTC: repeats merged, the blank 0 left out)
            if k != last and 0 < k < len(self.chars):
                text.append(self.chars[k])
            last = k
        return "".join(text).strip()


def engine(kind):
    if kind not in _engines:
        _engines[kind] = Engine(kind)
    return _engines[kind]


def recognise(bgr, whole=None):
    """The words of a picture (BGR) as ocr.Word, in paragraphs. whole: a whole screen (tiny models; None: by size)."""
    from .ocr import Word
    if whole is None:
        whole = bgr.shape[0] * bgr.shape[1] > WHOLE_PIXELS
    kind = "tiny" if whole and installed("tiny") else "small"
    if not installed(kind):
        raise RuntimeError("the PaddleOCR models are not installed (models/ocr-pp)")
    if bgr.ndim == 2:
        import cv2
        bgr = cv2.cvtColor(bgr, cv2.COLOR_GRAY2BGR)
    try:
        with _lock:                             # (one picture at a time: a network is not shared between threads)
            found = engine(kind).lines(bgr)
    except Exception as e:                      # (OpenCV's own errors: a damaged model file)
        raise RuntimeError("OCR failed: %s" % e) from e
    return words_of(found, Word)


def words_of(lines, Word):
    """Lines [(text, box)] -> words with their boxes (shared out over the line by letters) and paragraphs: a line
    right under another one that overlaps it sideways goes on its paragraph."""
    pars = []                                   # [last box, paragraph number, line count]
    out = []
    for text, (x, y, w, h) in lines:
        for p in reversed(pars):
            px, py, pw, ph = p[0]
            gap = y - (py + ph)
            if -0.5 * h <= gap <= PAR_GAP * max(h, ph) and x < px + pw and x + w > px and 0.6 < h / ph < 1.6:
                p[0], p[2] = (x, y, w, h), p[2] + 1
                par, line = p[1], p[2]
                break
        else:
            pars.append([(x, y, w, h), len(pars), 0])
            par, line = len(pars) - 1, 0
        per = w / max(1, len(text))
        at = 0
        for word in text.split(" "):
            if word:
                out.append(Word(word, 100.0, (x + at * per, y, len(word) * per, h), 1, par, line))
            at += len(word) + 1
    return out
