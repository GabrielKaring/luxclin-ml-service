from fastapi import FastAPI

from app.api.routes import health, metrics
from app.core.config import get_settings
from app.core.errors import ErrorHandlingMiddleware
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings)
    app = FastAPI(
        title="LuxClin ML Service",
        description="Microsserviço de análise preditiva da LuxClin.",
        version=settings.version,
    )
    app.add_middleware(ErrorHandlingMiddleware, settings=settings)
    app.add_middleware(RequestContextMiddleware)
    app.include_router(health.router)
    app.include_router(metrics.router)
    return app


app = create_app()
