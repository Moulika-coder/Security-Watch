import smtplib
from datetime import UTC, datetime, timedelta
from email import message_from_bytes, policy
from email.message import EmailMessage

import pytest
from fg_api.core.config import get_settings
from fg_api.models import Incident
from fg_api.services import alerts, notifier

SETTINGS = "/api/v1/settings"
INCIDENTS = "/api/v1/incidents"
WORKER = {"X-Worker-Token": "test-worker-token"}
JPEG = b"\xff\xd8\xff\xe0" + b"7" * 40


class FakeSMTP:
    """Stands in for smtplib.SMTP / SMTP_SSL and records what the app does with it."""

    sent: list[tuple[EmailMessage, list[str]]] = []
    events: list[str] = []
    failures_left = 0

    def __init__(self, host, port, timeout=None, context=None):
        FakeSMTP.events.append(
            f"connect {host}:{port}" + (" ssl" if context and port == 465 else "")
        )

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        FakeSMTP.events.append("starttls")

    def login(self, user, password):
        FakeSMTP.events.append(f"login {user}")

    def send_message(self, msg, to_addrs=None):
        if FakeSMTP.failures_left > 0:
            FakeSMTP.failures_left -= 1
            raise smtplib.SMTPServerDisconnected("server went away")
        FakeSMTP.sent.append((msg, list(to_addrs)))


@pytest.fixture(autouse=True)
def smtp(tmp_path, monkeypatch):
    FakeSMTP.sent, FakeSMTP.events, FakeSMTP.failures_left = [], [], 0
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSMTP)
    monkeypatch.setattr(alerts, "RETRY_DELAY_S", 0)
    settings = get_settings()
    monkeypatch.setattr(settings, "data_dir", tmp_path)
    monkeypatch.setattr(settings, "smtp_host", "smtp.test")
    monkeypatch.setattr(settings, "smtp_port", 587)
    monkeypatch.setattr(settings, "smtp_user", "bot@example.com")
    monkeypatch.setattr(settings, "smtp_password", "pw")
    monkeypatch.setattr(settings, "smtp_from", "falls@example.com")
    monkeypatch.setattr(settings, "public_url", "http://guard.local:8000")
    return FakeSMTP


@pytest.fixture
def camera_id(client, admin_headers):
    res = client.post(
        "/api/v1/cameras", headers=admin_headers, json={"name": "Hall", "source": "0"}
    )
    return res.json()["id"]


def set_recipients(client, headers, *emails, **extra):
    res = client.put(SETTINGS, headers=headers, json={"alert_recipients": list(emails), **extra})
    assert res.status_code == 200, res.text


def report(client, camera_id, snapshot=JPEG, **data):
    files = {"snapshot": ("s.jpg", snapshot, "image/jpeg")} if snapshot else None
    return client.post(
        "/api/v1/worker/incidents",
        headers=WORKER,
        data={"camera_id": camera_id, **data},
        files=files,
    )


def notifications(client, headers, incident_id):
    return client.get(f"{INCIDENTS}/{incident_id}/notifications", headers=headers).json()


def make_incident(**overrides) -> Incident:
    values = {
        "id": 12,
        "camera_name": "Hall",
        "person_name": None,
        "detected_at": datetime(2026, 5, 1, 9, 30, tzinfo=UTC),
    }
    return Incident(**{**values, **overrides})


# --- message building -------------------------------------------------------------------------


def build(incident, **kwargs):
    defaults = {"sender": "falls@example.com", "public_url": "http://guard.local:8000/"}
    return notifier.build_incident_message(incident, **{**defaults, **kwargs})


def test_unknown_person_message_content_and_privacy():
    msg = build(make_incident())
    assert msg["Subject"] == "FALL ALERT - Hall - Unknown person"
    assert msg["To"] == "falls@example.com"  # recipients are envelope-only
    text = msg.get_body(("plain",)).get_content()
    assert "Camera: Hall" in text and "Person: Unknown person" in text
    assert "http://guard.local:8000/incidents/12" in text
    assert "not verified" not in text


