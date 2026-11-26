import time

import httpx
import numpy as np
from fg_worker.types import Pose, Track
from fg_worker.vision.scene import OllamaJudge, SceneTheftDetector, crop_person

FRAME = np.zeros((480, 640, 3), dtype=np.uint8)


def track(track_id=1, height=0.5) -> Track:
    kp = np.zeros((33, 3), dtype=np.float32)
    top = 0.2
    for i, (x, y) in {
        11: (0.4, top),
        12: (0.5, top),
        23: (0.4, top + height),
        24: (0.5, top + height),
    }.items():
        kp[i] = (x, y, 0.99)
    pose = Pose(kp)
    return Track(track_id, pose, pose.bbox, age=0)


class FakeJudge:
    def __init__(self, answers):
        self.answers = list(answers)
        self.calls = 0

    def classify(self, crop):
        self.calls += 1
        return self.answers.pop(0) if self.answers else "A"


def run(detector, seconds, step=0.5, tracks=None):
    events, t = [], 0.0
    while t < seconds:
        events += detector.update(tracks or [track()], FRAME, t)
        t += step
    return events


def test_crop_is_scaled_to_the_model_size():
    crop = crop_person(FRAME, track())
    assert max(crop.shape[:2]) == 448


def test_alarm_when_the_model_says_putting_into_own_bag():
    judge = FakeJudge("BBCD")
    events = run(SceneTheftDetector(judge, interval_s=1.0), 10)
    assert len(events) == 1
    assert events[0].track_id == 1
    assert events[0].answers == "BBCD"


def test_ordinary_browsing_never_alarms():
    events = run(SceneTheftDetector(FakeJudge("BBCBBEAB"), interval_s=1.0), 10)
    # carrying things and using a trolley are normal: no concealment alarm
    assert [e for e in events if e.kind == "concealed"] == []


def test_more_hits_can_be_required_to_cut_false_alarms():
    single = run(SceneTheftDetector(FakeJudge("BDBB"), interval_s=1.0, hits_needed=2), 10)
    assert single == []
    repeated = run(SceneTheftDetector(FakeJudge("BDBD"), interval_s=1.0, hits_needed=2), 10)
    assert len(repeated) == 1


def test_hits_far_apart_do_not_add_up():
    detector = SceneTheftDetector(
        FakeJudge("DAAAAAAAAAAAAAAAAD"), interval_s=1.0, hits_needed=2, window_s=5
    )
    assert run(detector, 20) == []


def test_one_alert_then_quiet_for_the_cooldown():
    events = run(SceneTheftDetector(FakeJudge("DDDDDDDD"), interval_s=1.0, cooldown_s=60), 10)
    assert len(events) == 1


def test_people_are_sampled_at_the_interval_and_small_ones_skipped():
    judge = FakeJudge([])
    detector = SceneTheftDetector(judge, interval_s=2.0)
    run(detector, 10, tracks=[track(1), track(2, height=0.05)])  # person 2 is tiny
    assert judge.calls == 5  # person 1 only, once every 2 s over 10 s


def test_no_answer_from_the_model_is_ignored():
    judge = FakeJudge([None, None, "D"])
    events = run(SceneTheftDetector(judge, interval_s=1.0), 5)
    assert len(events) == 1


def test_background_mode_delivers_answers_without_blocking():
    class SlowJudge:
        def classify(self, crop):
            time.sleep(0.2)
            return "D"

    detector = SceneTheftDetector(SlowJudge(), interval_s=0.5, sync=False)
    started = time.monotonic()
    first = detector.update([track()], FRAME, 0.0)
    assert time.monotonic() - started < 0.15  # did not wait for the model
    assert first == []
    events = []
    deadline = time.monotonic() + 3
    while not events and time.monotonic() < deadline:
        time.sleep(0.05)
        events += detector.update([track()], FRAME, 1.0)
    detector.close()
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


def test_putting_products_in_a_trolley_is_reported_separately_not_as_concealment():
    events = run(SceneTheftDetector(FakeJudge("BCEE"), interval_s=1.0), 10)
    assert [e.kind for e in events] == ["trolley"]  # once, then quiet for the cooldown


def test_bag_pocket_and_trolley_answers_are_both_recognised_for_one_person():
    events = run(SceneTheftDetector(FakeJudge("EAAD"), interval_s=1.0), 10)
    assert [e.kind for e in events] == ["trolley", "concealed"]
