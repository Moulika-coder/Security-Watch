import numpy as np
from fg_worker.vision.faces import DetectedFace, FaceGallery
from fg_worker.vision.identity import IdentityResolver
from test_faces import GALLERY, unit
from test_fall import make_track

FRAME = np.zeros((1000, 1000, 3), dtype=np.uint8)


def face_at(cx: float, cy: float, size: float = 100.0) -> DetectedFace:
    return DetectedFace(np.zeros(15), cx - size / 2, cy - size / 2, size, size, 0.99)


class FakeEngine:
    """Returns scripted faces; the embedding of a face is looked up by its x position."""

    def __init__(self) -> None:
        self.faces: list[DetectedFace] = []
        self.vectors: dict[float, np.ndarray] = {}
        self.detect_calls = 0

    def detect(self, frame):
        self.detect_calls += 1
        return self.faces

    def embed(self, frame, face):
        return self.vectors[face.x]


def setup(**kwargs):
    engine = FakeEngine()
    resolver = IdentityResolver(engine, FaceGallery(GALLERY, threshold=0.5), **kwargs)
    return engine, resolver


def person_track(track_id=1, cx=0.5, cy=0.5):
    return make_track(cx, cy, 0.0, track_id=track_id)


def script_face(engine, track, vector):
    """Place a face at the centre of the track's box (in the 1000px frame)."""
    box = track.bbox
    face = face_at((box.x1 + box.x2) / 2 * 1000, (box.y1 + box.y2) / 2 * 1000)
    engine.faces = [face]
    engine.vectors[face.x] = vector


def test_needs_two_agreeing_frames_before_naming():
    engine, resolver = setup(retry_interval_s=0)
    track = person_track()
    script_face(engine, track, unit(0))
    resolver.update(FRAME, [track], 0.0)
    assert resolver.identity(1) is None
    resolver.update(FRAME, [track], 0.1)
    assert resolver.identity(1).name == "Asha"


def test_disagreeing_frames_restart_the_vote():
    engine, resolver = setup(retry_interval_s=0)
    track = person_track()
    script_face(engine, track, unit(0))
    resolver.update(FRAME, [track], 0.0)
    script_face(engine, track, unit(2))  # now looks like Ravi
    resolver.update(FRAME, [track], 0.1)
    assert resolver.identity(1) is None
    resolver.update(FRAME, [track], 0.2)
    assert resolver.identity(1).name == "Ravi"


def test_unrecognised_face_stays_unknown():
    engine, resolver = setup(retry_interval_s=0)
    track = person_track()
    script_face(engine, track, unit(6))
    for i in range(5):
        resolver.update(FRAME, [track], i * 0.1)
    assert resolver.identity(1) is None


def test_identity_sticks_after_face_disappears():
    engine, resolver = setup(retry_interval_s=0)
    track = person_track()
    script_face(engine, track, unit(0))
    resolver.update(FRAME, [track], 0.0)
    resolver.update(FRAME, [track], 0.1)
    engine.faces = []
    resolver.update(FRAME, [track], 0.2)
    assert resolver.identity(1).name == "Asha"


def test_face_is_attributed_to_the_track_that_contains_it():
    engine, resolver = setup(retry_interval_s=0)
    left, right = person_track(1, cx=0.2), person_track(2, cx=0.8)
    script_face(engine, right, unit(2))
    for i in range(2):
        resolver.update(FRAME, [left, right], i * 0.1)
    assert resolver.identity(2).name == "Ravi"
    assert resolver.identity(1) is None


def test_face_outside_every_track_and_tiny_faces_are_ignored():
    engine, resolver = setup(retry_interval_s=0)
    track = person_track(cx=0.2)
    engine.faces = [face_at(900, 500)]  # nowhere near the track
    engine.vectors[850.0] = unit(0)
    for i in range(3):
        resolver.update(FRAME, [track], i * 0.1)
    assert resolver.identity(1) is None

    box = track.bbox
    tiny = face_at((box.x1 + box.x2) / 2 * 1000, (box.y1 + box.y2) / 2 * 1000, size=10)
    engine.faces, engine.vectors = [tiny], {tiny.x: unit(0)}
    for i in range(3):
        resolver.update(FRAME, [track], 1 + i * 0.1)
    assert resolver.identity(1) is None


def test_detection_is_throttled_and_skipped_once_everyone_is_named():
    engine, resolver = setup(retry_interval_s=0.5, min_votes=1)
    track = person_track()
    script_face(engine, track, unit(0))
    resolver.update(FRAME, [track], 0.0)
    assert resolver.identity(1) is not None
    calls = engine.detect_calls
    for i in range(10):
        resolver.update(FRAME, [track], 0.1 + i * 0.1)
    assert engine.detect_calls == calls  # nobody left to identify

    other = person_track(2, cx=0.8)
    script_face(engine, other, unit(6))
    resolver.update(FRAME, [track, other], 2.0)
    resolver.update(FRAME, [track, other], 2.1)  # inside the retry interval
    assert engine.detect_calls == calls + 1


def test_stale_tracks_are_forgotten():
    engine, resolver = setup(retry_interval_s=0, min_votes=1, forget_after_s=5)
    track = person_track()
    script_face(engine, track, unit(0))
    resolver.update(FRAME, [track], 0.0)
    assert resolver.identity(1) is not None
    resolver.update(FRAME, [], 10.0)
    assert resolver.identity(1) is None


def test_empty_gallery_skips_face_detection_entirely():
    engine = FakeEngine()
    resolver = IdentityResolver(engine, FaceGallery([]), retry_interval_s=0)
    resolver.update(FRAME, [person_track()], 0.0)
    assert engine.detect_calls == 0


def test_refreshed_gallery_is_used_for_people_not_yet_named():
    engine = FakeEngine()
    resolver = IdentityResolver(engine, FaceGallery([]), retry_interval_s=0)
    track = person_track()
    script_face(engine, track, unit(0))
    resolver.update(FRAME, [track], 0.0)
    resolver.set_gallery(FaceGallery(GALLERY, threshold=0.5))
    resolver.update(FRAME, [track], 0.1)
    resolver.update(FRAME, [track], 0.2)
    assert resolver.identity(1).name == "Asha"
