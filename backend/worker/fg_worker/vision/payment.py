"""Who has paid, and who walks out with unpaid goods.

Two areas of the camera picture are configured by an admin: the checkout and the exit. A person
who stays in the checkout area for a moment counts as having paid, from then on. A person who put
products into a trolley or basket (reported by the vision check) and then enters the exit area
without ever having been at the checkout is leaving without paying.

Goods in a bag or pocket are handled by the detectors themselves; this module only suppresses
those alarms for people who have already paid.
"""

from dataclasses import dataclass, field

from fg_worker.types import Track
from fg_worker.vision.items import parse_zone

Zone = tuple[float, float, float, float]


@dataclass
class _Person:
    last_bbox: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    last_seen: float = 0.0
    at_checkout_since: float | None = None
    in_exit_since: float | None = None
    paid: bool = False
    goods: bool = False  # took products into a trolley / basket
    fired: bool = False


@dataclass(frozen=True)
class PaymentEvent:
    track_id: int
    timestamp_s: float


def _inside(zone: Zone, bbox) -> bool:
    cx, foot = (bbox[0] + bbox[2]) / 2, bbox[3]
    return zone[0] <= cx <= zone[2] and zone[1] <= foot <= zone[3]


@dataclass
class PaymentTracker:
    checkout_zone: str | None = None
    exit_zone: str | None = None
    dwell_s: float = 1.5  # time at the checkout that counts as paying
    exit_hold_s: float = 0.5
    leave_grace_s: float = 1.5  # missing this long after being in the exit area = walked out
    _people: dict[int, _Person] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._checkout: Zone | None = parse_zone(self.checkout_zone)
        self._exit: Zone | None = parse_zone(self.exit_zone)

    @property
    def can_detect_unpaid_exit(self) -> bool:
        """Leaving without paying needs both areas, otherwise paying customers would alarm."""
        return self._checkout is not None and self._exit is not None

    def is_paid(self, track_id: int) -> bool:
        person = self._people.get(track_id)
        return bool(person and person.paid)

    def mark_goods(self, track_id: int) -> None:
        self._people.setdefault(track_id, _Person()).goods = True

    def update(self, tracks: list[Track], t: float) -> list[PaymentEvent]:
        present = set()
        for tr in tracks:
            present.add(tr.id)
            person = self._people.setdefault(tr.id, _Person())
            b = tr.bbox
            person.last_bbox, person.last_seen = (b.x1, b.y1, b.x2, b.y2), t
            if self._checkout and not person.paid:
                if _inside(self._checkout, person.last_bbox):
                    person.at_checkout_since = person.at_checkout_since or t
                    person.paid = t - person.at_checkout_since >= self.dwell_s
                else:
                    person.at_checkout_since = None
        events = self._unpaid_exits(present, t) if self.can_detect_unpaid_exit else []
        for track_id in [i for i, p in self._people.items() if t - p.last_seen > 120.0]:
            del self._people[track_id]
        return events

    def _unpaid_exits(self, present: set[int], t: float) -> list[PaymentEvent]:
        events = []
        for track_id, person in self._people.items():
            if person.fired or person.paid or not person.goods:
                continue
            in_exit = _inside(self._exit, person.last_bbox)  # type: ignore[arg-type]
            left = False
            if track_id in present:
                person.in_exit_since = (person.in_exit_since or t) if in_exit else None
                left = (
                    person.in_exit_since is not None
                    and t - person.in_exit_since >= self.exit_hold_s
                )
            else:
                left = in_exit and t - person.last_seen >= self.leave_grace_s
            if left:
                person.fired = True
                events.append(PaymentEvent(track_id, t))
        return events
