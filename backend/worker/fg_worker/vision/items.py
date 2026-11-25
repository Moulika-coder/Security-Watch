"""Detect "took an item from the premises and left with it" from tracked people and objects.

An item counts as *on display* once it has sat still, away from anyone's hands, for a few
seconds. It counts as *taken* when it then moves away together with a person's hand. A person
holding a taken item who walks into the exit zone (or off the edge of the frame when no zone is
set) raises one event. Items that were already in someone's hands when first seen are treated as
their own belongings and never trigger anything. Putting an item back clears it.
"""

import math
from dataclasses import dataclass, field

import numpy as np

from fg_worker.types import MIN_VISIBILITY, Track
from fg_worker.vision.objects import DetectedObject

LEFT_SHOULDER, RIGHT_SHOULDER, LEFT_HIP, RIGHT_HIP = 11, 12, 23, 24
LEFT_WRIST, RIGHT_WRIST = 15, 16

SETTLE_S = 2.0  # an item still this long (away from hands) is "on display"
STILL_RADIUS = 0.02  # movement below this fraction of the frame diagonal counts as still
MATCH_RADIUS = 0.10  # same-label detections closer than this are the same item
HELD_MATCH_RADIUS = 0.30  # ...or this, when the new detection is in someone's hand
HAND_REACH = 0.7  # item within this many torso-lengths of a wrist is "in the hand"
TAKEN_MOVE = 0.05  # item must travel this far from its display spot to count as taken
HOLD_ROUNDS = 2  # consecutive detection rounds in hand before it counts as taken
ITEM_FORGET_S = 3.0  # items unseen this long are dropped (unless held by a person)
EXIT_HOLD_S = 0.5  # time inside the exit zone before alerting
LEAVE_GRACE_S = 1.5  # track missing this long near the frame edge counts as leaving
EDGE_MARGIN = 0.05


@dataclass
class _Item:
    id: int
    label: str
    cx: float
    cy: float
    first_seen: float
    last_seen: float
    anchor: tuple[float, float]  # where it has been resting
    anchor_since: float
    on_display: bool = False
    display_pos: tuple[float, float] = (0.0, 0.0)
    holder: int | None = None
    hold_rounds: int = 0
    holder_candidate: int | None = None


@dataclass
class _Person:
    taken: dict[int, str] = field(default_factory=dict)  # item id -> label
    last_bbox: tuple[float, float, float, float] = (0, 0, 0, 0)
    last_seen: float = 0.0
    in_exit_since: float | None = None
    taken_at: float | None = None  # when they first picked something up (None = holding nothing)
    fired: bool = False


@dataclass(frozen=True)
class ItemTheftEvent:
    track_id: int
    timestamp_s: float
    items: tuple[str, ...]
    reason: str  # "carried", "exit_zone" or "left_frame"


def parse_zone(text: str | None) -> tuple[float, float, float, float] | None:
    if not text:
        return None
    x1, y1, x2, y2 = (float(p) for p in text.split(","))
    return x1, y1, x2, y2


