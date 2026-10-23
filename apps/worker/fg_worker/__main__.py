"""Worker entry point. Example: python -m fg_worker --source 0 --seconds 10 --snapshot out.jpg"""

import argparse
import threading
from pathlib import Path

import cv2

from fg_worker import draw, pipeline
from fg_worker.config import WorkerSettings


def main() -> int:
    settings = WorkerSettings()
    parser = argparse.ArgumentParser(prog="fg_worker")
    parser.add_argument("--source", default=settings.camera_source)
    parser.add_argument("--seconds", type=float, default=0, help="stop after N seconds (0 = run)")
    parser.add_argument("--snapshot", type=Path, help="save an annotated frame that has a person")
    args = parser.parse_args()

    if args.snapshot:
        args.snapshot.parent.mkdir(parents=True, exist_ok=True)
    stop = threading.Event()
    stats = {"frames": 0, "with_people": 0, "ids": set()}
    started = None

    def on_result(result: pipeline.FrameResult) -> None:
        nonlocal started
        started = started or result.timestamp_s
        stats["frames"] += 1
        if result.tracks:
            stats["with_people"] += 1
            stats["ids"].update(t.id for t in result.tracks)
            if args.snapshot:
                cv2.imwrite(str(args.snapshot), draw.annotate(result.frame, result.tracks))
        if args.seconds and result.timestamp_s - started >= args.seconds:
            stop.set()

    try:
        pipeline.run(args.source, on_result, stop, settings.pose_model, settings.process_fps)
    except KeyboardInterrupt:
        stop.set()
    print(
        f"frames={stats['frames']} frames_with_people={stats['with_people']} "
        f"track_ids={sorted(stats['ids'])}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
