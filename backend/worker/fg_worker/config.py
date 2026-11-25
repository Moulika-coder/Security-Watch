from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


class WorkerSettings(BaseSettings):
    """Worker settings from FG_* environment variables or .env."""

    model_config = SettingsConfigDict(env_prefix="FG_", env_file=".env", extra="ignore")

    camera_source: str = "0"
    pose_model: Path = Path("models/pose_landmarker_lite.task")
    process_fps: float = 10.0
    face_detector_model: Path = Path("models/face_detection_yunet_2023mar.onnx")
    face_recognizer_model: Path = Path("models/face_recognition_sface_2021dec.onnx")
    api_url: str = "http://127.0.0.1:8000"
    worker_token: str = ""
    camera_id: int = 1
    theft_detection: bool = True  # flag reach-and-conceal gestures as possible theft
    preview: bool = False  # show a live camera window with face name tags and a fall alarm
