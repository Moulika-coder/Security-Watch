from datetime import UTC, datetime, timedelta

import pytest
from fg_api.core.config import get_settings
from fg_api.models import Incident
from fg_api.services import incident_service, retention

CAMERAS = "/api/v1/cameras"
INCIDENTS = "/api/v1/incidents"
WORKER = "/api/v1/worker"
WORKER_HEADERS = {"X-Worker-Token": "test-worker-token"}
WEBM = b"\x1a\x45\xdf\xa3" + b"0" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)


@pytest.fixture
def camera_id(client, admin_headers):
    res = client.post(CAMERAS, headers=admin_headers, json={"name": "Shop", "source": "0"})
    return res.json()["id"]


def make_incident(client, camera_id, **data):
    files = {"snapshot": ("s.jpg", JPEG, "image/jpeg")}
    res = client.post(
        f"{WORKER}/incidents",
        headers=WORKER_HEADERS,
        data={"camera_id": camera_id, **data},
        files=files,
    )
    assert res.status_code == 201
    return res.json()


def test_incident_carries_details_and_marks_unknown_person(client, camera_id):
    body = make_incident(client, camera_id, type="theft", details="Left with a bottle")
    assert body["details"] == "Left with a bottle"
    assert body["person_unknown"] is True
    assert body["has_clip"] is False


def test_clip_upload_and_playback(client, admin_headers, camera_id):
    incident = make_incident(client, camera_id)
    url = f"{WORKER}/incidents/{incident['id']}/clip"
    assert (
        client.get(f"{INCIDENTS}/{incident['id']}/clip", headers=admin_headers).status_code == 404
    )

    assert client.put(url, headers=WORKER_HEADERS, content=WEBM).status_code == 204
    res = client.get(f"{INCIDENTS}/{incident['id']}/clip", headers=admin_headers)
    assert res.status_code == 200
    assert res.headers["content-type"] == "video/webm"
    assert res.content == WEBM
    assert client.get(f"{INCIDENTS}/{incident['id']}", headers=admin_headers).json()["has_clip"]


def test_clip_requires_credentials_and_valid_webm(client, camera_id):
    incident = make_incident(client, camera_id)
    url = f"{WORKER}/incidents/{incident['id']}/clip"
    assert client.get(f"{INCIDENTS}/{incident['id']}/clip").status_code == 401
    assert client.put(url, headers={"X-Worker-Token": "bad"}, content=WEBM).status_code == 401
    assert client.put(url, headers=WORKER_HEADERS, content=b"not a video").status_code == 422
    assert (
        client.put(f"{WORKER}/incidents/999/clip", headers=WORKER_HEADERS, content=WEBM).status_code
        == 404
    )


def test_replacing_a_clip_removes_the_old_file(client, camera_id, db_factory):
    incident = make_incident(client, camera_id)
    url = f"{WORKER}/incidents/{incident['id']}/clip"
    client.put(url, headers=WORKER_HEADERS, content=WEBM)
    client.put(url, headers=WORKER_HEADERS, content=WEBM + b"2")
    assert len(list(incident_service.clip_dir().glob("*.webm"))) == 1


def test_exit_zone_is_validated_stored_and_clearable(client, admin_headers, camera_id):
    url = f"{CAMERAS}/{camera_id}"
    bad = client.patch(url, headers=admin_headers, json={"exit_zone": "0.8,0.1,0.2,0.9"})
    assert bad.status_code == 422
    assert (
        client.patch(url, headers=admin_headers, json={"exit_zone": "nonsense"}).status_code == 422
    )
    ok = client.patch(url, headers=admin_headers, json={"exit_zone": "0.7,0.1,1,0.9"})
    assert ok.json()["exit_zone"] == "0.7000,0.1000,1.0000,0.9000"
    config = client.get(f"{WORKER}/cameras/{camera_id}", headers=WORKER_HEADERS).json()
    assert config["exit_zone"] == "0.7000,0.1000,1.0000,0.9000"
    cleared = client.patch(url, headers=admin_headers, json={"exit_zone": None})
    assert cleared.json()["exit_zone"] is None


def test_checkout_zone_is_stored_validated_and_cleared_independently(
    client, admin_headers, camera_id
):
    url = f"{CAMERAS}/{camera_id}"
    both = {"exit_zone": "0.7,0.1,1,0.9", "checkout_zone": "0.1,0.5,0.4,1"}
    ok = client.patch(url, headers=admin_headers, json=both).json()
    assert ok["exit_zone"] == "0.7000,0.1000,1.0000,0.9000"
    assert ok["checkout_zone"] == "0.1000,0.5000,0.4000,1.0000"
    bad = client.patch(url, headers=admin_headers, json={"checkout_zone": "0.9,0.1,0.2,0.9"})
    assert bad.status_code == 422
    config = client.get(f"{WORKER}/cameras/{camera_id}", headers=WORKER_HEADERS).json()
    assert config["checkout_zone"] == "0.1000,0.5000,0.4000,1.0000"
    cleared = client.patch(url, headers=admin_headers, json={"checkout_zone": None}).json()
    assert cleared["checkout_zone"] is None
    assert cleared["exit_zone"] == "0.7000,0.1000,1.0000,0.9000"  # untouched


def test_retention_deletes_old_incidents_and_their_files(client, camera_id, db_factory):
    old = make_incident(client, camera_id)
    new = make_incident(client, camera_id)
    client.put(f"{WORKER}/incidents/{old['id']}/clip", headers=WORKER_HEADERS, content=WEBM)
    with db_factory() as db:
        row = db.get(Incident, old["id"])
        row.detected_at = datetime.now(UTC) - timedelta(days=45)  # default retention is 30 days
        db.commit()
        old_files = [incident_service.snapshot_path(row), incident_service.clip_path(row)]
        assert all(old_files)
        assert retention.purge_old_incidents(db) == 1
        assert db.get(Incident, old["id"]) is None
        assert db.get(Incident, new["id"]) is not None
    assert not any(p.exists() for p in old_files)
