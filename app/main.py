from fastapi import FastAPI

from app.api.routes import health
from app.core.config import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="LuxClin ML Service",
        description="Microsserviço de análise preditiva da LuxClin.",
        version=settings.version,
    )
    app.include_router(health.router)
    return app


app = create_app()
