import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from fg_worker import capture
from fg_worker.types import Track
from fg_worker.vision.fall import FallDetector, FallEvent
from fg_worker.vision.lowlight import (
    DARK_BRIGHTNESS,
    VERY_DARK_BRIGHTNESS,
    brightness,
    enhance,
)
from fg_worker.vision.pose import DEFAULT_MODEL, PoseDetector
from fg_worker.vision.tracker import IoUTracker


@dataclass(frozen=True)
class FrameResult:
    timestamp_s: float
    frame: np.ndarray
    tracks: list[Track]
    dark: bool = False  # the camera picture was dark (and has been brightened)


def run(
    source: str,
    on_result: Callable[[FrameResult], None],
    stop: threading.Event,
    model_path: Path = DEFAULT_MODEL,
    process_fps: float = 10.0,
    loop_file: bool = False,
    realtime_file: bool = True,
) -> None:
    """Read frames, detect poses, track people, and hand each processed frame to `on_result`.

    Frames arriving faster than `process_fps` are skipped so slow machines don't fall behind.
    """
    detector = PoseDetector(model_path)
    tracker = IoUTracker()
    min_interval = 1.0 / process_fps
    last = -min_interval
    try:
        for ts, frame in capture.frames(
            source, stop, loop_file=loop_file, realtime_file=realtime_file
        ):
            if ts - last < min_interval:
                continue
            last = ts
            level = brightness(frame)
            dark = level < DARK_BRIGHTNESS
            original = frame
            if dark:
                frame = enhance(frame)  # objects, faces, snapshots and clips see this one
            pose_input = frame if level < VERY_DARK_BRIGHTNESS else original
            tracks = tracker.update(detector.detect(pose_input, ts))
            on_result(FrameResult(ts, frame, tracks, dark))
    finally:
        detector.close()


def fall_handler(
    detector: FallDetector, on_fall: Callable[[FrameResult, FallEvent], None]
) -> Callable[[FrameResult], None]:
    """Adapt a FallDetector into a per-frame callback that calls `on_fall` for each fall."""

    def handle(result: FrameResult) -> None:
        height, width = result.frame.shape[:2]
        for event in detector.update(result.tracks, result.timestamp_s, (width, height)):
            on_fall(result, event)

    return handle
