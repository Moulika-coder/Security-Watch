from dataclasses import dataclass

import numpy as np

# Keypoints are an (33, 3) array of normalised x, y (0-1 of frame) and visibility (0-1).
MIN_VISIBILITY = 0.5


@dataclass(frozen=True)
class BBox:
    x1: float
    y1: float
    x2: float
    y2: float

    @property
    def width(self) -> float:
        return self.x2 - self.x1

    @property
    def height(self) -> float:
        return self.y2 - self.y1

    @property
    def area(self) -> float:
        return max(self.width, 0.0) * max(self.height, 0.0)

    def iou(self, other: "BBox") -> float:
        ix = max(0.0, min(self.x2, other.x2) - max(self.x1, other.x1))
        iy = max(0.0, min(self.y2, other.y2) - max(self.y1, other.y1))
        inter = ix * iy
        union = self.area + other.area - inter
        return inter / union if union > 0 else 0.0


@dataclass(frozen=True)
class Pose:
    keypoints: np.ndarray

    @property
    def bbox(self) -> BBox | None:
        """Box around confident, in-frame keypoints, or None if too few qualify.

        MediaPipe extrapolates body parts that are cut off by the frame edge, so
        keypoints outside 0-1 are ignored even when reported as visible.
        """
        kp = self.keypoints
        in_frame = (kp[:, 0] >= 0) & (kp[:, 0] <= 1) & (kp[:, 1] >= 0) & (kp[:, 1] <= 1)
        visible = kp[(kp[:, 2] >= MIN_VISIBILITY) & in_frame]
        if len(visible) < 4:
            return None
        xs, ys = visible[:, 0], visible[:, 1]
        return BBox(float(xs.min()), float(ys.min()), float(xs.max()), float(ys.max()))


@dataclass(frozen=True)
class Track:
    id: int
    pose: Pose
    bbox: BBox
    age: int  # frames since this track was created
