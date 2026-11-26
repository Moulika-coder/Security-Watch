from fg_worker.vision.payment import PaymentTracker
from test_items import person

CHECKOUT = "0.1,0.5,0.35,1.0"
EXIT = "0.8,0.5,1.0,1.0"
HANGING = lambda cx: [(cx - 0.06, 0.78), (cx + 0.06, 0.78)]  # noqa: E731


class Walk:
    """Drives the tracker in 0.1 s steps for one person."""

    def __init__(self, checkout=CHECKOUT, exit_zone=EXIT):
        self.tracker = PaymentTracker(checkout, exit_zone)
        self.t = 0.0
        self.events = []

    def stay(self, seconds, cx):
        for _ in range(round(seconds / 0.1)):
            tracks = [] if cx is None else [person(cx, HANGING(cx))]
            self.events += self.tracker.update(tracks, self.t)
            self.t += 0.1


def test_standing_at_the_checkout_counts_as_paying():
    walk = Walk()
    walk.stay(1.0, 0.5)
    assert not walk.tracker.is_paid(1)
    walk.stay(0.6, 0.2)  # only just arrived
    assert not walk.tracker.is_paid(1)
    walk.stay(1.5, 0.2)
    assert walk.tracker.is_paid(1)
    walk.stay(2.0, 0.5)  # and walking away keeps it
    assert walk.tracker.is_paid(1)


def test_walking_past_the_checkout_area_quickly_is_not_paying():
    walk = Walk()
    walk.stay(0.5, 0.2)
    walk.stay(1.0, 0.5)
    walk.stay(0.5, 0.2)
    assert not walk.tracker.is_paid(1)


def test_leaving_through_the_exit_with_unpaid_goods_is_reported_once():
    walk = Walk()
    walk.stay(1.0, 0.5)
    walk.tracker.mark_goods(1)
    walk.stay(1.0, 0.5)
    assert walk.events == []
    walk.stay(1.0, 0.9)  # into the exit area
    assert [e.track_id for e in walk.events] == [1]
    walk.stay(3.0, 0.9)
    assert len(walk.events) == 1


def test_leaving_after_paying_is_fine():
    walk = Walk()
    walk.tracker.mark_goods(1)
    walk.stay(2.5, 0.2)  # checkout
    walk.stay(2.0, 0.9)  # exit
    assert walk.events == []


def test_leaving_with_nothing_taken_is_fine():
    walk = Walk()
    walk.stay(1.0, 0.5)
    walk.stay(2.0, 0.9)
    assert walk.events == []


def test_walking_out_of_view_through_the_exit_counts():
    walk = Walk()
    walk.tracker.mark_goods(1)
    walk.stay(0.3, 0.9)  # seen in the exit area only very briefly
    assert walk.events == []
    walk.stay(2.5, None)  # then gone through the door
    assert [e.track_id for e in walk.events] == [1]


def test_unpaid_exits_need_both_zones_so_paying_customers_never_alarm():
    for checkout, exit_zone in ((None, EXIT), (CHECKOUT, None), (None, None)):
        walk = Walk(checkout, exit_zone)
        walk.tracker.mark_goods(1)
        walk.stay(3.0, 0.9)
        assert walk.events == []
        assert not walk.tracker.can_detect_unpaid_exit
