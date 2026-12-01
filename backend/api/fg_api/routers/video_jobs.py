"""Upload a video and have it analysed for falls and theft."""

import time
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
    status,
)
from fg_worker import capture
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from fg_api.core.db import get_session_factory
from fg_api.core.deps import CurrentUser, DbSession, audit
from fg_api.models import Camera, Incident, VideoJob
from fg_api.schemas import Mode, VideoJobOut
from fg_api.services import video_runner as runner

router = APIRouter(prefix="/video-jobs", tags=["video"])

_CHUNK = 1024 * 1024


def _to_out(db: Session, job: VideoJob) -> VideoJobOut:
    ids = db.scalars(
        select(Incident.id).where(Incident.video_job_id == job.id).order_by(Incident.id)
    )
    out = VideoJobOut.model_validate(job)
    out.incident_ids = list(ids)
    return out


def _get_or_404(db: Session, job_id: int) -> VideoJob:
    job = db.get(VideoJob, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Video not found")
    return job


@router.post("", response_model=VideoJobOut, status_code=status.HTTP_201_CREATED)
def upload_video(
    request: Request,
    user: CurrentUser,
    db: DbSession,
    factory: Annotated[sessionmaker[Session], Depends(get_session_factory)],
    file: Annotated[UploadFile, File()],
    camera_id: Annotated[int | None, Form()] = None,
    mode: Annotated[Mode | None, Form()] = None,  # default: the camera's mode
) -> VideoJobOut:
    name = Path(file.filename or "video").name[:200] or "video"
    ext = Path(name).suffix.lower()
    if ext not in runner.VIDEO_EXTENSIONS:
        allowed = ", ".join(runner.VIDEO_EXTENSIONS)
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, f"Use a video file ({allowed})")
    camera = (
        db.get(Camera, camera_id) if camera_id else db.scalar(select(Camera).order_by(Camera.id))
    )
    if camera is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Add a camera first; results are filed to it")

    stored = f"{uuid.uuid4().hex}{ext}"
    path = runner.video_dir() / stored
    size = 0
    try:
        with open(path, "wb") as out:
            while chunk := file.file.read(_CHUNK):
                size += len(chunk)
                if size > runner.MAX_VIDEO_BYTES:
                    raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Video is too large")
                out.write(chunk)
        ok, message, _ = capture.probe(str(path))
        if not ok:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, f"Could not read this video: {message}"
            )
    except Exception:
        path.unlink(missing_ok=True)
        raise

    job = VideoJob(
        filename=name,
        stored_file=stored,
        camera_id=camera.id,
        mode=mode or camera.mode,
        created_by_id=user.id,
        # from the first byte of the request until the file was saved and verified
        upload_seconds=round(time.perf_counter() - request.state.received_at, 2),
    )
    db.add(job)
    audit(db, user, "video_upload", name)
    db.commit()
    runner.video_runner.kick(factory)
    return _to_out(db, job)


@router.get("", response_model=list[VideoJobOut])
def list_videos(
    _: CurrentUser, db: DbSession, limit: Annotated[int, Query(ge=1, le=100)] = 30
) -> list[VideoJobOut]:
    jobs = db.scalars(select(VideoJob).order_by(VideoJob.id.desc()).limit(limit))
    return [_to_out(db, j) for j in jobs]


@router.get("/{job_id}", response_model=VideoJobOut)
def get_video(job_id: int, _: CurrentUser, db: DbSession) -> VideoJobOut:
    return _to_out(db, _get_or_404(db, job_id))


@router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_video(job_id: int, user: CurrentUser, db: DbSession) -> None:
    """Stop the analysis if running and delete the uploaded file. Incidents already raised stay."""
    job = _get_or_404(db, job_id)
    runner.video_runner.cancel(job.id)
    runner.video_path(job).unlink(missing_ok=True)
    audit(db, user, "video_delete", job.filename)
    db.delete(job)
    db.commit()
