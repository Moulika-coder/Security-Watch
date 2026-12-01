"""Optional on-screen camera window for testing: face name tags, fall alarm banner and beep.

Keys in the window:  F = simulate a fall   T = simulate a theft alert
                     Q or Esc = close the window (worker keeps running)
"""

import threading
import time

import cv2
import numpy as np

from fg_worker.vision.faces import DetectedFace, Match

WINDOW = "Security Watch - camera preview"
ALARM_SHOW_S = 10.0
_GREEN, _ORANGE, _RED, _WHITE = (0, 200, 0), (0, 165, 255), (0, 0, 230), (255, 255, 255)


def beep_alarm() -> None:
    """Short siren on Windows (skipped elsewhere), played in a thread so video never stalls."""

    def play() -> None:
        try:
            import winsound

            for _ in range(3):
                winsound.Beep(1200, 250)
                winsound.Beep(800, 250)
        except (ImportError, RuntimeError):
            pass

    threading.Thread(target=play, name="alarm-beep", daemon=True).start()


def draw_faces(frame: np.ndarray, faces: list[tuple[DetectedFace, Match | None]]) -> np.ndarray:
    out = frame
    for face, match in faces:
        x, y, w, h = int(face.x), int(face.y), int(face.w), int(face.h)
        color = _GREEN if match else _ORANGE
        label = f"{match.name}" if match else "Unknown"
        cv2.rectangle(out, (x, y), (x + w, y + h), color, 2)
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.7, 2)
        top = max(y - th - 10, 0)
        cv2.rectangle(out, (x, top), (x + tw + 8, top + th + 10), color, -1)
        cv2.putText(out, label, (x + 4, top + th + 3), cv2.FONT_HERSHEY_SIMPLEX, 0.7, _WHITE, 2)
    return out


def draw_alarm(frame: np.ndarray, who: str, label: str = "FALL ALARM") -> np.ndarray:
    h, w = frame.shape[:2]
    cv2.rectangle(frame, (0, 0), (w - 1, h - 1), _RED, 10)
    cv2.rectangle(frame, (0, 0), (w, 48), _RED, -1)
    cv2.putText(frame, f"{label} - {who}", (12, 34), cv2.FONT_HERSHEY_SIMPLEX, 1.0, _WHITE, 2)
    return frame


class PreviewWindow:
    def __init__(self) -> None:
        self._alarm_until = 0.0
        self._alarm_who = ""
        self._alarm_label = "FALL ALARM"
        self.closed = False

    def raise_alarm(self, who: str, label: str = "FALL ALARM") -> None:
        self._alarm_until = time.monotonic() + ALARM_SHOW_S
        self._alarm_who = who
        self._alarm_label = label
        beep_alarm()

    def show(self, frame: np.ndarray) -> str | None:
        """Display a frame; returns "fall" or "theft" if a simulate key was pressed."""
        if self.closed:
            return None
        if time.monotonic() < self._alarm_until:
            frame = draw_alarm(frame, self._alarm_who, self._alarm_label)
        hint = "F = simulate fall   T = simulate theft   Q = close"
        cv2.putText(
            frame, hint, (10, frame.shape[0] - 10), cv2.FONT_HERSHEY_SIMPLEX, 0.5, _WHITE, 1
        )
        cv2.imshow(WINDOW, frame)
        key = cv2.waitKey(1) & 0xFF
        if key in (ord("q"), 27) or cv2.getWindowProperty(WINDOW, cv2.WND_PROP_VISIBLE) < 1:
            self.close()
        elif key in (ord("f"), ord("F")):
            return "fall"
        elif key in (ord("t"), ord("T")):
            return "theft"
        return None

    def close(self) -> None:
        if not self.closed:
            self.closed = True
            cv2.destroyWindow(WINDOW)
