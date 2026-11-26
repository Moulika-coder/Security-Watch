"""Run the real worker service on a scripted scene: someone takes a bottle and leaves."""

import threading
from datetime import datetime

import numpy as np
from fg_worker import pipeline, service
from fg_worker.api_client import CameraConfig
from fg_worker.config import WorkerSettings
from fg_worker.recorder import WEBM_MAGIC
from fg_worker.vision.objects import DetectedObject
from test_items import DISPLAY, person

ZONE = "0.8,0.5,1.0,1.0"
FRAME = np.zeros((480, 640, 3), dtype=np.uint8)
SECONDS = 16.0


def scene(t: float):
    """Person and bottle positions at time t (seconds)."""
    if t < 3.5:  # bottle on the shelf, person standing by
        return 0.5, [(0.44, 0.78), (0.56, 0.78)], DISPLAY
    if t < 4.1:  # hand reaches the bottle
        return 0.5, [(0.3, 0.55), (0.56, 0.78)], DISPLAY
    if t < 5.6:  # carries it away from the shelf
        f = (t - 4.1) / 1.5
        hand = (0.3 + 0.15 * f, 0.55 + 0.05 * f)
        return 0.5, [hand, (0.56, 0.78)], (0.2 + 0.23 * f, 0.55 + 0.05 * f)
    if t < 8.5:  # keeps holding it, still inside the shop
        return 0.5, [(0.45, 0.6), (0.56, 0.78)], (0.43, 0.6)
    return 0.9, [(0.85, 0.6), (0.96, 0.78)], (0.88, 0.6)  # walks into the exit zone


class FakeObjects:
    def __init__(self):
        self.t = 0.0

    def detect(self, frame, t):
        _, _, (x, y) = scene(t)
        return [DetectedObject("bottle", 0.9, x - 0.02, y - 0.04, x + 0.02, y + 0.04)]

    def close(self):
        pass


class FakeClient:
    instance = None

    def __init__(self, *args, **kwargs):
        FakeClient.instance = self
        self.reports: list[dict] = []
        self.clips: list[tuple[int, bytes]] = []
        self.job_updates: list[tuple] = []

    def camera_config(self, camera_id):
        return CameraConfig(camera_id, "Shop", "0", True, 5, 3.0, ZONE)

    def face_gallery(self):
        raise AssertionError("face recognition is switched off in this test")

    def report_fall(
        self,
        camera_id,
        detected_at,
        jpeg,
        person_id=None,
        incident_type="fall",
        details="",
        video_job_id=None,
    ):
        assert isinstance(detected_at, datetime) and jpeg.startswith(b"\xff\xd8")
        self.reports.append(
            {
                "type": incident_type,
                "details": details,
                "person_id": person_id,
                "video_job_id": video_job_id,
            }
        )
        return 7

    def upload_clip(self, incident_id, webm):
        self.clips.append((incident_id, webm))

    def push_frame(self, camera_id, jpeg):
        FakeClient.pushed = getattr(FakeClient, "pushed", 0) + 1
        return False

    def update_video_job(self, job_id, status=None, progress=None, error=None):
        self.job_updates.append((job_id, status, progress, error))

    def close(self):
        pass


def install_fakes(monkeypatch):
    def fake_run(
        source, on_result, stop, model_path, process_fps, loop_file=False, realtime_file=True
    ):
        fake_run.calls.append({"source": source, "realtime_file": realtime_file})
        for step in range(round(SECONDS * 10)):
            t = step / 10
            cx, wrists, _ = scene(t)
            on_result(pipeline.FrameResult(t, FRAME.copy(), [person(cx, wrists)]))

    fake_run.calls = []
    monkeypatch.setattr(service, "ApiClient", FakeClient)
    FakeClient.run_calls = fake_run.calls
    monkeypatch.setattr(service, "build_resolver", lambda *a, **k: None)
    monkeypatch.setattr(service, "build_objects", lambda settings: FakeObjects())
    monkeypatch.setattr(service, "build_vision", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "run", fake_run)


