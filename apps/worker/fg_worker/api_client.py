from dataclasses import dataclass
from datetime import datetime

import httpx


@dataclass(frozen=True)
class CameraConfig:
    id: int
    name: str
    source: str
    enabled: bool
    sensitivity: int
    fall_hold_seconds: float


class ApiClient:
    """Talks to the Fall Guard API using the shared worker token."""

    def __init__(
        self, base_url: str, token: str, client: httpx.Client | None = None, timeout: float = 15.0
    ) -> None:
        self._http = client or httpx.Client(base_url=base_url, timeout=timeout)
        self._headers = {"X-Worker-Token": token}

    def camera_config(self, camera_id: int) -> CameraConfig:
        res = self._http.get(f"/api/v1/worker/cameras/{camera_id}", headers=self._headers)
        res.raise_for_status()
        return CameraConfig(**res.json())

    def report_fall(self, camera_id: int, detected_at: datetime, jpeg: bytes) -> None:
        res = self._http.post(
            "/api/v1/worker/incidents",
            headers=self._headers,
            data={"camera_id": camera_id, "detected_at": detected_at.isoformat()},
            files={"snapshot": ("snapshot.jpg", jpeg, "image/jpeg")},
        )
        res.raise_for_status()

    def close(self) -> None:
        self._http.close()
