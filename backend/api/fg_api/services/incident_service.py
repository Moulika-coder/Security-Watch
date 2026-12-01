import uuid
from datetime import datetime
from pathlib import Path

from sqlalchemy.orm import Session

from fg_api.core.config import get_settings
from fg_api.models import Camera, Incident, Person, VideoJob

INCIDENT_TYPES = ("fall", "theft", "intrusion")
MAX_SNAPSHOT_BYTES = 5 * 1024 * 1024
MAX_CLIP_BYTES = 30 * 1024 * 1024
_JPEG_MAGIC = b"\xff\xd8\xff"
_WEBM_MAGIC = b"\x1a\x45\xdf\xa3"  # EBML header, also used by Matroska/WebM


class InvalidSnapshot(ValueError):
    pass


class InvalidClip(ValueError):
    pass


def snapshot_dir() -> Path:
    path = get_settings().data_dir / "snapshots"
    path.mkdir(parents=True, exist_ok=True)
    return path


def snapshot_path(incident: Incident) -> Path | None:
    """Absolute path of the incident's snapshot, or None. The name is server-generated."""
    if not incident.snapshot_file:
        return None
    path = snapshot_dir() / Path(incident.snapshot_file).name
    return path if path.is_file() else None


def clip_dir() -> Path:
    path = get_settings().data_dir / "clips"
    path.mkdir(parents=True, exist_ok=True)
    return path


def clip_path(incident: Incident) -> Path | None:
    """Absolute path of the incident's video clip, or None. The name is server-generated."""
    if not incident.clip_file:
        return None
    path = clip_dir() / Path(incident.clip_file).name
    return path if path.is_file() else None


def save_clip(db: Session, incident: Incident, data: bytes) -> None:
    """Attach a WebM clip (replacing any earlier one)."""
    if len(data) > MAX_CLIP_BYTES:
        raise InvalidClip("Clip too large")
    if not data.startswith(_WEBM_MAGIC):
        raise InvalidClip("Clip must be a WebM video")
    old = clip_path(incident)
    filename = f"{uuid.uuid4().hex}.webm"
    (clip_dir() / filename).write_bytes(data)
    incident.clip_file = filename
    db.commit()
    if old:
        old.unlink(missing_ok=True)


def create_incident(
    db: Session,
    camera: Camera,
    snapshot: bytes | None,
    detected_at: datetime | None = None,
    person_id: int | None = None,
    incident_type: str = "fall",
    details: str = "",
    video_job: VideoJob | None = None,
) -> Incident:
    if incident_type not in INCIDENT_TYPES:
        raise ValueError(f"Unknown incident type: {incident_type}")
    if snapshot is not None:
        if len(snapshot) > MAX_SNAPSHOT_BYTES:
            raise InvalidSnapshot("Snapshot too large")
        if not snapshot.startswith(_JPEG_MAGIC):
            raise InvalidSnapshot("Snapshot must be a JPEG image")
    filename = None
    if snapshot:
        filename = f"{uuid.uuid4().hex}.jpg"
        (snapshot_dir() / filename).write_bytes(snapshot)
    person = db.get(Person, person_id) if person_id else None
    incident = Incident(
        camera_id=camera.id,
        camera_name=f"Video: {video_job.filename}"[:80] if video_job else camera.name,
        video_job_id=video_job.id if video_job else None,
        type=incident_type,
        details=details.strip()[:300],
        snapshot_file=filename,
        person_id=person.id if person else None,
        person_name=person.name if person else None,
    )
    if detected_at:
        incident.detected_at = detected_at
    db.add(incident)
    db.commit()
    return incident
