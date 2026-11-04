import numpy as np
from fg_worker.types import Pose
from fg_worker.vision.tracker import IoUTracker


def make_pose(x1: float, y1: float, x2: float, y2: float) -> Pose:
    """A pose whose visible keypoints span the given box."""
    kp = np.zeros((33, 3), dtype=np.float32)
    corners = [(x1, y1), (x2, y1), (x1, y2), (x2, y2), (x1, y1), (x2, y2)]
    for i, (x, y) in enumerate(corners):
        kp[i] = (x, y, 0.99)
    return Pose(kp)


def test_pose_with_too_few_visible_keypoints_has_no_bbox():
    assert Pose(np.zeros((33, 3), dtype=np.float32)).bbox is None


def test_bbox_ignores_keypoints_outside_the_frame():
    pose = make_pose(0.2, 0.2, 0.6, 0.6)
    pose.keypoints[4] = (0.4, 1.4, 0.99)  # extrapolated below the frame edge
    box = pose.bbox
    assert box is not None and box.y2 <= 1.0


def test_keeps_id_for_moving_person():
    tracker = IoUTracker()
    first = tracker.update([make_pose(0.1, 0.1, 0.3, 0.9)])
    second = tracker.update([make_pose(0.12, 0.1, 0.32, 0.9)])
    assert [t.id for t in first] == [t.id for t in second] == [1]
    assert second[0].age == 1


def test_distinct_people_get_distinct_ids():
    tracker = IoUTracker()
    tracks = tracker.update([make_pose(0.0, 0.1, 0.2, 0.9), make_pose(0.6, 0.1, 0.8, 0.9)])
    assert sorted(t.id for t in tracks) == [1, 2]


def test_track_survives_short_dropout_but_expires():
    tracker = IoUTracker(max_missed=2)
    tracker.update([make_pose(0.1, 0.1, 0.3, 0.9)])
    assert tracker.update([]) == []  # not reported while missing...
    back = tracker.update([make_pose(0.1, 0.1, 0.3, 0.9)])
    assert back[0].id == 1  # ...but keeps its id when it returns

    tracker.update([])
    tracker.update([])
    tracker.update([])  # exceeds max_missed
    assert tracker.update([make_pose(0.1, 0.1, 0.3, 0.9)])[0].id == 2
