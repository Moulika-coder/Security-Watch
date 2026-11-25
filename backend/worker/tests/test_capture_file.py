import threading

import cv2
import numpy as np
from fg_worker import capture


def make_video(path, frames=20, fps=10, size=(320, 240)):
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, size)
    for i in range(frames):
        writer.write(np.full((size[1], size[0], 3), i * 10, np.uint8))
    writer.release()


def test_video_file_plays_once_with_video_clock_timestamps(tmp_path):
    path = tmp_path / "clip.mp4"
    make_video(path)
    got = list(capture.file_frames(str(path), threading.Event(), realtime=False))
    assert len(got) == 20
    times = [t for t, _ in got]
    assert times[0] == 0.0
    assert abs(times[-1] - 1.9) < 0.01  # 19 frames after the first at 10 fps
    assert times == sorted(times)


def test_looping_keeps_timestamps_increasing(tmp_path):
    path = tmp_path / "clip.mp4"
    make_video(path, frames=10)
    stop = threading.Event()
    times = []
    for t, _ in capture.file_frames(str(path), stop, loop=True, realtime=False):
        times.append(t)
        if len(times) >= 35:
            stop.set()
    assert times == sorted(times)
    assert len(set(times)) == len(times)


def test_large_video_is_shrunk(tmp_path):
    path = tmp_path / "big.mp4"
    make_video(path, frames=3, size=(1920, 1080))
    _, frame = next(capture.file_frames(str(path), threading.Event(), realtime=False))
    assert frame.shape[1] <= capture.MAX_FILE_WIDTH


def test_frames_uses_the_file_reader_for_an_existing_path(tmp_path):
    path = tmp_path / "clip.mp4"
    make_video(path, frames=5)
    got = list(capture.frames(str(path), threading.Event()))
    assert [round(t, 1) for t, _ in got] == [0.0, 0.1, 0.2, 0.3, 0.4]


def test_missing_file_yields_nothing(tmp_path):
    assert list(capture.file_frames(str(tmp_path / "nope.mp4"), threading.Event())) == []
