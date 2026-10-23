from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class WorkerSettings(BaseSettings):
    """Worker settings from FG_* environment variables or .env."""

    model_config = SettingsConfigDict(env_prefix="FG_", env_file=".env", extra="ignore")

    camera_source: str = "0"
    pose_model: Path = Path("models/pose_landmarker_lite.task")
    process_fps: float = 10.0
