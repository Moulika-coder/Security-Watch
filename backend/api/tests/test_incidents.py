import pytest
from fg_api.core.config import get_settings
from fg_api.services import incident_service

CAMERAS = "/api/v1/cameras"
INCIDENTS = "/api/v1/incidents"
WORKER = "/api/v1/worker"
WORKER_HEADERS = {"X-Worker-Token": "test-worker-token"}
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)


@pytest.fixture
def camera_id(client, admin_headers):
    res = client.post(CAMERAS, headers=admin_headers, json={"name": "Laptop", "source": "0"})
    return res.json()["id"]


def report(client, camera_id, snapshot=JPEG, headers=WORKER_HEADERS):
    files = {"snapshot": ("s.jpg", snapshot, "image/jpeg")} if snapshot is not None else None
    return client.post(
        f"{WORKER}/incidents", headers=headers, data={"camera_id": camera_id}, files=files
    )


def test_worker_endpoints_require_the_token(client, camera_id):
    assert client.get(f"{WORKER}/cameras/{camera_id}").status_code == 401
    bad = {"X-Worker-Token": "wrong"}
    assert client.get(f"{WORKER}/cameras/{camera_id}", headers=bad).status_code == 401
    assert report(client, camera_id, headers={}).status_code == 401


def test_user_token_does_not_work_for_worker_endpoints(client, camera_id, admin_headers):
    assert client.get(f"{WORKER}/cameras/{camera_id}", headers=admin_headers).status_code == 401


def test_worker_gets_camera_config_with_real_source(client, camera_id):
    res = client.get(f"{WORKER}/cameras/{camera_id}", headers=WORKER_HEADERS)
    assert res.status_code == 200
    assert res.json()["source"] == "0" and res.json()["sensitivity"] == 5
    assert client.get(f"{WORKER}/cameras/999", headers=WORKER_HEADERS).status_code == 404


def test_report_incident_and_fetch_snapshot(client, camera_id, operator_headers):
    created = report(client, camera_id)
    assert created.status_code == 201
    body = created.json()
    assert body["status"] == "open" and body["type"] == "fall"
    assert body["camera_name"] == "Laptop" and body["has_snapshot"] is True

    snap = client.get(f"{INCIDENTS}/{body['id']}/snapshot", headers=operator_headers)
    assert snap.status_code == 200 and snap.content == JPEG
    assert snap.headers["content-type"] == "image/jpeg"
    assert client.get(f"{INCIDENTS}/{body['id']}/snapshot").status_code == 401


def test_incident_without_snapshot(client, camera_id, operator_headers):
    body = report(client, camera_id, snapshot=None).json()
    assert body["has_snapshot"] is False
    snap = client.get(f"{INCIDENTS}/{body['id']}/snapshot", headers=operator_headers)
    assert snap.status_code == 404


def test_bad_snapshot_rejected(client, camera_id):
    assert report(client, camera_id, snapshot=b"not a jpeg").status_code == 422
    too_big = b"\xff\xd8\xff" + b"0" * incident_service.MAX_SNAPSHOT_BYTES
    assert report(client, camera_id, snapshot=too_big).status_code == 422


def test_unknown_camera_rejected(client):
    assert report(client, 999).status_code == 404


def test_lifecycle_acknowledge_then_resolve(client, camera_id, operator_headers):
    iid = report(client, camera_id).json()["id"]
    ack = client.post(f"{INCIDENTS}/{iid}/acknowledge", headers=operator_headers)
    assert ack.json()["status"] == "acknowledged" and ack.json()["acknowledged_by_id"]
    again = client.post(f"{INCIDENTS}/{iid}/acknowledge", headers=operator_headers)
    assert again.status_code == 409
    done = client.post(
        f"{INCIDENTS}/{iid}/resolve", headers=operator_headers, json={"notes": "Helped up"}
    )
    assert done.json()["status"] == "resolved" and done.json()["notes"] == "Helped up"
    assert done.json()["resolved_at"]
    # final states are immutable
    for action in ("resolve", "false-alarm", "acknowledge"):
        res = client.post(f"{INCIDENTS}/{iid}/{action}", headers=operator_headers)
        assert res.status_code == 409


def test_false_alarm_straight_from_open(client, camera_id, operator_headers):
    iid = report(client, camera_id).json()["id"]
    res = client.post(f"{INCIDENTS}/{iid}/false-alarm", headers=operator_headers)
    assert res.json()["status"] == "false_alarm"
    assert res.json()["acknowledged_by_id"] is not None


def test_list_filter_and_pagination(client, camera_id, operator_headers):
    ids = [report(client, camera_id).json()["id"] for _ in range(3)]
    client.post(f"{INCIDENTS}/{ids[0]}/false-alarm", headers=operator_headers)

    everything = client.get(INCIDENTS, headers=operator_headers).json()
    assert everything["total"] == 3
    assert [i["id"] for i in everything["items"]] == sorted(ids, reverse=True)

    open_only = client.get(f"{INCIDENTS}?status=open", headers=operator_headers).json()
    assert open_only["total"] == 2
    page = client.get(f"{INCIDENTS}?limit=1&offset=1", headers=operator_headers).json()
    assert len(page["items"]) == 1 and page["total"] == 3
    assert client.get(f"{INCIDENTS}?limit=0", headers=operator_headers).status_code == 422
    assert client.get(INCIDENTS).status_code == 401


def test_incident_survives_camera_deletion(client, camera_id, admin_headers):
    iid = report(client, camera_id).json()["id"]
    assert client.delete(f"{CAMERAS}/{camera_id}", headers=admin_headers).status_code == 204
    kept = client.get(f"{INCIDENTS}/{iid}", headers=admin_headers).json()
    assert kept["camera_id"] is None and kept["camera_name"] == "Laptop"


def test_snapshot_filename_is_server_generated_and_contained(client, camera_id, tmp_path):
    report(client, camera_id)
    files = list((tmp_path / "snapshots").iterdir())
    assert len(files) == 1 and files[0].suffix == ".jpg" and len(files[0].stem) == 32
    assert incident_service.snapshot_dir() == tmp_path / "snapshots"
