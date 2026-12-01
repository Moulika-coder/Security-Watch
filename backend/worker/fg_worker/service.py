import logging
import queue
import threading
import time
from concurrent.futures import Future
from dataclasses import dataclass
from datetime import UTC, datetime

import cv2
import httpx

from fg_worker import draw, pipeline
from fg_worker.api_client import ApiClient
from fg_worker.config import WorkerSettings
from fg_worker.live import FramePublisher
from fg_worker.preview import ALARM_SHOW_S, PreviewWindow, draw_alarm, draw_faces
from fg_worker.recorder import ClipRecorder
from fg_worker.vision.faces import FaceEngine, FaceGallery
from fg_worker.vision.fall import FallDetector, FallEvent
from fg_worker.vision.home import (
    CARRYING_ANSWER,
    HOME_PROMPT,
    MASKED_ANSWER,
    VISION_ITEMS,
    HomeGuard,
)
from fg_worker.vision.identity import IdentityResolver
from fg_worker.vision.items import ItemTheftDetector, parse_zone
from fg_worker.vision.lowlight import in_hours
from fg_worker.vision.objects import PERSON_LABEL, ObjectEngine
from fg_worker.vision.payment import PaymentTracker
from fg_worker.vision.scene import OllamaJudge, SceneTheftDetector
from fg_worker.vision.theft import TheftDetector

log = logging.getLogger("fg_worker")

ALARM_LABELS = {"fall": "fall alarm", "theft": "possible theft", "intrusion": "intruder alert"}
OBJECT_EVERY = 3  # run the object detector on every Nth processed frame
FACE_LABEL_EVERY_S = 0.25
CONFIG_RETRY_S = 5.0
GALLERY_REFRESH_S = 60.0


class IncidentReporter:
    """Sends incidents to the API from a background thread so slow networks don't stall video."""

    def __init__(
        self,
        client: ApiClient,
        camera_id: int,
        attempts: int = 5,
        base_delay_s: float = 1.0,
        video_job_id: int | None = None,
    ) -> None:
        self._client = client
        self._camera_id = camera_id
        self._video_job_id = video_job_id
        self._attempts = attempts
        self._base_delay = base_delay_s
        self._queue: queue.Queue[tuple | None] = queue.Queue()
        self._thread = threading.Thread(target=self._loop, name="incident-reporter", daemon=True)
        self._thread.start()

    def submit(
        self,
        detected_at: datetime,
        jpeg: bytes,
        person_id: int | None = None,
        incident_type: str = "fall",
        details: str = "",
    ) -> "Future[int | None]":
        """Queue an incident; the returned future resolves to its id (None if it never arrived)."""
        future: Future[int | None] = Future()
        self._queue.put((detected_at, jpeg, person_id, incident_type, details, future))
        return future

    def close(self, timeout_s: float = 30.0) -> None:
        """Finish sending queued incidents (bounded by timeout), then stop."""
        self._queue.put(None)
        self._thread.join(timeout_s)

    def _loop(self) -> None:
        while (item := self._queue.get()) is not None:
            *args, future = item
            try:
                future.set_result(self._send(*args))
            except Exception:  # never let one bad incident kill the reporter
                log.exception("Unexpected error while reporting an incident")
                future.set_result(None)

    def _send(
        self,
        detected_at: datetime,
        jpeg: bytes,
        person_id: int | None,
        incident_type: str,
        details: str,
    ) -> int | None:
        for attempt in range(1, self._attempts + 1):
            try:
                extra = {"video_job_id": self._video_job_id} if self._video_job_id else {}
                incident_id = self._client.report_fall(
                    self._camera_id, detected_at, jpeg, person_id, incident_type, details, **extra
                )
                log.info("%s reported for camera %s", incident_type.capitalize(), self._camera_id)
                return incident_id
            except httpx.HTTPError as exc:
                log.warning("Report failed (attempt %s/%s): %s", attempt, self._attempts, exc)
                if attempt < self._attempts:
                    threading.Event().wait(self._base_delay * 2 ** (attempt - 1))
        log.error("Giving up on a %s incident after %s attempts", incident_type, self._attempts)
        return None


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


def build_objects(settings: WorkerSettings) -> ObjectEngine | None:
    """Object detection is optional: without the model the worker still detects falls."""
    if not settings.theft_detection:
        return None
    try:
        engine = ObjectEngine(settings.object_model)
    except FileNotFoundError as exc:
        log.warning("Item-theft detection disabled: %s", exc)
        return None
    log.info("Item-theft detection on")
    return engine


