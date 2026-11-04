from datetime import UTC, datetime

import httpx
import numpy as np
from fg_worker import pipeline
from fg_worker.api_client import ApiClient
from fg_worker.service import IncidentReporter
from fg_worker.vision.fall import FallDetector
from test_fall import FRAME, drop, lying, make_track, standing

NOW = datetime(2026, 1, 1, tzinfo=UTC)


def make_client(handler) -> ApiClient:
    http = httpx.Client(base_url="http://api", transport=httpx.MockTransport(handler))
    return ApiClient("http://api", "tok", client=http)


def test_report_fall_sends_token_camera_and_snapshot():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["token"] = request.headers["x-worker-token"]
        seen["body"] = request.read()
        return httpx.Response(201, json={})

    make_client(handler).report_fall(7, NOW, b"\xff\xd8\xff-jpeg")
    assert seen["token"] == "tok"
    assert b'name="camera_id"' in seen["body"] and b"\r\n7\r\n" in seen["body"]
    assert b"\xff\xd8\xff-jpeg" in seen["body"]


def test_camera_config_parsed():
    payload = {
        "id": 1, "name": "Cam", "source": "0", "enabled": True,
        "sensitivity": 6, "fall_hold_seconds": 2.5,
    }  # fmt: skip
    cfg = make_client(lambda r: httpx.Response(200, json=payload)).camera_config(1)
    assert cfg.sensitivity == 6 and cfg.fall_hold_seconds == 2.5


def test_reporter_retries_then_succeeds():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(503) if len(calls) < 3 else httpx.Response(201, json={})

    reporter = IncidentReporter(make_client(handler), 1, attempts=5, base_delay_s=0.01)
    reporter.submit(NOW, b"\xff\xd8\xff")
    reporter.close(timeout_s=5)
    assert len(calls) == 3


def test_reporter_gives_up_after_max_attempts():
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        raise httpx.ConnectError("down")

    reporter = IncidentReporter(make_client(handler), 1, attempts=3, base_delay_s=0.01)
    reporter.submit(NOW, b"\xff\xd8\xff")
    reporter.close(timeout_s=5)
    assert len(calls) == 3


def test_fall_handler_fires_callback_with_frame_dimensions():
    detector = FallDetector(sensitivity=5, hold_seconds=3.0)
    fired = []
    handle = pipeline.fall_handler(detector, lambda result, event: fired.append(event.track_id))
    frame = np.zeros((FRAME[1], FRAME[0], 3), dtype=np.uint8)
    for t, cx, cy, angle in standing(0, 3) + drop(3, 0.5) + lying(3.5, 5):
        handle(pipeline.FrameResult(t, frame, [make_track(cx, cy, angle)]))
    assert fired == [1]


def test_face_gallery_parsed_into_a_matcher():
    payload = {
        "threshold": 0.5,
        "people": [{"person_id": 3, "name": "Asha", "embeddings": [[1.0, 0.0, 0.0]]}],
    }
    gallery = make_client(lambda r: httpx.Response(200, json=payload)).face_gallery()
    assert len(gallery) == 1
    match = gallery.match(np.array([0.9, 0.1, 0.0], dtype=np.float32))
    assert match is not None and (match.person_id, match.name) == (3, "Asha")
    assert gallery.match(np.array([0.0, 1.0, 0.0], dtype=np.float32)) is None


def test_report_fall_includes_person_id_only_when_known():
    bodies = []

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(request.read())
        return httpx.Response(201, json={})

    client = make_client(handler)
    client.report_fall(1, NOW, b"\xff\xd8\xff", person_id=9)
    client.report_fall(1, NOW, b"\xff\xd8\xff")
    assert b'name="person_id"' in bodies[0] and b"\r\n9\r\n" in bodies[0]
    assert b'name="person_id"' not in bodies[1]
