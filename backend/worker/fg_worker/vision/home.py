"""Home security: unrecognised people at night, masked people, and people leaving with things.

Valuables such as jewellery or cash are too small to recognise on camera, so the alarm is
about the intruder, not the item:

* at night, any unrecognised person who stays in view for a moment;
* at any time, an unrecognised person whose face is deliberately covered;
* at any time, an unrecognised person leaving with things (below).

Someone counts as *unknown* unless face recognition matches them to an enrolled household member.
They count as *carrying* when the vision check confirms it, or when the object detector saw them
take an item that had been sitting still. The alarm fires once, when such a person leaves:
through the door area (the camera's exit zone) or, without one, out of view. Order does not
matter: a "carrying" verdict may arrive after the person has already left.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field

from fg_worker.types import Track
from fg_worker.vision.items import parse_zone

HOME_PROMPT = (
    "This image is a crop from a home security camera showing one person. Choose the single best "
    "description:\n"
    "A) face visible, not carrying anything\n"
    "B) carrying household items or valuables, for example a laptop, a TV, a box, a filled bag, "
    "a jewellery box or money\n"
    "C) face visible, holding only a small personal thing such as their own phone or keys\n"
    "D) face deliberately hidden by a mask, balaclava, scarf or cloth\n"
    "If the face is hidden, answer D. Answer with the letter only."
)
CARRYING_ANSWER = "B"
MASKED_ANSWER = "D"
UNSEEN_TRACK = -1  # someone detected as a person but without body tracking
VISION_ITEMS = "household items (vision check)"
EDGE_MARGIN = 0.05


@dataclass
class _Person:
    last_bbox: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    last_seen: float = 0.0
    known: bool = False
    carrying: list[str] = field(default_factory=list)
    in_door_since: float | None = None
    reached_door: bool = False
    fired: bool = False
    first_seen: float | None = None
    masked: bool = False


@dataclass(frozen=True)
class IntruderEvent:
    track_id: int
    timestamp_s: float
    items: tuple[str, ...]
    reason: str  # "night", "masked", "exit_zone", "left_view" or "video_ended"


class HomeGuard:
    def __init__(
        self,
        exit_zone: str | None = None,
        edge_only: bool = True,
        leave_grace_s: float = 2.0,
        door_hold_s: float = 0.5,
        night_dwell_s: float = 2.0,
        urgent_cooldown_s: float = 300.0,
    ) -> None:
        """Without an exit zone, `edge_only` requires disappearing at the side of the picture
        (live camera, where the tracker may briefly lose someone mid-room). For uploaded videos
        any disappearance counts as leaving."""
        self._zone = parse_zone(exit_zone)
        self._edge_only = edge_only
        self._grace = leave_grace_s
        self._hold = door_hold_s
        self._dwell = night_dwell_s  # time to give face recognition a chance first
        self._cooldown = urgent_cooldown_s  # one night / mask alert per this period
        self._quiet_until = -1e9
        self._sighting: tuple[float, float] | None = None  # (since, last) without tracking
        self._people: dict[int, _Person] = {}

    def mark_carrying(self, track_id: int, what: str) -> None:
        person = self._people.setdefault(track_id, _Person())
        if what not in person.carrying:
            person.carrying.append(what)

    def mark_masked(self, track_id: int) -> None:
        self._people.setdefault(track_id, _Person()).masked = True

    def person_sighted(self, t: float) -> list[IntruderEvent]:
        """A person was detected at night although body tracking found nobody."""
        if self._sighting is None or t - self._sighting[1] > 1.5:
            self._sighting = (t, t)
        else:
            self._sighting = (self._sighting[0], t)
        if t - self._sighting[0] < self._dwell or t < self._quiet_until:
            return []
        self._quiet_until = t + self._cooldown
        return [IntruderEvent(UNSEEN_TRACK, t, (), "night")]

    def is_suspect(self, track_id: int) -> bool:
        person = self._people.get(track_id)
        return bool(person and person.carrying and not person.known)

    def update(
        self, tracks: list[Track], t: float, known_ids: Iterable[int], night: bool = False
    ) -> list[IntruderEvent]:
        known = set(known_ids)
        present = set()
        for track in tracks:
            present.add(track.id)
            person = self._people.setdefault(track.id, _Person())
            b = track.bbox
            person.last_bbox, person.last_seen = (b.x1, b.y1, b.x2, b.y2), t
            person.known = person.known or track.id in known
            if person.first_seen is None:
                person.first_seen = t
            if self._zone and self._in_door(person.last_bbox):
                if person.in_door_since is None:
                    person.in_door_since = t
                if t - person.in_door_since >= self._hold:
                    person.reached_door = True
            else:
                person.in_door_since = None

        events = []
        for track_id, person in self._people.items():
            if person.fired or person.known:
                continue
            at_night = (
                night
                and track_id in present
                and person.first_seen is not None
                and t - person.first_seen >= self._dwell
            )
            if (person.masked or at_night) and t >= self._quiet_until:
                self._quiet_until = t + self._cooldown
                events.append(
                    self._fire(track_id, person, t, "masked" if person.masked else "night")
                )
                continue
            if not person.carrying:
                continue
            reason = None
            if person.reached_door:
                reason = "exit_zone"
            elif track_id not in present and t - person.last_seen >= self._grace:
                if self._zone:
                    reason = "exit_zone" if self._in_door(person.last_bbox) else None
                elif not self._edge_only or self._at_edge(person.last_bbox):
                    reason = "left_view"
            if reason:
                events.append(self._fire(track_id, person, t, reason))
        return events

    def finish(self, t: float) -> list[IntruderEvent]:
        """An uploaded video ended: report unknown people still carrying things."""
        return [
            self._fire(track_id, person, t, "video_ended")
            for track_id, person in self._people.items()
            if person.carrying and not person.known and not person.fired
        ]

    def _fire(self, track_id: int, person: _Person, t: float, reason: str) -> IntruderEvent:
        person.fired = True
        return IntruderEvent(track_id, t, tuple(person.carrying), reason)

    def _in_door(self, bbox) -> bool:
        x1, y1, x2, y2 = self._zone  # type: ignore[misc]
        cx, foot = (bbox[0] + bbox[2]) / 2, bbox[3]
        return x1 <= cx <= x2 and y1 <= foot <= y2

    @staticmethod
    def _at_edge(bbox) -> bool:
        return bbox[0] <= EDGE_MARGIN or bbox[2] >= 1 - EDGE_MARGIN
