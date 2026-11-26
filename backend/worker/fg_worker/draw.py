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


_ITEM = (0, 215, 255)  # amber
_ZONE = (255, 200, 0)
_BAG = (255, 0, 200)  # magenta: a bag carried by a person


def draw_zones(
    image: np.ndarray, exit_zone: tuple | None, checkout_zone: tuple | None
) -> np.ndarray:
    """Outline the configured exit (cyan) and checkout (green) areas."""
    h, w = image.shape[:2]
    for zone, name, color in ((exit_zone, "EXIT", _ZONE), (checkout_zone, "CHECKOUT", (0, 200, 0))):
        if zone:
            p1, p2 = (int(zone[0] * w), int(zone[1] * h)), (int(zone[2] * w), int(zone[3] * h))
            cv2.rectangle(image, p1, p2, color, 1)
            cv2.putText(
                image, name, (p1[0] + 4, p1[1] + 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 1
            )
    return image


def draw_items(
    image: np.ndarray,
    items: list,
    taken_ids: set[int],
    zone: tuple | None = None,
    bags: list | None = None,
) -> np.ndarray:
    """Draw tracked items (amber; red + TAKEN once a person has them) and the exit zone."""
    h, w = image.shape[:2]
    if zone:
        p1, p2 = (int(zone[0] * w), int(zone[1] * h)), (int(zone[2] * w), int(zone[3] * h))
        cv2.rectangle(image, p1, p2, _ZONE, 1)
        cv2.putText(image, "EXIT", (p1[0] + 4, p1[1] + 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, _ZONE, 1)
    for bag, owner in bags or []:
        p1, p2 = (int(bag.x1 * w), int(bag.y1 * h)), (int(bag.x2 * w), int(bag.y2 * h))
        color = _BAG if owner is not None else (150, 150, 150)
        cv2.rectangle(image, p1, p2, color, 2)
        text = f"OWN {bag.label.upper()}" if owner is not None else bag.label
        cv2.putText(image, text, (p1[0], p2[1] + 16), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2)
    for item in items:
        taken = item.id in taken_ids
        color = _ALERT if taken else _ITEM
        cx, cy = int(item.cx * w), int(item.cy * h)
        cv2.circle(image, (cx, cy), 14, color, 2)
        text = f"TAKEN: {item.label}" if taken else item.label
        cv2.putText(image, text, (cx + 16, cy + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2)
    return image


def _usable(point: np.ndarray) -> bool:
    return point[2] >= MIN_VISIBILITY and 0 <= point[0] <= 1 and 0 <= point[1] <= 1


def annotate(
    frame: np.ndarray,
    tracks: list[Track],
    highlight: frozenset[int] = frozenset(),
    labels: dict[int, str] | None = None,
) -> np.ndarray:
    """Return a copy of the frame with boxes, labels and skeletons drawn (highlighted ids in red).

    `labels` replaces the default "#id" text, e.g. a person's name or "UNKNOWN".
    """
    out = frame.copy()
    h, w = out.shape[:2]
    for track in tracks:
        b = track.bbox
        p1, p2 = (int(b.x1 * w), int(b.y1 * h)), (int(b.x2 * w), int(b.y2 * h))
        color = _ALERT if track.id in highlight else _BOX
        cv2.rectangle(out, p1, p2, color, 2)
        text = labels.get(track.id, f"#{track.id}") if labels else f"#{track.id}"
        cv2.putText(out, text, (p1[0], max(p1[1] - 6, 12)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2)  # fmt: skip
        kp = track.pose.keypoints
        for a, c in _LIMBS:
            if _usable(kp[a]) and _usable(kp[c]):
                cv2.line(out, (int(kp[a, 0] * w), int(kp[a, 1] * h)),
                         (int(kp[c, 0] * w), int(kp[c, 1] * h)), _BONE, 2)  # fmt: skip
    return out
