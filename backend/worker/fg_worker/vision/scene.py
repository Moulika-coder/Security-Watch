"""Ask a local vision model (Ollama) what each shopper is doing, and flag "into their own bag".

Items such as snack packets and handbags are not recognised by the object detector, and overhead
CCTV makes body-pose rules unreliable. A vision-language model understands the scene, so each
tracked person is cropped and classified. Everything runs on this computer; nothing is uploaded.

The question is a neutral multiple choice (a yes/no question made the small model say "yes" to
everything). An alarm needs `hits_needed` "D" answers for the same person within `window_s`.
"""

import logging
import queue
import re
import threading
from collections import defaultdict, deque
from dataclasses import dataclass

import cv2
import httpx
import numpy as np

from fg_worker.types import Track

log = logging.getLogger("fg_worker")

PROMPT = (
    "This image is a crop from a store security camera (looking down from above) showing one "
    "shopper. Choose the single best description of what the shopper is doing right now:\n"
    "A) walking or standing, hands empty or at their sides\n"
    "B) looking at or reaching toward a shelf, nothing taken yet\n"
    "C) holding a store product in their hand\n"
    "D) putting a product into their own bag, backpack, pocket, clothing or other "
    "personal baggage\n"
    "E) putting a product into a shopping trolley, cart or basket\n"
    "Answer with the letter only."
)
BAG_ANSWER = "D"  # into their own bag/pocket/clothing: concealed
TROLLEY_ANSWER = "E"  # into a trolley or basket: normal until they leave without paying
_ANSWER = re.compile(r"\b([A-E])\b")
CROP_SIDE_PX = 448


def crop_person(frame: np.ndarray, track: Track) -> np.ndarray | None:
    """The person with some margin, scaled so the longest side is CROP_SIDE_PX."""
    h, w = frame.shape[:2]
    b = track.bbox
    mx, my = 0.35 * b.width, 0.2 * b.height
    x1, y1 = max(int((b.x1 - mx) * w), 0), max(int((b.y1 - my) * h), 0)
    x2, y2 = min(int((b.x2 + mx) * w), w), min(int((b.y2 + my) * h), h)
    crop = frame[y1:y2, x1:x2]
    if crop.size == 0:
        return None
    scale = CROP_SIDE_PX / max(crop.shape[:2])
    return cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)


class OllamaJudge:
    """Classifies a crop with a local Ollama vision model; returns "A".."E" or None."""

    def __init__(self, url: str, model: str, timeout_s: float = 300.0) -> None:
        self._url = url.rstrip("/")
        self._model = model
        self._http = httpx.Client(timeout=timeout_s)

    def available(self) -> bool:
        try:
            res = self._http.get(f"{self._url}/api/tags", timeout=3.0)
            res.raise_for_status()
            names = [m.get("name", "") for m in res.json().get("models", [])]
        except (httpx.HTTPError, ValueError):
            return False
        wanted = self._model.split(":")[0]
        return any(n == self._model or n.split(":")[0] == wanted for n in names)

    def warm_up(self) -> None:
        """Load the model into memory so the first real question is not very slow."""
        self._generate({"prompt": "Reply with OK.", "options": {"num_predict": 1}})

    def classify(self, crop: np.ndarray) -> str | None:
        import base64

        ok, jpg = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 90])
        if not ok:
            return None
        text = self._generate(
            {
                "prompt": PROMPT,
                "images": [base64.b64encode(jpg.tobytes()).decode()],
                "options": {"temperature": 0, "num_predict": 4},
            }
        )
        match = _ANSWER.search((text or "").upper())
        return match.group(1) if match else None

    def _generate(self, payload: dict) -> str | None:
        body = {"model": self._model, "stream": False, "keep_alive": "30m", **payload}
        try:
            res = self._http.post(f"{self._url}/api/generate", json=body)
            res.raise_for_status()
            return str(res.json().get("response", "")).strip()
        except (httpx.HTTPError, ValueError) as exc:
            log.warning("Vision model request failed: %s", exc)
            return None

    def close(self) -> None:
        self._http.close()


