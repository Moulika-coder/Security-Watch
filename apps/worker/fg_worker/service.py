import logging
import queue
import threading
from datetime import UTC, datetime

import cv2
import httpx

from fg_worker import draw, pipeline
from fg_worker.api_client import ApiClient
from fg_worker.config import WorkerSettings
from fg_worker.fall import FallDetector, FallEvent

log = logging.getLogger("fg_worker")

CONFIG_RETRY_S = 5.0


class IncidentReporter:
    """Sends incidents to the API from a background thread so slow networks don't stall video."""

    def __init__(
        self, client: ApiClient, camera_id: int, attempts: int = 5, base_delay_s: float = 1.0
    ) -> None:
        self._client = client
        self._camera_id = camera_id
        self._attempts = attempts
        self._base_delay = base_delay_s
        self._queue: queue.Queue[tuple[datetime, bytes] | None] = queue.Queue()
        self._thread = threading.Thread(target=self._loop, name="incident-reporter", daemon=True)
        self._thread.start()

    def submit(self, detected_at: datetime, jpeg: bytes) -> None:
        self._queue.put((detected_at, jpeg))

    def close(self, timeout_s: float = 30.0) -> None:
        """Finish sending queued incidents (bounded by timeout), then stop."""
        self._queue.put(None)
        self._thread.join(timeout_s)

    def _loop(self) -> None:
        while (item := self._queue.get()) is not None:
            self._send(*item)

    def _send(self, detected_at: datetime, jpeg: bytes) -> None:
        for attempt in range(1, self._attempts + 1):
            try:
                self._client.report_fall(self._camera_id, detected_at, jpeg)
                log.info("Fall reported for camera %s", self._camera_id)
                return
            except httpx.HTTPError as exc:
                log.warning("Report failed (attempt %s/%s): %s", attempt, self._attempts, exc)
                if attempt < self._attempts:
                    threading.Event().wait(self._base_delay * 2 ** (attempt - 1))
        log.error("Giving up on a fall incident after %s attempts", self._attempts)


def _fetch_config(client: ApiClient, camera_id: int, stop: threading.Event):
    while not stop.is_set():
        try:
            return client.camera_config(camera_id)
        except httpx.HTTPError as exc:
            log.warning("Cannot load camera %s config (%s); retrying", camera_id, exc)
            stop.wait(CONFIG_RETRY_S)
    return None


def run_service(settings: WorkerSettings, stop: threading.Event) -> None:
    """Watch the configured camera and report falls to the API until stopped."""
    client = ApiClient(settings.api_url, settings.worker_token)
    reporter: IncidentReporter | None = None
    try:
        config = _fetch_config(client, settings.camera_id, stop)
        if config is None:
            return
        if not config.enabled:
            log.warning("Camera %s is disabled; nothing to do", config.name)
            return
        log.info("Watching camera %s (sensitivity %s)", config.name, config.sensitivity)
        reporter = IncidentReporter(client, config.id)
        detector = FallDetector(config.sensitivity, config.fall_hold_seconds)

        def on_fall(result: pipeline.FrameResult, event: FallEvent) -> None:
            image = draw.annotate(result.frame, result.tracks, frozenset({event.track_id}))
            ok, jpeg = cv2.imencode(".jpg", image)
            if ok:
                reporter.submit(datetime.now(UTC), jpeg.tobytes())

        pipeline.run(
            config.source,
            pipeline.fall_handler(detector, on_fall),
            stop,
            settings.pose_model,
            settings.process_fps,
        )
    finally:
        if reporter:
            reporter.close()
        client.close()
