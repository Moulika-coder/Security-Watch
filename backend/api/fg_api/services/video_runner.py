"""Runs uploaded videos through the detector, one at a time, in a separate process.

The heavy ML work (pose, objects, faces) runs in `python -m fg_worker analyze`, which reports
progress and incidents back to this API like the live camera worker does.
"""

import logging
import os
import subprocess
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from fg_api.core.config import get_settings
from fg_api.models import VideoJob, VideoJobStatus

log = logging.getLogger("fg_api.video")

VIDEO_EXTENSIONS = (".mp4", ".avi", ".mov", ".mkv", ".webm", ".m4v")
MAX_VIDEO_BYTES = 500 * 1024 * 1024


def video_dir() -> Path:
    path = get_settings().data_dir / "videos"
    path.mkdir(parents=True, exist_ok=True)
    return path


def video_path(job: VideoJob) -> Path:
    return video_dir() / Path(job.stored_file).name


class VideoRunner:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._active = False
        self._proc: subprocess.Popen | None = None
        self._job_id: int | None = None
        self.test_mode = False  # tests opt in; otherwise "test" env never spawns anything

    # --- process control ------------------------------------------------------------------

    def spawn(self, job_id: int, path: Path, camera_id: int | None, mode: str) -> subprocess.Popen:
        settings = get_settings()
        cmd = [sys.executable, "-m", "fg_worker", "analyze", "--video", str(path)]
        cmd += ["--job", str(job_id), "--mode", mode]
        if camera_id:
            cmd += ["--camera", str(camera_id)]
        host = "127.0.0.1" if settings.host in ("0.0.0.0", "::") else settings.host
        env = {
            **os.environ,
            "FG_API_URL": f"http://{host}:{settings.port}",
            "PYTHONUNBUFFERED": "1",
        }
        Path("logs").mkdir(exist_ok=True)
        log_file = open(Path("logs") / "analysis.log", "ab")  # noqa: SIM115 - handed to the child
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        return subprocess.Popen(cmd, env=env, stdout=log_file, stderr=log_file, creationflags=flags)

    def cancel(self, job_id: int) -> None:
        """Stop the analysis if this job is the one running."""
        with self._lock:
            if self._job_id == job_id and self._proc and self._proc.poll() is None:
                self._proc.kill()

    # --- queue ----------------------------------------------------------------------------

    def kick(self, factory: sessionmaker[Session]) -> None:
        """Start working through queued jobs if nothing is running yet."""
        if get_settings().env == "test" and not self.test_mode:
            return
        with self._lock:
            if self._active:
                return
            self._active = True
        threading.Thread(
            target=self._drain, args=(factory,), name="video-runner", daemon=True
        ).start()

    def _next_job(self, factory: sessionmaker[Session]) -> tuple | None:
        with factory() as db:
            job = db.scalar(
                select(VideoJob)
                .where(VideoJob.status == VideoJobStatus.queued)
                .order_by(VideoJob.id)
            )
            if job is None:
                return None
            job.status, job.progress = VideoJobStatus.running, 0
            job.started_at = datetime.now(UTC)
            db.commit()
            return job.id, video_path(job), job.camera_id, job.mode

    def _drain(self, factory: sessionmaker[Session]) -> None:
        try:
            while True:
                with self._lock:
                    nxt = self._next_job(factory)
                    if nxt is None:
                        self._active = False  # decided under the lock, so a new upload isn't lost
                        return
                    job_id, path, camera_id, mode = nxt
                    self._job_id = job_id
                try:
                    proc = self.spawn(job_id, path, camera_id, mode)
                except Exception as exc:
                    log.exception("Could not start the analysis for job %s", job_id)
                    self._fail(factory, job_id, f"Could not start the analysis: {exc}"[:300])
                    continue
                with self._lock:
                    self._proc = proc
                code = proc.wait()
                self._fail(
                    factory, job_id, f"Analysis stopped unexpectedly (exit code {code})", True
                )
        finally:
            with self._lock:
                self._proc, self._job_id = None, None

    @staticmethod
    def _fail(factory, job_id: int, message: str, only_if_unfinished: bool = False) -> None:
        with factory() as db:
            job = db.get(VideoJob, job_id)
            if job is None:
                return
            unfinished = job.status in (VideoJobStatus.queued, VideoJobStatus.running)
            if only_if_unfinished and not unfinished:
                return
            job.status, job.error = VideoJobStatus.failed, message
            job.finished_at = datetime.now(UTC)
            db.commit()


def recover_after_restart(factory: sessionmaker[Session]) -> None:
    """Jobs that were mid-analysis when the API stopped cannot continue; queued ones can."""
    with factory() as db:
        for job in db.scalars(select(VideoJob).where(VideoJob.status == VideoJobStatus.running)):
            job.status, job.error = VideoJobStatus.failed, "Interrupted when the app restarted"
            job.finished_at = datetime.now(UTC)
        db.commit()


video_runner = VideoRunner()
