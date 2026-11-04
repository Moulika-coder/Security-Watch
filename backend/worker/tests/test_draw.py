import numpy as np
from fg_worker.draw import annotate
from fg_worker.vision.tracker import IoUTracker
from test_tracker import make_pose


def test_annotate_draws_on_a_copy():
    frame = np.zeros((100, 100, 3), dtype=np.uint8)
    tracks = IoUTracker().update([make_pose(0.2, 0.2, 0.8, 0.8)])
    out = annotate(frame, tracks)
    assert out.shape == frame.shape
    assert out.any() and not frame.any()  # original untouched


def test_annotate_without_tracks_is_identical():
    frame = np.full((50, 50, 3), 7, dtype=np.uint8)
    assert np.array_equal(annotate(frame, []), frame)
