import base64
from functools import lru_cache

import cv2
import numpy as np
from fastapi import HTTPException, status
from fg_worker.vision.faces import FaceEngine

from fg_api.core.config import get_settings
from fg_api.core.security import decrypt_secret, encrypt_secret

MAX_PHOTO_BYTES = 5 * 1024 * 1024
MIN_ENROLL_FACE_PX = 80
MIN_ENROLL_SCORE = 0.8
MAX_SAMPLES_PER_PERSON = 20
MAX_PHOTOS_PER_REQUEST = 10


@lru_cache
def get_face_engine() -> FaceEngine:
    settings = get_settings()
    try:
        return FaceEngine(settings.face_detector_model, settings.face_recognizer_model)
    except FileNotFoundError as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(exc)) from None


def pack_embedding(vector: np.ndarray) -> str:
    return encrypt_secret(base64.b64encode(vector.astype(np.float32).tobytes()).decode())


def unpack_embedding(token: str) -> np.ndarray:
    return np.frombuffer(base64.b64decode(decrypt_secret(token)), dtype=np.float32)


def embed_enrollment_photo(engine: FaceEngine, data: bytes) -> np.ndarray:
    """Embedding for the one clear face in a photo. Raises ValueError with a user-facing reason.

    The photo only ever exists in memory; nothing is written to disk.
    """
    if len(data) > MAX_PHOTO_BYTES:
        raise ValueError("Photo is larger than 5 MB")
    image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Not a readable image")
    faces = engine.detect(image)
    if not faces:
        raise ValueError("No face found")
    if len(faces) > 1:
        raise ValueError("More than one face in the photo")
    face = faces[0]
    if face.score < MIN_ENROLL_SCORE:
        raise ValueError("Face not clear enough")
    if min(face.w, face.h) < MIN_ENROLL_FACE_PX:
        raise ValueError(f"Face too small (needs at least {MIN_ENROLL_FACE_PX}px)")
    return engine.embed(image, face)
