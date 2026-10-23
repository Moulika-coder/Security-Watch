# Fall Guard

Open-source (MIT) CCTV fall-detection and alert system. Detects people and falls from a camera,
recognises enrolled people from a local database, and sends email alerts. Runs natively on Windows.

> Status: Phase 4 (fall detection + incidents). Detection, recognition, alerts and the UI are built in later phases.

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
Edit `.env` (see `.env.example`) to add SMTP settings for email alerts.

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

## Running the detector
1. Start the API (`scripts\start.ps1`), create an admin, and add a camera through the API (`POST /api/v1/cameras`, source `0` = laptop webcam). Note its id.
2. Set `FG_CAMERA_ID` in `.env`, then `scripts\start-worker.ps1`. The worker reads the camera's sensitivity and hold time from the API at startup (restart it after changing them).
3. A confirmed fall creates an incident (with a snapshot) visible at `GET /api/v1/incidents`; operators acknowledge, resolve, or mark it a false alarm.

**How a fall is decided:** a person who was upright becomes horizontal faster than normal lying down or bending, and stays down for the camera's hold time (default 3 s). Sensitivity 1-10 loosens or tightens the speed and angle thresholds. Needs shoulders and hips in view; otherwise it falls back to the body's box shape, which is less reliable.

## Checks
```powershell
.\.venv\Scripts\ruff check .
.\.venv\Scripts\pytest
```

## Layout
- `apps/api` - FastAPI backend
- `apps/worker` - camera / detection worker
- `apps/web` - React frontend
- `packages/design-tokens` - single source of design values (`tokens.json` -> `tokens.css`)

## Privacy and limits
Face recognition is biometric processing: enrol only people who have consented. This is an
assistive tool, not a certified safety or medical alarm.
