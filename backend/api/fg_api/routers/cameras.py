from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Response, status
from fg_worker import capture
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from fg_api.core.deps import AdminUser, CurrentUser, DbSession, audit
from fg_api.core.security import decrypt_secret, encrypt_secret
from fg_api.models import Camera
from fg_api.schemas import CameraCreate, CameraOut, CameraTestResult, CameraUpdate
from fg_api.services.live_frames import live_frames

router = APIRouter(prefix="/cameras", tags=["cameras"])


def mask_source(source: str) -> str:
    """Describe a camera source without exposing credentials embedded in a URL."""
    parts = urlsplit(source)
    if not parts.scheme or not parts.hostname:
        return source
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{parts.hostname}{port}{parts.path}"


def to_out(camera: Camera) -> CameraOut:
    return CameraOut(
        **{c: getattr(camera, c) for c in CameraOut.model_fields if c != "source_hint"},
        source_hint=mask_source(decrypt_secret(camera.source_encrypted)),
    )


def _get_or_404(db: DbSession, camera_id: int) -> Camera:
    camera = db.get(Camera, camera_id)
    if camera is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Camera not found")
    return camera


def _commit(db: DbSession) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "Camera name already in use") from None


@router.get("", response_model=list[CameraOut])
def list_cameras(_: CurrentUser, db: DbSession) -> list[CameraOut]:
    return [to_out(c) for c in db.scalars(select(Camera).order_by(Camera.id))]


@router.get("/{camera_id}", response_model=CameraOut)
def get_camera(camera_id: int, _: CurrentUser, db: DbSession) -> CameraOut:
    return to_out(_get_or_404(db, camera_id))


@router.get("/{camera_id}/frame")
def live_frame(camera_id: int, _: CurrentUser, db: DbSession) -> Response:
    """Newest annotated frame from the worker (face name tags included); 204 if none yet."""
    _get_or_404(db, camera_id)
    jpeg = live_frames.latest(camera_id)
    headers = {"Cache-Control": "no-store"}
    if jpeg is None:
        return Response(status_code=status.HTTP_204_NO_CONTENT, headers=headers)
    return Response(jpeg, media_type="image/jpeg", headers=headers)


@router.post("", response_model=CameraOut, status_code=status.HTTP_201_CREATED)
def create_camera(body: CameraCreate, admin: AdminUser, db: DbSession) -> CameraOut:
    data = body.model_dump(exclude={"source"})
    camera = Camera(**data, source_encrypted=encrypt_secret(body.source))
    db.add(camera)
    audit(db, admin, "camera_create", body.name)
    _commit(db)
    return to_out(camera)


@router.patch("/{camera_id}", response_model=CameraOut)
def update_camera(camera_id: int, body: CameraUpdate, admin: AdminUser, db: DbSession) -> CameraOut:
    camera = _get_or_404(db, camera_id)
    changes = body.model_dump(exclude_unset=True, exclude_none=True)
    for zone in ("exit_zone", "checkout_zone"):
        if zone in body.model_fields_set:  # explicitly sent, null clears it
            setattr(camera, zone, getattr(body, zone))
            changes.pop(zone, None)
    if "source" in changes:
        camera.source_encrypted = encrypt_secret(changes.pop("source"))
    for field, value in changes.items():
        setattr(camera, field, value)
    audit(db, admin, "camera_update", camera.name)
    _commit(db)
    return to_out(camera)


@router.delete("/{camera_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_camera(camera_id: int, admin: AdminUser, db: DbSession) -> None:
    camera = _get_or_404(db, camera_id)
    audit(db, admin, "camera_delete", camera.name)
    db.delete(camera)
    db.commit()


@router.post("/{camera_id}/test", response_model=CameraTestResult)
def test_camera(camera_id: int, _: AdminUser, db: DbSession) -> CameraTestResult:
    camera = _get_or_404(db, camera_id)
    ok, message, size = capture.probe(decrypt_secret(camera.source_encrypted))
    return CameraTestResult(
        ok=ok, message=message, width=size[0] if size else None, height=size[1] if size else None
    )
