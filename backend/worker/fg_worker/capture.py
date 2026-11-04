import os
import threading
import time
from collections.abc import Iterator

import cv2
import numpy as np


def parse_source(source: str) -> int | str:
    """'0' -> webcam index 0; anything else (rtsp://, file path) is passed through."""
    source = source.strip()
    return int(source) if source.isdigit() else source


def _open(source: int | str) -> cv2.VideoCapture:
    if isinstance(source, int) and os.name == "nt":
        return cv2.VideoCapture(source, cv2.CAP_DSHOW)
    return cv2.VideoCapture(source)


def probe(source: str, timeout_s: float = 8.0) -> tuple[bool, str, tuple[int, int] | None]:
    """Try to grab one frame. Returns (ok, message, (width, height))."""
    cap = _open(parse_source(source))
    try:
        if not cap.isOpened():
            return False, "Could not open the camera source", None
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            ok, frame = cap.read()
            # webcams often return dark/empty frames while auto-exposure warms up
            if ok and frame is not None and frame.size:
                h, w = frame.shape[:2]
                return True, "Frame received", (w, h)
            time.sleep(0.1)
        return False, "Opened the source but received no frames", None
    finally:
        cap.release()


def frames(
    source: str, stop: threading.Event, reconnect_delay_s: float = 2.0
) -> Iterator[tuple[float, np.ndarray]]:
    """Yield (monotonic_timestamp_s, BGR frame), reconnecting if the source drops."""
    parsed = parse_source(source)
    while not stop.is_set():
        cap = _open(parsed)
        try:
            if not cap.isOpened():
                stop.wait(reconnect_delay_s)
                continue
            while not stop.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    break  # drop out to the reconnect path
                yield time.monotonic(), frame
        finally:
            cap.release()
        stop.wait(reconnect_delay_s)
