from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field

from fg_api.models import IncidentStatus, Role

Password = Annotated[str, Field(min_length=10, max_length=128)]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- auth ---
class LoginRequest(BaseModel):
    email: str = Field(max_length=254)
    password: str = Field(max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(max_length=128)
    new_password: Password


# --- users ---
class UserOut(ORMModel):
    id: int
    email: str
    full_name: str
    role: Role
    is_active: bool
    created_at: datetime


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=1, max_length=120)
    password: Password
    role: Role = Role.operator


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=120)
    role: Role | None = None
    is_active: bool | None = None
    password: Password | None = None


# --- cameras ---
def _check_zone(value: str | None) -> str | None:
    """An exit zone is "x1,y1,x2,y2" as fractions of the frame, with x1 < x2 and y1 < y2."""
    if value is None or value == "":
        return None
    try:
        x1, y1, x2, y2 = (float(part) for part in value.split(","))
    except ValueError:
        raise ValueError("Exit zone must be four numbers: x1,y1,x2,y2") from None
    if not (0 <= x1 < x2 <= 1 and 0 <= y1 < y2 <= 1):
        raise ValueError("Exit zone must be inside the frame (0 to 1) with x1<x2 and y1<y2")
    return f"{x1:.4f},{y1:.4f},{x2:.4f},{y2:.4f}"


ExitZone = Annotated[str | None, AfterValidator(_check_zone)]


Mode = Literal["shop", "home"]


class CameraBase(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    location: str = Field(default="", max_length=120)
    enabled: bool = True
    sensitivity: int = Field(default=5, ge=1, le=10)
    fall_hold_seconds: float = Field(default=3.0, ge=1.0, le=30.0)
    exit_zone: ExitZone = None
    checkout_zone: ExitZone = None
    mode: Mode = "shop"


class CameraCreate(CameraBase):
    source: str = Field(min_length=1, max_length=500, description="Device index or rtsp:// URL")


class CameraUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    location: str | None = Field(default=None, max_length=120)
    enabled: bool | None = None
    sensitivity: int | None = Field(default=None, ge=1, le=10)
    fall_hold_seconds: float | None = Field(default=None, ge=1.0, le=30.0)
    source: str | None = Field(default=None, min_length=1, max_length=500)
    mode: Mode | None = None
    exit_zone: ExitZone = None
    checkout_zone: ExitZone = None


class CameraOut(CameraBase, ORMModel):
    id: int
    source_hint: str
    created_at: datetime


class CameraTestResult(BaseModel):
    ok: bool
    message: str
    width: int | None = None
    height: int | None = None


# --- incidents ---
class IncidentOut(ORMModel):
    id: int
    camera_id: int | None
    camera_name: str
    type: str
    status: IncidentStatus
    detected_at: datetime
    has_snapshot: bool
    has_clip: bool
    details: str
    person_id: int | None
    person_name: str | None
    person_unknown: bool
    acknowledged_by_id: int | None
    acknowledged_at: datetime | None
    resolved_at: datetime | None
    notes: str


# --- uploaded video analysis ---
class VideoJobOut(ORMModel):
    id: int
    filename: str
    status: str
    progress: int
    error: str
    camera_id: int | None
    mode: str
    created_at: datetime
    upload_seconds: float | None
    started_at: datetime | None
    finished_at: datetime | None
    incident_ids: list[int] = []


class VideoJobUpdate(BaseModel):
    status: Literal["running", "done", "failed"] | None = None
    progress: int | None = Field(default=None, ge=0, le=100)
    error: str | None = Field(default=None, max_length=300)


class IncidentAction(BaseModel):
    notes: str = Field(default="", max_length=1000)


class IncidentPage(BaseModel):
    items: list[IncidentOut]
    total: int


# --- people / faces ---
class PersonCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    notes: str = Field(default="", max_length=300)
    consent: bool = False


class PersonUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    notes: str | None = Field(default=None, max_length=300)
    consent: bool | None = None


class PersonOut(ORMModel):
    id: int
    name: str
    notes: str
    consent: bool
    consent_at: datetime | None
    sample_count: int
    created_at: datetime


class RejectedPhoto(BaseModel):
    filename: str
    reason: str


class EnrollResult(BaseModel):
    accepted: int
    rejected: list[RejectedPhoto]
    sample_count: int


class GalleryPerson(BaseModel):
    person_id: int
    name: str
    embeddings: list[list[float]]


class FaceGalleryOut(BaseModel):
    threshold: float
    people: list[GalleryPerson]


class WorkerCameraConfig(BaseModel):
    id: int
    name: str
    source: str
    enabled: bool
    sensitivity: int
    fall_hold_seconds: float
    exit_zone: str | None = None
    checkout_zone: str | None = None
    mode: str = "shop"


# --- app settings ---
class AppSettings(BaseModel):
    alert_recipients: list[EmailStr] = []
    retention_days: int = Field(default=30, ge=1, le=3650)
    face_match_threshold: float = Field(default=0.363, ge=0.0, le=1.0)
    escalation_minutes: int = Field(default=5, ge=0, le=240, description="0 = never escalate")


class AppSettingsUpdate(BaseModel):
    alert_recipients: list[EmailStr] | None = None
    retention_days: int | None = Field(default=None, ge=1, le=3650)
    face_match_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    escalation_minutes: int | None = Field(default=None, ge=0, le=240)


class NotificationOut(ORMModel):
    id: int
    kind: str
    status: str
    recipients: int
    error: str
    created_at: datetime


class TestEmailResult(BaseModel):
    sent_to: int
