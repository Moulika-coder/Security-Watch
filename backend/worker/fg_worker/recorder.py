"""Record a short video around each incident: a few seconds before and after it.

Frames are kept as JPEGs in a small in-memory ring buffer; nothing is written to disk until an
incident happens, and then only briefly (a temp file that is encoded, uploaded and deleted).
"""

import logging
import os
import tempfile
import threading
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field

import cv2
import numpy as np

log = logging.getLogger("fg_worker")

PRE_S = 8.0
POST_S = 5.0
MAX_WIDTH = 640
JPEG_QUALITY = 70
WEBM_MAGIC = b"\x1a\x45\xdf\xa3"


def encode_webm(frames: list[tuple[float, bytes]]) -> bytes | None:
    """Encode (timestamp, jpeg) frames as a VP8 WebM video; None if nothing could be encoded."""
    images = [cv2.imdecode(np.frombuffer(j, np.uint8), cv2.IMREAD_COLOR) for _, j in frames]
    images = [im for im in images if im is not None]
    if len(images) < 2:
        return None
    span = frames[-1][0] - frames[0][0]
    fps = min(max((len(images) - 1) / span, 2.0), 30.0) if span > 0 else 10.0
    height, width = images[0].shape[:2]
    if width > MAX_WIDTH:
        scale = MAX_WIDTH / width
        width, height = MAX_WIDTH, int(height * scale)
    width, height = width - width % 2, height - height % 2  # VP8 wants even sizes
    handle, path = tempfile.mkstemp(suffix=".webm", prefix="fg_clip_")
    os.close(handle)
    try:
        writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"VP80"), fps, (width, height))
        if not writer.isOpened():
            return None
        for image in images:
            writer.write(cv2.resize(image, (width, height)))
        writer.release()
        with open(path, "rb") as fh:
            data = fh.read()
        return data if data.startswith(WEBM_MAGIC) else None
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


@dataclass
class _Job:
    frames: list[tuple[float, bytes]]
    end_t: float
    incident: "Future[int | None]"
    done: bool = field(default=False)


class ClipRecorder:
    """`upload(incident_id, webm_bytes)` is called from a background thread."""

    def __init__(
        self,
        upload: Callable[[int, bytes], None],
        pre_s: float = PRE_S,
        post_s: float = POST_S,
    ) -> None:
        self._upload = upload
        self._pre, self._post = pre_s, post_s
        self._buffer: deque[tuple[float, bytes]] = deque()
        self._jobs: list[_Job] = []
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="clip-encoder")
        self._lock = threading.Lock()

    def add_frame(self, t: float, image: np.ndarray) -> None:
        ok, jpeg = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
        if not ok:
            return
        entry = (t, jpeg.tobytes())
        with self._lock:
            self._buffer.append(entry)
            while self._buffer and t - self._buffer[0][0] > self._pre:
                self._buffer.popleft()
            for job in self._jobs:
                job.frames.append(entry)
            finished = [j for j in self._jobs if t >= j.end_t]
            self._jobs = [j for j in self._jobs if t < j.end_t]
        for job in finished:
            self._pool.submit(self._finish, job)

    def trigger(self, t: float, incident: "Future[int | None]") -> None:
        """Start a clip: the buffered past plus the next few seconds, for this incident."""
        with self._lock:
            self._jobs.append(_Job(list(self._buffer), t + self._post, incident))

    def close(self, timeout_s: float = 30.0) -> None:
        """Finish clips still waiting for their post-incident footage, then stop."""
        with self._lock:
            pending, self._jobs = self._jobs, []
        for job in pending:
            self._pool.submit(self._finish, job)
        self._pool.shutdown(wait=True, cancel_futures=False)

    def _finish(self, job: _Job) -> None:
        try:
            data = encode_webm(job.frames)
            incident_id = job.incident.result(timeout=120)
            if data and incident_id is not None:
                self._upload(incident_id, data)
                log.info("Saved a %.0f KB clip for incident %s", len(data) / 1024, incident_id)
        except Exception:
            log.exception("Could not save the incident clip")
