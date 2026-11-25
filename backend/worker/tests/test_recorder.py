from concurrent.futures import Future

import cv2
import numpy as np
from fg_worker.recorder import WEBM_MAGIC, ClipRecorder, encode_webm


def frame(value: int) -> np.ndarray:
    image = np.full((240, 320, 3), value, dtype=np.uint8)
    cv2.putText(image, str(value), (20, 120), cv2.FONT_HERSHEY_SIMPLEX, 2, (255, 255, 255), 3)
    return image


def jpegs(count: int, fps: float = 10.0):
    out = []
    for i in range(count):
        ok, data = cv2.imencode(".jpg", frame(i * 5 % 250))
        assert ok
        out.append((i / fps, data.tobytes()))
    return out


def test_encode_webm_produces_a_playable_clip():
    data = encode_webm(jpegs(30))
    assert data is not None
    assert data.startswith(WEBM_MAGIC)


def test_encode_needs_at_least_two_frames():
    assert encode_webm(jpegs(1)) is None
    assert encode_webm([]) is None


def test_recorder_uploads_pre_and_post_roll_for_the_incident():
    uploaded: list[tuple[int, bytes]] = []
    recorder = ClipRecorder(lambda i, d: uploaded.append((i, d)), pre_s=2.0, post_s=1.0)
    incident: Future[int | None] = Future()
    for step in range(60):  # 6 s of video at 10 fps; the incident happens at t = 4.0
        t = step / 10
        recorder.add_frame(t, frame(step * 4 % 250))
        if abs(t - 4.0) < 1e-9:
            recorder.trigger(t, incident)
    incident.set_result(42)
    recorder.close()
    assert len(uploaded) == 1
    incident_id, data = uploaded[0]
    assert incident_id == 42
    assert data.startswith(WEBM_MAGIC)

    path = "clip_check.webm"
    try:
        with open(path, "wb") as fh:
            fh.write(data)
        cap = cv2.VideoCapture(path)
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        cap.release()
    finally:
        import os

        os.remove(path)
    assert 25 <= frames <= 40  # about 2 s before + 1 s after at 10 fps


def test_recorder_skips_upload_when_the_incident_never_reached_the_api():
    uploaded = []
    recorder = ClipRecorder(lambda i, d: uploaded.append(i), pre_s=1.0, post_s=0.5)
    incident: Future[int | None] = Future()
    for step in range(20):
        recorder.add_frame(step / 10, frame(10))
        if step == 10:
            recorder.trigger(step / 10, incident)
    incident.set_result(None)
    recorder.close()
    assert uploaded == []
