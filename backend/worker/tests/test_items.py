import numpy as np
from fg_worker.types import Pose, Track
from fg_worker.vision.items import ItemTheftDetector
from fg_worker.vision.objects import DetectedObject

FRAME = (1000, 1000)
STEP = 0.1  # seconds per processed frame
ZONE = "0.8,0.5,1.0,1.0"
DISPLAY = (0.2, 0.55)  # where the bottle sits on the shelf


def person(cx: float, wrists, track_id: int = 1) -> Track:
    """Standing person with torso centred at cx (shoulders y=0.35, hips y=0.65)."""
    kp = np.zeros((33, 3), dtype=np.float32)
    kp[11] = (cx - 0.08, 0.35, 0.99)
    kp[12] = (cx + 0.08, 0.35, 0.99)
    kp[23] = (cx - 0.06, 0.65, 0.99)
    kp[24] = (cx + 0.06, 0.65, 0.99)
    for index, wrist in zip((15, 16), wrists, strict=False):
        kp[index] = (wrist[0], wrist[1], 0.99)
    pose = Pose(kp)
    return Track(track_id, pose, pose.bbox, age=0)


def handbag(x: float, y: float) -> DetectedObject:
    return DetectedObject("handbag", 0.9, x - 0.05, y - 0.05, x + 0.05, y + 0.05)


def bottle(x: float, y: float) -> DetectedObject:
    return DetectedObject("bottle", 0.9, x - 0.02, y - 0.04, x + 0.02, y + 0.04)


HANGING = lambda cx: [(cx - 0.06, 0.78), (cx + 0.06, 0.78)]  # noqa: E731


def lerp(a, b, f):
    return a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f


class Scene:
    """Drives the detector in 0.1 s steps; objects are detected on every 3rd step."""

    def __init__(self, zone=ZONE):
        self.detector = ItemTheftDetector(zone)
        self.t = 0.0
        self.step_n = 0
        self.events = []
        self.bag = None  # a bag detected in every round, if set

    def step(self, cx, wrists, obj):
        tracks = [] if cx is None else [person(cx, wrists)]
        self.step_n += 1
        seen = None
        if self.step_n % 3 == 0:
            seen = [] if obj is None else [obj]
            if self.bag is not None:
                seen.append(self.bag)
        self.events += self.detector.update(tracks, seen, self.t, FRAME)
        self.t += STEP

    def run(self, seconds, cx, wrists, obj):
        for _ in range(round(seconds / STEP)):
            self.step(cx, wrists, obj() if callable(obj) else obj)

    def shelf_for(self, seconds):
        self.run(seconds, 0.5, HANGING(0.5), bottle(*DISPLAY))

    def glide(self, seconds, cx, hand_from, hand_to, item_from, item_to):
        """Hand and item move together in a straight line (cx = person's torso position)."""
        steps = round(seconds / STEP)
        for i in range(1, steps + 1):
            f = i / steps
            hand, item = lerp(hand_from, hand_to, f), lerp(item_from, item_to, f)
            self.step(cx, [hand, (cx + 0.06, 0.78)], bottle(*item))

    def take_bottle(self):
        """Hand reaches the bottle, grips it and carries it away from the shelf."""
        self.run(0.6, 0.5, [(0.3, 0.55), (0.56, 0.78)], bottle(*DISPLAY))
        self.glide(1.5, 0.5, (0.3, 0.55), (0.45, 0.6), DISPLAY, (0.43, 0.6))


def test_taking_an_item_and_entering_the_exit_zone_raises_one_event():
    scene = Scene()
    scene.shelf_for(3.0)
    scene.take_bottle()
    assert scene.events == []  # still inside the shop
    assert scene.detector.taken_item_ids()
    scene.run(1.5, 0.9, [(0.85, 0.6), (0.96, 0.78)], bottle(0.88, 0.6))
    assert len(scene.events) == 1
    event = scene.events[0]
    assert event.track_id == 1
    assert event.items == ("bottle",)
    assert event.reason == "exit_zone"
    scene.run(3.0, 0.9, [(0.85, 0.6), (0.96, 0.78)], bottle(0.88, 0.6))
    assert len(scene.events) == 1  # reported once per person


