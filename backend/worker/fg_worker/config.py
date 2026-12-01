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
    api_url: str = "http://127.0.0.1:8000"  # FG_API_URL
    worker_token: str = ""
    camera_id: int = 1
    object_model: Path = Path("models/efficientdet_lite0.tflite")
    theft_detection: bool = True  # watch for items being taken out of the premises
    # What counts as theft (comma separated):
    #   bag   - a taken item disappears into the person's OWN bag (supermarket: items put in a
    #           shopping cart or basket never alarm)
    #   carry - alarm shortly after any item is picked up and carried away (desk testing)
    #   exit  - a person with a taken item enters the exit zone / leaves the picture
    theft_triggers: str = "bag"
    theft_carry_alarm_seconds: float = 1.5  # how long to carry before the 'carry' trigger
    # A local vision model (Ollama) looks at each shopper and flags putting a product into
    # their own bag/pocket. Works for items and bags the object detector cannot see.
    vision_theft: bool = True
    vision_model: str = "gemma3:latest"
    ollama_url: str = "http://127.0.0.1:11434"
    vision_interval_s: float = 1.5  # seconds of video between checks of one person
    # To avoid false alarms, an 'into own bag' answer must be confirmed: this many of a short
    # burst of frames must agree (1 = alarm on a single answer, more sensitive).
    vision_hits_needed: int = 2
    vision_confirm_frames: int = 3
    vision_confirm_gap_s: float = 0.5  # seconds of video between the frames of a burst
    # Payment rules (OFF by default): when on, people who stood at the camera's checkout zone
    # are never flagged, and trolley_alarm='exit' flags products put into a trolley/basket
    # only if the person then leaves through the exit zone without visiting the checkout.
    # With them off, putting a product into their own bag, backpack, pocket or clothing is
    # always theft, immediately, and trolleys are ignored.
    payment_rules: bool = False
    # 'off' = ignore trolleys; 'exit' = see payment_rules; 'immediate' = alarm straight away.
    trolley_alarm: str = "off"
    theft_gesture_alerts: bool = False  # also alert on repeated reach-and-conceal gestures alone
    # Home mode, night: alert on any unrecognised person. 'Night' is a dark picture, or (live
    # camera) the clock being inside night_hours ("" = judge by darkness only).
    night_alert: bool = True
    night_hours: str = "22:00-06:00"
    record_clips: bool = True  # save a short video around every incident
    # Test mode: analyse this video file instead of the camera (real alarms, clips, dashboard).
    video_file: Path | None = None
    video_loop: bool = False
    preview: bool = False  # show a live camera window with face name tags and a fall alarm