def test_alarm_fires_automatically_when_an_item_is_picked_up_and_carried_away(monkeypatch):
    install_fakes(monkeypatch)
    settings = WorkerSettings(worker_token="x", preview=False, theft_triggers="carry")
    service.run_service(settings, threading.Event())

    client = FakeClient.instance
    thefts = [r for r in client.reports if r["type"] == "theft"]
    assert len(thefts) == 1  # once, even though the person later reaches the exit too
    assert thefts[0]["details"] == "Picked up and carried away: bottle"
    assert len(client.clips) == 1


def test_taking_an_item_out_through_the_exit_is_reported_with_a_video_clip(monkeypatch):
    install_fakes(monkeypatch)

    settings = WorkerSettings(
        worker_token="x", preview=False, record_clips=True, theft_triggers="exit"
    )
    service.run_service(settings, threading.Event())

    client = FakeClient.instance
    thefts = [r for r in client.reports if r["type"] == "theft"]
    assert len(thefts) == 1
    assert "bottle" in thefts[0]["details"]
    assert "through the exit" in thefts[0]["details"]
    assert thefts[0]["person_id"] is None  # nobody enrolled, so the person is unidentified
    assert len(client.clips) == 1
    incident_id, data = client.clips[0]
    assert incident_id == 7
    assert data.startswith(WEBM_MAGIC)


def test_analysing_an_uploaded_video_files_incidents_under_the_job(monkeypatch):
    install_fakes(monkeypatch)
    FakeClient.pushed = 0
    analysis = service.Analysis(job_id=5, path="uploaded.mp4", camera_id=1, duration_s=SECONDS)
    settings = WorkerSettings(worker_token="x", theft_triggers="carry")
    service.run_service(settings, threading.Event(), analysis)

    client = FakeClient.instance
    thefts = [r for r in client.reports if r["type"] == "theft"]
    assert len(thefts) == 1
    assert thefts[0]["video_job_id"] == 5
    assert thefts[0]["details"].startswith("At 0:0")  # when it happened in the video
    assert thefts[0]["details"].endswith("Picked up and carried away: bottle")
    assert len(client.clips) == 1  # the clip is recorded in video time, not wall time
    assert FakeClient.run_calls[-1] == {"source": "uploaded.mp4", "realtime_file": False}
    assert FakeClient.pushed == 0  # nothing is streamed to the live camera panel
    assert all(update[0] == 5 for update in client.job_updates)
    assert client.job_updates  # progress was reported (the first report is 0%)


def test_analyze_command_marks_the_job_done_or_failed(monkeypatch, tmp_path):
    import argparse

    from fg_worker import __main__ as cli

    video = tmp_path / "clip.mp4"
    video.write_bytes(b"x")
    monkeypatch.setattr(cli, "ApiClient", FakeClient)
    monkeypatch.setattr(cli.capture, "video_duration", lambda path: 10.0)
    args = argparse.Namespace(video=video, job=9, camera=2)
    settings = WorkerSettings(worker_token="x")

    monkeypatch.setattr(cli.service, "run_service", lambda *a, **k: None)
    assert cli._analyze(args, settings, threading.Event()) == 0
    assert FakeClient.instance.job_updates == [
        (9, "running", 0, None),
        (9, "done", 100, None),
    ]

    def explode(*a, **k):
        raise RuntimeError("pose model missing")

    monkeypatch.setattr(cli.service, "run_service", explode)
    assert cli._analyze(args, settings, threading.Event()) == 1
    status, error = FakeClient.instance.job_updates[-1][1], FakeClient.instance.job_updates[-1][3]
    assert status == "failed"
    assert "pose model missing" in error


BAG_AT = (0.57, 0.62)


