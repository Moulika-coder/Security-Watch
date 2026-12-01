"""Worker entry point.

python -m fg_worker run                 # watch the API-configured camera, report falls
python -m fg_worker run --video clip.mp4 [--loop]  # test: analyse a video file, raise alarms
python -m fg_worker watch --seconds 30  # local check: no API, prints detections and falls
python -m fg_worker identify --seconds 20  # check face recognition against the API's people
"""

import argparse
import logging
import threading
from pathlib import Path

import cv2

from fg_worker import capture, draw, pipeline, service
from fg_worker.api_client import ApiClient
from fg_worker.config import WorkerSettings
from fg_worker.vision.faces import FaceEngine
from fg_worker.vision.fall import FallDetector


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


def _identify(args: argparse.Namespace, settings: WorkerSettings, stop: threading.Event) -> None:
    """Print who the webcam sees, with similarity scores, to check enrolment and the threshold."""
    client = ApiClient(settings.api_url, settings.worker_token)
    gallery = client.face_gallery()
    engine = FaceEngine(settings.face_detector_model, settings.face_recognizer_model)
    print(f"Gallery: {len(gallery)} enrolled people. Looking at the camera...")
    seen, started = 0, None
    for ts, frame in capture.frames(args.source or settings.camera_source, stop):
        started = started or ts
        if ts - started >= args.seconds:
            break
        for face in engine.detect(frame):
            seen += 1
            ranked = gallery.ranked(engine.embed(frame, face))
            match = gallery.match(engine.embed(frame, face))
            scores = ", ".join(f"{n}={s:.2f}" for _, n, s in ranked[:3]) or "no one enrolled"
            print(f"face {int(face.w)}px -> {match.name if match else 'UNKNOWN'}  [{scores}]")
    print(f"faces seen: {seen}")


def _analyze(args: argparse.Namespace, settings: WorkerSettings, stop: threading.Event) -> int:
    """Analyse an uploaded video for the API: reports progress, incidents and the final result."""
    client = ApiClient(settings.api_url, settings.worker_token)
    log = logging.getLogger("fg_worker")
    try:
        duration = capture.video_duration(str(args.video))
        client.update_video_job(args.job, status="running", progress=0)
        analysis = service.Analysis(
            args.job,
            str(args.video),
            args.camera or settings.camera_id,
            duration,
            getattr(args, "mode", None) or "",
        )
        service.run_service(settings, stop, analysis)
        if stop.is_set():
            return 1  # cancelled; the API already knows
        client.update_video_job(args.job, status="done", progress=100)
        return 0
    except Exception as exc:
        log.exception("Video analysis failed")
        try:
            client.update_video_job(
                args.job, status="failed", error=f"{type(exc).__name__}: {exc}"[:300]
            )
        except Exception:
            log.exception("Could not report the failure")
        return 1
    finally:
        client.close()


def main() -> int:
    settings = WorkerSettings()
    parser = argparse.ArgumentParser(prog="fg_worker")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="watch the camera configured in the API and report incidents")
    run.add_argument("--video", type=Path, help="test mode: analyse this video file instead")
    run.add_argument("--loop", action="store_true", help="with --video: repeat the video")
    analyze = sub.add_parser("analyze", help="analyse an uploaded video (started by the API)")
    analyze.add_argument("--video", type=Path, required=True)
    analyze.add_argument("--job", type=int, required=True, help="video job id in the API")
    analyze.add_argument("--camera", type=int, help="camera the results are filed under")
    analyze.add_argument("--mode", choices=("shop", "home"), help="default: the camera's")
    identify = sub.add_parser("identify", help="show who the camera recognises (needs the API)")
    identify.add_argument("--source")
    identify.add_argument("--seconds", type=float, default=15)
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
            if args.video:
                if not args.video.is_file():
                    parser.error(f"video file not found: {args.video}")
                settings.video_file, settings.video_loop = args.video, args.loop
                settings.preview = True  # a test video is for watching
            service.run_service(settings, stop)
        elif args.command == "analyze":
            return _analyze(args, settings, stop)
        elif args.command == "identify":
            _identify(args, settings, stop)
        else:
            _watch(args, settings, stop)
    except KeyboardInterrupt:
        stop.set()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
