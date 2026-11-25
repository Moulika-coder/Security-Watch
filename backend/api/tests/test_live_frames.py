import pytest
from fg_api.services.live_frames import live_frames

CAMERAS = "/api/v1/cameras"
WORKER = "/api/v1/worker"
WORKER_HEADERS = {"X-Worker-Token": "test-worker-token"}
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64


@pytest.fixture(autouse=True)
def _clean_frames():
    live_frames.clear()
    yield
    live_frames.clear()


@pytest.fixture
def camera_id(client, admin_headers):
    return client.post(
        CAMERAS, headers=admin_headers, json={"name": "Laptop", "source": "0"}
    ).json()["id"]


def push(client, camera_id, body=JPEG, headers=WORKER_HEADERS):
    return client.put(f"{WORKER}/cameras/{camera_id}/frame", headers=headers, content=body)


def test_no_frame_yet_returns_204(client, admin_headers, camera_id):
    assert client.get(f"{CAMERAS}/{camera_id}/frame", headers=admin_headers).status_code == 204


def test_worker_frame_is_served_to_signed_in_users(client, admin_headers, camera_id):
    assert push(client, camera_id).json() == {"watched": False}
    res = client.get(f"{CAMERAS}/{camera_id}/frame", headers=admin_headers)
    assert res.status_code == 200
    assert res.content == JPEG
    assert res.headers["content-type"] == "image/jpeg"
    assert res.headers["cache-control"] == "no-store"
    # the viewer's poll tells the worker someone is watching
    assert push(client, camera_id).json() == {"watched": True}


def test_frame_requires_the_right_credentials(client, camera_id):
    assert client.get(f"{CAMERAS}/{camera_id}/frame").status_code == 401
    assert push(client, camera_id, headers={"X-Worker-Token": "wrong"}).status_code == 401


def test_rejects_non_jpeg_and_unknown_camera(client, camera_id):
    assert push(client, camera_id, body=b"not an image").status_code == 422
    assert push(client, camera_id, body=b"").status_code == 422
    assert push(client, 999).status_code == 404
