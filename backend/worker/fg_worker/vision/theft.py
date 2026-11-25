"""Rule-based "possible concealment" detection from tracked poses.

This only sees body pose, not objects. It looks for the gesture sequence of taking something and
hiding it: a hand reaches out (or up), then goes to the waist/pocket/jacket area and stays there.
One such sequence is normal (people use pockets), so an alert needs several repeats within a
window. It is a hint for a human to review, never proof of theft.
"""

from collections import deque
from dataclasses import dataclass, field

import numpy as np

from fg_worker.types import MIN_VISIBILITY, Track

LEFT_SHOULDER, RIGHT_SHOULDER, LEFT_HIP, RIGHT_HIP = 11, 12, 23, 24
LEFT_WRIST, RIGHT_WRIST = 15, 16

REACH_DIST = 1.0  # wrist this many torso-lengths from the torso centre counts as reaching out
REACH_WINDOW_S = 5.0  # a conceal must follow a reach within this time to count
CONCEAL_HOLD_S = 1.0  # hand must stay in the waist/pocket zone this long
LOST_GRACE_S = 1.5  # a hand that vanishes inside the zone (under clothing) still counts
SEQUENCE_WINDOW_S = 60.0  # repeats are counted over this period
COOLDOWN_S = 30.0  # quiet period after an alert for the same person
MIN_TORSO_PX = 30.0  # ignore people too small/far away to judge


def required_repeats(sensitivity: int) -> int:
    """Map the 1-10 camera sensitivity to how many reach-and-conceal repeats raise an alert."""
    s = min(max(sensitivity, 1), 10)
    return 4 if s <= 3 else 3 if s <= 6 else 2 if s <= 9 else 1


@dataclass(frozen=True)
class TheftEvent:
    track_id: int
    timestamp_s: float


@dataclass
class _Hand:
    last_reach: float = -1e9
    in_zone_since: float | None = None
    last_zone_seen: float = -1e9
    counted: bool = False


@dataclass
class _PersonState:
    hands: dict[int, _Hand] = field(default_factory=dict)
    sequences: deque[float] = field(default_factory=deque)
    quiet_until: float = -1e9
    last_seen: float = 0.0


class TheftDetector:
    def __init__(self, sensitivity: int = 5) -> None:
        self._needed = required_repeats(sensitivity)
        self._people: dict[int, _PersonState] = {}

    def update(
        self, tracks: list[Track], t: float, frame_size: tuple[int, int]
    ) -> list[TheftEvent]:
        width, height = frame_size
        events: list[TheftEvent] = []
        for track in tracks:
            state = self._people.setdefault(track.id, _PersonState())
            state.last_seen = t
            if self._step(state, track, t, width, height):
                events.append(TheftEvent(track.id, t))
        self._forget_stale(t)
        return events

    def _step(self, s: _PersonState, track: Track, t: float, width: int, height: int) -> bool:
        kp = track.pose.keypoints

        def point(i: int) -> np.ndarray | None:
            x, y, vis = kp[i]
            if vis < MIN_VISIBILITY or not (0 <= x <= 1 and 0 <= y <= 1):
                return None
            return np.array([float(x) * width, float(y) * height])

        pts = [point(i) for i in (LEFT_SHOULDER, RIGHT_SHOULDER, LEFT_HIP, RIGHT_HIP)]
        if any(p is None for p in pts):
            return False
        ls, rs, lh, rh = pts
        shoulders, hips = (ls + rs) / 2, (lh + rh) / 2
        length = float(np.hypot(*(hips - shoulders)))
        if length < MIN_TORSO_PX:
            return False
        centre = (shoulders + hips) / 2

        alert = False
        for wrist_index in (LEFT_WRIST, RIGHT_WRIST):
            hand = s.hands.setdefault(wrist_index, _Hand())
            wrist = point(wrist_index)
            if wrist is None:
                # Hand disappeared: if it was just in the zone it is probably inside clothing.
                if t - hand.last_zone_seen > LOST_GRACE_S:
                    hand.in_zone_since, hand.counted = None, False
                    continue
                in_zone, reaching = hand.in_zone_since is not None, False
            else:
                rel = (wrist - centre) / length
                reaching = bool(
                    np.hypot(*rel) >= REACH_DIST or wrist[1] < shoulders[1] - 0.2 * length
                )
                # Inside hip width and between mid-torso and just below the hips (not arms hanging).
                in_zone = bool(
                    abs(rel[0]) <= 0.35 and -0.05 <= rel[1] <= (hips[1] - centre[1]) / length + 0.15
                )
            if reaching:
                hand.last_reach = t
                hand.in_zone_since, hand.counted = None, False
            elif in_zone:
                hand.last_zone_seen = t
                if hand.in_zone_since is None:
                    hand.in_zone_since = t
                held = t - hand.in_zone_since >= CONCEAL_HOLD_S
                recent_reach = hand.in_zone_since - hand.last_reach <= REACH_WINDOW_S
                if held and recent_reach and not hand.counted:
                    hand.counted = True
                    alert = self._record_sequence(s, t) or alert
            else:
                hand.in_zone_since, hand.counted = None, False
        return alert

    def _record_sequence(self, s: _PersonState, t: float) -> bool:
        s.sequences.append(t)
        while s.sequences and t - s.sequences[0] > SEQUENCE_WINDOW_S:
            s.sequences.popleft()
        if len(s.sequences) >= self._needed and t >= s.quiet_until:
            s.sequences.clear()
            s.quiet_until = t + COOLDOWN_S
            return True
        return False

    def _forget_stale(self, t: float, max_age_s: float = 10.0) -> None:
        for track_id in [i for i, s in self._people.items() if t - s.last_seen > max_age_s]:
            del self._people[track_id]