@dataclass(frozen=True)
class Analysis:
    """Analyse an uploaded video file (as fast as possible) instead of watching a camera."""

    job_id: int
    path: str
    camera_id: int
    duration_s: float = 0.0
    mode: str = ""  # "shop" / "home"; empty = the camera's mode


def _clock(seconds: float) -> str:
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


def build_vision(
    settings: WorkerSettings, sync: bool, home: bool = False
) -> SceneTheftDetector | None:
    """The local vision model is optional: without Ollama the other detectors still run."""
    if not (settings.theft_detection and settings.vision_theft):
        return None
    prompt = {"prompt": HOME_PROMPT} if home else {}
    judge = OllamaJudge(settings.ollama_url, settings.vision_model, **prompt)
    if not judge.available():
        log.warning(
            "Vision theft check disabled: Ollama model %s not available at %s",
            settings.vision_model,
            settings.ollama_url,
        )
        judge.close()
        return None
    log.info("Vision theft check on (%s); loading the model...", settings.vision_model)
    if sync:
        judge.warm_up()  # an upload is analysed slowly anyway; start with the model ready
    else:
        threading.Thread(target=judge.warm_up, name="vision-warmup", daemon=True).start()
    return SceneTheftDetector(
        judge,
        interval_s=settings.vision_interval_s,
        hits_needed=settings.vision_hits_needed,
        confirm_frames=settings.vision_confirm_frames,
        confirm_gap_s=settings.vision_confirm_gap_s,
        sync=sync,
        # at home the question is whether they carry things; there are no trolleys
        **({"target": CARRYING_ANSWER + MASKED_ANSWER, "trolley": None} if home else {}),
    )