class ItemTheftDetector:
    def __init__(self, exit_zone: str | None = None, carry_alarm_s: float | None = None) -> None:
        """`carry_alarm_s`: also alarm once someone has carried a taken item this long, without
        waiting for them to reach the exit. None = only alarm on leaving."""
        self._zone = parse_zone(exit_zone)
        self._carry_s = carry_alarm_s
        self._items: dict[int, _Item] = {}
        self._people: dict[int, _Person] = {}
        self._next_id = 1

    # --- public API -------------------------------------------------------------------------

    def taken_item_ids(self) -> set[int]:
        return {i for p in self._people.values() for i in p.taken}

    def items(self) -> list[_Item]:
        return list(self._items.values())

    def update(
        self,
        tracks: list[Track],
        objects: list[DetectedObject] | None,
        t: float,
        frame_size: tuple[int, int],
    ) -> list[ItemTheftEvent]:
        """`objects` is None on frames where the object detector did not run."""
        width, height = frame_size
        hands = {tr.id: self._hands(tr, width, height) for tr in tracks}
        for tr in tracks:
            person = self._people.setdefault(tr.id, _Person())
            b = tr.bbox
            person.last_bbox, person.last_seen = (b.x1, b.y1, b.x2, b.y2), t
        if objects is not None:
            self._update_items(objects, hands, t, (width, height))
        events = self._exit_events(tracks, t)
        self._forget(t)
        return events

    # --- items ------------------------------------------------------------------------------

    @staticmethod
    def _hands(track: Track, width: int, height: int):
        """Wrist positions in pixels plus the torso length, or None if it can't be judged."""
        kp = track.pose.keypoints

        def pt(i: int) -> np.ndarray | None:
            x, y, vis = kp[i]
            if vis < MIN_VISIBILITY or not (0 <= x <= 1 and 0 <= y <= 1):
                return None
            return np.array([float(x) * width, float(y) * height])

        shoulders = [p for p in (pt(LEFT_SHOULDER), pt(RIGHT_SHOULDER)) if p is not None]
        hips = [p for p in (pt(LEFT_HIP), pt(RIGHT_HIP)) if p is not None]
        wrists = [p for p in (pt(LEFT_WRIST), pt(RIGHT_WRIST)) if p is not None]
        if shoulders and hips:
            length = float(np.hypot(*(np.mean(hips, axis=0) - np.mean(shoulders, axis=0))))
        else:
            b = track.bbox
            length = 0.4 * b.height * height
        return wrists, max(length, 1.0)

    def _update_items(self, objects, hands, t, size) -> None:
        width, height = size
        diag = math.hypot(width, height)
        unmatched = set(self._items)
        for obj in objects:
            cx, cy = obj.center
            # A hand can move an item a long way between detections, so match more loosely.
            in_hand = self._holder_near(obj, hands, size) is not None
            best, best_d = None, HELD_MATCH_RADIUS if in_hand else MATCH_RADIUS
            for item_id in unmatched:
                item = self._items[item_id]
                if item.label != obj.label:
                    continue
                d = math.hypot((cx - item.cx) * width, (cy - item.cy) * height) / diag
                if d < best_d:
                    best, best_d = item_id, d
            if best is None:
                item = _Item(self._next_id, obj.label, cx, cy, t, t, (cx, cy), t)
                self._next_id += 1
                self._items[item.id] = item
                # Already in someone's hand when first seen: their own belonging.
                holder = self._holder_near(obj, hands, size)
                if holder is not None:
                    item.holder = holder
                    item.on_display = False
                    item.anchor_since = 1e18  # never becomes "on display" while held
            else:
                unmatched.discard(best)
                item = self._items[best]
                item.cx, item.cy, item.last_seen = cx, cy, t
                self._step_item(item, obj, hands, t, size, diag)

    def _holder_near(self, obj: DetectedObject, hands, size) -> int | None:
        width, height = size
        cx, cy = obj.center[0] * width, obj.center[1] * height
        for track_id, (wrists, length) in hands.items():
            for wrist in wrists:
                if math.hypot(cx - wrist[0], cy - wrist[1]) <= HAND_REACH * length:
                    return track_id
        return None

    def _step_item(self, item: _Item, obj, hands, t, size, diag: float) -> None:
        width, height = size
        holder = self._holder_near(obj, hands, size)
        moved = (
            math.hypot((item.cx - item.anchor[0]) * width, (item.cy - item.anchor[1]) * height)
            / diag
        )
        if holder is None and moved <= STILL_RADIUS:
            if not item.on_display and t - item.anchor_since >= SETTLE_S:
                item.on_display, item.display_pos = True, item.anchor
            if item.holder is not None and t - item.anchor_since >= SETTLE_S:
                self._release(item)  # put back down somewhere: no longer carried
            item.hold_rounds, item.holder_candidate = 0, None
            return
        if holder is None:
            item.anchor, item.anchor_since = (item.cx, item.cy), t
            item.hold_rounds, item.holder_candidate = 0, None
            return
        # In a hand.
        if item.holder is None and item.on_display:
            away = (
                math.hypot(
                    (item.cx - item.display_pos[0]) * width,
                    (item.cy - item.display_pos[1]) * height,
                )
                / diag
            )
            same = item.holder_candidate == holder
            item.hold_rounds = item.hold_rounds + 1 if same else 1
            item.holder_candidate = holder
            if item.hold_rounds >= HOLD_ROUNDS and away >= TAKEN_MOVE:
                item.holder, item.on_display = holder, False
                person = self._people.setdefault(holder, _Person())
                person.taken[item.id] = item.label
                if person.taken_at is None:
                    person.taken_at = t
        elif item.holder is not None:
            item.anchor, item.anchor_since = (item.cx, item.cy), t  # moving with the carrier

    def _release(self, item: _Item) -> None:
        for person in self._people.values():
            person.taken.pop(item.id, None)
        item.holder = None

    # --- leaving ----------------------------------------------------------------------------

    def _exit_events(self, tracks: list[Track], t: float) -> list[ItemTheftEvent]:
        events: list[ItemTheftEvent] = []
        present = {tr.id for tr in tracks}
        for track_id, person in self._people.items():
            if not person.taken:
                person.taken_at = None  # put everything back
            if person.fired or not person.taken:
                continue
            reason = None
            if (
                self._carry_s is not None
                and person.taken_at is not None
                and t - person.taken_at >= self._carry_s
            ):
                reason = "carried"
            elif track_id in present:
                if self._zone and self._in_zone(person.last_bbox):
                    person.in_exit_since = person.in_exit_since if person.in_exit_since else t
                    if t - person.in_exit_since >= EXIT_HOLD_S:
                        reason = "exit_zone"
                else:
                    person.in_exit_since = None
            elif (
                not self._zone
                and t - person.last_seen >= LEAVE_GRACE_S
                and self._at_edge(person.last_bbox)
            ):
                reason = "left_frame"
            elif (
                self._zone
                and t - person.last_seen >= LEAVE_GRACE_S
                and self._in_zone(person.last_bbox)
            ):
                reason = "exit_zone"  # walked out of view through the door
            if reason:
                person.fired = True
                labels = tuple(sorted(person.taken.values()))
                events.append(ItemTheftEvent(track_id, t, labels, reason))
        return events

    def _in_zone(self, bbox) -> bool:
        zx1, zy1, zx2, zy2 = self._zone  # type: ignore[misc]
        cx, foot = (bbox[0] + bbox[2]) / 2, bbox[3]
        return zx1 <= cx <= zx2 and zy1 <= foot <= zy2

    @staticmethod
    def _at_edge(bbox) -> bool:
        return bbox[0] <= EDGE_MARGIN or bbox[2] >= 1 - EDGE_MARGIN

    def _forget(self, t: float) -> None:
        for item_id in [
            i
            for i, it in self._items.items()
            if it.holder is None and t - it.last_seen > ITEM_FORGET_S
        ]:
            del self._items[item_id]
        for track_id in [i for i, p in self._people.items() if t - p.last_seen > 30.0]:
            del self._people[track_id]
