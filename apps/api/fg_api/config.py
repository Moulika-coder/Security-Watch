from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings, loaded from FG_* environment variables or .env."""

    model_config = SettingsConfigDict(env_prefix="FG_", env_file=".env", extra="ignore")

    env: str = "development"
    host: str = "127.0.0.1"
    port: int = 8000
    secret_key: str = Field(min_length=32)
    database_url: str = "sqlite:///./data/fallguard.db"
    data_dir: Path = Path("./data")
    web_dist: Path = Path("./apps/web/dist")  # built frontend; served if present
    access_token_minutes: int = 15
    refresh_token_days: int = 7
    worker_token: str = Field(min_length=8)

    camera_source: str = "0"
    face_detector_model: Path = Path("models/face_detection_yunet_2023mar.onnx")
    face_recognizer_model: Path = Path("models/face_recognition_sface_2021dec.onnx")

    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_from: str = ""
    public_url: str = "http://127.0.0.1:8000"


@lru_cache
def get_settings() -> Settings:
    return Settings()