def test_carry_alarm_fires_shortly_after_the_item_is_taken_without_reaching_the_exit():
    scene = Scene()
    scene.detector = ItemTheftDetector(ZONE, carry_alarm_s=1.5)
    scene.shelf_for(3.0)
    scene.take_bottle()
    assert scene.events == []  # only just picked up
    scene.run(1.5, 0.5, [(0.45, 0.6), (0.56, 0.78)], bottle(0.43, 0.6))  # still far from the exit
    assert len(scene.events) == 1
    assert scene.events[0].reason == "carried"
    assert scene.events[0].items == ("bottle",)
    scene.run(3.0, 0.5, [(0.45, 0.6), (0.56, 0.78)], bottle(0.45, 0.6))
    assert len(scene.events) == 1  # only once per person


def test_carry_alarm_is_cancelled_if_the_item_is_put_back_in_time():
    scene = Scene()
    scene.detector = ItemTheftDetector(ZONE, carry_alarm_s=5.0)
    scene.shelf_for(3.0)
    scene.take_bottle()
    scene.glide(1.0, 0.5, (0.45, 0.6), (0.15, 0.8), (0.43, 0.6), (0.13, 0.85))
    scene.run(4.0, 0.5, HANGING(0.5), bottle(0.13, 0.85))
    scene.run(5.0, 0.5, HANGING(0.5), bottle(0.13, 0.85))
    assert scene.events == []


def test_leaving_the_frame_edge_works_without_an_exit_zone():
    scene = Scene(zone=None)
    scene.shelf_for(3.0)
    scene.take_bottle()
    scene.run(1.0, 0.9, [(0.85, 0.6), (0.96, 0.78)], bottle(0.88, 0.6))
    assert scene.events == []  # still visible
    scene.run(2.5, None, [], None)  # walked out of view at the right edge
    assert len(scene.events) == 1
    assert scene.events[0].reason == "left_frame"


def test_walking_to_the_exit_without_taking_anything_is_fine():
    scene = Scene()
    scene.shelf_for(5.0)
    scene.run(3.0, 0.9, HANGING(0.9), bottle(*DISPLAY))
    assert scene.events == []


def test_a_personal_item_already_in_hand_never_counts():
    scene = Scene()
    # The person walks in already holding a bottle, then leaves with it.
    scene.run(1.5, 0.5, [(0.45, 0.6), (0.56, 0.78)], bottle(0.45, 0.6))
    scene.run(3.0, 0.9, [(0.85, 0.6), (0.96, 0.78)], bottle(0.88, 0.6))
    assert scene.events == []


def test_putting_the_item_back_clears_it():
    scene = Scene()
    scene.shelf_for(3.0)
    scene.take_bottle()
    assert scene.detector.taken_item_ids()
    # Lowers it to a table, lets go, and it sits still away from the hands.
    scene.glide(1.5, 0.5, (0.45, 0.6), (0.15, 0.8), (0.43, 0.6), (0.13, 0.85))
    scene.run(4.0, 0.5, HANGING(0.5), bottle(0.13, 0.85))
    assert not scene.detector.taken_item_ids()
    scene.run(3.0, 0.9, HANGING(0.9), None)
    assert scene.events == []


def test_hand_merely_passing_in_front_does_not_take_it():
    scene = Scene()
    scene.shelf_for(3.0)
    # Hand is near the bottle but the bottle never moves.
    scene.run(2.0, 0.5, [(0.3, 0.55), (0.56, 0.78)], bottle(*DISPLAY))
    assert not scene.detector.taken_item_ids()


# --- supermarket rule: into their own bag, not into the shopping cart ---------------------------

BAG_AT = (0.57, 0.62)  # a handbag at the person's hip: inside their box, so it is theirs


