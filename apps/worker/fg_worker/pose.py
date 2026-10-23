from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

from fg_worker.types import Pose

DEFAULT_MODEL = Path("models/pose_landmarker_lite.task")


class PoseDetector:
    """MediaPipe Pose Landmarker in video mode (timestamps must increase)."""

    def __init__(self, model_path: Path = DEFAULT_MODEL, max_people: int = 4) -> None:
        if not model_path.exists():
            raise FileNotFoundError(
                f"Pose model not found at {model_path}. See README for the download step."
            )
        options = vision.PoseLandmarkerOptions(
            base_options=BaseOptions(model_asset_path=str(model_path)),
            running_mode=vision.RunningMode.VIDEO,
            num_poses=max_people,
        )
        self._landmarker = vision.PoseLandmarker.create_from_options(options)
        self._last_ts_ms = -1

    def detect(self, frame_bgr: np.ndarray, timestamp_s: float) -> list[Pose]:
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        ts_ms = max(int(timestamp_s * 1000), self._last_ts_ms + 1)
        self._last_ts_ms = ts_ms
        result = self._landmarker.detect_for_video(image, ts_ms)
        return [
            Pose(np.array([[lm.x, lm.y, lm.visibility] for lm in person], dtype=np.float32))
            for person in result.pose_landmarks
        ]

    def close(self) -> None:
        self._landmarker.close()
