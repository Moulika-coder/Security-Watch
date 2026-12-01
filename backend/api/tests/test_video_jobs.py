import time
from datetime import UTC, datetime, timedelta

import cv2
import numpy as np
import pytest
from fg_api.core.config import get_settings
from fg_api.models import VideoJob
from fg_api.services import retention, video_runner
from fg_api.services.video_runner import video_path

VIDEOS = "/api/v1/video-jobs"
CAMERAS = "/api/v1/cameras"
WORKER = "/api/v1/worker"
WORKER_HEADERS = {"X-Worker-Token": "test-worker-token"}
JPEG = b"\xff\xd8\xff\xe0" + b"0" * 64


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(get_settings(), "data_dir", tmp_path)


@pytest.fixture
def camera_id(client, admin_headers):
    return client.post(CAMERAS, headers=admin_headers, json={"name": "Shop", "source": "0"}).json()[
        "id"
    ]


@pytest.fixture
def mp4(tmp_path):
    path = tmp_path / "source.mp4"
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 10, (160, 120))
    for i in range(10):
        writer.write(np.full((120, 160, 3), i * 20, np.uint8))
    writer.release()
    return path.read_bytes()


def upload(client, headers, content, name="theft.mp4", **data):
    return client.post(
        VIDEOS, headers=headers, files={"file": (name, content, "video/mp4")}, data=data
    )


def test_upload_creates_a_queued_job_and_stores_the_file(client, admin_headers, camera_id, mp4):
    res = upload(client, admin_headers, mp4)
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["filename"] == "theft.mp4"
    assert body["status"] == "queued"  # the runner is disabled while testing
    assert body["camera_id"] == camera_id
    assert body["incident_ids"] == []
    with_file = list(video_runner.video_dir().glob("*.mp4"))
    assert len(with_file) == 1
    assert client.get(f"{VIDEOS}/{body['id']}", headers=admin_headers).json()["id"] == body["id"]
    assert [j["id"] for j in client.get(VIDEOS, headers=admin_headers).json()] == [body["id"]]


def test_upload_duration_and_analysis_times_are_recorded(
    client, admin_headers, camera_id, mp4, db_factory, monkeypatch
):
    began = time.perf_counter()
    job = upload(client, admin_headers, mp4).json()
    elapsed = time.perf_counter() - began
    assert 0 <= job["upload_seconds"] <= elapsed + 0.01
    assert job["started_at"] is None and job["finished_at"] is None  # still queued

    def spawn(job_id, path, cam, mode):
        def finish():
            time.sleep(0.2)
            client.put(
                f"{WORKER}/video-jobs/{job_id}",
                headers=WORKER_HEADERS,
                json={"status": "done", "progress": 100},
            )
            return 0

        return FakeProcess(finish)

    runner = video_runner.VideoRunner()
    runner.test_mode = True
    monkeypatch.setattr(runner, "spawn", spawn)
    runner.kick(db_factory)
    # wait for the runner thread to finish completely: the in-memory test database has one
    # connection, so reading while it is still writing is unreliable
    assert wait_until(lambda: not runner._active)
    assert status_of(db_factory, job["id"]) == "done"
    done = client.get(f"{VIDEOS}/{job['id']}", headers=admin_headers).json()
    started = datetime.fromisoformat(done["started_at"])
    finished = datetime.fromisoformat(done["finished_at"])
    seconds = (finished.replace(tzinfo=None) - started.replace(tzinfo=None)).total_seconds()
    assert 0.15 <= seconds < 5  # the analysis took about 0.2 s


def test_operators_can_upload_but_anonymous_cannot(client, operator_headers, camera_id, mp4):
    assert upload(client, {}, mp4).status_code == 401
    assert upload(client, operator_headers, mp4).status_code == 201


def test_rejects_wrong_extension_unreadable_video_and_missing_camera(client, admin_headers, mp4):
    assert upload(client, admin_headers, mp4).status_code == 409  # no camera yet
    client.post(CAMERAS, headers=admin_headers, json={"name": "Shop", "source": "0"})
    assert upload(client, admin_headers, mp4, name="notes.txt").status_code == 422
    bad = upload(client, admin_headers, b"this is not a video", name="fake.mp4")
    assert bad.status_code == 422
    assert "Could not read" in bad.json()["detail"]
    assert list(video_runner.video_dir().iterdir()) == []  # nothing left behind


def test_too_large_upload_is_refused_and_cleaned_up(
    client, admin_headers, camera_id, mp4, monkeypatch
):
    monkeypatch.setattr(video_runner, "MAX_VIDEO_BYTES", 100)
    assert upload(client, admin_headers, mp4).status_code == 413
    assert list(video_runner.video_dir().iterdir()) == []


def test_delete_removes_the_file_but_keeps_incidents(client, admin_headers, camera_id, mp4):
    job = upload(client, admin_headers, mp4).json()
    incident = client.post(
        f"{WORKER}/incidents",
        headers=WORKER_HEADERS,
        data={"camera_id": camera_id, "type": "theft", "video_job_id": job["id"]},
        files={"snapshot": ("s.jpg", JPEG, "image/jpeg")},
    ).json()
    assert client.delete(f"{VIDEOS}/{job['id']}", headers=admin_headers).status_code == 204
    assert list(video_runner.video_dir().iterdir()) == []
    assert client.get(f"{VIDEOS}/{job['id']}", headers=admin_headers).status_code == 404
    kept = client.get(f"/api/v1/incidents/{incident['id']}", headers=admin_headers)
    assert kept.status_code == 200


