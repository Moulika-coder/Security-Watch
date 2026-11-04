"""Face detection (OpenCV YuNet) and recognition (OpenCV SFace), plus gallery matching."""

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

DEFAULT_DETECTOR = Path("models/face_detection_yunet_2023mar.onnx")
DEFAULT_RECOGNIZER = Path("models/face_recognition_sface_2021dec.onnx")

# SFace's published cosine-similarity threshold for "same person".
DEFAULT_MATCH_THRESHOLD = 0.363
# The best person must beat the runner-up by this much, so look-alikes aren't mislabelled.
MATCH_MARGIN = 0.03


@dataclass(frozen=True)
class DetectedFace:
    row: np.ndarray  # raw YuNet row (box, 5 landmarks, score) used for alignment
    x: float
    y: float
    w: float
    h: float
    score: float

    @property
    def center(self) -> tuple[float, float]:
        return self.x + self.w / 2, self.y + self.h / 2


class FaceEngine:
    def __init__(
        self,
        detector_model: Path = DEFAULT_DETECTOR,
        recognizer_model: Path = DEFAULT_RECOGNIZER,
        detect_threshold: float = 0.7,
    ) -> None:
        for model in (detector_model, recognizer_model):
            if not model.exists():
                raise FileNotFoundError(f"Face model not found at {model}. See README.")
        self._detector = cv2.FaceDetectorYN.create(
            str(detector_model), "", (320, 320), detect_threshold, 0.3, 5000
        )
        self._recognizer = cv2.FaceRecognizerSF.create(str(recognizer_model), "")

    def detect(self, frame_bgr: np.ndarray) -> list[DetectedFace]:
        h, w = frame_bgr.shape[:2]
        self._detector.setInputSize((w, h))
        _, rows = self._detector.detect(frame_bgr)
        if rows is None:
            return []
        return [
            DetectedFace(r, float(r[0]), float(r[1]), float(r[2]), float(r[3]), float(r[14]))
            for r in rows
        ]

    def embed(self, frame_bgr: np.ndarray, face: DetectedFace) -> np.ndarray:
        """L2-normalised 128-d embedding of an aligned face."""
        aligned = self._recognizer.alignCrop(frame_bgr, face.row)
        vector = self._recognizer.feature(aligned).flatten().astype(np.float32)
        return vector / (np.linalg.norm(vector) or 1.0)


@dataclass(frozen=True)
class Match:
    person_id: int
    name: str
    score: float


class FaceGallery:
    """Enrolled embeddings, grouped by person, with cosine-similarity matching."""

    def __init__(
        self,
        people: list[tuple[int, str, list[np.ndarray]]],
        threshold: float = DEFAULT_MATCH_THRESHOLD,
    ) -> None:
        self._threshold = threshold
        self._people = [(pid, name) for pid, name, vectors in people if vectors]
        self._matrices = [
            np.vstack([v / (np.linalg.norm(v) or 1.0) for v in vectors]).astype(np.float32)
            for _, _, vectors in people
            if vectors
        ]

    def __len__(self) -> int:
        return len(self._people)

    def ranked(self, embedding: np.ndarray) -> list[tuple[int, str, float]]:
        """Every enrolled person with their best similarity, highest first."""
        embedding = embedding / (np.linalg.norm(embedding) or 1.0)
        scored = [
            (pid, name, float((m @ embedding).max()))
            for (pid, name), m in zip(self._people, self._matrices, strict=True)
        ]
        return sorted(scored, key=lambda item: item[2], reverse=True)

    def match(self, embedding: np.ndarray) -> Match | None:
        """Best enrolled person above the threshold and clear of the runner-up, else None."""
        ranked = self.ranked(embedding)
        if not ranked or ranked[0][2] < self._threshold:
            return None
        if len(ranked) > 1 and ranked[0][2] - ranked[1][2] < MATCH_MARGIN:
            return None
        pid, name, score = ranked[0]
        return Match(pid, name, score)
