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

    zones = (ZONE, None)  # (exit zone, checkout zone) the fake camera is configured with

    def camera_config(self, camera_id):
        exit_zone, checkout_zone = FakeClient.zones
        return CameraConfig(camera_id, "Shop", "0", True, 5, 3.0, exit_zone, checkout_zone)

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


# --- paying: bag / pocket vs trolley, with exit and checkout zones -------------------------------

CHECKOUT_ZONE = "0.1,0.5,0.35,1.0"


class ScriptedVision:
    """Stands in for the vision model: emits scripted events once their time has come."""

    def __init__(self, script):
        self._script = sorted(script)  # (time, kind)

    def update(self, tracks, frame, t):
        from fg_worker.vision.scene import SceneEvent

        out = []
        while self._script and t >= self._script[0][0] and tracks:
            _, kind = self._script.pop(0)
            out.append(SceneEvent(tracks[0].id, t, "", kind))
        return out

    def flush(self):
        return []

    def close(self):
        pass


def run_shop(monkeypatch, path, script, **settings):
    """path(t) -> person x position (None = out of view). Returns the theft reports."""
    monkeypatch.setattr(FakeClient, "zones", (ZONE, CHECKOUT_ZONE))

    def fake_run(source, on_result, stop, model_path, process_fps, **kwargs):
        for step in range(round(SECONDS * 10)):
            t = step / 10
            cx = path(t)
            tracks = [] if cx is None else [person(cx, [(cx - 0.06, 0.78), (cx + 0.06, 0.78)])]
            on_result(pipeline.FrameResult(t, FRAME.copy(), tracks))

    monkeypatch.setattr(service, "ApiClient", FakeClient)
    monkeypatch.setattr(service, "build_resolver", lambda *a, **k: None)
    monkeypatch.setattr(service, "build_objects", lambda s: None)
    monkeypatch.setattr(service, "build_vision", lambda s, sync: ScriptedVision(script))
    monkeypatch.setattr(pipeline, "run", fake_run)
    options = {"payment_rules": True, "trolley_alarm": "exit", **settings}
    service.run_service(
        WorkerSettings(worker_token="x", preview=False, **options), threading.Event()
    )
    return [r for r in FakeClient.instance.reports if r["type"] == "theft"]


def walk_to_exit_without_paying(t):
    return 0.5 if t < 6 else 0.9


def pay_then_leave(t):
    if t < 3:
        return 0.5
    return 0.2 if t < 6 else 0.9  # at the checkout from 3 to 6, then out


def test_a_bag_or_pocket_without_paying_is_theft_immediately(monkeypatch):
    thefts = run_shop(monkeypatch, walk_to_exit_without_paying, [(2.0, "concealed")])
    assert len(thefts) == 1
    assert "own bag or pocket" in thefts[0]["details"]


def test_a_bag_or_pocket_after_paying_is_not_theft(monkeypatch):
    thefts = run_shop(monkeypatch, pay_then_leave, [(5.0, "concealed")])  # already at the till
    assert thefts == []


def test_a_trolley_is_fine_while_in_the_shop_and_theft_only_when_leaving_unpaid(monkeypatch):
    thefts = run_shop(monkeypatch, walk_to_exit_without_paying, [(1.0, "trolley")])
    assert len(thefts) == 1
    assert "without paying" in thefts[0]["details"]
    # and the alarm came when they reached the exit, not when they loaded the trolley
    assert FakeClient.instance.clips  # recorded like any incident


def test_a_trolley_paid_for_at_the_checkout_is_never_theft(monkeypatch):
    assert run_shop(monkeypatch, pay_then_leave, [(1.0, "trolley")]) == []


def test_trolley_can_alarm_immediately_if_configured(monkeypatch):
    thefts = run_shop(monkeypatch, lambda t: 0.5, [(1.0, "trolley")], trolley_alarm="immediate")
    assert len(thefts) == 1
    assert "trolley or basket" in thefts[0]["details"]


def test_trolley_alarm_can_be_switched_off(monkeypatch):
    assert (
        run_shop(monkeypatch, walk_to_exit_without_paying, [(1.0, "trolley")], trolley_alarm="off")
        == []
    )


def test_by_default_there_is_no_paid_exemption_bag_or_pocket_is_always_theft(monkeypatch):
    # They stood at the checkout (would count as paid), yet putting a product in their own bag
    # is still flagged because the payment rules are off by default.
    thefts = run_shop(monkeypatch, pay_then_leave, [(5.0, "concealed")], payment_rules=False)
    assert len(thefts) == 1
    assert "own bag or pocket" in thefts[0]["details"]


def test_by_default_trolleys_and_unpaid_exits_do_not_alarm(monkeypatch):
    thefts = run_shop(
        monkeypatch,
        walk_to_exit_without_paying,
        [(1.0, "trolley")],
        payment_rules=False,
        trolley_alarm="off",
    )
    assert thefts == []


# --- home security mode ------------------------------------------------------------------------


