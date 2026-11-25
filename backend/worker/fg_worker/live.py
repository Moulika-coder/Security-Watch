"""Publish annotated frames to the API so the dashboard can show a live camera view."""

import logging
import threading
import time

import cv2
import httpx
import numpy as np

from fg_worker.api_client import ApiClient

log = logging.getLogger("fg_worker")

WATCHED_INTERVAL_S = 0.2  # ~5 fps while someone is watching
IDLE_INTERVAL_S = 2.0  # slow probe otherwise, so the API can tell us when a viewer arrives
JPEG_QUALITY = 70


class FramePublisher:
    """Keeps only the newest frame and sends it from a background thread (never blocks video)."""

    def __init__(self, client: ApiClient, camera_id: int) -> None:
        self._client = client
        self._camera_id = camera_id
        self._watched = True  # assume yes until the first reply, so the first frame appears fast
        self._next_at = 0.0
        self._latest: bytes | None = None
        self._ready = threading.Event()
        self._stop = False
        self._thread = threading.Thread(target=self._loop, name="frame-publisher", daemon=True)
        self._thread.start()

    def wants_frame(self) -> bool:
        """True when it is time to build and send another frame."""
        return time.monotonic() >= self._next_at

    def submit(self, image: np.ndarray) -> None:
        interval = WATCHED_INTERVAL_S if self._watched else IDLE_INTERVAL_S
        self._next_at = time.monotonic() + interval
        ok, jpeg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        if ok:
            self._latest = jpeg.tobytes()
            self._ready.set()

    def close(self) -> None:
        self._stop = True
        self._ready.set()
        self._thread.join(2.0)

    def _loop(self) -> None:
        while self._ready.wait() and not self._stop:
            self._ready.clear()
            jpeg, self._latest = self._latest, None
            if jpeg is None:
                continue
            try:
                self._watched = self._client.push_frame(self._camera_id, jpeg)
            except httpx.HTTPError as exc:
                log.debug("Could not publish live frame: %s", exc)
