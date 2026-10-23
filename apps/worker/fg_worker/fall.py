"""Rule-based fall detection from tracked poses.

A fall is reported when a person who was upright becomes horizontal faster than a walking or
bending motion would (sudden drop), and then stays horizontal for `hold_seconds`. Slow, deliberate
lying down and brief ducks/bends do not qualify.
"""

import math
from collections import deque
from dataclasses import dataclass, field

from fg_worker.types import MIN_VISIBILITY, Track

LEFT_SHOULDER, RIGHT_SHOULDER, LEFT_HIP, RIGHT_HIP = 11, 12, 23, 24

UPRIGHT_ANGLE = 35.0  # torso within this many degrees of vertical counts as upright
WINDOW_S = 1.5  # how far back to look for the "was upright" and drop-speed evidence
MIN_DT_S = 0.15  # ignore speed estimates over shorter spans (noise)
REARM_S = 1.0  # must be upright this long before the same person can trigger again
GRACE_S = 0.5  # tolerated pose flicker while lying before the fall candidate is dropped
ASPECT_HORIZONTAL = 1.2  # fallback when torso joints are unseen: box wider than tall


@dataclass(frozen=True)
class Thresholds:
    drop_speed: float  # downward speed in body-lengths per second
    horizontal_angle: float  # degrees from vertical at or beyond which the torso is "down"


def thresholds_for(sensitivity: int) -> Thresholds:
    """Map the 1-10 camera sensitivity setting to thresholds (10 = most sensitive)."""
    t = (min(max(sensitivity, 1), 10) - 1) / 9
    return Thresholds(drop_speed=1.2 - 0.8 * t, horizontal_angle=65.0 - 15.0 * t)


@dataclass(frozen=True)
class FallEvent:
    track_id: int
    timestamp_s: float


@dataclass(frozen=True)
class _Sample:
    t: float
    center_y: float  # pixels
    scale: float  # body length in pixels
    angle: float  # degrees from vertical, 90 = lying


def _measure(track: Track, t: float, width: int, height: int) -> _Sample | None:
    kp = track.pose.keypoints

    def point(i: int) -> tuple[float, float] | None:
        x, y, vis = kp[i]
        if vis < MIN_VISIBILITY or not (0 <= x <= 1 and 0 <= y <= 1):
            return None
        return float(x) * width, float(y) * height

    def mean(indices: tuple[int, int]) -> tuple[float, float] | None:
        pts = [p for p in map(point, indices) if p]
        if not pts:
            return None
        return sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)

    shoulders, hips = mean((LEFT_SHOULDER, RIGHT_SHOULDER)), mean((LEFT_HIP, RIGHT_HIP))
    if shoulders and hips:
        dx, dy = hips[0] - shoulders[0], hips[1] - shoulders[1]
        length = math.hypot(dx, dy)
        if length > 1e-6:
            angle = math.degrees(math.atan2(abs(dx), abs(dy)))
            return _Sample(t, (shoulders[1] + hips[1]) / 2, length, angle)

    # Torso joints not both visible: fall back to the overall box shape.
    box = track.bbox
    bw, bh = box.width * width, box.height * height
    if bw <= 0 or bh <= 0:
        return None
    angle = 90.0 if bw / bh >= ASPECT_HORIZONTAL else 0.0
    return _Sample(t, (box.y1 + box.y2) / 2 * height, max(bw, bh), angle)


@dataclass
class _PersonState:
    history: deque[_Sample] = field(default_factory=deque)
    armed: bool = True
    candidate_since: float | None = None
    broke_since: float | None = None
    upright_since: float | None = None
    last_seen: float = 0.0


class FallDetector:
    def __init__(self, sensitivity: int = 5, hold_seconds: float = 3.0) -> None:
        self._th = thresholds_for(sensitivity)
        self._hold = hold_seconds
        self._people: dict[int, _PersonState] = {}

    def update(
        self, tracks: list[Track], t: float, frame_size: tuple[int, int]
    ) -> list[FallEvent]:
        width, height = frame_size
        events: list[FallEvent] = []
        for track in tracks:
            sample = _measure(track, t, width, height)
            if sample is None:
                continue
            state = self._people.setdefault(track.id, _PersonState())
            state.last_seen = t
            if self._step(state, sample):
                events.append(FallEvent(track.id, t))
        self._forget_stale(t)
        return events

    def _step(self, s: _PersonState, now: _Sample) -> bool:
        s.history.append(now)
        while s.history and now.t - s.history[0].t > WINDOW_S:
            s.history.popleft()

        if now.angle >= self._th.horizontal_angle:
            s.broke_since = None
            s.upright_since = None
            if s.candidate_since is None:
                if s.armed and self._sudden_drop(s, now):
                    s.candidate_since = now.t
            elif now.t - s.candidate_since >= self._hold:
                s.candidate_since = None
                s.armed = False
                return True
            return False

        # Not horizontal: tolerate brief flicker, otherwise the candidate is cancelled.
        if s.candidate_since is not None:
            s.broke_since = s.broke_since if s.broke_since is not None else now.t
            if now.t - s.broke_since > GRACE_S:
                s.candidate_since = s.broke_since = None
        if now.angle <= UPRIGHT_ANGLE:
            s.upright_since = s.upright_since if s.upright_since is not None else now.t
            if now.t - s.upright_since >= REARM_S:
                s.armed = True
        else:
            s.upright_since = None
        return False

    def _sudden_drop(self, s: _PersonState, now: _Sample) -> bool:
        if not any(h.angle <= UPRIGHT_ANGLE for h in s.history):
            return False  # wasn't upright recently, e.g. already lying or just appeared
        for past in s.history:
            dt = now.t - past.t
            if dt >= MIN_DT_S and (now.center_y - past.center_y) / (now.scale * dt) >= (
                self._th.drop_speed
            ):
                return True
        return False

    def _forget_stale(self, t: float, max_age_s: float = 5.0) -> None:
        for track_id in [i for i, s in self._people.items() if t - s.last_seen > max_age_s]:
            del self._people[track_id]
