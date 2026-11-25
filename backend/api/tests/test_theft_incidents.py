from datetime import UTC, datetime

import pytest
from fg_api.core.config import get_settings
from fg_api.models import Incident
from fg_api.services import notifier

CAMERAS = "/api/v1/cameras"
INCIDENTS = "/api/v1/incidents"
WORKER = "/api/v1/worker"
WORKER_HEADERS = {"X-Worker-Token": "test-worker-token"}


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)


@pytest.fixture
def camera_id(client, admin_headers):
    res = client.post(CAMERAS, headers=admin_headers, json={"name": "Shop", "source": "0"})
    return res.json()["id"]


def report(client, camera_id, **extra):
    return client.post(
        f"{WORKER}/incidents", headers=WORKER_HEADERS, data={"camera_id": camera_id, **extra}
    )


def test_worker_can_report_a_theft_incident(client, admin_headers, camera_id):
    res = report(client, camera_id, type="theft")
    assert res.status_code == 201
    assert res.json()["type"] == "theft"
    listed = client.get(INCIDENTS, headers=admin_headers).json()["items"]
    assert [i["type"] for i in listed] == ["theft"]


def test_type_defaults_to_fall_and_rejects_unknown_values(client, camera_id):
    assert report(client, camera_id).json()["type"] == "fall"
    assert report(client, camera_id, type="fire").status_code == 422


def make_incident(incident_type):
    return Incident(
        camera_id=1,
        camera_name="Shop",
        type=incident_type,
        detected_at=datetime(2026, 11, 25, 12, 0, tzinfo=UTC),
        person_name=None,
    )


def build(incident, **kwargs):
    defaults = {"sender": "alerts@example.com", "public_url": "http://guard.local:8000"}
    return notifier.build_incident_message(incident, **{**defaults, **kwargs})


def test_theft_email_is_labelled_as_possible_theft_needing_review():
    msg = build(make_incident("theft"))
    assert msg["Subject"] == "POSSIBLE THEFT - Shop - Unknown person"
    body = msg.get_body(("plain",)).get_content()
    assert "Possible theft" in body
    assert "please review" in body
    assert "Fall" not in body


def test_theft_reminder_email_keeps_the_type():
    msg = build(make_incident("theft"), escalation_minutes=5)
    assert msg["Subject"].startswith("UNACKNOWLEDGED POSSIBLE THEFT")
    assert "Possible theft alert still unacknowledged" in msg.get_body(("plain",)).get_content()


def test_fall_email_is_unchanged():
    msg = build(make_incident("fall"))
    assert msg["Subject"] == "FALL ALERT - Shop - Unknown person"
