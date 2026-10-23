from dataclasses import dataclass

from fg_worker.types import BBox, Pose, Track


@dataclass
class _State:
    id: int
    bbox: BBox
    pose: Pose
    age: int = 0
    missed: int = 0


class IoUTracker:
    """Assigns stable ids to people across frames by greedy bounding-box overlap."""

    def __init__(self, min_iou: float = 0.2, max_missed: int = 15) -> None:
        self._min_iou = min_iou
        self._max_missed = max_missed
        self._states: list[_State] = []
        self._next_id = 1

    def update(self, poses: list[Pose]) -> list[Track]:
        detections = [(p, p.bbox) for p in poses]
        detections = [(p, b) for p, b in detections if b is not None]

        pairs = sorted(
            (
                (state.bbox.iou(bbox), si, di)
                for si, state in enumerate(self._states)
                for di, (_, bbox) in enumerate(detections)
            ),
            reverse=True,
        )
        used_states: set[int] = set()
        used_dets: set[int] = set()
        for iou, si, di in pairs:
            if iou < self._min_iou:
                break
            if si in used_states or di in used_dets:
                continue
            pose, bbox = detections[di]
            state = self._states[si]
            state.bbox, state.pose, state.missed = bbox, pose, 0
            state.age += 1
            used_states.add(si)
            used_dets.add(di)

        for si, state in enumerate(self._states):
            if si not in used_states:
                state.missed += 1
        for di, (pose, bbox) in enumerate(detections):
            if di not in used_dets:
                self._states.append(_State(self._next_id, bbox, pose))
                used_states.add(len(self._states) - 1)
                self._next_id += 1

        self._states = [s for s in self._states if s.missed <= self._max_missed]
        return [Track(s.id, s.pose, s.bbox, s.age) for s in self._states if s.missed == 0]