def test_named_person_is_flagged_as_unverified():
    text = build(make_incident(person_name="Asha")).get_body(("plain",)).get_content()
    assert "Person: Asha (face match, not verified)" in text


def test_escalation_message_says_how_long():
    msg = build(make_incident(), escalation_minutes=7)
    assert msg["Subject"].startswith("UNACKNOWLEDGED FALL ALERT")
    assert "after 7 minutes" in msg.get_body(("plain",)).get_content()


def test_snapshot_is_embedded_inline():
    msg = build(make_incident(), snapshot=JPEG)
    parsed = message_from_bytes(msg.as_bytes(), policy=policy.default)
    images = [p for p in parsed.walk() if p.get_content_type() == "image/jpeg"]
    assert len(images) == 1 and images[0].get_content() == JPEG
    html_body = parsed.get_body(("html",)).get_content()
    assert f"cid:{images[0]['Content-ID'][1:-1]}" in html_body
    assert not any(p.get_content_type() == "image/jpeg" for p in build(make_incident()).walk())


def test_untrusted_names_cannot_inject_headers_or_html():
    evil = make_incident(
        camera_name="Hall\r\nBcc: attacker@evil.com", person_name="<script>x</script>"
    )
    msg = build(evil)
    assert "\n" not in msg["Subject"] and "Bcc" not in msg
    html_body = msg.get_body(("html",)).get_content()
    assert "<script>" not in html_body and "&lt;script&gt;" in html_body


# --- delivery ---------------------------------------------------------------------------------


def test_deliver_uses_starttls_and_login_on_587(smtp):
    notifier.deliver(build(make_incident()), ["a@example.com"], get_settings())
    assert smtp.events == ["connect smtp.test:587", "starttls", "login bot@example.com"]
    assert smtp.sent[0][1] == ["a@example.com"]


def test_deliver_uses_implicit_tls_on_465(smtp, monkeypatch):
    monkeypatch.setattr(get_settings(), "smtp_port", 465)
    notifier.deliver(build(make_incident()), ["a@example.com"], get_settings())
    assert smtp.events[0] == "connect smtp.test:465 ssl" and "starttls" not in smtp.events


def test_deliver_requires_configuration(monkeypatch):
    monkeypatch.setattr(get_settings(), "smtp_host", "")
    with pytest.raises(notifier.EmailNotConfigured):
        notifier.deliver(build(make_incident()), ["a@example.com"], get_settings())


# --- alerts on new incidents -----------------------------------------------------------------


def test_new_incident_emails_every_recipient_and_records_it(client, admin_headers, camera_id, smtp):
    set_recipients(client, admin_headers, "a@example.com", "b@example.com")
    res = report(client, camera_id)
    assert res.status_code == 201
    ((msg, to_addrs),) = smtp.sent
    assert to_addrs == ["a@example.com", "b@example.com"]
    assert msg["Subject"] == "FALL ALERT - Hall - Unknown person"
    assert any(p.get_content_type() == "image/jpeg" for p in msg.walk())
    (note,) = notifications(client, admin_headers, res.json()["id"])
    assert (note["kind"], note["status"], note["recipients"]) == ("initial", "sent", 2)


def test_incident_without_recipients_is_recorded_as_skipped(client, admin_headers, camera_id, smtp):
    res = report(client, camera_id)
    assert res.status_code == 201 and smtp.sent == []
    (note,) = notifications(client, admin_headers, res.json()["id"])
    assert note["status"] == "skipped" and "recipients" in note["error"]


def test_unconfigured_smtp_does_not_break_reporting(client, admin_headers, camera_id, monkeypatch):
    monkeypatch.setattr(get_settings(), "smtp_host", "")
    set_recipients(client, admin_headers, "a@example.com")
    res = report(client, camera_id)
    assert res.status_code == 201
    (note,) = notifications(client, admin_headers, res.json()["id"])
    assert note["status"] == "skipped" and "SMTP is not configured" in note["error"]


