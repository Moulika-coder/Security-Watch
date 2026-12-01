from dataclasses import dataclass
from datetime import datetime

import httpx
import numpy as np

from fg_worker.vision.faces import FaceGallery


@dataclass(frozen=True)
class CameraConfig:
    id: int
    name: str
    source: str
    enabled: bool
    sensitivity: int
    fall_hold_seconds: float
    exit_zone: str | None = None
    checkout_zone: str | None = None
    mode: str = "shop"  # "shop" or "home"


class ApiClient:
    """Talks to the Security Watch API using the shared worker token."""

    def __init__(
        self, base_url: str, token: str, client: httpx.Client | None = None, timeout: float = 15.0
    ) -> None:
        self._http = client or httpx.Client(base_url=base_url, timeout=timeout)
        self._headers = {"X-Worker-Token": token}

    def camera_config(self, camera_id: int) -> CameraConfig:
        res = self._http.get(f"/api/v1/worker/cameras/{camera_id}", headers=self._headers)
        res.raise_for_status()
        return CameraConfig(**res.json())

    def face_gallery(self) -> FaceGallery:
        res = self._http.get("/api/v1/worker/faces", headers=self._headers)
        res.raise_for_status()
        body = res.json()
        people = [
            (p["person_id"], p["name"], [np.array(e, dtype=np.float32) for e in p["embeddings"]])
            for p in body["people"]
        ]
        return FaceGallery(people, body["threshold"])

    def report_fall(
        self,
        camera_id: int,
        detected_at: datetime,
        jpeg: bytes,
        person_id: int | None = None,
        incident_type: str = "fall",
        details: str = "",
        video_job_id: int | None = None,
    ) -> int | None:
        """Report an incident; returns its id so a video clip can be attached later."""
        data = {
            "camera_id": camera_id,
            "detected_at": detected_at.isoformat(),
            "type": incident_type,
            "details": details,
        }
        if person_id is not None:
            data["person_id"] = person_id
        if video_job_id is not None:
            data["video_job_id"] = video_job_id
        res = self._http.post(
            "/api/v1/worker/incidents",
            headers=self._headers,
            data=data,
            files={"snapshot": ("snapshot.jpg", jpeg, "image/jpeg")},
        )
        res.raise_for_status()
        try:
            return int(res.json()["id"])
        except (ValueError, KeyError, TypeError):
            return None

    def update_video_job(
        self,
        job_id: int,
        status: str | None = None,
        progress: int | None = None,
        error: str | None = None,
    ) -> None:
        body = {k: v for k, v in (("status", status), ("progress", progress), ("error", error))
                if v is not None}  # fmt: skip
        res = self._http.put(
            f"/api/v1/worker/video-jobs/{job_id}", headers=self._headers, json=body
        )
        res.raise_for_status()

    def upload_clip(self, incident_id: int, webm: bytes) -> None:
        res = self._http.put(
            f"/api/v1/worker/incidents/{incident_id}/clip",
            headers={**self._headers, "Content-Type": "video/webm"},
            content=webm,
            timeout=120.0,
        )
        res.raise_for_status()

    def push_frame(self, camera_id: int, jpeg: bytes) -> bool:
        """Send the latest annotated frame; returns whether a dashboard viewer is watching."""
        res = self._http.put(
            f"/api/v1/worker/cameras/{camera_id}/frame",
            headers={**self._headers, "Content-Type": "image/jpeg"},
            content=jpeg,
        )
        res.raise_for_status()
        return bool(res.json().get("watched"))

    def close(self) -> None:
        self._http.close()
