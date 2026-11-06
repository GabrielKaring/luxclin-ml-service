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
def client_com_service_token(monkeypatch: pytest.MonkeyPatch) -> Iterator[ClienteComToken]:
    """Monta um `TestClient` cujas settings leem `service_token` de `ML_SERVICE_TOKEN`.

    Passa pela variável de ambiente real em vez do construtor, para exercitar o mesmo
    parser que a aplicação usa em produção com o valor recebido tal como o teste o escreveu.
    """

    def _fabrica(service_token: str) -> TestClient:
        monkeypatch.setenv("ML_SERVICE_TOKEN", service_token)
        fastapi_app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None)
        return TestClient(fastapi_app)

    yield _fabrica

    fastapi_app.dependency_overrides.clear()


def ultima_linha_json(saida: str) -> dict[str, object]:
    linhas = [linha for linha in saida.splitlines() if linha]
    return dict(json.loads(linhas[-1]))


CapturaDeLogger = Callable[..., tuple[logging.Logger, io.StringIO]]


@pytest.fixture
def fabrica_logger_json_capturado() -> Iterator[CapturaDeLogger]:
    """Fábrica de loggers isolados com formatação JSON, para inspecionar a saída em teste."""
    loggers_criados: list[tuple[logging.Logger, int]] = []

    def _fabrica(
        nome: str, *, com_filtro_de_contexto: bool = False
    ) -> tuple[logging.Logger, io.StringIO]:
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        handler.setFormatter(JsonLogFormatter())
        if com_filtro_de_contexto:
            handler.addFilter(RequestContextFilter())

        logger = logging.getLogger(nome)
        loggers_criados.append((logger, logger.level))
        logger.setLevel(logging.INFO)
        logger.propagate = False
        logger.handlers = [handler]

        return logger, stream

    yield _fabrica

    for logger, nivel_original in reversed(loggers_criados):
        logger.handlers = []
        logger.propagate = True
        logger.setLevel(nivel_original)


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
