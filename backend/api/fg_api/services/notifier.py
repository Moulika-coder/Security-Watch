"""Building and sending alert emails over SMTP."""

import html
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

from fg_api.core.config import Settings
from fg_api.models import Incident

SMTP_TIMEOUT_S = 20
UNKNOWN_PERSON = "Unknown person"


class EmailNotConfigured(RuntimeError):
    pass


def _clean(text: str, limit: int = 200) -> str:
    """Single-line, control-character-free text, safe for headers."""
    return re.sub(r"[\x00-\x1f\x7f]+", " ", text).strip()[:limit]


def _who(incident: Incident) -> str:
    return _clean(incident.person_name) if incident.person_name else UNKNOWN_PERSON


def _when(incident: Incident) -> str:
    return incident.detected_at.astimezone().strftime("%Y-%m-%d %H:%M:%S %Z").strip()


def build_incident_message(
    incident: Incident,
    *,
    sender: str,
    public_url: str,
    snapshot: bytes | None = None,
    escalation_minutes: int | None = None,
) -> EmailMessage:
    """An incident alert; `escalation_minutes` marks a reminder for an unacknowledged incident."""
    camera, who, when = _clean(incident.camera_name), _who(incident), _when(incident)
    link = f"{public_url.rstrip('/')}/incidents/{incident.id}"
    escalated = escalation_minutes is not None
    prefix = "UNACKNOWLEDGED " if escalated else ""
    headline, subject = {
        "theft": ("Possible theft (suspicious behaviour, please review)", "POSSIBLE THEFT"),
        "intrusion": (
            "Intruder alert: unrecognised person at home (please check now)",
            "INTRUDER ALERT",
        ),
    }.get(incident.type, ("Fall detected", "FALL ALERT"))

    lines = [
        headline if not escalated else f"{headline.split(' (')[0]} alert still unacknowledged",
        "",
        f"Camera: {camera}",
        f"Person: {who}" + ("" if who == UNKNOWN_PERSON else " (face match, not verified)"),
        f"Time:   {when}",
    ]
    if escalated:
        lines += ["", f"No one has acknowledged this after {escalation_minutes} minutes."]
    if incident.video_job_id is not None:
        lines += ["", "This is the only email for this video. See the app for any other alerts."]
    lines += ["", f"Open the incident: {link}"]

    msg = EmailMessage()
    msg["Subject"] = _clean(f"{prefix}{subject} - {camera} - {who}")
    msg["From"] = sender
    msg["To"] = sender  # real recipients go in the envelope only, so they stay private
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid()
    msg.set_content("\n".join(lines))

    cid = make_msgid()
    body = "".join(f"<p>{html.escape(line)}</p>" if line else "" for line in lines[:-1])
    body += f'<p><a href="{html.escape(link)}">Open the incident</a></p>'
    if snapshot:
        body += f'<p><img src="cid:{cid[1:-1]}" alt="Snapshot" style="max-width:480px"></p>'
    msg.add_alternative(f"<html><body>{body}</body></html>", subtype="html")
    if snapshot:
        msg.get_payload()[1].add_related(snapshot, "image", "jpeg", cid=cid)
    return msg


def build_test_message(*, sender: str) -> EmailMessage:
    msg = EmailMessage()
    msg["Subject"] = "Security Watch test email"
    msg["From"] = sender
    msg["To"] = sender
    msg["Date"] = formatdate(localtime=True)
    msg.set_content("This is a test. Security alerts will be delivered to this address.")
    return msg


def deliver(message: EmailMessage, recipients: list[str], settings: Settings) -> None:
    """Send over SMTP (implicit TLS on port 465, otherwise STARTTLS)."""
    if not settings.smtp_host or not settings.smtp_from:
        raise EmailNotConfigured("SMTP is not configured (set FG_SMTP_HOST and FG_SMTP_FROM)")
    context = ssl.create_default_context()
    if settings.smtp_port == 465:
        client = smtplib.SMTP_SSL(
            settings.smtp_host, settings.smtp_port, context=context, timeout=SMTP_TIMEOUT_S
        )
    else:
        client = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=SMTP_TIMEOUT_S)
    with client:
        if settings.smtp_port != 465:
            client.starttls(context=context)
        if settings.smtp_user:
            client.login(settings.smtp_user, settings.smtp_password)
        client.send_message(message, to_addrs=recipients)
