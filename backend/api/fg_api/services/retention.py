"""Delete old incidents together with their snapshots and video clips (the retention setting)."""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from fg_api.models import Incident
from fg_api.routers.settings import load_settings
from fg_api.services import incident_service

log = logging.getLogger("fg_api.retention")

PURGE_INTERVAL_S = 6 * 3600


def purge_old_incidents(db: Session, now: datetime | None = None) -> int:
    """Remove incidents older than the retention period; returns how many were deleted."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=load_settings(db).retention_days)
    old = list(db.scalars(select(Incident).where(Incident.detected_at < cutoff)))
    for incident in old:
        for path in (
            incident_service.snapshot_path(incident),
            incident_service.clip_path(incident),
        ):
            if path:
                path.unlink(missing_ok=True)
        db.delete(incident)
    db.commit()
    return len(old)


async def purge_loop(factory: sessionmaker[Session]) -> None:
    while True:
        try:
            with factory() as db:
                removed = await asyncio.to_thread(purge_old_incidents, db)
            if removed:
                log.info("Retention: deleted %s old incidents", removed)
        except Exception:
            log.exception("Retention purge failed")
        await asyncio.sleep(PURGE_INTERVAL_S)
