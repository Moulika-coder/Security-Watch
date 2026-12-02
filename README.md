# Security Watch

Self-hosted camera monitoring for Windows. It watches a webcam, RTSP camera or video file and raises an alert, with a snapshot and a short clip, when it sees:

- **Falls**: a person drops to the floor and stays down.
- **Shop theft**: someone puts a product into their own bag, backpack, pocket or clothing.
- **Home intrusion** (home mode): an unknown person, especially at night, masked, or leaving with things.

It can recognise enrolled, consenting people by face, shows live video with name tags, emails alerts (one email per incident, one per uploaded video), and has a web dashboard for reviewing incidents. Everything runs on your own machine, and no video leaves it. MIT licensed.

> Detections are hints for a person to review, not proof, and this is not a certified safety or security system. Expect false alarms and misses.

## How it works
- **Pose and falls**: MediaPipe pose plus rules (fast drop to horizontal, stays down).
- **Objects**: MediaPipe EfficientDet finds people, bags and common items.
- **Local vision model**: for theft and home checks, [Ollama](https://ollama.com) with `gemma3` answers a neutral multiple-choice question about a frame. A theft needs 2 of 3 frames 0.5 s apart to agree. This is slow on CPU (tens of seconds per check).
- **Faces**: YuNet + SFace; only encrypted face vectors are stored, never photos.
- **Night**: dark frames are brightened; in home mode an unknown person at night (default 22:00-06:00, or when the picture is dark) or a covered face raises an alert.
- **Camera modes**: each camera or uploaded video is `shop` or `home`. An optional exit zone marks the door area.
- **Test videos page**: upload a video, choose the mode, and see incidents with clips plus how long upload and analysis took.

## Requirements
- Windows 10/11, Python 3.11+, Node.js LTS, Git
- Optional, for theft and home checks: Ollama with `ollama pull gemma3`

## Quick start
```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\scripts\demo.ps1            # add -Preview for a desktop camera window
```
First run installs dependencies, downloads the models, starts the API, web app and camera worker, creates an admin and prints the one-time password. Keys: **F** simulate a fall, **O** open the app, **Q** stop everything. The app is at http://127.0.0.1:8000.

Manual setup instead: `.\scripts\setup.ps1`, then `.\scripts\start.ps1`, then create an admin with `.\.venv\Scripts\python -m fg_api.cli create-admin --email you@example.com`.

## Settings you will likely change (`.env`, see `.env.example`)
| Variable | Meaning |
|---|---|
| `FG_SMTP_*` | Email server (for Gmail: smtp.gmail.com, 587, an App Password) |
| `FG_PREVIEW` | Desktop camera window with name tags |
| `FG_THEFT_DETECTION` | Turn theft detection on or off |
| `FG_VISION_*` | Local model: name, check interval, confirmation frames |
| `FG_NIGHT_ALERT`, `FG_NIGHT_HOURS` | Home-mode night alerts, e.g. `22:00-06:00` |
| `FG_RECORD_CLIPS` | Save a short clip with each incident |
| `FG_VIDEO_FILE` | Run the worker on a video file instead of a camera |

Alert recipients are set in the app under Settings, then use "test email".

## Web interface
Built by `setup.ps1` (needs Node.js) and served by the API. Rebuild with `cd frontend; npm run build`, or `npm run dev` for development.
- **Dashboard**: counts, recent incidents, live camera.
- **Incidents**: filter, open one for snapshot, clip, details, email attempts; acknowledge, resolve or mark false alarm.
- **Test videos**: upload and analyse recorded footage.
- **People** (admins): add a person with the consent box, then add photos. Photos are never stored.
- **Cameras** and **Settings** (admins): cameras, mode, exit zone, recipients, face threshold, users, password.
- Dark theme by default with a light toggle. Design values come from `packages/design-tokens/tokens.json`.

## Pose model
The worker needs MediaPipe's pose model in `models/` (gitignored):
```powershell
New-Item -ItemType Directory -Force models | Out-Null
Invoke-WebRequest https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task -OutFile models\pose_landmarker_lite.task
```
Local check on the webcam, no API needed (Ctrl+C to stop; prints a line when a fall is detected):
```powershell
.\.venv\Scripts\python -m fg_worker watch --seconds 30 --snapshot data\fall.jpg
```
Pose detection needs most of the body in view; a laptop camera at desk distance sees only head and shoulders.

## Face models (for recognising people)
Two small OpenCV model files, also in `models/` (Apache-2.0):
```powershell
$zoo = "https://github.com/opencv/opencv_zoo/raw/main/models"
Invoke-WebRequest "$zoo/face_detection_yunet/face_detection_yunet_2023mar.onnx" -OutFile models\face_detection_yunet_2023mar.onnx
Invoke-WebRequest "$zoo/face_recognition_sface/face_recognition_sface_2021dec.onnx" -OutFile models\face_recognition_sface_2021dec.onnx
```
Without them the worker still detects falls, it just reports "unknown person".

## Enrolling people
Admins can use the People page, or the API:
1. `POST /api/v1/people` with `{"name": "Asha", "consent": true}`. Enrolment is refused unless consent is recorded.
2. `POST /api/v1/people/{id}/faces` with 1-10 clear, single-face photos (multipart field `photos`; up to 20 samples per person). **The photos are never saved**, only an encrypted face vector per photo.
3. Check it: `python -m fg_worker identify --seconds 15` prints who the camera sees and the similarity scores.

Withdrawing consent (`PATCH` with `"consent": false`) or deleting a person erases their face data at once, and removes their name from past incidents. The worker reloads the enrolled people every minute.

When a fall happens, the incident names the person if the worker had already recognised their face (a name needs two consecutive matching frames, and sticks to the tracked person even after they turn away or fall). Otherwise it is "unknown person".

## Running the detector
1. Start the API (`scripts\start.ps1`), create an admin, and add a camera through the API (`POST /api/v1/cameras`, source `0` = laptop webcam). Note its id.
2. Set `FG_CAMERA_ID` in `.env`, then `scripts\start-worker.ps1`. The worker reads the camera's sensitivity and hold time from the API at startup (restart it after changing them).
3. A confirmed fall creates an incident (with a snapshot) visible at `GET /api/v1/incidents`; operators acknowledge, resolve, or mark it a false alarm.

**How a fall is decided:** a person who was upright becomes horizontal faster than normal lying down or bending, and stays down for the camera's hold time (default 3 s). Sensitivity 1-10 loosens or tightens the speed and angle thresholds. Needs shoulders and hips in view; otherwise it falls back to the body's box shape, which is less reliable.

## Email alerts
1. Put your SMTP details in `.env`: `FG_SMTP_HOST`, `FG_SMTP_PORT`, `FG_SMTP_USER`, `FG_SMTP_PASSWORD`, `FG_SMTP_FROM`. For Gmail use `smtp.gmail.com`, port 587, and an [App Password](https://myaccount.google.com/apppasswords) (needs 2-step verification), never your normal password. Restart the API after editing.
2. Set who gets alerts: `PUT /api/v1/settings` with `{"alert_recipients": ["you@example.com"], "escalation_minutes": 5}` (admin only).
3. Prove it works: `POST /api/v1/settings/test-email` (admin only) sends a test message and reports the exact SMTP error if it fails.

Every confirmed incident emails all recipients with the camera, time, who it was (marked "not verified" when a name is given), a link, and the snapshot. Recipients are hidden from each other. If nobody acknowledges within `escalation_minutes` (default 5, `0` turns it off), one **UNACKNOWLEDGED** reminder is sent (falls only; theft and intrusion send a single email). Each attempt, including failures and skips, is listed at `GET /api/v1/incidents/{id}/notifications`. A failed send is retried 3 times and never blocks fall reporting.

## Live updates
`WS /api/v1/ws/events`: after connecting, send `{"token": "<access token>"}` as the first message (it is kept out of URLs and logs). You get `{"type": "ready"}`, then `incident_created` and `incident_updated` events carrying the incident. The connection stays open until the browser closes it, so the UI should reconnect and refetch the list when it drops.

## Checks
```powershell
.\.venv\Scripts\ruff check --config backend\pyproject.toml backend
.\.venv\Scripts\pytest -c backend\pyproject.toml --rootdir backend
cd frontend; npm test
```

## Layout
- `backend/` - everything Python (run from the repo root so `.env`, `data/`, `models/` resolve)
  - `api/fg_api/` - FastAPI service: `routers/` (HTTP), `services/` (alerts, incidents, faces, email, live events), `core/` (config, db, security, deps), `models.py`, `schemas.py`; plus `migrations/` and `tests/`
  - `worker/fg_worker/` - camera worker: `capture.py`, `vision/` (pose, tracker, fall rules, faces, objects, theft, home, scene model, low light), `pipeline.py`, `service.py`, `api_client.py`; plus `tests/`
  - `pyproject.toml`, `alembic.ini` - packaging, test and migration config
- `frontend/` - React app: `src/app` (App, router), `pages/`, `components/`, `services/` (API client, live socket), `context/`, `hooks/`, `utils/`, `styles/`
- `packages/design-tokens` - single source of design values (`tokens.json` -> `tokens.css`)

## Privacy and limits
Face recognition is biometric processing: enrol only people who have consented, and check the
law where you operate. Face data stays on your machine (encrypted embeddings, no photos).

Recognition is a hint, not proof. Similarity above the threshold (default 0.363, adjustable in
settings) counts as a match, and a close runner-up makes the result "unknown". Faces that are
small, turned away, dark, or blurred are often missed. Accuracy on other people's faces and on
CCTV-quality video has not been measured. Treat names in alerts as unverified.

This is an assistive tool, not a certified safety or medical alarm.

Theft and home detection depend on a general-purpose local vision model and cannot recognise valuables such as gold, cash or diamonds. Night footage needs a camera that sees in the dark (infrared). Neither mode has been validated on large amounts of real footage.
