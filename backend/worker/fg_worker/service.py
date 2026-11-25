import logging
import queue
import threading
import time
from datetime import UTC, datetime

import cv2
import httpx

from fg_worker import draw, pipeline
from fg_worker.api_client import ApiClient
from fg_worker.config import WorkerSettings
from fg_worker.live import FramePublisher
from fg_worker.preview import ALARM_SHOW_S, PreviewWindow, draw_alarm, draw_faces
from fg_worker.vision.faces import FaceEngine, FaceGallery
from fg_worker.vision.fall import FallDetector, FallEvent
from fg_worker.vision.identity import IdentityResolver

log = logging.getLogger("fg_worker")

CONFIG_RETRY_S = 5.0
GALLERY_REFRESH_S = 60.0


class IncidentReporter:
    """Sends incidents to the API from a background thread so slow networks don't stall video."""

    def __init__(
        self, client: ApiClient, camera_id: int, attempts: int = 5, base_delay_s: float = 1.0
    ) -> None:
        self._client = client
        self._camera_id = camera_id
        self._attempts = attempts
        self._base_delay = base_delay_s
        self._queue: queue.Queue[tuple[datetime, bytes, int | None] | None] = queue.Queue()
        self._thread = threading.Thread(target=self._loop, name="incident-reporter", daemon=True)
        self._thread.start()

    def submit(self, detected_at: datetime, jpeg: bytes, person_id: int | None = None) -> None:
        self._queue.put((detected_at, jpeg, person_id))

    def close(self, timeout_s: float = 30.0) -> None:
        """Finish sending queued incidents (bounded by timeout), then stop."""
        self._queue.put(None)
        self._thread.join(timeout_s)

    def _loop(self) -> None:
        while (item := self._queue.get()) is not None:
            self._send(*item)

    def _send(self, detected_at: datetime, jpeg: bytes, person_id: int | None) -> None:
        for attempt in range(1, self._attempts + 1):
            try:
                self._client.report_fall(self._camera_id, detected_at, jpeg, person_id)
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


def _start_gallery_refresh(
    client: ApiClient, resolver: IdentityResolver, stop: threading.Event
) -> None:
    """Keep the resolver's gallery current as people are enrolled or removed."""

    def loop() -> None:
        while not stop.wait(GALLERY_REFRESH_S):
            try:
                resolver.set_gallery(client.face_gallery())
            except httpx.HTTPError as exc:
                log.warning("Could not refresh the face gallery: %s", exc)

    threading.Thread(target=loop, name="gallery-refresh", daemon=True).start()


def build_resolver(
    settings: WorkerSettings, client: ApiClient, stop: threading.Event
) -> IdentityResolver | None:
    """Face recognition is optional: without models or gallery the worker still detects falls."""
    try:
        engine = FaceEngine(settings.face_detector_model, settings.face_recognizer_model)
    except FileNotFoundError as exc:
        log.warning("Face recognition disabled: %s", exc)
        return None
    try:
        gallery = client.face_gallery()
    except httpx.HTTPError as exc:
        log.warning("Could not load the face gallery yet (%s); starting empty", exc)
        gallery = FaceGallery([])
    resolver = IdentityResolver(engine, gallery)
    _start_gallery_refresh(client, resolver, stop)
    log.info("Face recognition on (%s enrolled people)", len(gallery))
    return resolver


def run_service(settings: WorkerSettings, stop: threading.Event) -> None:
    """Watch the configured camera and report falls to the API until stopped."""
    client = ApiClient(settings.api_url, settings.worker_token)
    reporter: IncidentReporter | None = None
    window: PreviewWindow | None = None
    publisher: FramePublisher | None = None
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
        resolver = build_resolver(settings, client, stop)

        window = PreviewWindow() if settings.preview else None
        publisher = FramePublisher(client, config.id)
        fallen: set[int] = set()
        alarm = {"until": 0.0, "who": ""}  # drives the red banner on the dashboard's live view

        def report(result: pipeline.FrameResult, track_id: int | None) -> None:
            person = resolver.identity(track_id) if resolver and track_id is not None else None
            who = person.name if person else "unknown person"
            log.info("Fall detected: %s", who)
            highlight = frozenset({track_id}) if track_id is not None else frozenset()
            image = draw.annotate(result.frame, result.tracks, highlight)
            ok, jpeg = cv2.imencode(".jpg", image)
            if ok:
                reporter.submit(
                    datetime.now(UTC), jpeg.tobytes(), person.person_id if person else None
                )
            if track_id is not None:
                fallen.add(track_id)
            alarm.update(until=time.monotonic() + ALARM_SHOW_S, who=who)
            if window:
                window.raise_alarm(who)

        def on_fall(result: pipeline.FrameResult, event: FallEvent) -> None:
            report(result, event.track_id)

        check_falls = pipeline.fall_handler(detector, on_fall)

        def on_result(result: pipeline.FrameResult) -> None:
            if resolver:
                resolver.update(result.frame, result.tracks, result.timestamp_s)
            check_falls(result)
            show_window = window is not None and not window.closed
            publish = publisher.wants_frame()
            if not (show_window or publish):
                return
            image = draw.annotate(result.frame, result.tracks, frozenset(fallen))
            if resolver:
                image = draw_faces(image, resolver.label_faces(result.frame))
            if publish:
                web = image.copy()
                if time.monotonic() < alarm["until"]:
                    web = draw_alarm(web, alarm["who"])
                publisher.submit(web)
            if show_window and window.show(image) == "fall":
                report(result, None)

        pipeline.run(config.source, on_result, stop, settings.pose_model, settings.process_fps)
    finally:
        if publisher:
            publisher.close()
        if window:
            window.close()
        if reporter:
            reporter.close()
        client.close()
