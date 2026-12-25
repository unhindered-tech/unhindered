"""Pretrained gaze network (stage 1 try-out): face crop -> gaze yaw, pitch in degrees.

Model: yakhyo/gaze-estimation (MIT), MobileOne S0 trained on Gaze360 (MAE 12.6 deg there), ONNX,
run with OpenCV's dnn (no extra dependency, ~10 ms per frame on the i5-1235U). Weights in
~/.local/share/unhindered/models/ (downloaded once from the project's GitHub release; runs offline).
Output: 90 bins of 4 deg per angle, decoded as softmax expectation, like the project's own code.
The face crop is the landmark bounding box, squared and widened (the project used RetinaFace boxes).
"""
from .system import data_dir

import cv2
import numpy as np

MODELS = data_dir() / "models"
MODEL = "mobileone_s0_gaze.onnx"
SIZE = 448
MARGIN = 1.15                   # crop side = this x the larger side of the landmark box
MEAN = np.array([0.485, 0.456, 0.406], np.float32)
STD = np.array([0.229, 0.224, 0.225], np.float32)


class GazeNet:
    def __init__(self, name=MODEL):
        path = MODELS / name
        self.ready = path.exists()
        if self.ready:
            self.net = cv2.dnn.readNetFromONNX(str(path))
            self.outs = self.net.getUnconnectedOutLayersNames()
            self.idx = np.arange(90, dtype=np.float32)

    def __call__(self, frame, landmarks):
        """(yaw, pitch) in degrees, or None."""
        if not self.ready or frame is None or landmarks is None:
            return None
        h, w = frame.shape[:2]
        xs = np.array([p.x for p in landmarks]) * w
        ys = np.array([p.y for p in landmarks]) * h
        cx, cy = (xs.min() + xs.max()) / 2, (ys.min() + ys.max()) / 2
        half = MARGIN * max(xs.max() - xs.min(), ys.max() - ys.min()) / 2
        x0, y0, x1, y1 = (int(round(v)) for v in (cx - half, cy - half, cx + half, cy + half))
        if x1 - x0 < 16:
            return None
        crop = cv2.copyMakeBorder(frame[max(y0, 0):y1, max(x0, 0):x1], max(-y0, 0), max(y1 - h, 0),
                                  max(-x0, 0), max(x1 - w, 0), cv2.BORDER_CONSTANT)
        img = cv2.resize(cv2.cvtColor(crop, cv2.COLOR_BGR2RGB), (SIZE, SIZE)).astype(np.float32) / 255.0
        self.net.setInput(((img - MEAN) / STD).transpose(2, 0, 1)[None])
        out = dict(zip(self.outs, self.net.forward(self.outs)))
        res = []
        for logits in (out["yaw"], out["pitch"]):
            e = np.exp(logits[0] - logits[0].max())
            res.append(float((e / e.sum()) @ self.idx * 4 - 180))
        return tuple(res)
