"""Night-time home security: dark footage, intruders, covered faces."""

import threading
from datetime import time

import numpy as np
from fg_worker import pipeline
from fg_worker.vision import lowlight
from fg_worker.vision.home import UNSEEN_TRACK, HomeGuard
from test_items import person

HANGING = lambda cx: [(cx - 0.06, 0.78), (cx + 0.06, 0.78)]  # noqa: E731


def dark_frame() -> np.ndarray:
    frame = np.full((120, 160, 3), 12, np.uint8)
    frame[40:80, 60:100] = 30  # a dim shape
    return frame


def test_dark_frames_are_detected_and_brightened():
    dark = dark_frame()
    assert lowlight.brightness(dark) < lowlight.DARK_BRIGHTNESS
    better = lowlight.enhance(dark)
    assert better.shape == dark.shape
    assert lowlight.brightness(better) > lowlight.brightness(dark) * 2
    # the dim shape stands out more than before
    assert int(better[60, 80, 0]) - int(better[5, 5, 0]) > 30 - 12


def test_daylight_is_not_considered_dark():
    assert lowlight.brightness(np.full((100, 100, 3), 140, np.uint8)) > lowlight.DARK_BRIGHTNESS


def test_night_hours_wrap_past_midnight():
    night = "22:00-06:00"
    assert lowlight.in_hours(time(23, 30), night)
    assert lowlight.in_hours(time(2, 0), night)
    assert not lowlight.in_hours(time(6, 0), night)
    assert not lowlight.in_hours(time(14, 0), night)
    assert lowlight.in_hours(time(13, 0), "12:00-14:00")
    assert not lowlight.in_hours(time(2, 0), "")


def test_body_tracking_gets_the_brightened_picture_only_when_nearly_black(monkeypatch):
    given = []

    class SpyPose:
        def __init__(self, *args):
            pass

        def detect(self, frame, ts):
            given.append(lowlight.brightness(frame))
            return []

        def close(self):
            pass

    nearly_black = np.full((90, 120, 3), 5, np.uint8)
    dim = np.full((90, 120, 3), 25, np.uint8)
    monkeypatch.setattr(pipeline, "PoseDetector", SpyPose)
    monkeypatch.setattr(
        pipeline.capture, "frames", lambda *a, **k: iter([(0.0, nearly_black), (1.0, dim)])
    )
    seen = []
    pipeline.run("x", seen.append, threading.Event())
    assert given[0] > 20  # brightened for the nearly black frame
    assert abs(given[1] - 25) < 1  # original for the merely dim one
    assert all(r.dark and lowlight.brightness(r.frame) > 40 for r in seen)


def test_pipeline_flags_dark_frames_and_hands_on_the_brightened_picture(monkeypatch):
    class NoPose:
        def __init__(self, *args):
            pass

        def detect(self, frame, ts):
            return []

        def close(self):
            pass

    frames = [(0.0, dark_frame()), (1.0, np.full((120, 160, 3), 150, np.uint8))]
    monkeypatch.setattr(pipeline, "PoseDetector", NoPose)
    monkeypatch.setattr(pipeline.capture, "frames", lambda *a, **k: iter(frames))
    seen = []
    pipeline.run("x", seen.append, threading.Event())
    assert [r.dark for r in seen] == [True, False]
    assert lowlight.brightness(seen[0].frame) > lowlight.brightness(dark_frame())


class Night:
    def __init__(self, **options):
        self.guard = HomeGuard(None, edge_only=True, **options)
        self.t = 0.0
        self.events = []

    def stay(self, seconds, cx=0.5, known=False, night=True, track_id=1):
        for _ in range(round(seconds / 0.1)):
            tracks = [] if cx is None else [person(cx, HANGING(cx), track_id)]
            ids = [track_id] if known else []
            self.events += self.guard.update(tracks, self.t, ids, night)
            self.t += 0.1


def test_unknown_person_at_night_alarms_after_a_moment_without_taking_anything():
    house = Night()
    house.stay(1.5)
    assert house.events == []  # face recognition gets a chance first
    house.stay(1.0)
    assert [e.reason for e in house.events] == ["night"]
    house.stay(10)
    assert len(house.events) == 1


def test_a_recognised_household_member_at_night_is_ignored():
    house = Night()
    house.stay(1.0, known=True)
    house.stay(10)  # even if the face is lost afterwards
    assert house.events == []


def test_daytime_presence_alone_is_not_an_alarm():
    house = Night()
    house.stay(10, night=False)
    assert house.events == []


def test_tracking_hiccups_do_not_send_a_stream_of_night_alerts():
    house = Night(urgent_cooldown_s=300)
    house.stay(3, track_id=1)
    house.stay(3, track_id=2)  # same intruder, re-numbered by the tracker
    house.stay(3, track_id=3)
    assert len(house.events) == 1


def test_covered_face_alarms_day_or_night_even_without_items():
    house = Night()
    house.guard.mark_masked(1)
    house.stay(0.3, night=False)
    assert [e.reason for e in house.events] == ["masked"]


def test_covered_face_of_a_recognised_person_is_ignored():
    house = Night()
    house.stay(0.5, known=True, night=False)
    house.guard.mark_masked(1)
    house.stay(1.0, night=False)
    assert house.events == []


def test_person_detected_in_the_dark_without_body_tracking_still_alarms():
    guard = HomeGuard()
    events = []
    for i in range(12):
        events += guard.person_sighted(i * 0.3)
    assert [(e.track_id, e.reason) for e in events] == [(UNSEEN_TRACK, "night")]


def test_a_single_flicker_detection_in_the_dark_is_ignored():
    guard = HomeGuard()
    events = []
    for t in (0.0, 5.0, 10.0, 15.0):  # isolated detections far apart
        events += guard.person_sighted(t)
    assert events == []