def put_in_bag(scene, vanish_seconds=3.0):
    """Takes the bottle, carries it to the hip and it disappears (hidden by the bag)."""
    scene.shelf_for(3.0)
    scene.take_bottle()
    scene.glide(1.0, 0.5, (0.45, 0.6), BAG_AT, (0.43, 0.6), (0.56, 0.62))
    scene.run(vanish_seconds, 0.5, [BAG_AT, (0.56, 0.78)], None)


def test_item_vanishing_into_the_persons_own_bag_raises_a_bagged_event():
    scene = Scene()
    scene.bag = handbag(*BAG_AT)
    put_in_bag(scene)
    assert len(scene.events) == 1
    event = scene.events[0]
    assert event.reason == "bagged"
    assert event.bag == "handbag"
    assert event.items == ("bottle",)


def test_alarm_fires_as_soon_as_the_item_reaches_a_handbag_without_waiting_to_vanish():
    scene = Scene()
    scene.bag = handbag(*BAG_AT)
    scene.shelf_for(3.0)
    scene.take_bottle()
    assert scene.events == []  # carried, but not at the bag yet
    scene.glide(1.0, 0.5, (0.45, 0.6), BAG_AT, (0.43, 0.6), (0.56, 0.62))
    scene.run(1.0, 0.5, [BAG_AT, (0.56, 0.78)], bottle(0.56, 0.62))  # still visible
    assert len(scene.events) == 1
    assert scene.events[0].reason == "bagged"


def test_a_backpack_needs_the_item_to_disappear_because_it_overlaps_the_body():
    scene = Scene()
    scene.bag = DetectedObject("backpack", 0.9, 0.38, 0.3, 0.62, 0.7)  # worn on the back
    scene.shelf_for(3.0)
    scene.take_bottle()  # the bottle is held in front of the body, inside that box
    scene.run(4.0, 0.5, [(0.45, 0.6), (0.56, 0.78)], bottle(0.43, 0.6))
    assert scene.events == []
    scene.run(2.0, 0.5, [(0.45, 0.6), (0.56, 0.78)], None)  # now it is gone
    assert len(scene.events) == 1
    assert scene.events[0].bag == "backpack"


def test_detector_asks_for_full_rate_detection_while_an_item_is_held():
    scene = Scene()
    scene.shelf_for(3.0)
    assert not scene.detector.watching()
    scene.take_bottle()
    assert scene.detector.watching()


def test_item_vanishing_with_no_bag_around_is_like_the_shopping_cart_and_does_not_alarm():
    scene = Scene()
    scene.detector = ItemTheftDetector(None, alarm_on_exit=False)  # only the bag rule is active
    put_in_bag(scene)  # same motion, but no bag was ever detected
    scene.run(5.0, 0.5, [(0.45, 0.6), (0.56, 0.78)], None)
    assert scene.events == []


def test_a_bag_that_belongs_to_somebody_else_does_not_count():
    scene = Scene()
    scene.bag = handbag(0.85, 0.62)  # well away from this person's box
    put_in_bag(scene)
    assert scene.events == []


def test_putting_a_personal_item_in_a_bag_does_not_alarm():
    scene = Scene()
    scene.bag = handbag(*BAG_AT)
    # They arrive already holding their own bottle and put it in their bag.
    scene.run(1.5, 0.5, [(0.45, 0.6), (0.56, 0.78)], bottle(0.43, 0.6))
    scene.glide(1.0, 0.5, (0.45, 0.6), BAG_AT, (0.43, 0.6), (0.56, 0.62))
    scene.run(4.0, 0.5, [BAG_AT, (0.56, 0.78)], None)
    assert scene.events == []


def test_bag_trigger_can_be_switched_off():
    scene = Scene()
    scene.detector = ItemTheftDetector(ZONE, alarm_on_bag=False)
    scene.bag = handbag(*BAG_AT)
    put_in_bag(scene)
    assert scene.events == []
