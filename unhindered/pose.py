"""Body pose from a camera picture (MediaPipe Pose Landmarker, the lite model): 33 points per person, among them
the ankles, heels and toes. Used for recording feet (your own recordings); no foot triggers yet (those come from
labelled recordings first).

Points (MediaPipe's numbering): 23/24 hips, 25/26 knees, 27/28 ankles, 29/30 heels, 31/32 toes ("foot index");
odd = the person's left."""
import time

import numpy as np

MODEL = "pose_landmarker_lite.task"
FEET = (27, 28, 29, 30, 31, 32)                 # ankles, heels, toes (left, right)
LEGS = ((23, 25), (25, 27), (27, 29), (29, 31), (27, 31), (24, 26), (26, 28), (28, 30), (30, 32), (28, 32), (23, 24))


class PoseTracker:
    """detect(frame) -> 33 x 4 array (x, y 0-1 of the picture, z, visibility 0-1) of the first person, or None."""

    def __init__(self, model):
        from mediapipe.tasks.python import BaseOptions, vision
        opts = vision.PoseLandmarkerOptions(base_options=BaseOptions(model_asset_path=str(model)),
                                            running_mode=vision.RunningMode.VIDEO, num_poses=1)
        self.landmarker = vision.PoseLandmarker.create_from_options(opts)
        self.t0, self.last_ms = time.monotonic(), -1

    def detect(self, frame):
        import cv2
        import mediapipe as mp
        if frame is None:
            return None
        rgb = cv2.cvtColor(frame if frame.ndim == 3 else cv2.cvtColor(frame, cv2.COLOR_GRAY2BGR), cv2.COLOR_BGR2RGB)
        self.last_ms = max(int((time.monotonic() - self.t0) * 1000), self.last_ms + 1)   # (must always increase)
        res = self.landmarker.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), self.last_ms)
        if not res.pose_landmarks:
            return None
        return np.array([(p.x, p.y, p.z, p.visibility if p.visibility is not None else 1.0)
                         for p in res.pose_landmarks[0]], np.float32)

    def close(self):
        self.landmarker.close()
