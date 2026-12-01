"""Low-light handling: notice dark footage, brighten it, and know the night hours."""

import math
from datetime import time

import cv2
import numpy as np

DARK_BRIGHTNESS = 45.0  # mean grey level (0-255) below which a frame counts as dark (night)
# Body tracking only benefits from brightening when it is nearly black; in merely dim light it
# does better on the original picture (measured on darkened footage).
VERY_DARK_BRIGHTNESS = 12.0
TARGET_BRIGHTNESS = 100.0


def brightness(frame: np.ndarray) -> float:
    small = cv2.resize(frame, (64, 36), interpolation=cv2.INTER_AREA)
    return float(cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).mean())


def enhance(frame: np.ndarray) -> np.ndarray:
    """Lift shadows (gamma) and local contrast (CLAHE on lightness). Colours are kept.

    This helps detection in dim light; it cannot recover detail from true darkness, which needs
    an infrared (night-vision) camera.
    """
    mean = max(brightness(frame), 1.0)
    gamma = min(max(math.log(TARGET_BRIGHTNESS / 255) / math.log(mean / 255), 0.4), 1.0)
    table = ((np.arange(256) / 255.0) ** gamma * 255).astype(np.uint8)
    lab = cv2.cvtColor(cv2.LUT(frame, table), cv2.COLOR_BGR2LAB)
    clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
    lab[:, :, 0] = clahe.apply(lab[:, :, 0])
    return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)


def in_hours(now: time, hours: str) -> bool:
    """Is `now` inside "HH:MM-HH:MM"? The range may wrap past midnight. Empty means never."""
    if not hours.strip():
        return False
    start, end = (time.fromisoformat(part.strip()) for part in hours.split("-"))
    if start <= end:
        return start <= now < end
    return now >= start or now < end
