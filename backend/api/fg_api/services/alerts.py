"""Sending incident alerts, recording the outcome, and escalating unacknowledged incidents."""

import asyncio
import logging
import time
from datetime import UTC, datetime, timedelta

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from fg_api.core.config import get_settings
from fg_api.core.db import get_session_factory
from fg_api.models import Incident, IncidentStatus, Notification
from fg_api.routers.settings import load_settings
from fg_api.services import incident_service, notifier

log = logging.getLogger("fg_api.services.alerts")

SEND_ATTEMPTS = 3
RETRY_DELAY_S = 2.0
ESCALATION_POLL_S = 30.0


def _record(db: Session, incident: Incident, kind: str, status: str, count: int, error: str = ""):
    db.add(
        Notification(
            incident_id=incident.id, kind=kind, status=status, recipients=count, error=error[:300]
        )
    )
    db.commit()


def _snapshot_bytes(incident: Incident) -> bytes | None:
    path = incident_service.snapshot_path(incident)
    return path.read_bytes() if path else None


def send_incident_alert(
    incident_id: int, factory: sessionmaker[Session], escalation: bool = False
) -> None:
    """Email everyone on the alert list about an incident. Never raises; logs the outcome."""
    kind = "escalation" if escalation else "initial"
    with factory() as db:
        incident = db.get(Incident, incident_id)
        if incident is None:
            return
        app_settings = load_settings(db)
        recipients = [str(r) for r in app_settings.alert_recipients]
        if not recipients:
            log.warning("No alert recipients configured; incident %s not emailed", incident_id)
            _record(db, incident, kind, "skipped", 0, "No alert recipients configured")
            return

        settings = get_settings()
        try:
            message = notifier.build_incident_message(
                incident,
                sender=settings.smtp_from,
                public_url=settings.public_url,
                snapshot=_snapshot_bytes(incident),
                escalation_minutes=app_settings.escalation_minutes if escalation else None,
            )
        except Exception as exc:  # building must never take the API down
            log.exception("Could not build alert email")
            _record(db, incident, kind, "failed", len(recipients), f"Build error: {exc}")
            return

        error = ""
        for attempt in range(1, SEND_ATTEMPTS + 1):
            try:
                notifier.deliver(message, recipients, settings)
                log.info(
                    "Alert (%s) for incident %s sent to %s people",
                    kind,
                    incident_id,
                    len(recipients),
                )
                _record(db, incident, kind, "sent", len(recipients))
                return
            except notifier.EmailNotConfigured as exc:
                _record(db, incident, kind, "skipped", len(recipients), str(exc))
                log.warning("%s", exc)
                return
            except Exception as exc:  # smtplib raises many distinct errors
                error = f"{type(exc).__name__}: {exc}"
                log.warning("Alert email attempt %s/%s failed: %s", attempt, SEND_ATTEMPTS, error)
                if attempt < SEND_ATTEMPTS:
                    time.sleep(RETRY_DELAY_S * attempt)
        _record(db, incident, kind, "failed", len(recipients), error)


def run_escalation_pass(factory: sessionmaker[Session], now: datetime | None = None) -> int:
    """Escalate open, unacknowledged incidents older than the configured time. Returns the count."""
    now = now or datetime.now(UTC)
    with factory() as db:
        minutes = load_settings(db).escalation_minutes
        if minutes <= 0:
            return 0
        due = db.scalars(
            select(Incident).where(
                Incident.status == IncidentStatus.open,
                Incident.escalated_at.is_(None),
                Incident.detected_at <= now - timedelta(minutes=minutes),
            )
        ).all()
        ids = [incident.id for incident in due]
        for incident in due:
            incident.escalated_at = now  # mark first so a slow SMTP server can't cause repeats
        db.commit()
    for incident_id in ids:
        send_incident_alert(incident_id, factory, escalation=True)
    return len(ids)


async def escalation_loop() -> None:
    factory = get_session_factory()
    while True:
        await asyncio.sleep(ESCALATION_POLL_S)
        try:
            await run_in_threadpool(run_escalation_pass, factory)
        except Exception:
            log.exception("Escalation pass failed")
