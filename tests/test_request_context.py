import asyncio
import io
import logging
import uuid

import pytest
from fastapi import Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.types import Message, Receive, Scope, Send

from app.core.middleware import RequestContextMiddleware
from app.core.request_context import (
    REQUEST_ID_HEADER,
    bind_request_context,
    reset_request_context,
    sanitize_context_value,
)
from app.core.tenancy import TENANT_HEADER, require_tenant_id
from app.main import app as real_app
from tests.conftest import CapturaDeLogger, ultima_linha_json

_logger_de_teste = logging.getLogger("teste.request_context")


@pytest.fixture
def logger_com_contexto(
    fabrica_logger_json_capturado: CapturaDeLogger,
) -> tuple[logging.Logger, io.StringIO]:
    return fabrica_logger_json_capturado(_logger_de_teste.name, com_filtro_de_contexto=True)


app = FastAPI()
app.add_middleware(RequestContextMiddleware)


@app.get("/eco")
async def eco() -> dict[str, bool]:
    _logger_de_teste.info("processando eco")
    return {"processado": True}


@app.get("/protegido")
async def protegido(tenant_id: str = Depends(require_tenant_id)) -> dict[str, str]:
    _logger_de_teste.info("processando protegido")
    return {"tenant_id": tenant_id}


@app.get("/rejeita-por-outro-motivo")
async def rejeita_por_outro_motivo(tenant_id: str = Depends(require_tenant_id)) -> None:
    _logger_de_teste.info("antes de rejeitar por motivo de negocio")
    raise HTTPException(status_code=400, detail="motivo de negocio nao relacionado ao tenant")


@app.get("/explode")
async def explode() -> None:
    raise RuntimeError("falha proposital")


client = TestClient(app, raise_server_exceptions=False)


def test_ecoa_request_id_valido_enviado_pelo_cliente() -> None:
    response = client.get("/eco", headers={REQUEST_ID_HEADER: "req-cliente-123"})

    assert response.headers[REQUEST_ID_HEADER] == "req-cliente-123"


def test_gera_request_id_quando_header_ausente() -> None:
    response = client.get("/eco")

    assert uuid.UUID(response.headers[REQUEST_ID_HEADER])


def test_descarta_request_id_fora_do_formato_e_gera_novo() -> None:
    valor_invalido = "a" * 65
    response = client.get("/eco", headers={REQUEST_ID_HEADER: valor_invalido})

    request_id_devolvido = response.headers[REQUEST_ID_HEADER]
    assert request_id_devolvido != valor_invalido
    assert uuid.UUID(request_id_devolvido)


def test_tenant_id_fora_do_formato_nao_aparece_no_log(
    logger_com_contexto: tuple[logging.Logger, io.StringIO],
) -> None:
    _, stream = logger_com_contexto

    response = client.get("/protegido", headers={TENANT_HEADER: "t" * 8000})

    assert response.status_code == 200
    assert "tenant_id" not in ultima_linha_json(stream.getvalue())


def test_tenant_id_valido_chega_ao_log(
    logger_com_contexto: tuple[logging.Logger, io.StringIO],
) -> None:
    _, stream = logger_com_contexto

    response = client.get("/protegido", headers={TENANT_HEADER: "clinica-42"})

    assert response.status_code == 200
    assert ultima_linha_json(stream.getvalue())["tenant_id"] == "clinica-42"


def test_contexto_nao_vaza_entre_requisicoes_consecutivas(
    logger_com_contexto: tuple[logging.Logger, io.StringIO],
) -> None:
    _, stream = logger_com_contexto

    client.get("/protegido", headers={TENANT_HEADER: "clinica-a"})
    tenant_da_primeira = ultima_linha_json(stream.getvalue())["tenant_id"]

    client.get("/protegido", headers={TENANT_HEADER: "clinica-b"})
    tenant_da_segunda = ultima_linha_json(stream.getvalue())["tenant_id"]

    client.get("/eco")
    payload_sem_tenant = ultima_linha_json(stream.getvalue())

    assert tenant_da_primeira == "clinica-a"
    assert tenant_da_segunda == "clinica-b"
    assert "tenant_id" not in payload_sem_tenant


def test_contexto_e_resetado_mesmo_quando_a_rota_lanca_excecao(
    logger_com_contexto: tuple[logging.Logger, io.StringIO],
) -> None:
    _, stream = logger_com_contexto

    response = client.get("/explode", headers={TENANT_HEADER: "clinica-que-explodiu"})
    assert response.status_code == 500

    client.get("/eco")
    assert "tenant_id" not in ultima_linha_json(stream.getvalue())


def test_middleware_ignora_scope_que_nao_e_http() -> None:
    chamadas: list[str] = []

    async def app_interno(scope: Scope, receive: Receive, send: Send) -> None:
        chamadas.append(scope["type"])

    async def receive_vazio() -> Message:
        return {"type": "lifespan.startup"}

    async def send_vazio(message: Message) -> None:
        return None

    middleware = RequestContextMiddleware(app_interno)

    asyncio.run(middleware({"type": "lifespan"}, receive_vazio, send_vazio))

    assert chamadas == ["lifespan"]


def test_extra_explicito_tem_precedencia_sobre_contexto_do_filtro(
    logger_com_contexto: tuple[logging.Logger, io.StringIO],
) -> None:
    logger, stream = logger_com_contexto

    tokens = bind_request_context("request-do-contexto", "tenant-do-contexto")
    try:
        logger.info("mensagem com extra explicito", extra={"request_id": "request-do-extra"})
    finally:
        reset_request_context(tokens)

    assert ultima_linha_json(stream.getvalue())["request_id"] == "request-do-extra"


def test_tenant_id_aparece_no_log_mesmo_quando_a_rota_rejeita_com_400(
    logger_com_contexto: tuple[logging.Logger, io.StringIO],
) -> None:
    _, stream = logger_com_contexto

    response = client.get("/rejeita-por-outro-motivo", headers={TENANT_HEADER: "clinica-rejeitada"})

    assert response.status_code == 400
    assert ultima_linha_json(stream.getvalue())["tenant_id"] == "clinica-rejeitada"


def test_middleware_esta_registrado_no_app_real() -> None:
    client_real = TestClient(real_app)

    response = client_real.get("/health", headers={REQUEST_ID_HEADER: "wiring-check"})

    assert response.headers[REQUEST_ID_HEADER] == "wiring-check"


@pytest.mark.parametrize(
    "valor_invalido",
    [
        "a" * 65,
        "",
        'valor com "aspas" e espaco raro!',
        "abc\n",
        "a" * 64 + "\n",
        "abc\ndef",
    ],
)
def test_sanitize_context_value_rejeita_valor_fora_do_formato(valor_invalido: str) -> None:
    assert sanitize_context_value(valor_invalido) is None


def test_sanitize_context_value_aceita_valor_dentro_do_formato() -> None:
    assert sanitize_context_value("clinica-42") == "clinica-42"
