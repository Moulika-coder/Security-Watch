"""One email per uploaded video, and no reminder emails for theft."""

from datetime import UTC, datetime, timedelta

import pytest
from fg_api.core.config import get_settings
from fg_api.models import Incident, Notification, VideoJob
from fg_api.services import alerts, notifier
from sqlalchemy import select

CAMERAS = "/api/v1/cameras"
WORKER = "/api/v1/worker"
WORKER_HEADERS = {"X-Worker-Token": "test-worker-token"}


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)
    monkeypatch.setattr(get_settings(), "smtp_from", "alerts@example.com")
    monkeypatch.setattr(alerts, "RETRY_DELAY_S", 0)


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(notifier, "deliver", lambda message, to, settings: sent.append(message))
    return sent


@pytest.fixture
def camera_id(client, admin_headers):
    client.put(
        "/api/v1/settings", headers=admin_headers, json={"alert_recipients": ["a@example.com"]}
    )
    res = client.post(CAMERAS, headers=admin_headers, json={"name": "Shop", "source": "0"})
    return res.json()["id"]


def video(db_factory, name="clip.mp4") -> int:
    with db_factory() as db:
        job = VideoJob(filename=name, stored_file=name)
        db.add(job)
        db.commit()
        return job.id


def report(client, camera_id, kind="theft", **extra) -> int:
    res = client.post(
        f"{WORKER}/incidents",
        headers=WORKER_HEADERS,
        data={"camera_id": camera_id, "type": kind, **extra},
    )
    assert res.status_code == 201, res.text
    return res.json()["id"]


def statuses(db_factory, incident_id):
    with db_factory() as db:
        query = select(Notification).where(Notification.incident_id == incident_id)
        return [(n.status, n.error) for n in db.scalars(query)]


def test_several_incidents_in_one_video_send_a_single_email(client, camera_id, db_factory, outbox):
    job = video(db_factory)
    first = report(client, camera_id, video_job_id=job)
    second = report(client, camera_id, video_job_id=job)
    third = report(client, camera_id, kind="fall", video_job_id=job)
    assert len(outbox) == 1
    assert statuses(db_factory, first) == [("sent", "")]
    assert statuses(db_factory, second) == [("skipped", alerts.ONE_PER_VIDEO)]
    assert statuses(db_factory, third) == [("skipped", alerts.ONE_PER_VIDEO)]
    assert "only email for this video" in outbox[0].get_body(("plain",)).get_content()


def test_each_video_gets_its_own_email(client, camera_id, db_factory, outbox):
    for name in ("one.mp4", "two.mp4"):
        job = video(db_factory, name)
        report(client, camera_id, video_job_id=job)
        report(client, camera_id, video_job_id=job)
    assert len(outbox) == 2


def test_live_camera_incidents_are_each_emailed(client, camera_id, outbox):
    report(client, camera_id)
    report(client, camera_id)
    assert len(outbox) == 2
    assert "only email for this video" not in outbox[0].get_body(("plain",)).get_content()


def test_if_the_first_email_fails_a_later_incident_still_sends_one(
    client, camera_id, db_factory, monkeypatch
):
    sent, working = [], {"ok": False}

    def deliver(message, to, settings):
        if not working["ok"]:
            raise OSError("smtp down")
        sent.append(message)

    monkeypatch.setattr(notifier, "deliver", deliver)
    job = video(db_factory)
    report(client, camera_id, video_job_id=job)
    working["ok"] = True
    report(client, camera_id, video_job_id=job)
    report(client, camera_id, video_job_id=job)
    assert len(sent) == 1


def test_no_reminder_emails_for_theft_or_uploaded_videos(client, camera_id, db_factory, outbox):
    job = video(db_factory)
    ids = {
        "live theft": report(client, camera_id),
        "video theft": report(client, camera_id, video_job_id=job),
        "video fall": report(client, camera_id, kind="fall", video_job_id=job),
        "live fall": report(client, camera_id, kind="fall"),
    }
    before = len(outbox)
    later = datetime.now(UTC) + timedelta(hours=1)
    assert alerts.run_escalation_pass(db_factory, later) == 1  # only the live fall
    assert len(outbox) == before + 1
    with db_factory() as db:
        assert db.get(Incident, ids["live fall"]).escalated_at is not None
        assert db.get(Incident, ids["live theft"]).escalated_at is None


def test_deleting_the_video_does_not_start_reminders(
    client, admin_headers, camera_id, db_factory, outbox
):
    job = video(db_factory)
    report(client, camera_id, kind="fall", video_job_id=job)
    assert client.delete(f"/api/v1/video-jobs/{job}", headers=admin_headers).status_code == 204
    later = datetime.now(UTC) + timedelta(hours=1)
    assert alerts.run_escalation_pass(db_factory, later) == 0
