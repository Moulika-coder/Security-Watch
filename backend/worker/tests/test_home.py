"""Home security: an unknown person leaving with things."""

from fg_worker.vision.home import HomeGuard
from test_items import person

DOOR = "0.8,0.5,1.0,1.0"
HANGING = lambda cx: [(cx - 0.06, 0.78), (cx + 0.06, 0.78)]  # noqa: E731


class House:
    def __init__(self, exit_zone=DOOR, **options):
        self.guard = HomeGuard(exit_zone, **options)
        self.t = 0.0
        self.events = []

    def stay(self, seconds, cx, known=False):
        for _ in range(round(seconds / 0.1)):
            tracks = [] if cx is None else [person(cx, HANGING(cx))]
            self.events += self.guard.update(tracks, self.t, [1] if known else [])
            self.t += 0.1


def test_unknown_person_walking_to_the_door_with_things_alarms_once():
    house = House()
    house.stay(1.0, 0.5)
    house.guard.mark_carrying(1, "laptop")
    house.stay(1.0, 0.5)
    assert house.events == []  # still inside the home
    house.stay(1.5, 0.9)
    assert len(house.events) == 1
    event = house.events[0]
    assert (event.items, event.reason) == (("laptop",), "exit_zone")
    house.stay(3.0, 0.9)
    assert len(house.events) == 1


def test_a_household_member_taking_things_out_never_alarms():
    house = House()
    house.guard.mark_carrying(1, "laptop")
    house.stay(1.0, 0.5, known=True)  # face recognised once is enough
    house.stay(2.0, 0.9)
    house.stay(3.0, None)
    assert house.events == []
    assert house.guard.finish(10.0) == []


def test_unknown_person_leaving_empty_handed_does_not_alarm():
    house = House()
    house.stay(1.0, 0.5)
    house.stay(2.0, 0.9)
    house.stay(3.0, None)
    assert house.events == []
    assert house.guard.finish(10.0) == []


def test_a_late_vision_verdict_after_they_left_still_alarms():
    house = House()
    house.stay(1.0, 0.9)
    house.stay(3.0, None)  # gone through the door
    assert house.events == []
    house.guard.mark_carrying(1, "household items (vision check)")  # answer arrives late
    house.stay(0.2, None)
    assert [e.reason for e in house.events] == ["exit_zone"]


def test_with_a_door_zone_being_lost_mid_room_is_not_leaving():
    house = House()
    house.guard.mark_carrying(1, "tv")
    house.stay(1.0, 0.4)
    house.stay(5.0, None)
    assert house.events == []


def test_live_camera_without_a_zone_needs_them_to_leave_at_the_edge():
    house = House(exit_zone=None, edge_only=True)
    house.guard.mark_carrying(1, "tv")
    house.stay(1.0, 0.4)
    house.stay(5.0, None)  # tracker lost them in the middle of the room
    assert house.events == []
    other = House(exit_zone=None, edge_only=True)
    other.guard.mark_carrying(1, "tv")
    other.stay(1.0, 0.9)  # at the side of the picture
    other.stay(3.0, None)
    assert [e.reason for e in other.events] == ["left_view"]


def test_uploaded_video_reports_leaving_view_or_the_video_ending():
    gone = House(exit_zone=None, edge_only=False)
    gone.guard.mark_carrying(1, "box")
    gone.stay(1.0, 0.4)
    gone.stay(3.0, None)
    assert [e.reason for e in gone.events] == ["left_view"]
    still = House(exit_zone=None, edge_only=False)
    still.guard.mark_carrying(1, "box")
    still.stay(1.0, 0.4)
    assert still.events == []
    assert [e.reason for e in still.guard.finish(still.t)] == ["video_ended"]
