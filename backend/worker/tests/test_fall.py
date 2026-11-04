import math

import numpy as np
from fg_worker.types import Pose, Track
from fg_worker.vision.fall import FallDetector, thresholds_for

FPS = 10
FRAME = (1000, 1000)  # square so normalised and pixel units match
LENGTH = 0.3  # torso length


def make_track(cx: float, cy: float, angle_deg: float, track_id: int = 1) -> Track:
    """A person whose torso is centred at (cx, cy) tilted angle_deg from vertical."""
    a = math.radians(angle_deg)
    ox, oy = LENGTH / 2 * math.sin(a), LENGTH / 2 * math.cos(a)
    kp = np.zeros((33, 3), dtype=np.float32)
    kp[11] = (cx - ox - 0.02, cy - oy, 0.99)
    kp[12] = (cx - ox + 0.02, cy - oy, 0.99)
    kp[23] = (cx + ox - 0.02, cy + oy, 0.99)
    kp[24] = (cx + ox + 0.02, cy + oy, 0.99)
    pose = Pose(kp)
    bbox = pose.bbox
    assert bbox is not None
    return Track(track_id, pose, bbox, age=0)


def lerp(a: float, b: float, f: float) -> float:
    return a + (b - a) * f


def run(frames, detector=None):
    """frames: iterable of (t_seconds, cx, cy, angle). Returns confirmed fall events."""
    detector = detector or FallDetector(sensitivity=5, hold_seconds=3.0)
    events = []
    for t, cx, cy, angle in frames:
        events += detector.update([make_track(cx, cy, angle)], t, FRAME)
    return events


def standing(t0: float, seconds: float):
    return [(t0 + i / FPS, 0.5, 0.5, 0.0) for i in range(int(seconds * FPS))]


def drop(t0: float, seconds: float):
    """Transition from standing to lying over `seconds`; ends at t0 + seconds."""
    n = max(int(seconds * FPS), 1)
    return [
        (t0 + i / FPS, 0.5, lerp(0.5, 0.8, i / n), lerp(0.0, 90.0, i / n)) for i in range(1, n + 1)
    ]


def lying(t0: float, seconds: float):
    return [(t0 + i / FPS, 0.5, 0.8, 90.0) for i in range(int(seconds * FPS))]


def test_standing_person_never_triggers():
    assert run(standing(0, 20)) == []


def test_sudden_fall_then_staying_down_triggers_once():
    frames = standing(0, 3) + drop(3, 0.5) + lying(3.5, 8)
    events = run(frames)
    assert len(events) == 1
    assert events[0].track_id == 1
    assert 6.4 <= events[0].timestamp_s <= 7.0  # ~hold_seconds after the fall began


def test_no_alarm_before_hold_time_elapses():
    assert run(standing(0, 3) + drop(3, 0.5) + lying(3.5, 2.0)) == []


def test_person_who_gets_up_quickly_does_not_trigger():
    frames = standing(0, 3) + drop(3, 0.5) + lying(3.5, 1.5) + standing(5.0, 5)
    assert run(frames) == []


def test_slow_deliberate_lying_down_does_not_trigger():
    assert run(standing(0, 3) + drop(3, 8) + lying(11, 10)) == []


def test_sitting_or_bending_does_not_trigger():
    bend = [(i / FPS, 0.5, 0.55, 30.0) for i in range(80)]
    assert run(standing(0, 2) + [(t + 2, x, y, a) for t, x, y, a in bend]) == []


def test_already_lying_when_first_seen_does_not_trigger():
    assert run(lying(0, 10)) == []


def test_pose_flicker_while_down_still_triggers():
    frames = standing(0, 3) + drop(3, 0.5)
    down = lying(3.5, 8)
    flicker = {i for i in range(5, 70, 11)}
    frames += [(t, x, 0.55, 20.0) if i in flicker else (t, x, y, a)
               for i, (t, x, y, a) in enumerate(down)]  # fmt: skip
    assert len(run(frames)) == 1


def test_rearms_after_person_stands_again():
    frames = (
        standing(0, 3) + drop(3, 0.5) + lying(3.5, 4)  # first fall (fires)
        + standing(8.0, 3)  # gets up, stays upright > re-arm time
        + drop(11, 0.5) + lying(11.5, 4)  # second fall
    )  # fmt: skip
    assert len(run(frames)) == 2


def test_stays_silent_after_firing_while_still_down():
    assert len(run(standing(0, 3) + drop(3, 0.5) + lying(3.5, 30))) == 1


def test_people_are_tracked_independently():
    det = FallDetector(sensitivity=5, hold_seconds=3.0)
    events = []
    for t, cx, cy, angle in standing(0, 3) + drop(3, 0.5) + lying(3.5, 5):
        faller = make_track(cx, cy, angle, track_id=1)
        bystander = make_track(0.1, 0.5, 0.0, track_id=2)
        events += det.update([faller, bystander], t, FRAME)
    assert [e.track_id for e in events] == [1]


def test_box_shape_fallback_when_torso_joints_hidden():
    kp = np.zeros((33, 3), dtype=np.float32)

    def track(x1, y1, x2, y2):
        for i, (x, y) in enumerate([(x1, y1), (x2, y1), (x1, y2), (x2, y2)]):
            kp[i] = (x, y, 0.99)  # head-area keypoints only; no shoulders/hips
        pose = Pose(kp.copy())
        return Track(1, pose, pose.bbox, 0)

    det = FallDetector(sensitivity=5, hold_seconds=1.0)
    events = []
    for i in range(30):  # tall box (standing)
        events += det.update([track(0.4, 0.2, 0.6, 0.8)], i / FPS, FRAME)
    for i in range(5):  # sudden wide, low box (fallen)
        events += det.update([track(0.2, 0.7, 0.8, 0.9)], 3 + i / FPS, FRAME)
    for i in range(20):
        events += det.update([track(0.2, 0.7, 0.8, 0.9)], 3.5 + i / FPS, FRAME)
    assert len(events) == 1


def test_sensitivity_changes_thresholds():
    low, high = thresholds_for(1), thresholds_for(10)
    assert low.drop_speed > high.drop_speed
    assert low.horizontal_angle > high.horizontal_angle
    assert thresholds_for(99) == high and thresholds_for(-5) == low
