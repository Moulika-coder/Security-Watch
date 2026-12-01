"""Object detection (MediaPipe EfficientDet, COCO labels) for items people might carry away."""

from dataclasses import dataclass
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks.python import BaseOptions, vision

DEFAULT_MODEL = Path("models/efficientdet_lite0.tflite")

# Things that plausibly belong to the premises. Bags and umbrellas are excluded because people
# bring their own; they would cause constant false alarms.
WATCHED_LABELS = frozenset(
    {
        "bottle", "cup", "wine glass", "bowl", "banana", "apple", "orange", "sandwich", "donut",
        "cake", "book", "cell phone", "laptop", "remote", "keyboard", "mouse", "scissors", "vase",
        "teddy bear", "clock", "toothbrush", "knife", "fork", "spoon", "tv", "microwave",
        "toaster",
    }
)  # fmt: skip


# Personal bags. They are never "items": a taken item that disappears into the carrier's own
# bag is the theft signal, whereas a shopping cart or basket (not recognised by this model)
# is normal.
BAG_LABELS = frozenset({"backpack", "handbag", "suitcase"})
# Used as a fall-back sign of someone being there when body tracking fails in the dark.
PERSON_LABEL = "person"


@dataclass(frozen=True)
class DetectedObject:
    label: str
    score: float
    x1: float  # normalised 0-1 of the frame
    y1: float
    x2: float
    y2: float

    @property
    def center(self) -> tuple[float, float]:
        return (self.x1 + self.x2) / 2, (self.y1 + self.y2) / 2


class ObjectEngine:
    """MediaPipe object detector in video mode (timestamps must increase)."""

    def __init__(
        self,
        model_path: Path = DEFAULT_MODEL,
        min_score: float = 0.35,
        labels: frozenset[str] = WATCHED_LABELS | BAG_LABELS | {PERSON_LABEL},
    ) -> None:
        if not model_path.exists():
            raise FileNotFoundError(f"Object model not found at {model_path}. See README.")
        options = vision.ObjectDetectorOptions(
            base_options=BaseOptions(model_asset_path=str(model_path)),
            running_mode=vision.RunningMode.VIDEO,
            score_threshold=min_score,
            max_results=15,
        )
        self._detector = vision.ObjectDetector.create_from_options(options)
        self._labels = labels
        self._last_ts_ms = -1

    def detect(self, frame_bgr: np.ndarray, timestamp_s: float) -> list[DetectedObject]:
        height, width = frame_bgr.shape[:2]
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        ts_ms = max(int(timestamp_s * 1000), self._last_ts_ms + 1)
        self._last_ts_ms = ts_ms
        found: list[DetectedObject] = []
        for det in self._detector.detect_for_video(image, ts_ms).detections:
            category = det.categories[0]
            if category.category_name not in self._labels:
                continue
            box = det.bounding_box
            found.append(
                DetectedObject(
                    category.category_name,
                    float(category.score),
                    box.origin_x / width,
                    box.origin_y / height,
                    (box.origin_x + box.width) / width,
                    (box.origin_y + box.height) / height,
                )
            )
        return found

    def close(self) -> None:
        self._detector.close()