def run_service(
    settings: WorkerSettings, stop: threading.Event, analysis: Analysis | None = None
) -> None:
    """Watch the configured camera (or analyse an uploaded video) and report incidents."""
    client = ApiClient(settings.api_url, settings.worker_token)
    reporter: IncidentReporter | None = None
    recorder: ClipRecorder | None = None
    window: PreviewWindow | None = None
    publisher: FramePublisher | None = None
    objects: ObjectEngine | None = None
    vision: SceneTheftDetector | None = None
    try:
        config = _fetch_config(client, analysis.camera_id if analysis else settings.camera_id, stop)
        if config is None:
            return
        if not config.enabled and not analysis:
            log.warning("Camera %s is disabled; nothing to do", config.name)
            return
        log.info("Watching camera %s (sensitivity %s)", config.name, config.sensitivity)
        reporter = IncidentReporter(
            client, config.id, video_job_id=analysis.job_id if analysis else None
        )
        recorder = ClipRecorder(client.upload_clip) if settings.record_clips else None
        detector = FallDetector(config.sensitivity, config.fall_hold_seconds)
        resolver = build_resolver(settings, client, stop)
        objects = build_objects(settings)
        home = ((analysis.mode if analysis else "") or config.mode) == "home"
        log.info("Mode: %s", "home security" if home else "shop")
        sync = analysis is not None
        if home:
            vision = build_vision(settings, sync=sync, home=True)
            if not resolver:
                log.warning("Face recognition is off: everyone counts as unknown")
        else:
            vision = build_vision(settings, sync=sync)
        triggers = {t.strip() for t in settings.theft_triggers.lower().split(",")}
        carry_s = (settings.theft_carry_alarm_seconds or None) if "carry" in triggers else None
        # an uploaded video has its own layout, so the camera's exit zone does not apply
        exit_zone = None if analysis else config.exit_zone
        items = (
            ItemTheftDetector(
                exit_zone,
                None if home else carry_s,
                # at home the items detector only supplies evidence of things taken
                alarm_on_exit=not home and "exit" in triggers,
                alarm_on_bag=not home and "bag" in triggers,
            )
            if objects
            else None
        )
        guard = HomeGuard(exit_zone, edge_only=analysis is None) if home else None
        gestures = (
            TheftDetector(config.sensitivity)
            if settings.theft_detection and settings.theft_gesture_alerts and not home
            else None
        )
        zone = parse_zone(exit_zone)
        checkout_zone = None if analysis else config.checkout_zone
        # who has paid / leaves without paying (not meaningful for an uploaded video)
        use_payment = settings.payment_rules and not analysis and not home
        payment = PaymentTracker(checkout_zone, exit_zone) if use_payment else None
        if payment and settings.trolley_alarm == "exit" and not payment.can_detect_unpaid_exit:
            log.info("Set the exit AND checkout zones on the camera to catch unpaid exits")

        window = PreviewWindow() if settings.preview and not analysis else None
        publisher = None if analysis else FramePublisher(client, config.id)
        flagged: dict[int, str] = {}  # track id -> incident kind that flagged them
        # drives the red banner on the dashboard's live view and in recordings
        alarm: dict = {"until": 0.0, "who": "", "label": ""}
        cache: dict = {"objects": [], "n": 0, "faces": [], "faces_t": -1e9, "seen": {}}

        def person_labels(result: pipeline.FrameResult) -> dict[int, str]:
            """Names for recognised people; everyone else is marked UNKNOWN."""
            if not resolver:
                return {}
            labels = {}
            for track in result.tracks:
                match = resolver.identity(track.id)
                name = match.name if match else "UNKNOWN"
                kind = flagged.get(track.id)
                if payment and payment.is_paid(track.id):
                    name += " [paid]"
                labels[track.id] = f"{name} - {ALARM_LABELS[kind].upper()}" if kind else name
            return labels

        def report(
            result: pipeline.FrameResult,
            track_id: int | None,
            kind: str,
            details: str = "",
            shot: pipeline.FrameResult | None = None,
        ) -> None:
            """`shot`: frame for the snapshot, when the person has already left."""
            if kind == "theft" and track_id is not None and payment and payment.is_paid(track_id):
                log.info("Ignoring a theft alert for track %s: they already paid", track_id)
                return
            person = resolver.identity(track_id) if resolver and track_id is not None else None
            who = person.name if person else "unknown person"
            label = ALARM_LABELS[kind]
            if analysis:
                details = f"At {_clock(result.timestamp_s)} in the video. {details}".strip()
            log.info("%s: %s %s", label.capitalize(), who, details)
            if track_id is not None:
                flagged[track_id] = kind
            seen_in = shot or result
            image = draw.annotate(
                seen_in.frame, seen_in.tracks, frozenset(flagged), person_labels(seen_in)
            )
            ok, jpeg = cv2.imencode(".jpg", image)
            if ok:
                incident = reporter.submit(
                    datetime.now(UTC),
                    jpeg.tobytes(),
                    person.person_id if person else None,
                    kind,
                    details,
                )
                if recorder:
                    recorder.trigger(result.timestamp_s, incident)
            alarm.update(until=result.timestamp_s + ALARM_SHOW_S, who=who, label=label.upper())
            if window:
                window.raise_alarm(who, label.upper())

        def on_fall(result: pipeline.FrameResult, event: FallEvent) -> None:
            report(result, event.track_id, "fall")

        check_falls = pipeline.fall_handler(detector, on_fall)

        def render(result: pipeline.FrameResult):
            image = draw.annotate(
                result.frame, result.tracks, frozenset(flagged), person_labels(result)
            )
            draw.draw_zones(image, zone, parse_zone(checkout_zone))
            if items:
                draw.draw_items(image, items.items(), items.taken_item_ids(), None, items.bags())
            if resolver:
                if result.timestamp_s - cache["faces_t"] >= FACE_LABEL_EVERY_S:
                    cache["faces"] = resolver.label_faces(result.frame)
                    cache["faces_t"] = result.timestamp_s
                image = draw_faces(image, cache["faces"])
            return image

        def handle_intruders(result: pipeline.FrameResult, events: list) -> None:
            for event in events:
                things = ", ".join(event.items)
                text = {
                    "night": "Unknown person in the home at night",
                    "masked": "Unknown person with their face covered",
                    "exit_zone": f"Unknown person leaving through the door with: {things}",
                    "left_view": f"Unknown person leaving out of view with: {things}",
                    "video_ended": f"Unknown person with: {things} (seen until the video ended)",
                }[event.reason]
                if event.reason in ("night", "masked") and things:
                    text += f", carrying: {things}"
                shot = cache["seen"].get(event.track_id)
                report(result, event.track_id, "intrusion", text, shot)

        def handle_vision(result: pipeline.FrameResult, events: list) -> None:
            for seen in events:
                if guard:  # home: the answer means "face covered" or "carrying things"
                    if MASKED_ANSWER in seen.answers:
                        guard.mark_masked(seen.track_id)
                    else:
                        guard.mark_carrying(seen.track_id, VISION_ITEMS)
                    continue
                if seen.kind == "trolley":
                    if settings.trolley_alarm == "immediate":
                        text = "A vision check saw them put products into a trolley or basket"
                        report(result, seen.track_id, "theft", text)
                    elif settings.trolley_alarm == "exit" and payment:
                        payment.mark_goods(seen.track_id)  # theft only if they leave unpaid
                    continue
                text = "A vision check confirmed a product going into their own bag or pocket"
                report(result, seen.track_id, "theft", text)

        def on_result(result: pipeline.FrameResult) -> None:
            t = result.timestamp_s
            height, width = result.frame.shape[:2]
            cache["last"] = result
            if resolver:
                resolver.update(result.frame, result.tracks, t)
            if guard:
                for track in result.tracks:
                    cache["seen"][track.id] = result
            check_falls(result)
            seen_objects = None  # object detections, on the frames where that detector ran
            if gestures:
                for gesture in gestures.update(result.tracks, t, (width, height)):
                    report(result, gesture.track_id, "theft", "Repeated reach-and-conceal gestures")
            if items and objects:
                cache["n"] += 1
                seen = None
                # while someone is holding a taken item, look at every frame so that the
                # moment it goes into a bag is caught
                if items.watching() or cache["n"] % OBJECT_EVERY == 0:
                    cache["objects"] = seen = seen_objects = objects.detect(result.frame, t)
                for event in items.update(result.tracks, seen, t, (width, height)):
                    what = ", ".join(event.items)
                    text = {
                        "bagged": f"Put into their own {event.bag}: {what}",
                        "carried": f"Picked up and carried away: {what}",
                        "exit_zone": f"Left through the exit with: {what}",
                        "left_frame": f"Left out of view with: {what}",
                    }[event.reason]
                    report(result, event.track_id, "theft", text)

            if analysis and time.monotonic() - cache.setdefault("progress_at", 0.0) >= 1.0:
                cache["progress_at"] = time.monotonic()
                if analysis.duration_s > 0:
                    percent = min(99, int(t / analysis.duration_s * 100))
                    try:
                        client.update_video_job(analysis.job_id, progress=percent)
                    except httpx.HTTPError:
                        pass

            if vision:
                handle_vision(result, vision.update(result.tracks, result.frame, t))
            if guard:
                if items:
                    for track in result.tracks:
                        for label in items.taken_by(track.id):
                            guard.mark_carrying(track.id, label)
                known = [tr.id for tr in result.tracks if resolver and resolver.identity(tr.id)]
                clock = not analysis and in_hours(datetime.now().time(), settings.night_hours)
                night = settings.night_alert and (result.dark or clock)
                handle_intruders(result, guard.update(result.tracks, t, known, night))
                # body tracking often fails in the dark: a detected person still counts
                if night and not result.tracks and seen_objects is not None:
                    if any(o.label == PERSON_LABEL for o in seen_objects):
                        handle_intruders(result, guard.person_sighted(t))
            if payment:
                for unpaid in payment.update(result.tracks, t):
                    text = "Left through the exit without paying (products in a trolley or basket)"
                    report(result, unpaid.track_id, "theft", text)

            show_window = window is not None and not window.closed
            publish = publisher is not None and publisher.wants_frame()
            if not (show_window or publish or recorder):
                return
            image = render(result)
            banner = image
            if t < alarm["until"]:
                banner = draw_alarm(image.copy(), alarm["who"], alarm["label"])
            if recorder:
                recorder.add_frame(t, banner)
            if publish and publisher:
                publisher.submit(banner)
            if show_window:
                simulated = window.show(image)
                if simulated:
                    report(result, None, simulated, "Simulated from the preview window")

        if analysis:
            source = analysis.path
        else:
            source = str(settings.video_file) if settings.video_file else config.source
        if settings.video_file and not analysis:
            log.info("TEST MODE: analysing video file %s instead of the camera", source)
        pipeline.run(
            source,
            on_result,
            stop,
            settings.pose_model,
            settings.process_fps,
            loop_file=settings.video_loop and not analysis,
            realtime_file=not analysis,
        )
        if vision and "last" in cache:  # judge anything still unconfirmed when the video ends
            handle_vision(cache["last"], vision.flush())
        if guard and analysis and "last" in cache:
            handle_intruders(cache["last"], guard.finish(cache["last"].timestamp_s))
    finally:
        if publisher:
            publisher.close()
        if window:
            window.close()
        if vision:
            vision.close()
        if objects:
            objects.close()
        if reporter:
            reporter.close()
        if recorder:
            recorder.close()
        client.close()
