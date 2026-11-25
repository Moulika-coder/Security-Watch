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

    def camera_config(self, camera_id):
        return CameraConfig(camera_id, "Shop", "0", True, 5, 3.0, ZONE)

    def face_gallery(self):
        raise AssertionError("face recognition is switched off in this test")

    def report_fall(
        self, camera_id, detected_at, jpeg, person_id=None, incident_type="fall", details=""
    ):
        assert isinstance(detected_at, datetime) and jpeg.startswith(b"\xff\xd8")
        self.reports.append({"type": incident_type, "details": details, "person_id": person_id})
        return 7

    def upload_clip(self, incident_id, webm):
        self.clips.append((incident_id, webm))

    def push_frame(self, camera_id, jpeg):
        return False

    def close(self):
        pass


def install_fakes(monkeypatch):
    def fake_run(source, on_result, stop, model_path, process_fps, loop_file=False):
        for step in range(round(SECONDS * 10)):
            t = step / 10
            cx, wrists, _ = scene(t)
            on_result(pipeline.FrameResult(t, FRAME.copy(), [person(cx, wrists)]))

    monkeypatch.setattr(service, "ApiClient", FakeClient)
    monkeypatch.setattr(service, "build_resolver", lambda *a, **k: None)
    monkeypatch.setattr(service, "build_objects", lambda settings: FakeObjects())
    monkeypatch.setattr(pipeline, "run", fake_run)


def test_alarm_fires_automatically_when_an_item_is_picked_up_and_carried_away(monkeypatch):
    install_fakes(monkeypatch)
    service.run_service(WorkerSettings(worker_token="x", preview=False), threading.Event())

    client = FakeClient.instance
    thefts = [r for r in client.reports if r["type"] == "theft"]
    assert len(thefts) == 1  # once, even though the person later reaches the exit too
    assert thefts[0]["details"] == "Picked up and carried away: bottle"
    assert len(client.clips) == 1


def test_taking_an_item_out_through_the_exit_is_reported_with_a_video_clip(monkeypatch):
    install_fakes(monkeypatch)

    settings = WorkerSettings(
        worker_token="x", preview=False, record_clips=True, theft_carry_alarm_seconds=0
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
