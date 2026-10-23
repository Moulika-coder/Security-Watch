from fastapi import APIRouter, FastAPI

from fg_api.config import get_settings

api_v1 = APIRouter(prefix="/api/v1")


@api_v1.get("/health", tags=["system"])
def health() -> dict[str, str]:
    return {"status": "ok", "env": get_settings().env}


def create_app() -> FastAPI:
    app = FastAPI(title="Fall Guard API", version="0.1.0")
    app.include_router(api_v1)
    return app


app = create_app()
