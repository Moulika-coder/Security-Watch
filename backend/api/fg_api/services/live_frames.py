"""Latest annotated camera frame per camera, kept in memory only (never written to disk).

The worker pushes frames while someone is watching; the dashboard polls for the newest one.
"""

import time
from threading import Lock

FRAME_MAX_AGE_S = 5.0  # older frames are treated as "camera offline"
WATCH_TIMEOUT_S = 5.0  # the worker streams at full rate only this long after the last viewer
MAX_FRAME_BYTES = 2 * 1024 * 1024


class LiveFrames:
    def __init__(self) -> None:
        self._lock = Lock()
        self._frames: dict[int, tuple[float, bytes]] = {}
        self._last_viewed: dict[int, float] = {}

    def put(self, camera_id: int, jpeg: bytes) -> None:
        with self._lock:
            self._frames[camera_id] = (time.monotonic(), jpeg)

    def is_watched(self, camera_id: int) -> bool:
        with self._lock:
            return time.monotonic() - self._last_viewed.get(camera_id, -1e9) < WATCH_TIMEOUT_S

    def latest(self, camera_id: int) -> bytes | None:
        """Newest fresh frame, and record that someone is watching."""
        now = time.monotonic()
        with self._lock:
            self._last_viewed[camera_id] = now
            entry = self._frames.get(camera_id)
        if entry is None or now - entry[0] > FRAME_MAX_AGE_S:
            return None
        return entry[1]

    def clear(self) -> None:
        with self._lock:
            self._frames.clear()
            self._last_viewed.clear()


live_frames = LiveFrames()
