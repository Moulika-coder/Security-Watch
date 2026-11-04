import cv2
import numpy as np

from fg_worker.types import MIN_VISIBILITY, Track

# Index pairs into the 33-point MediaPipe pose: arms, torso, legs.
_LIMBS = [
    (11, 12), (11, 13), (13, 15), (12, 14), (14, 16),
    (11, 23), (12, 24), (23, 24),
    (23, 25), (25, 27), (24, 26), (26, 28),
]  # fmt: skip
_BOX = (0, 200, 0)
_ALERT = (0, 0, 230)
_BONE = (255, 160, 0)


def _usable(point: np.ndarray) -> bool:
    return point[2] >= MIN_VISIBILITY and 0 <= point[0] <= 1 and 0 <= point[1] <= 1


def annotate(
    frame: np.ndarray, tracks: list[Track], highlight: frozenset[int] = frozenset()
) -> np.ndarray:
    """Return a copy of the frame with boxes, ids and skeletons drawn (highlighted ids in red)."""
    out = frame.copy()
    h, w = out.shape[:2]
    for track in tracks:
        b = track.bbox
        p1, p2 = (int(b.x1 * w), int(b.y1 * h)), (int(b.x2 * w), int(b.y2 * h))
        color = _ALERT if track.id in highlight else _BOX
        cv2.rectangle(out, p1, p2, color, 2)
        cv2.putText(out, f"#{track.id}", (p1[0], max(p1[1] - 6, 12)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)  # fmt: skip
        kp = track.pose.keypoints
        for a, c in _LIMBS:
            if _usable(kp[a]) and _usable(kp[c]):
                cv2.line(out, (int(kp[a, 0] * w), int(kp[a, 1] * h)),
                         (int(kp[c, 0] * w), int(kp[c, 1] * h)), _BONE, 2)  # fmt: skip
    return out
