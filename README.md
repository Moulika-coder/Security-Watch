# Security Watch

Open-source (MIT) CCTV safety and security alert system, running natively on Windows. It detects
falls, possible shoplifting, and (home mode) unknown people leaving with household items,
recognises enrolled people from a local database, and sends email alerts. Detections are hints
for a person to review, not proof.

> Status: Phase 7 (fall detection, incidents, face recognition, email alerts, web interface).

## Requirements
- Windows 10/11, Python 3.11+, Node.js LTS, Git

## Setup
```powershell
.\scripts\setup.ps1     # venv, dependencies, .env with generated secrets
.\scripts\start.ps1     # API at http://127.0.0.1:8000  (docs at /docs)
```
Create the first administrator (prompts for a password, min 10 chars):
```powershell
.\.venv\Scripts\python -m fg_api.cli create-admin --email you@example.com
```
Edit `.env` (see `.env.example`) to add your SMTP settings (see Email alerts below).
Then open http://127.0.0.1:8000 and sign in (see Web interface below).

## Quick start (one command)
```powershell
.\scripts\demo.ps1
```
Sets up anything missing (first run installs dependencies and downloads the models), starts the API, web app and camera worker, opens the browser, and streams both logs in the window (also saved to `logs\`). On the first run it creates an admin and prints the one-time password. Press **F** to simulate a fall (instant alarm test), **O** to open the app, **Q** to stop everything.

## Web interface
`setup.ps1` builds it (needs Node.js); the API serves it at http://127.0.0.1:8000. To rebuild after changes: `cd frontend; npm run build`. For frontend development run `npm run dev` there (proxies `/api` to the running API).
- **Dashboard**: counts, recent incidents, cameras. A red banner with **Acknowledge** appears on every page the moment a fall is reported (no refresh), and stays until someone acknowledges it.
- **Alarm sound**: browsers block audio until you click, so press "Alarm sound: off" once per page load to turn it on. Keep a tab open on the monitoring machine.
- **Incidents**: filter, open one to see the snapshot, who it was (marked not verified), email delivery attempts, and acknowledge / resolve / mark false alarm.
- **People** (admins): add a person with the consent box, then take photos with the webcam or upload files. Photos stay in the browser tab until saved and are never stored; only the face vector is.
- **Cameras** and **Settings** (admins): cameras, alert recipients, reminder delay, face threshold, test email, users, your password. Operators can view everything else and handle incidents.
- Light or dark follows your system setting. All colours, sizes and radii come from `packages/design-tokens/tokens.json`.
- You stay signed in for the browser tab (refresh token in tab storage); closing the tab signs you out.
Not covered yet: the detector's online/offline status (the worker has no heartbeat), and the UI is not translated.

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
Admins manage people through the API (the UI comes later):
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

Every confirmed fall emails all recipients with the camera, time, who it was (marked "not verified" when a name is given), a link, and the snapshot. Recipients are hidden from each other. If nobody acknowledges within `escalation_minutes` (default 5, `0` turns it off), one **UNACKNOWLEDGED** reminder is sent. Each attempt, including failures and skips, is listed at `GET /api/v1/incidents/{id}/notifications`. A failed send is retried 3 times and never blocks fall reporting.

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
  - `worker/fg_worker/` - camera worker: `capture.py`, `vision/` (pose, tracker, fall rules, faces, identity), `pipeline.py`, `service.py`, `api_client.py`; plus `tests/`
  - `pyproject.toml`, `alembic.ini` - packaging, test and migration config
- `frontend/` - React app: `src/app` (App, router), `pages/`, `components/`, `services/` (API client, live socket, alarm), `context/`, `hooks/`, `utils/`, `styles/`
- `packages/design-tokens` - single source of design values (`tokens.json` -> `tokens.css`)

## Privacy and limits
Face recognition is biometric processing: enrol only people who have consented, and check the
law where you operate. Face data stays on your machine (encrypted embeddings, no photos).

Recognition is a hint, not proof. Similarity above the threshold (default 0.363, adjustable in
settings) counts as a match, and a close runner-up makes the result "unknown". Faces that are
small, turned away, dark, or blurred are often missed. Accuracy on other people's faces and on
CCTV-quality video has not been measured. Treat names in alerts as unverified.

This is an assistive tool, not a certified safety or medical alarm.
