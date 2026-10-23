from fastapi import APIRouter, FastAPI

from fg_api.config import get_settings
from fg_api.routers import auth, cameras, incidents, people, settings, users, worker

api_v1 = APIRouter(prefix="/api/v1")


@api_v1.get("/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok", "env": get_settings().env}


for module in (auth, users, cameras, incidents, people, settings, worker):
    api_v1.include_router(module.router)


def create_app() -> FastAPI:
    app = FastAPI(title="Fall Guard API", version="0.1.0")
    app.include_router(api_v1)
    return app


app = create_app()
