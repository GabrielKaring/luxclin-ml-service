import io
import json
import logging
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.core.logging import JsonLogFormatter
from app.core.request_context import RequestContextFilter
from app.main import app as fastapi_app

ClienteComToken = Callable[[str], TestClient]


@pytest.fixture
def client_com_service_token() -> Iterator[ClienteComToken]:
    """Monta um `TestClient` cujas settings têm o `service_token` informado.

    Sobrescreve `get_settings` via `dependency_overrides` em vez de variável de
    ambiente porque `get_settings` é `lru_cache`: mexer no ambiente depois do
    primeiro uso não alteraria a instância já cacheada.
    """

    def _fabrica(service_token: str) -> TestClient:
        fastapi_app.dependency_overrides[get_settings] = lambda: Settings(
            service_token=service_token
        )
        return TestClient(fastapi_app)

    yield _fabrica

    fastapi_app.dependency_overrides.clear()


def ultima_linha_json(saida: str) -> dict[str, object]:
    linhas = [linha for linha in saida.splitlines() if linha]
    return dict(json.loads(linhas[-1]))


CapturaDeLogger = Callable[..., tuple[logging.Logger, io.StringIO]]


@pytest.fixture
def fabrica_logger_json_capturado() -> Iterator[CapturaDeLogger]:
    """Fábrica de loggers isolados com formatação JSON, para inspecionar a saída em teste.

    Quando `com_filtro_de_contexto=True`, o filtro é anexado manualmente ao handler de
    teste — isso não substitui a verificação de que `configure_logging` instala esse
    mesmo filtro no handler real; essa costura só é provada testando o handler que
    `configure_logging` de fato monta.
    """
    loggers_criados: list[logging.Logger] = []

    def _fabrica(
        nome: str, *, com_filtro_de_contexto: bool = False
    ) -> tuple[logging.Logger, io.StringIO]:
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(JsonLogFormatter())
        if com_filtro_de_contexto:
            handler.addFilter(RequestContextFilter())

        logger = logging.getLogger(nome)
        logger.setLevel(logging.INFO)
        logger.propagate = False
        logger.handlers = [handler]
        loggers_criados.append(logger)

        return logger, stream

    yield _fabrica

    for logger in loggers_criados:
        logger.handlers = []
        logger.propagate = True


@pytest.fixture
def loggers_uvicorn_restaurados() -> Iterator[None]:
    nomes = ("uvicorn", "uvicorn.access", "uvicorn.error")
    root = logging.getLogger()
    estado_root = (root.handlers[:], root.level)
    estado_uvicorn = {}
    for nome in nomes:
        logger = logging.getLogger(nome)
        estado_uvicorn[nome] = (logger.handlers[:], logger.propagate, logger.level)

    yield

    root.handlers, root.level = estado_root
    for nome, (handlers, propagate, level) in estado_uvicorn.items():
        logger = logging.getLogger(nome)
        logger.handlers = handlers
        logger.propagate = propagate
        logger.level = level
