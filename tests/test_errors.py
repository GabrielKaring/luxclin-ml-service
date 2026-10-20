import asyncio
import io

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

from app.core.config import Settings
from app.core.errors import GENERIC_ERROR_DETAIL, ErrorHandlingMiddleware
from app.core.middleware import RequestContextMiddleware
from app.core.request_context import REQUEST_ID_HEADER
from app.main import app as real_app
from tests.conftest import CapturaDeLogger, ultima_linha_json

SEGREDO_NA_EXCECAO = "senha-do-banco-super-secreta-9f8e7d"

_NOME_LOGGER_DE_ERROS = "app.core.errors"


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
def logger_de_erros_capturado(fabrica_logger_json_capturado: CapturaDeLogger) -> io.StringIO:
    _, stream = fabrica_logger_json_capturado(_NOME_LOGGER_DE_ERROS, com_filtro_de_contexto=True)
    return stream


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

    payload = ultima_linha_json(logger_de_erros_capturado.getvalue())
    assert payload["request_id"] == response.headers[REQUEST_ID_HEADER] == "req-para-log"
    assert "RuntimeError" in str(payload["exception"])


def test_middleware_de_erro_esta_registrado_no_app_real() -> None:
    def _rota_instavel() -> None:
        raise RuntimeError("falha proposital do teste de wiring")

    real_app.add_api_route("/__teste_wiring_erro", _rota_instavel, methods=["GET"])
    try:
        client_real = TestClient(real_app, raise_server_exceptions=False)

        response = client_real.get(
            "/__teste_wiring_erro", headers={REQUEST_ID_HEADER: "req-wiring-erro"}
        )

        assert response.status_code == 500
        assert response.headers[REQUEST_ID_HEADER] == "req-wiring-erro"
        assert response.json()["detail"] == GENERIC_ERROR_DETAIL
    finally:
        real_app.router.routes = [
            rota
            for rota in real_app.router.routes
            if getattr(rota, "path", None) != "/__teste_wiring_erro"
        ]


def test_middleware_de_erro_nao_intercepta_excecao_em_scope_que_nao_e_http() -> None:
    async def app_interno(scope: Scope, receive: Receive, send: Send) -> None:
        raise RuntimeError("falha em escopo nao http")

    async def receive_vazio() -> Message:
        return {"type": "lifespan.startup"}

    async def send_vazio(message: Message) -> None:
        return None

    middleware = ErrorHandlingMiddleware(app_interno, settings=Settings(environment="production"))

    with pytest.raises(RuntimeError, match="falha em escopo nao http"):
        asyncio.run(middleware({"type": "lifespan"}, receive_vazio, send_vazio))


def test_excecao_apos_resposta_iniciada_sobe_sem_tentar_responder_de_novo() -> None:
    async def app_que_ja_comecou_a_responder(scope: Scope, receive: Receive, send: Send) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": 200,
                "headers": [],
            }
        )
        raise RuntimeError("falha depois do início da resposta")

    async def receive_vazio() -> Message:
        return {"type": "http.disconnect"}

    mensagens_enviadas: list[Message] = []

    async def send_gravador(message: Message) -> None:
        mensagens_enviadas.append(message)

    middleware = ErrorHandlingMiddleware(
        app_que_ja_comecou_a_responder, settings=Settings(environment="production")
    )

    with pytest.raises(RuntimeError, match="falha depois do início da resposta"):
        asyncio.run(middleware({"type": "http"}, receive_vazio, send_gravador))

    assert len(mensagens_enviadas) == 1
    assert mensagens_enviadas[0]["type"] == "http.response.start"
