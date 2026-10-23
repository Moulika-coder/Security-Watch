"""Endpoints used by the detection worker, authenticated with a shared token."""

import secrets
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Header, HTTPException, UploadFile, status

from fg_api import incident_service
from fg_api.config import get_settings
from fg_api.deps import DbSession
from fg_api.models import Camera
from fg_api.schemas import IncidentOut, WorkerCameraConfig
from fg_api.security import decrypt_secret


def require_worker(x_worker_token: Annotated[str | None, Header()] = None) -> None:
    expected = get_settings().worker_token
    if not x_worker_token or not secrets.compare_digest(x_worker_token, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid worker token")


router = APIRouter(prefix="/worker", tags=["worker"], dependencies=[Depends(require_worker)])


def _camera_or_404(db: DbSession, camera_id: int) -> Camera:
    camera = db.get(Camera, camera_id)
    if camera is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Camera not found")
    return camera


@router.get("/cameras/{camera_id}", response_model=WorkerCameraConfig)
def camera_config(camera_id: int, db: DbSession) -> WorkerCameraConfig:
    camera = _camera_or_404(db, camera_id)
    return WorkerCameraConfig(
        id=camera.id,
        name=camera.name,
        source=decrypt_secret(camera.source_encrypted),
        enabled=camera.enabled,
        sensitivity=camera.sensitivity,
        fall_hold_seconds=camera.fall_hold_seconds,
    )


@router.post("/incidents", response_model=IncidentOut, status_code=status.HTTP_201_CREATED)
async def report_incident(
    db: DbSession,
    camera_id: Annotated[int, Form()],
    detected_at: Annotated[datetime | None, Form()] = None,
    snapshot: Annotated[UploadFile | None, File()] = None,
):
    camera = _camera_or_404(db, camera_id)
    data = await snapshot.read(incident_service.MAX_SNAPSHOT_BYTES + 1) if snapshot else None
    try:
        return incident_service.create_incident(db, camera, data, detected_at)
    except incident_service.InvalidSnapshot as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
