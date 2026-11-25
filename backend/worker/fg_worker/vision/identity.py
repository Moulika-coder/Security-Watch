"""Attach recognised identities to tracked people, one confirmed match at a time."""

from typing import Protocol

import numpy as np

from fg_worker.types import Track
from fg_worker.vision.faces import DetectedFace, FaceGallery, Match


class _Engine(Protocol):
    def detect(self, frame_bgr: np.ndarray) -> list[DetectedFace]: ...
    def embed(self, frame_bgr: np.ndarray, face: DetectedFace) -> np.ndarray: ...


class IdentityResolver:
    """Names tracked people from the faces seen on them.

    A track is only given a name after `min_votes` consecutive frames agree on the same person,
    which guards against a single misread. Once named, the identity sticks for the track's
    lifetime, so a person who falls (and turns their face away) is still known.
    """

    def __init__(
        self,
        engine: _Engine,
        gallery: FaceGallery,
        min_votes: int = 2,
        retry_interval_s: float = 0.4,
        min_face_px: float = 40.0,
        forget_after_s: float = 15.0,
    ) -> None:
        self._engine = engine
        self._gallery = gallery
        self._min_votes = min_votes
        self._retry = retry_interval_s
        self._min_face = min_face_px
        self._forget_after = forget_after_s
        self._known: dict[int, Match] = {}
        self._votes: dict[int, tuple[int, int]] = {}  # track id -> (person id, consecutive count)
        self._last_try: dict[int, float] = {}
        self._last_seen: dict[int, float] = {}

    def set_gallery(self, gallery: FaceGallery) -> None:
        """Swap in a refreshed gallery; already-named tracks keep their identity."""
        self._gallery = gallery

    def identity(self, track_id: int) -> Match | None:
        return self._known.get(track_id)

    def label_faces(self, frame: np.ndarray) -> list[tuple[DetectedFace, Match | None]]:
        """Every visible face with its gallery match (None = unknown), for the preview window."""
        labelled = []
        for face in self._engine.detect(frame):
            match = (
                self._gallery.match(self._engine.embed(frame, face)) if len(self._gallery) else None
            )
            labelled.append((face, match))
        return labelled

    def update(self, frame: np.ndarray, tracks: list[Track], t: float) -> None:
        for track in tracks:
            self._last_seen[track.id] = t
        pending = [
            tr
            for tr in tracks
            if len(self._gallery) > 0
            and tr.id not in self._known
            and t - self._last_try.get(tr.id, -1e9) >= self._retry
        ]
        if pending:
            self._identify(frame, pending, t)
        self._forget_stale(t)

    def _identify(self, frame: np.ndarray, pending: list[Track], t: float) -> None:
        height, width = frame.shape[:2]
        for track in pending:
            self._last_try[track.id] = t
        for face in self._engine.detect(frame):
            if min(face.w, face.h) < self._min_face:
                continue
            owner = self._owner(face, pending, width, height)
            if owner is None:
                continue
            match = self._gallery.match(self._engine.embed(frame, face))
            self._vote(owner.id, match)

    @staticmethod
    def _owner(face: DetectedFace, tracks: list[Track], width: int, height: int) -> Track | None:
        """The smallest track box containing the face centre."""
        cx, cy = face.center
        containing = [
            tr
            for tr in tracks
            if tr.bbox.x1 * width <= cx <= tr.bbox.x2 * width
            and tr.bbox.y1 * height <= cy <= tr.bbox.y2 * height
        ]
        return min(containing, key=lambda tr: tr.bbox.area, default=None)

    def _vote(self, track_id: int, match: Match | None) -> None:
        if match is None:
            self._votes.pop(track_id, None)
            return
        person, count = self._votes.get(track_id, (match.person_id, 0))
        count = count + 1 if person == match.person_id else 1
        self._votes[track_id] = (match.person_id, count)
        if count >= self._min_votes:
            self._known[track_id] = match
            self._votes.pop(track_id, None)

    def _forget_stale(self, t: float) -> None:
        stale = [i for i, seen in self._last_seen.items() if t - seen > self._forget_after]
        for track_id in stale:
            for table in (self._known, self._votes, self._last_try, self._last_seen):
                table.pop(track_id, None)
