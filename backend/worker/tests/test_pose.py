import numpy as np
import pytest
from fg_worker.vision.pose import DEFAULT_MODEL, PoseDetector


def test_missing_model_gives_clear_error(tmp_path):
    with pytest.raises(FileNotFoundError, match="Pose model not found"):
        PoseDetector(tmp_path / "missing.task")


@pytest.mark.skipif(not DEFAULT_MODEL.exists(), reason="pose model not downloaded")
def test_blank_frame_has_no_people():
    detector = PoseDetector()
    try:
        assert detector.detect(np.zeros((240, 320, 3), dtype=np.uint8), 0.0) == []
        assert detector.detect(np.zeros((240, 320, 3), dtype=np.uint8), 0.0) == []  # same ts ok
    finally:
        detector.close()
