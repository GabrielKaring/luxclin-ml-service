from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app.api.routes import features, health, metrics, next_procedure, propensity
from app.core.config import get_settings
from app.core.errors import ErrorHandlingMiddleware
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.core.security import log_service_token_status
from app.core.sentry import configure_sentry
from app.gateways.feature_store import log_feature_store_token_status
from app.services.next_procedure_models import load_next_procedure_models


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Carrega os modelos servidos e mantém um cliente HTTP só para o processo inteiro.

    Artefato inconsistente interrompe a subida antes de o serviço aceitar requisição.
    """
    app.state.next_procedure_models = load_next_procedure_models(get_settings())
    async with httpx.AsyncClient() as client:
        app.state.http_client = client
        yield


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings)
    configure_sentry(settings)
    log_service_token_status(settings)
    log_feature_store_token_status(settings)
    app = FastAPI(
        title="LuxClin ML Service",
        description="Microsserviço de análise preditiva da LuxClin.",
        version=settings.version,
        lifespan=lifespan,
    )
    app.add_middleware(ErrorHandlingMiddleware, settings=settings)
    app.add_middleware(RequestContextMiddleware)
    app.include_router(health.router)
    app.include_router(metrics.router)
    app.include_router(features.router)
    app.include_router(propensity.router)
    app.include_router(next_procedure.router)
    return app


app = create_app()
