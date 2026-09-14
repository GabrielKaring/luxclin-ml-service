import io
import json
import logging
from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.errors import GENERIC_ERROR_DETAIL, ErrorHandlingMiddleware
from app.core.logging import JsonLogFormatter
from app.core.middleware import RequestContextMiddleware
from app.core.request_context import REQUEST_ID_HEADER, RequestContextFilter
from app.main import app as real_app

SEGREDO_NA_EXCECAO = "senha-do-banco-super-secreta-9f8e7d"

_logger_de_erros = logging.getLogger("app.core.errors")


def _montar_app(settings: Settings) -> FastAPI:
    app = FastAPI()
    app.add_middleware(ErrorHandlingMiddleware, settings=settings)
    app.add_middleware(RequestContextMiddleware)

    @app.get("/explode")
    async def explode() -> None:
        raise RuntimeError(SEGREDO_NA_EXCECAO)

    return app


@pytest.fixture
def cliente_local() -> TestClient:
    app = _montar_app(Settings(environment="local"))
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def cliente_producao() -> TestClient:
    app = _montar_app(Settings(environment="production"))
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def logger_de_erros_capturado() -> Iterator[io.StringIO]:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonLogFormatter())
    handler.addFilter(RequestContextFilter())

    _logger_de_erros.propagate = False
    _logger_de_erros.handlers = [handler]
    _logger_de_erros.setLevel(logging.INFO)

    yield stream

    _logger_de_erros.handlers = []
    _logger_de_erros.propagate = True


def _ultima_linha(stream: io.StringIO) -> dict[str, object]:
    linhas = [linha for linha in stream.getvalue().splitlines() if linha]
    return dict(json.loads(linhas[-1]))


def test_500_ecoa_o_request_id_enviado_pelo_cliente(cliente_producao: TestClient) -> None:
    response = cliente_producao.get("/explode", headers={REQUEST_ID_HEADER: "req-cliente-erro"})

    assert response.status_code == 500
    assert response.headers[REQUEST_ID_HEADER] == "req-cliente-erro"
    assert response.json()["request_id"] == "req-cliente-erro"


def test_campo_error_aparece_em_ambiente_local(cliente_local: TestClient) -> None:
    response = cliente_local.get("/explode")

    body = response.json()
    assert body["detail"] == GENERIC_ERROR_DETAIL
    assert SEGREDO_NA_EXCECAO in body["error"]


@pytest.mark.parametrize("ambiente", ["production", "staging"])
def test_campo_error_ausente_fora_do_ambiente_local(ambiente: str) -> None:
    app = _montar_app(Settings(environment=ambiente))
    client = TestClient(app, raise_server_exceptions=False)

    response = client.get("/explode")

    assert "error" not in response.json()


def test_mensagem_da_excecao_nao_vaza_no_corpo_fora_do_local(
    cliente_producao: TestClient,
) -> None:
    response = cliente_producao.get("/explode")

    assert SEGREDO_NA_EXCECAO not in response.text
    assert response.json()["detail"] == GENERIC_ERROR_DETAIL


def test_log_do_erro_carrega_request_id_e_exception_do_mesmo_cliente(
    cliente_producao: TestClient,
    logger_de_erros_capturado: io.StringIO,
) -> None:
    response = cliente_producao.get("/explode", headers={REQUEST_ID_HEADER: "req-para-log"})

    payload = _ultima_linha(logger_de_erros_capturado)
    assert payload["request_id"] == response.headers[REQUEST_ID_HEADER] == "req-para-log"
    assert "RuntimeError" in str(payload["exception"])


def test_middleware_de_erro_esta_registrado_no_app_real() -> None:
    def _rota_instavel() -> None:
        raise RuntimeError("falha proposital do teste de wiring")

    real_app.add_api_route("/__teste_wiring_erro", _rota_instavel, methods=["GET"])
    client_real = TestClient(real_app, raise_server_exceptions=False)

    response = client_real.get(
        "/__teste_wiring_erro", headers={REQUEST_ID_HEADER: "req-wiring-erro"}
    )

    assert response.status_code == 500
    assert response.headers[REQUEST_ID_HEADER] == "req-wiring-erro"
    assert response.json()["detail"] == GENERIC_ERROR_DETAIL
