"""Endpoints used by the detection worker, authenticated with a shared token."""

import secrets
from datetime import UTC, datetime
from typing import Annotated

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    Header,
    HTTPException,
    Request,
    UploadFile,
    status,
)
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from fg_api.core.config import get_settings
from fg_api.core.db import get_session_factory
from fg_api.core.deps import DbSession
from fg_api.core.security import decrypt_secret
from fg_api.models import Camera, Incident, Person, VideoJob
from fg_api.routers.settings import load_settings
from fg_api.schemas import (
    FaceGalleryOut,
    GalleryPerson,
    IncidentOut,
    VideoJobUpdate,
    WorkerCameraConfig,
)
from fg_api.services import alerts, face_service, incident_service
from fg_api.services.live_frames import MAX_FRAME_BYTES, live_frames
from fg_api.services.realtime import hub, incident_event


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
        exit_zone=camera.exit_zone,
        checkout_zone=camera.checkout_zone,
        mode=camera.mode,
    )


@router.get("/faces", response_model=FaceGalleryOut)
def face_gallery(db: DbSession) -> FaceGalleryOut:
    """Embeddings of consenting people, for the worker's in-memory matcher."""
    people = db.scalars(select(Person).where(Person.consent).order_by(Person.id))
    return FaceGalleryOut(
        threshold=load_settings(db).face_match_threshold,
        people=[
            GalleryPerson(
                person_id=p.id,
                name=p.name,
                embeddings=[
                    face_service.unpack_embedding(e.embedding_encrypted).tolist()
                    for e in p.embeddings
                ],
            )
            for p in people
            if p.embeddings
        ],
    )


@router.put("/cameras/{camera_id}/frame")
async def push_frame(camera_id: int, request: Request, db: DbSession) -> dict[str, bool]:
    """Receive the latest annotated JPEG; tell the worker whether anyone is watching."""
    _camera_or_404(db, camera_id)
    data = await request.body()
    if not data or len(data) > MAX_FRAME_BYTES or not data.startswith(b"\xff\xd8"):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Expected a JPEG image")
    live_frames.put(camera_id, data)
    return {"watched": live_frames.is_watched(camera_id)}


@router.post("/incidents", response_model=IncidentOut, status_code=status.HTTP_201_CREATED)
async def report_incident(
    db: DbSession,
    background: BackgroundTasks,
    factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    camera_id: Annotated[int, Form()],
    detected_at: Annotated[datetime | None, Form()] = None,
    person_id: Annotated[int | None, Form()] = None,
    snapshot: Annotated[UploadFile | None, File()] = None,
    type: Annotated[str, Form()] = "fall",  # noqa: A002 - public form field name
    details: Annotated[str, Form()] = "",
    video_job_id: Annotated[int | None, Form()] = None,
):
    camera = _camera_or_404(db, camera_id)
    video_job = db.get(VideoJob, video_job_id) if video_job_id else None
    if video_job_id and video_job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Video job not found")
    if type not in incident_service.INCIDENT_TYPES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Unknown incident type")
    data = await snapshot.read(incident_service.MAX_SNAPSHOT_BYTES + 1) if snapshot else None
    try:
        incident = incident_service.create_incident(
            db,
            camera,
            data,
            detected_at,
            person_id,
            incident_type=type,
            details=details,
            video_job=video_job,
        )
    except incident_service.InvalidSnapshot as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    hub.publish(
        incident_event(
            "incident_created", IncidentOut.model_validate(incident).model_dump(mode="json")
        )
    )
    background.add_task(alerts.send_incident_alert, incident.id, factory)  # after the response
    return incident


@router.put("/video-jobs/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def update_video_job(job_id: int, body: VideoJobUpdate, db: DbSession) -> None:
    """Progress and result reports from the analysis process."""
    job = db.get(VideoJob, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Video job not found")
    if body.status:
        job.status = body.status
        if body.status in ("done", "failed"):
            job.finished_at = datetime.now(UTC)
    if body.progress is not None:
        job.progress = body.progress
    if body.error is not None:
        job.error = body.error
    db.commit()


@router.put("/incidents/{incident_id}/clip", status_code=status.HTTP_204_NO_CONTENT)
async def upload_clip(incident_id: int, request: Request, db: DbSession) -> None:
    """Attach the video recorded around an incident (sent after the post-incident footage)."""
    incident = db.get(Incident, incident_id)
    if incident is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Incident not found")
    data = await request.body()
    try:
        incident_service.save_clip(db, incident, data)
    except incident_service.InvalidClip as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from None
    hub.publish(
        incident_event(
            "incident_updated", IncidentOut.model_validate(incident).model_dump(mode="json")
        )
    )
