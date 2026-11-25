from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from fastapi.responses import FileResponse
from sqlalchemy import func, select

from fg_api.core.deps import CurrentUser, DbSession, audit
from fg_api.models import Incident, IncidentStatus, Notification
from fg_api.schemas import IncidentAction, IncidentOut, IncidentPage, NotificationOut
from fg_api.services import incident_service
from fg_api.services.realtime import hub, incident_event

router = APIRouter(prefix="/incidents", tags=["incidents"])

_ACTIVE = (IncidentStatus.open, IncidentStatus.acknowledged)


def _get_or_404(db: DbSession, incident_id: int) -> Incident:
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Incident not found")
    return incident


@router.get("", response_model=IncidentPage)
def list_incidents(
    _: CurrentUser,
    db: DbSession,
    status_filter: Annotated[IncidentStatus | None, Query(alias="status")] = None,
    camera_id: int | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 25,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> IncidentPage:
    query = select(Incident)
    if status_filter:
        query = query.where(Incident.status == status_filter)
    if camera_id:
        query = query.where(Incident.camera_id == camera_id)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.scalars(
        query.order_by(Incident.detected_at.desc(), Incident.id.desc()).limit(limit).offset(offset)
    )
    return IncidentPage(items=[IncidentOut.model_validate(r) for r in rows], total=total)


@router.get("/{incident_id}", response_model=IncidentOut)
def get_incident(incident_id: int, _: CurrentUser, db: DbSession) -> Incident:
    return _get_or_404(db, incident_id)


@router.get("/{incident_id}/notifications", response_model=list[NotificationOut])
def list_notifications(incident_id: int, _: CurrentUser, db: DbSession) -> list[Notification]:
    _get_or_404(db, incident_id)
    return list(
        db.scalars(
            select(Notification)
            .where(Notification.incident_id == incident_id)
            .order_by(Notification.id)
        )
    )


@router.get("/{incident_id}/snapshot")
def get_snapshot(incident_id: int, _: CurrentUser, db: DbSession) -> FileResponse:
    path = incident_service.snapshot_path(_get_or_404(db, incident_id))
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No snapshot")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private"})


@router.get("/{incident_id}/clip")
def get_clip(incident_id: int, _: CurrentUser, db: DbSession) -> FileResponse:
    path = incident_service.clip_path(_get_or_404(db, incident_id))
    if path is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No video clip")
    return FileResponse(path, media_type="video/webm", headers={"Cache-Control": "private"})


def _transition(
    db: DbSession,
    user,
    incident_id: int,
    body: IncidentAction | None,
    allowed_from: tuple[IncidentStatus, ...],
    to: IncidentStatus,
) -> Incident:
    incident = _get_or_404(db, incident_id)
    if incident.status not in allowed_from:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Cannot move an incident from {incident.status} to {to}"
        )
    now = datetime.now(UTC)
    incident.status = to
    if to == IncidentStatus.acknowledged:
        incident.acknowledged_by_id, incident.acknowledged_at = user.id, now
    else:
        incident.resolved_at = now
        incident.acknowledged_by_id = incident.acknowledged_by_id or user.id
        incident.acknowledged_at = incident.acknowledged_at or now
    if body and body.notes:
        incident.notes = body.notes
    audit(db, user, f"incident_{to.value}", str(incident.id))
    db.commit()
    hub.publish(
        incident_event(
            "incident_updated", IncidentOut.model_validate(incident).model_dump(mode="json")
        )
    )
    return incident


@router.post("/{incident_id}/acknowledge", response_model=IncidentOut)
def acknowledge(
    incident_id: int, user: CurrentUser, db: DbSession, body: IncidentAction | None = None
) -> Incident:
    return _transition(
        db, user, incident_id, body, (IncidentStatus.open,), IncidentStatus.acknowledged
    )


@router.post("/{incident_id}/resolve", response_model=IncidentOut)
def resolve(
    incident_id: int, user: CurrentUser, db: DbSession, body: IncidentAction | None = None
) -> Incident:
    return _transition(db, user, incident_id, body, _ACTIVE, IncidentStatus.resolved)


@router.post("/{incident_id}/false-alarm", response_model=IncidentOut)
def false_alarm(
    incident_id: int, user: CurrentUser, db: DbSession, body: IncidentAction | None = None
) -> Incident:
    return _transition(db, user, incident_id, body, _ACTIVE, IncidentStatus.false_alarm)
