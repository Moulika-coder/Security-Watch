"""Worker entry point.

  python -m fg_worker run                 # watch the API-configured camera, report falls
  python -m fg_worker watch --seconds 30  # local check: no API, prints detections and falls
"""

import argparse
import logging
import threading
from pathlib import Path

import cv2

from fg_worker import draw, pipeline, service
from fg_worker.config import WorkerSettings
from fg_worker.fall import FallDetector


def _watch(args: argparse.Namespace, settings: WorkerSettings, stop: threading.Event) -> None:
    if args.snapshot:
        args.snapshot.parent.mkdir(parents=True, exist_ok=True)
    detector = FallDetector(args.sensitivity, args.hold)
    stats = {"frames": 0, "with_people": 0, "falls": 0, "ids": set()}
    started: list[float] = []

    def on_fall(result: pipeline.FrameResult, event) -> None:
        stats["falls"] += 1
        print(f"FALL detected: person #{event.track_id}")
        if args.snapshot:
            image = draw.annotate(result.frame, result.tracks, frozenset({event.track_id}))
            cv2.imwrite(str(args.snapshot), image)

    check_falls = pipeline.fall_handler(detector, on_fall)

    def on_result(result: pipeline.FrameResult) -> None:
        if not started:
            started.append(result.timestamp_s)
        stats["frames"] += 1
        if result.tracks:
            stats["with_people"] += 1
            stats["ids"].update(t.id for t in result.tracks)
        check_falls(result)
        if args.seconds and result.timestamp_s - started[0] >= args.seconds:
            stop.set()

    pipeline.run(args.source or settings.camera_source, on_result, stop,
                 settings.pose_model, settings.process_fps)  # fmt: skip
    print(
        f"frames={stats['frames']} frames_with_people={stats['with_people']} "
        f"falls={stats['falls']} track_ids={sorted(stats['ids'])}"
    )


def main() -> int:
    settings = WorkerSettings()
    parser = argparse.ArgumentParser(prog="fg_worker")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run", help="watch the camera configured in the API and report falls")
    watch = sub.add_parser("watch", help="local check without the API")
    watch.add_argument("--source", help="camera index or URL (default: FG_CAMERA_SOURCE)")
    watch.add_argument("--seconds", type=float, default=0, help="stop after N seconds")
    watch.add_argument("--sensitivity", type=int, default=5)
    watch.add_argument("--hold", type=float, default=3.0, help="seconds down before alarming")
    watch.add_argument("--snapshot", type=Path, help="save an annotated frame on a fall")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    stop = threading.Event()
    try:
        if args.command == "run":
            service.run_service(settings, stop)
        else:
            _watch(args, settings, stop)
    except KeyboardInterrupt:
        stop.set()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
