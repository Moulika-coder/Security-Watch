import numpy as np
from fg_worker.types import Pose, Track
from fg_worker.vision.theft import TheftDetector, required_repeats

FPS = 10
FRAME = (1000, 1000)
# Standing person: shoulders y=0.35, hips y=0.65 (torso length 0.3), centred at x=0.5.
SHOULDER_Y, HIP_Y, CX = 0.35, 0.65, 0.5

# Wrist positions (x, y) relative to the frame.
POCKET = (0.5, 0.60)  # at the waist, inside hip width
REACH = (0.85, 0.40)  # arm stretched out sideways, > 1 torso length from the torso centre
HANGING = (0.62, 0.78)  # arms hanging naturally at the sides
NONE = None  # wrist not visible


def make_track(left_wrist, right_wrist=HANGING, track_id=1) -> Track:
    kp = np.zeros((33, 3), dtype=np.float32)
    kp[11] = (CX - 0.08, SHOULDER_Y, 0.99)
    kp[12] = (CX + 0.08, SHOULDER_Y, 0.99)
    kp[23] = (CX - 0.06, HIP_Y, 0.99)
    kp[24] = (CX + 0.06, HIP_Y, 0.99)
    for index, wrist in ((15, left_wrist), (16, right_wrist)):
        if wrist is not None:
            kp[index] = (wrist[0], wrist[1], 0.99)
    pose = Pose(kp)
    bbox = pose.bbox
    assert bbox is not None
    return Track(track_id, pose, bbox, age=0)


def run(detector, script, start=0.0):
    """script: list of (seconds, left_wrist_position). Returns (events, end_time)."""
    events, t = [], start
    for seconds, wrist in script:
        for _ in range(int(seconds * FPS)):
            events += detector.update([make_track(wrist)], t, FRAME)
            t += 1 / FPS
    return events, t


def one_take(hold=1.5):
    """Reach out, then hide the hand at the waist for `hold` seconds, then relax."""
    return [(0.5, HANGING), (0.5, REACH), (hold, POCKET), (0.5, HANGING)]


def test_hanging_arms_never_trigger():
    events, _ = run(TheftDetector(5), [(20, HANGING)])
    assert events == []


def test_hand_resting_in_pocket_without_reaching_never_triggers():
    events, _ = run(TheftDetector(5), [(1, HANGING), (30, POCKET)])
    assert events == []


def test_single_reach_and_conceal_is_not_enough_at_default_sensitivity():
    events, _ = run(TheftDetector(5), one_take())
    assert events == []


def test_repeated_reach_and_conceal_raises_one_alert():
    script = one_take() * 3
    events, _ = run(TheftDetector(5), script)
    assert len(events) == 1
    assert events[0].track_id == 1


def test_brief_touch_of_the_waist_is_ignored():
    events, _ = run(TheftDetector(10), [(0.5, REACH), (0.5, POCKET), (0.5, HANGING)] * 4)
    assert events == []


def test_hand_vanishing_into_clothing_still_counts():
    take = [(0.5, HANGING), (0.5, REACH), (0.6, POCKET), (1.0, NONE), (0.5, HANGING)]
    events, _ = run(TheftDetector(10), take)
    assert len(events) == 1


def test_cooldown_prevents_alert_spam():
    detector = TheftDetector(10)  # one take is enough
    events, t = run(detector, one_take() * 4)
    assert len(events) == 1  # 4 takes in ~14 s, all inside the 30 s cooldown
    later, _ = run(detector, [(30, HANGING)] + one_take(), start=t)
    assert len(later) == 1


def test_repeats_must_fall_inside_the_window():
    detector = TheftDetector(5)
    events, t = run(detector, one_take())
    more, _ = run(detector, [(70, HANGING)] + one_take() * 2, start=t)  # first take expired
    assert events + more == []


def test_sensitivity_controls_repeats_needed():
    assert required_repeats(1) > required_repeats(5) > required_repeats(10) == 1