def test_worker_reports_progress_and_incidents_appear_on_the_job(
    client, admin_headers, camera_id, mp4
):
    job = upload(client, admin_headers, mp4, name="Aisle 3.mp4").json()
    url = f"{WORKER}/video-jobs/{job['id']}"
    assert (
        client.put(
            url, headers=WORKER_HEADERS, json={"status": "running", "progress": 40}
        ).status_code
        == 204
    )
    incident = client.post(
        f"{WORKER}/incidents",
        headers=WORKER_HEADERS,
        data={
            "camera_id": camera_id,
            "type": "theft",
            "details": "At 0:12 in the video. Picked up and carried away: bottle",
            "video_job_id": job["id"],
        },
        files={"snapshot": ("s.jpg", JPEG, "image/jpeg")},
    )
    assert incident.status_code == 201
    assert incident.json()["camera_name"] == "Video: Aisle 3.mp4"
    assert incident.json()["person_unknown"] is True
    client.put(url, headers=WORKER_HEADERS, json={"status": "done", "progress": 100})
    done = client.get(f"{VIDEOS}/{job['id']}", headers=admin_headers).json()
    assert done["status"] == "done"
    assert done["progress"] == 100
    assert done["finished_at"] is not None
    assert done["incident_ids"] == [incident.json()["id"]]


def test_worker_job_endpoint_needs_the_token_and_a_real_job(client, camera_id):
    assert client.put(f"{WORKER}/video-jobs/1", json={"progress": 5}).status_code == 401
    missing = client.put(f"{WORKER}/video-jobs/99", headers=WORKER_HEADERS, json={"progress": 5})
    assert missing.status_code == 404
    bad = client.put(f"{WORKER}/video-jobs/1", headers=WORKER_HEADERS, json={"progress": 500})
    assert bad.status_code == 422


class FakeProcess:
    def __init__(self, on_wait):
        self._on_wait = on_wait

    def wait(self):
        return self._on_wait()


def wait_until(condition, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.02)
    return False


def status_of(db_factory, job_id):
    with db_factory() as db:
        return db.get(VideoJob, job_id).status


def test_runner_processes_queued_jobs_one_at_a_time(
    client, admin_headers, camera_id, mp4, db_factory, monkeypatch
):
    first = upload(client, admin_headers, mp4).json()["id"]
    second = upload(client, admin_headers, mp4).json()["id"]
    order = []

    def spawn(job_id, path, cam, mode):
        assert path.is_file() and cam == camera_id
        order.append(job_id)
        assert status_of(db_factory, job_id) == "running"

        def finish():
            with db_factory() as db:  # what the real worker does through the API
                db.get(VideoJob, job_id).status = "done"
                db.commit()
            return 0

        return FakeProcess(finish)

    runner = video_runner.VideoRunner()
    runner.test_mode = True
    monkeypatch.setattr(runner, "spawn", spawn)
    runner.kick(db_factory)
    assert wait_until(lambda: status_of(db_factory, second) == "done")
    assert order == [first, second]
    assert status_of(db_factory, first) == "done"


def test_runner_marks_a_crashed_analysis_as_failed(
    client, admin_headers, camera_id, mp4, db_factory, monkeypatch
):
    job_id = upload(client, admin_headers, mp4).json()["id"]
    runner = video_runner.VideoRunner()
    runner.test_mode = True
    monkeypatch.setattr(runner, "spawn", lambda *a: FakeProcess(lambda: 3))
    runner.kick(db_factory)
    assert wait_until(lambda: status_of(db_factory, job_id) == "failed")
    with db_factory() as db:
        assert "exit code 3" in db.get(VideoJob, job_id).error


def test_runner_reports_a_failure_to_start(
    client, admin_headers, camera_id, mp4, db_factory, monkeypatch
):
    job_id = upload(client, admin_headers, mp4).json()["id"]
    runner = video_runner.VideoRunner()
    runner.test_mode = True

    def boom(*args):
        raise OSError("no python")

    monkeypatch.setattr(runner, "spawn", boom)
    runner.kick(db_factory)
    assert wait_until(lambda: status_of(db_factory, job_id) == "failed")


def test_restart_recovery_fails_interrupted_jobs_only(
    client, admin_headers, camera_id, mp4, db_factory
):
    running = upload(client, admin_headers, mp4).json()["id"]
    queued = upload(client, admin_headers, mp4).json()["id"]
    with db_factory() as db:
        db.get(VideoJob, running).status = "running"
        db.commit()
    video_runner.recover_after_restart(db_factory)
    assert status_of(db_factory, running) == "failed"
    assert status_of(db_factory, queued) == "queued"


def test_retention_deletes_old_finished_videos(client, admin_headers, camera_id, mp4, db_factory):
    old = upload(client, admin_headers, mp4).json()["id"]
    fresh = upload(client, admin_headers, mp4).json()["id"]
    with db_factory() as db:
        job = db.get(VideoJob, old)
        job.status = "done"
        job.created_at = datetime.now(UTC) - timedelta(days=45)
        db.commit()
        old_file = video_path(job)
        assert old_file.exists()
        retention.purge_old_incidents(db)
        assert db.get(VideoJob, old) is None
        assert db.get(VideoJob, fresh) is not None
    assert not old_file.exists()