@dataclass(frozen=True)
class SceneEvent:
    track_id: int
    timestamp_s: float
    answers: str  # recent answers for this person, e.g. "BBCD"
    kind: str = "concealed"  # "concealed" (own bag/pocket) or "trolley" (cart/basket)


class SceneTheftDetector:
    """Samples each tracked person and alarms on repeated "putting into own bag" answers."""

    def __init__(
        self,
        judge,
        interval_s: float = 1.5,
        hits_needed: int = 1,
        window_s: float = 15.0,
        cooldown_s: float = 60.0,
        min_height_px: int = 90,
        sync: bool = True,
    ) -> None:
        self._judge = judge
        self._interval = interval_s
        self._needed = hits_needed
        self._window = window_s
        self._cooldown = cooldown_s
        self._min_h = min_height_px
        self._sync = sync
        self._next_at: dict[int, float] = {}
        self._history: dict[int, deque[tuple[float, str]]] = defaultdict(deque)
        self._quiet_until: dict[int, float] = {}
        self._trolley_quiet: dict[int, float] = {}
        self._pending: set[int] = set()
        self._jobs: queue.Queue = queue.Queue(maxsize=2)
        self._results: queue.Queue = queue.Queue()
        self._stop = False
        self._thread: threading.Thread | None = None
        if not sync:
            self._thread = threading.Thread(target=self._loop, name="vision-judge", daemon=True)
            self._thread.start()

    # --- public ---------------------------------------------------------------------------

    def update(self, tracks: list[Track], frame: np.ndarray, t: float) -> list[SceneEvent]:
        events: list[SceneEvent] = []
        while True:  # answers that arrived from the background thread
            try:
                track_id, when, answer = self._results.get_nowait()
            except queue.Empty:
                break
            self._pending.discard(track_id)
            events += self._record(track_id, when, answer)
        height = frame.shape[0]
        for track in tracks:
            if track.id in self._pending or t < self._next_at.get(track.id, -1e9):
                continue
            if track.bbox.height * height < self._min_h:
                continue
            crop = crop_person(frame, track)
            if crop is None:
                continue
            self._next_at[track.id] = t + self._interval
            if self._sync:
                events += self._record(track.id, t, self._judge.classify(crop))
            else:
                try:
                    self._jobs.put_nowait((track.id, t, crop))
                    self._pending.add(track.id)
                except queue.Full:
                    pass  # the model is busy; try again at the next sample time
        return events

    def history(self, track_id: int) -> str:
        return "".join(a for _, a in self._history[track_id])

    def close(self) -> None:
        self._stop = True
        if self._thread:
            self._jobs.put(None)
            self._thread.join(timeout=5.0)
        close = getattr(self._judge, "close", None)
        if close:
            close()

    # --- internals ------------------------------------------------------------------------

    def _loop(self) -> None:
        while not self._stop:
            job = self._jobs.get()
            if job is None:
                return
            track_id, when, crop = job
            self._results.put((track_id, when, self._judge.classify(crop)))

    def _record(self, track_id: int, t: float, answer: str | None) -> list[SceneEvent]:
        if answer is None:
            return []
        history = self._history[track_id]
        history.append((t, answer))
        while history and t - history[0][0] > self._window:
            history.popleft()
        if answer == TROLLEY_ANSWER and t >= self._trolley_quiet.get(track_id, -1e9):
            self._trolley_quiet[track_id] = t + self._cooldown
            return [SceneEvent(track_id, t, "".join(a for _, a in history), "trolley")]
        hits = sum(1 for _, a in history if a == BAG_ANSWER)
        if (
            answer == BAG_ANSWER
            and hits >= self._needed
            and t >= self._quiet_until.get(track_id, -1e9)
        ):
            self._quiet_until[track_id] = t + self._cooldown
            return [SceneEvent(track_id, t, "".join(a for _, a in history))]
        return []
