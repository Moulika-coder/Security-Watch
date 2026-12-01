import time

import httpx
import numpy as np
from fg_worker.types import Pose, Track
from fg_worker.vision.scene import OllamaJudge, SceneTheftDetector, crop_person

FRAME = np.zeros((480, 640, 3), dtype=np.uint8)


def track(track_id=1, height=0.5) -> Track:
    kp = np.zeros((33, 3), dtype=np.float32)
    top = 0.2
    corners = {11: (0.4, top), 12: (0.5, top), 23: (0.4, top + height), 24: (0.5, top + height)}
    for i, (x, y) in corners.items():
        kp[i] = (x, y, 0.99)
    pose = Pose(kp)
    return Track(track_id, pose, pose.bbox, age=0)


class FakeJudge:
    """Returns the scripted answers one per model call, then "A"."""

    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = 0

    def classify(self, crop):
        self.calls += 1
        return self.answers.pop(0) if self.answers else "A"


def run(detector, seconds, step=0.5, tracks=None):
    events = []
    for i in range(round(seconds / step)):
        events += detector.update(tracks or [track()], FRAME, i * step)
    return events


def detector(answers, **options):
    options.setdefault("interval_s", 2.0)
    judge = FakeJudge(answers)
    return SceneTheftDetector(judge, **options), judge


def test_crop_is_scaled_to_the_model_size():
    assert max(crop_person(FRAME, track()).shape[:2]) == 448


def test_a_confirmed_bag_answer_raises_the_alarm():
    scene, _ = detector("BDD")  # first sample B; next sample says D and the next frame agrees
    events = run(scene, 6)
    assert len(events) == 1
    assert events[0].track_id == 1
    assert events[0].answers == "DD"
    assert events[0].kind == "concealed"


def test_a_single_misread_is_not_enough():
    scene, judge = detector("DBB")  # "D" once, both follow-up frames disagree
    assert run(scene, 2) == []
    assert judge.calls == 3  # it double-checked before dismissing it


def test_two_out_of_three_frames_is_enough():
    scene, _ = detector("DBD")
    assert len(run(scene, 2)) == 1


def test_stops_asking_as_soon_as_the_outcome_is_decided():
    scene, judge = detector("DD")
    run(scene, 1.5)
    assert judge.calls == 2  # confirmed on the second frame, the third is not needed


def test_ordinary_browsing_costs_one_call_per_sample_and_never_alarms():
    scene, judge = detector("BCBAB")
    assert run(scene, 10) == []
    assert judge.calls == 5  # one per 2 s sample over 10 s


def test_confirmation_can_be_turned_off():
    scene, _ = detector("D", hits_needed=1)
    assert len(run(scene, 2)) == 1


def test_one_alert_then_quiet_for_the_cooldown():
    scene, _ = detector("D" * 40, cooldown_s=60)
    assert len(run(scene, 10)) == 1


def test_tiny_people_are_skipped():
    scene, judge = detector("")
    run(scene, 10, tracks=[track(1), track(2, height=0.05)])
    assert judge.calls == 5  # person 1 only


def test_no_answer_from_the_model_is_ignored():
    scene, _ = detector([None, "D", "D"])
    assert len(run(scene, 4)) == 1


def test_a_person_who_leaves_after_one_frame_cannot_be_confirmed():
    scene, judge = detector("D")
    assert scene.update([track()], FRAME, 0.0) == []
    events = []
    for i in range(1, 10):
        events += scene.update([], FRAME, i * 0.5)  # gone
    assert events == []
    assert judge.calls == 1


def test_unfinished_bursts_are_judged_when_the_video_ends():
    scene, _ = detector("DD")
    scene.update([track()], FRAME, 0.0)
    scene.update([track()], FRAME, 0.5)  # two frames captured, video stops here
    assert len(scene.flush()) == 1


def test_trolley_is_reported_separately_without_confirmation():
    scene, judge = detector("CE")
    events = run(scene, 4)
    assert [e.kind for e in events] == ["trolley"]
    assert judge.calls == 2


def test_background_mode_delivers_verdicts_without_blocking():
    class SlowJudge:
        def classify(self, crop):
            time.sleep(0.2)
            return "D"

    scene = SceneTheftDetector(SlowJudge(), interval_s=0.5, sync=False)
    started = time.monotonic()
    for i in range(3):
        assert scene.update([track()], FRAME, i * 0.5) == []
    assert time.monotonic() - started < 0.15  # did not wait for the model
    events = []
    deadline = time.monotonic() + 3
    while not events and time.monotonic() < deadline:
        time.sleep(0.05)
        events += scene.update([track()], FRAME, 1.5)
    scene.close()
    assert len(events) == 1


def test_ollama_judge_parses_answers_and_checks_the_model_is_installed():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/tags":
            return httpx.Response(200, json={"models": [{"name": "gemma3:latest"}]})
        assert request.url.path == "/api/generate"
        return httpx.Response(200, json={"response": "D"})

    judge = OllamaJudge("http://ollama.test", "gemma3:latest")
    judge._http = httpx.Client(transport=httpx.MockTransport(handler))
    assert judge.available()
    assert judge.classify(np.zeros((50, 50, 3), np.uint8)) == "D"
    other = OllamaJudge("http://ollama.test", "llava:7b")
    other._http = judge._http
    assert not other.available()


def test_ollama_judge_survives_the_server_being_down():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    judge = OllamaJudge("http://ollama.test", "gemma3:latest")
    judge._http = httpx.Client(transport=httpx.MockTransport(handler))
    assert not judge.available()
    assert judge.classify(np.zeros((50, 50, 3), np.uint8)) is None
