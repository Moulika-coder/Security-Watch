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


MAX_FILE_WIDTH = 960  # larger video is shrunk so detection keeps up with real time


def video_duration(path: str) -> float:
    """Length of a video file in seconds (0 if unknown)."""
    cap = cv2.VideoCapture(path)
    try:
        fps, count = cap.get(cv2.CAP_PROP_FPS), cap.get(cv2.CAP_PROP_FRAME_COUNT)
        return count / fps if fps > 0 and count > 0 else 0.0
    finally:
        cap.release()


def file_frames(
    path: str, stop: threading.Event, loop: bool = False, realtime: bool = True
) -> Iterator[tuple[float, np.ndarray]]:
    """Yield (video_time_s, frame) from a video file, paced to real time.

    Timestamps follow the video clock (so they keep increasing across loops). The generator
    ends when the file does, unless `loop` is set.
    """
    offset = 0.0
    while not stop.is_set():
        cap = cv2.VideoCapture(path)
        if not cap.isOpened():
            return
        fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
        if not 1.0 <= fps <= 120.0:
            fps = 25.0
        started, count = time.monotonic(), 0
        try:
            while not stop.is_set():
                ok, frame = cap.read()
                if not ok or frame is None:
                    break
                width = frame.shape[1]
                if width > MAX_FILE_WIDTH:
                    scale = MAX_FILE_WIDTH / width
                    frame = cv2.resize(frame, None, fx=scale, fy=scale)
                if realtime:
                    delay = started + count / fps - time.monotonic()
                    if delay > 0:
                        stop.wait(delay)
                yield offset + count / fps, frame
                count += 1
        finally:
            cap.release()
        offset += count / fps + 1.0
        if not loop or count == 0:
            return


def frames(
    source: str,
    stop: threading.Event,
    reconnect_delay_s: float = 2.0,
    loop_file: bool = False,
    realtime_file: bool = True,
) -> Iterator[tuple[float, np.ndarray]]:
    """Yield (monotonic_timestamp_s, BGR frame), reconnecting if the source drops.

    A path to an existing video file is played once (or looped) instead; with
    `realtime_file=False` it is read as fast as it can be processed.
    """
    parsed = parse_source(source)
    if isinstance(parsed, str) and os.path.isfile(parsed):
        yield from file_frames(parsed, stop, loop_file, realtime_file)
        return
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
