import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI

from fg_api import alerts
from fg_api.config import get_settings
from fg_api.routers import auth, cameras, events, incidents, people, settings, users, worker

api_v1 = APIRouter(prefix="/api/v1")


@api_v1.get("/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok", "env": get_settings().env}


for module in (auth, users, cameras, incidents, people, settings, worker, events):
    api_v1.include_router(module.router)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    task = None
    if get_settings().env != "test":  # tests must not start loops against a real database
        task = asyncio.create_task(alerts.escalation_loop())
    yield
    if task:
        task.cancel()


def create_app() -> FastAPI:
    app = FastAPI(title="Fall Guard API", version="0.1.0", lifespan=lifespan)
    app.include_router(api_v1)
    return app


app = create_app()
