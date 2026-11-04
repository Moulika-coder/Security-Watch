import threading

import cv2
import numpy as np
import pytest
from fg_worker import capture


def test_parse_source():
    assert capture.parse_source("0") == 0
    assert capture.parse_source(" 2 ") == 2
    assert capture.parse_source("rtsp://host/stream") == "rtsp://host/stream"


@pytest.fixture
def video_file(tmp_path):
    path = tmp_path / "clip.avi"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10, (64, 48))
    for i in range(5):
        writer.write(np.full((48, 64, 3), i * 40, dtype=np.uint8))
    writer.release()
    return str(path)


def test_probe_reads_a_frame(video_file):
    ok, _, size = capture.probe(video_file)
    assert ok and size == (64, 48)


def test_probe_reports_failure_for_missing_source(tmp_path):
    ok, message, size = capture.probe(str(tmp_path / "nope.avi"), timeout_s=1)
    assert not ok and size is None and message


def test_frames_yields_frames_in_order(video_file):
    stop = threading.Event()
    got = []
    for ts, frame in capture.frames(video_file, stop):
        got.append((ts, frame.shape))
        if len(got) == 5:
            stop.set()
    assert len(got) == 5
    assert all(shape == (48, 64, 3) for _, shape in got)
    assert [t for t, _ in got] == sorted(t for t, _ in got)