def bagging_scene(t: float):
    """Takes the bottle (as in `scene`), then hides it in their own handbag from t=8 on."""
    if t < 8.0:
        cx, wrists, item = scene(t)
        return cx, wrists, item
    f = min((t - 8.0) / 1.0, 1.0)
    hand = (0.45 + (BAG_AT[0] - 0.45) * f, 0.6 + (BAG_AT[1] - 0.6) * f)
    item = (0.43 + (0.56 - 0.43) * f, 0.6 + (0.62 - 0.6) * f)
    return 0.5, [hand, (0.56, 0.78)], item if t < 9.0 else None  # hidden by the bag from t=9


class BaggingObjects(FakeObjects):
    def detect(self, frame, t):
        found = []
        _, _, item = bagging_scene(t)
        if item is not None:
            x, y = item
            found.append(DetectedObject("bottle", 0.9, x - 0.02, y - 0.04, x + 0.02, y + 0.04))
        x, y = BAG_AT
        found.append(DetectedObject("handbag", 0.9, x - 0.05, y - 0.05, x + 0.05, y + 0.05))
        return found


def run_bagging(monkeypatch, objects_cls, **settings):
    def fake_run(source, on_result, stop, model_path, process_fps, **kwargs):
        for step in range(round(SECONDS * 10)):
            t = step / 10
            cx, wrists, _ = bagging_scene(t)
            on_result(pipeline.FrameResult(t, FRAME.copy(), [person(cx, wrists)]))

    monkeypatch.setattr(service, "ApiClient", FakeClient)
    monkeypatch.setattr(service, "build_resolver", lambda *a, **k: None)
    monkeypatch.setattr(service, "build_objects", lambda s: objects_cls())
    monkeypatch.setattr(service, "build_vision", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "run", fake_run)
    service.run_service(
        WorkerSettings(worker_token="x", preview=False, **settings), threading.Event()
    )
    return FakeClient.instance


def test_default_settings_alarm_when_an_item_goes_into_the_persons_own_bag(monkeypatch):
    client = run_bagging(monkeypatch, BaggingObjects)
    thefts = [r for r in client.reports if r["type"] == "theft"]
    assert len(thefts) == 1
    assert thefts[0]["details"] == "Put into their own handbag: bottle"
    assert len(client.clips) == 1


def test_default_settings_do_not_alarm_just_for_carrying_an_item_around(monkeypatch):
    class NoBagObjects(BaggingObjects):
        def detect(self, frame, t):
            return [o for o in super().detect(frame, t) if o.label != "handbag"]

    client = run_bagging(monkeypatch, NoBagObjects)  # same behaviour, but into a cart (no bag)
    assert [r for r in client.reports if r["type"] == "theft"] == []


def test_vision_check_raises_a_theft_alarm_even_when_no_object_is_recognised(monkeypatch):
    """The object detector sees nothing (snacks, unseen handbag) but the vision model does."""
    from fg_worker.vision.scene import SceneTheftDetector

    class NothingRecognised(FakeObjects):
        def detect(self, frame, t):
            return []

    class Judge:
        def classify(self, crop):
            return "D"

    install_fakes(monkeypatch)
    monkeypatch.setattr(service, "build_objects", lambda s: NothingRecognised())
    monkeypatch.setattr(
        service,
        "build_vision",
        lambda settings, sync: SceneTheftDetector(Judge(), interval_s=2.0, sync=True),
    )
    service.run_service(WorkerSettings(worker_token="x", preview=False), threading.Event())

    client = FakeClient.instance
    thefts = [r for r in client.reports if r["type"] == "theft"]
    assert len(thefts) == 1  # one alarm, then quiet for the cooldown
    assert "vision check" in thefts[0]["details"]
    assert len(client.clips) == 1


def test_build_vision_is_skipped_when_ollama_or_the_model_is_missing(monkeypatch):
    class NoOllama(service.OllamaJudge):
        def available(self):
            return False

    monkeypatch.setattr(service, "OllamaJudge", NoOllama)
    assert service.build_vision(WorkerSettings(worker_token="x"), sync=True) is None
    assert service.build_vision(WorkerSettings(worker_token="x", vision_theft=False), True) is None