def test_transient_smtp_failure_is_retried(client, admin_headers, camera_id, smtp):
    set_recipients(client, admin_headers, "a@example.com")
    smtp.failures_left = 2
    res = report(client, camera_id)
    assert len(smtp.sent) == 1
    assert notifications(client, admin_headers, res.json()["id"])[0]["status"] == "sent"


def test_persistent_smtp_failure_is_recorded_not_raised(client, admin_headers, camera_id, smtp):
    set_recipients(client, admin_headers, "a@example.com")
    smtp.failures_left = 99
    res = report(client, camera_id)
    assert res.status_code == 201 and smtp.sent == []
    (note,) = notifications(client, admin_headers, res.json()["id"])
    assert note["status"] == "failed" and "SMTPServerDisconnected" in note["error"]
    assert 99 - smtp.failures_left == alerts.SEND_ATTEMPTS


# --- escalation -------------------------------------------------------------------------------


def later(minutes):
    return datetime.now(UTC) + timedelta(minutes=minutes)


def test_unacknowledged_incident_escalates_once_after_the_delay(
    client, admin_headers, camera_id, smtp, db_factory
):
    set_recipients(client, admin_headers, "a@example.com", escalation_minutes=5)
    iid = report(client, camera_id).json()["id"]
    smtp.sent.clear()

    assert alerts.run_escalation_pass(db_factory, now=later(3)) == 0  # too soon
    assert alerts.run_escalation_pass(db_factory, now=later(6)) == 1
    assert alerts.run_escalation_pass(db_factory, now=later(60)) == 0  # only once
    ((msg, _),) = smtp.sent
    assert msg["Subject"].startswith("UNACKNOWLEDGED")
    kinds = [n["kind"] for n in notifications(client, admin_headers, iid)]
    assert kinds == ["initial", "escalation"]


def test_acknowledged_incidents_do_not_escalate(client, admin_headers, camera_id, smtp, db_factory):
    set_recipients(client, admin_headers, "a@example.com", escalation_minutes=5)
    iid = report(client, camera_id).json()["id"]
    client.post(f"{INCIDENTS}/{iid}/acknowledge", headers=admin_headers)
    smtp.sent.clear()
    assert alerts.run_escalation_pass(db_factory, now=later(30)) == 0 and smtp.sent == []


def test_escalation_can_be_disabled(client, admin_headers, camera_id, smtp, db_factory):
    set_recipients(client, admin_headers, "a@example.com", escalation_minutes=0)
    report(client, camera_id)
    smtp.sent.clear()
    assert alerts.run_escalation_pass(db_factory, now=later(600)) == 0 and smtp.sent == []


def test_escalation_setting_is_validated(client, admin_headers):
    for bad in (-1, 241):
        res = client.put(SETTINGS, headers=admin_headers, json={"escalation_minutes": bad})
        assert res.status_code == 422


# --- test-email endpoint ----------------------------------------------------------------------


def test_test_email_sends_to_saved_recipients(client, admin_headers, smtp):
    set_recipients(client, admin_headers, "a@example.com")
    res = client.post(f"{SETTINGS}/test-email", headers=admin_headers)
    assert res.status_code == 200 and res.json() == {"sent_to": 1}
    assert smtp.sent[0][0]["Subject"] == "Security Watch test email"


def test_test_email_error_cases(client, admin_headers, operator_headers, smtp, monkeypatch):
    url = f"{SETTINGS}/test-email"
    assert client.post(url, headers=operator_headers).status_code == 403
    assert client.post(url, headers=admin_headers).status_code == 409  # no recipients yet

    set_recipients(client, admin_headers, "a@example.com")
    smtp.failures_left = 1
    failed = client.post(url, headers=admin_headers)
    assert failed.status_code == 502 and "SMTPServerDisconnected" in failed.json()["detail"]

    monkeypatch.setattr(get_settings(), "smtp_host", "")
    assert client.post(url, headers=admin_headers).status_code == 503
