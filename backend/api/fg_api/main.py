import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from fg_api.core.config import get_settings
from fg_api.core.db import get_session_factory
from fg_api.core.timing import ArrivalTimeMiddleware
from fg_api.routers import (
    auth,
    cameras,
    events,
    incidents,
    people,
    settings,
    users,
    video_jobs,
    worker,
)
from fg_api.services import alerts, retention, video_runner

api_v1 = APIRouter(prefix="/api/v1")


@api_v1.get("/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok", "env": get_settings().env}


for module in (auth, users, cameras, incidents, people, video_jobs, settings, worker, events):
    api_v1.include_router(module.router)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    tasks: list[asyncio.Task] = []
    if get_settings().env != "test":  # tests must not start loops against a real database
        tasks.append(asyncio.create_task(alerts.escalation_loop()))
        tasks.append(asyncio.create_task(retention.purge_loop(get_session_factory())))
        video_runner.recover_after_restart(get_session_factory())
        video_runner.video_runner.kick(get_session_factory())
    yield
    for task in tasks:
        task.cancel()


def create_app() -> FastAPI:
    app = FastAPI(title="Security Watch API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(ArrivalTimeMiddleware)
    app.include_router(api_v1)
    _serve_web(app, get_settings().web_dist)
    return app


def _serve_web(app: FastAPI, dist: Path) -> None:
    """Serve the built frontend, falling back to index.html so deep links like /incidents/3 work."""
    index = dist / "index.html"
    if not index.is_file():
        return
    root = dist.resolve()
    if (dist / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=dist / "assets"), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def spa(path: str) -> FileResponse:
        if path.startswith("api/"):
            raise HTTPException(404)
        candidate = (dist / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(root):
            return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})


app = create_app()