class FakeResolver:
    def __init__(self, known: bool):
        self._known = known

    def update(self, frame, tracks, t):
        pass

    def identity(self, track_id):
        from fg_worker.vision.faces import Match

        return Match(3, "Asha", 0.9) if self._known else None

    def label_faces(self, frame):
        return []


def run_home(
    monkeypatch,
    known=False,
    carrying=True,
    analysis=None,
    mode="home",
    night_hours="",
    dark=False,
    script=None,
):
    """A person carries things (per the vision check) and walks to the door."""

    class HomeClient(FakeClient):
        def camera_config(self, camera_id):
            return CameraConfig(camera_id, "Hall", "0", True, 5, 3.0, ZONE, None, mode)

    def fake_run(source, on_result, stop, model_path, process_fps, **kwargs):
        for step in range(round(SECONDS * 10)):
            t = step / 10
            cx = 0.5 if t < 6 else 0.9
            tracks = [person(cx, [(cx - 0.06, 0.78), (cx + 0.06, 0.78)])]
            on_result(pipeline.FrameResult(t, FRAME.copy(), tracks, dark))

    asked = {}

    def build_vision(settings, sync, home=False):
        asked["home"] = home
        if script is not None:
            return script
        return ScriptedVision([(2.0, "concealed")] if carrying else [])

    monkeypatch.setattr(service, "ApiClient", HomeClient)
    monkeypatch.setattr(service, "build_resolver", lambda *a, **k: FakeResolver(known))
    monkeypatch.setattr(service, "build_objects", lambda s: None)
    monkeypatch.setattr(service, "build_vision", build_vision)
    monkeypatch.setattr(pipeline, "run", fake_run)
    service.run_service(
        WorkerSettings(worker_token="x", preview=False, night_hours=night_hours),
        threading.Event(),
        analysis,
    )
    return FakeClient.instance.reports, asked


def test_home_mode_unknown_person_leaving_with_things_raises_an_intruder_alert(monkeypatch):
    reports, asked = run_home(monkeypatch)
    assert asked["home"] is True
    assert [r["type"] for r in reports] == ["intrusion"]
    assert reports[0]["details"] == (
        "Unknown person leaving through the door with: household items (vision check)"
    )
    assert reports[0]["person_id"] is None
    assert len(FakeClient.instance.clips) == 1


def test_home_mode_recognised_family_member_does_not_alarm(monkeypatch):
    reports, _ = run_home(monkeypatch, known=True)
    assert reports == []


def test_home_mode_empty_handed_visitor_does_not_alarm(monkeypatch):
    reports, _ = run_home(monkeypatch, carrying=False)
    assert reports == []


def test_uploaded_video_can_be_analysed_as_home_security(monkeypatch):
    analysis = service.Analysis(
        job_id=4, path="home.mp4", camera_id=1, duration_s=SECONDS, mode="home"
    )
    reports, asked = run_home(monkeypatch, analysis=analysis, mode="shop")  # job mode wins
    assert asked["home"] is True
    assert [r["type"] for r in reports] == ["intrusion"]
    assert reports[0]["video_job_id"] == 4
    assert reports[0]["details"].startswith("At 0:")


def test_home_vision_check_asks_about_carrying(monkeypatch):
    created = {}

    class Judge(service.OllamaJudge):
        def __init__(self, url, model, **options):
            created.update(options)
            super().__init__(url, model, **options)

        def available(self):
            return True

        def warm_up(self):
            pass

    monkeypatch.setattr(service, "OllamaJudge", Judge)
    detector = service.build_vision(WorkerSettings(worker_token="x"), sync=True, home=True)
    assert "carrying household items" in created["prompt"]
    assert (detector._target, detector._trolley) == ("BD", None)
    shop = service.build_vision(WorkerSettings(worker_token="x"), sync=True)
    assert shop._target == "D"


def test_dark_scene_unknown_person_is_reported_at_once_as_a_night_intruder(monkeypatch):
    reports, _ = run_home(monkeypatch, carrying=False, dark=True)
    assert [r["type"] for r in reports] == ["intrusion"]
    assert reports[0]["details"] == "Unknown person in the home at night"


def test_dark_scene_family_member_is_not_reported(monkeypatch):
    reports, _ = run_home(monkeypatch, known=True, carrying=False, dark=True)
    assert reports == []


def test_night_alert_can_be_switched_off(monkeypatch):
    settings_hours = "00:00-23:59"  # clock says night, but the alert is disabled below
    monkeypatch.setenv("FG_NIGHT_ALERT", "false")
    reports, _ = run_home(monkeypatch, carrying=False, dark=True, night_hours=settings_hours)
    assert reports == []


def test_covered_face_answer_from_the_vision_model_raises_the_alarm(monkeypatch):
    class MaskedVision(ScriptedVision):
        def update(self, tracks, frame, t):
            events = super().update(tracks, frame, t)
            return [type(e)(e.track_id, e.timestamp_s, "DD", e.kind) for e in events]

    reports, _ = run_home(monkeypatch, script=MaskedVision([(1.0, "concealed")]))
    assert [r["details"] for r in reports] == ["Unknown person with their face covered"]
