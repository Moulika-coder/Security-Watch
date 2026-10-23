# Fall Guard

Open-source (MIT) CCTV fall-detection and alert system. Detects people and falls from a camera,
recognises enrolled people from a local database, and sends email alerts. Runs natively on Windows.

> Status: Phase 3 (backend core + camera/pose/tracking worker). Detection, recognition, alerts and the UI are built in later phases.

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
Try it on the webcam (Ctrl+C to stop; `--snapshot` saves an annotated frame):
```powershell
.\.venv\Scripts\python -m fg_worker --source 0 --seconds 10 --snapshot data\snap.jpg
```
Pose detection needs most of the body in view; a laptop camera at desk distance sees only head and shoulders.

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
