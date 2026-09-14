from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app.api.routes import features, health, metrics
from app.core.config import get_settings
from app.core.errors import ErrorHandlingMiddleware
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.core.security import log_service_token_status
from app.gateways.feature_store import log_feature_store_token_status


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Mantém um cliente HTTP só para o processo inteiro.

    Abrir um cliente por requisição pagaria handshake de conexão a cada
    inferência, e é justamente o caminho quente do serviço. O cliente fica com o
    teto padrão do httpx, e quem sabe quanto tempo a feature store pode demorar
    é o gateway, que passa `ML_FEATURE_STORE_TIMEOUT_SECONDS` em toda chamada e
    sobrepõe esse padrão. Consumidor novo deste cliente precisa fazer o mesmo,
    sob pena de herdar um teto que não é o dele.
    """
    async with httpx.AsyncClient() as client:
        app.state.http_client = client
        yield


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings)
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
    return app


app = create_app()
