import pytest
from fg_api.core.config import get_settings
from fg_api.services import alerts, notifier, video_runner

CAMERAS = "/api/v1/cameras"
WORKER = "/api/v1/worker"
WORKER_HEADERS = {"X-Worker-Token": "test-worker-token"}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)
    monkeypatch.setattr(get_settings(), "smtp_from", "alerts@example.com")


def camera(client, headers, **extra):
    body = {"name": "Hall", "source": "0", **extra}
    return client.post(CAMERAS, headers=headers, json=body)


def test_camera_mode_defaults_to_shop_and_can_be_home(client, admin_headers):
    created = camera(client, admin_headers).json()
    assert created["mode"] == "shop"
    url = f"{CAMERAS}/{created['id']}"
    assert client.patch(url, headers=admin_headers, json={"mode": "home"}).json()["mode"] == "home"
    assert client.patch(url, headers=admin_headers, json={"mode": "bank"}).status_code == 422
    config = client.get(f"{WORKER}/cameras/{created['id']}", headers=WORKER_HEADERS).json()
    assert config["mode"] == "home"


def test_uploaded_video_takes_the_chosen_mode_or_the_cameras(
    client, admin_headers, tmp_path, monkeypatch
):
    monkeypatch.setattr(video_runner, "MAX_VIDEO_BYTES", 10_000_000)
    monkeypatch.setattr("fg_worker.capture.probe", lambda path: (True, "ok", (1, 1)))
    camera(client, admin_headers, mode="home")

    def upload(**data):
        return client.post(
            "/api/v1/video-jobs",
            headers=admin_headers,
            files={"file": ("a.mp4", b"video", "video/mp4")},
            data=data,
        )

    assert upload().json()["mode"] == "home"
    assert upload(mode="shop").json()["mode"] == "shop"
    assert upload(mode="bank").status_code == 422


def test_intrusion_incident_sends_an_intruder_email_once_with_no_reminder(
    client, admin_headers, db_factory, monkeypatch
):
    from datetime import UTC, datetime, timedelta

    sent = []
    monkeypatch.setattr(notifier, "deliver", lambda message, to, settings: sent.append(message))
    client.put(
        "/api/v1/settings", headers=admin_headers, json={"alert_recipients": ["a@example.com"]}
    )
    camera_id = camera(client, admin_headers, mode="home").json()["id"]
    res = client.post(
        f"{WORKER}/incidents",
        headers=WORKER_HEADERS,
        data={"camera_id": camera_id, "type": "intrusion", "details": "left with: tv"},
    )
    assert res.status_code == 201
    assert res.json()["type"] == "intrusion"
    assert sent[0]["Subject"] == "INTRUDER ALERT - Hall - Unknown person"
    assert "unrecognised person at home" in sent[0].get_body(("plain",)).get_content()
    assert alerts.run_escalation_pass(db_factory, datetime.now(UTC) + timedelta(hours=1)) == 0
    assert len(sent) == 1
