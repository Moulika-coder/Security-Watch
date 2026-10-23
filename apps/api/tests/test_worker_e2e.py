"""The worker's real API client and reporter talking to the real FastAPI app."""

from datetime import UTC, datetime

import pytest
from fg_api.config import get_settings
from fg_worker.api_client import ApiClient
from fg_worker.service import IncidentReporter

JPEG = b"\xff\xd8\xff\xe0" + b"1" * 32


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)


def test_fall_flows_from_worker_to_api_incident_list(client, admin_headers):
    cam = client.post(
        "/api/v1/cameras",
        headers=admin_headers,
        json={"name": "Laptop", "source": "0", "sensitivity": 7, "fall_hold_seconds": 2.0},
    ).json()

    api = ApiClient("http://testserver", get_settings().worker_token, client=client)
    config = api.camera_config(cam["id"])
    assert (config.sensitivity, config.fall_hold_seconds, config.source) == (7, 2.0, "0")

    reporter = IncidentReporter(api, cam["id"], attempts=1)
    reporter.submit(datetime(2026, 3, 4, 12, 0, tzinfo=UTC), JPEG)
    reporter.close(timeout_s=10)

    page = client.get("/api/v1/incidents", headers=admin_headers).json()
    assert page["total"] == 1
    incident = page["items"][0]
    assert incident["status"] == "open" and incident["camera_name"] == "Laptop"
    assert incident["detected_at"].startswith("2026-03-04T12:00")
    snap = client.get(f"/api/v1/incidents/{incident['id']}/snapshot", headers=admin_headers)
    assert snap.content == JPEG
