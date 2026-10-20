import asyncio
import hmac
import logging

import pytest

from app.core.config import Settings
from app.core.security import log_service_token_status, require_service_token
from tests.conftest import ClienteComToken

TOKEN = "segredo"  # noqa: S105


def test_metrics_responde_503_quando_service_token_nao_configurado(
    client_com_service_token: ClienteComToken,
) -> None:
    client = client_com_service_token("")

    response = client.get("/metrics", headers={"Authorization": "Bearer qualquer"})

    assert response.status_code == 503


def test_health_continua_200_quando_service_token_nao_configurado(
    client_com_service_token: ClienteComToken,
) -> None:
    client = client_com_service_token("")

    response = client.get("/health")

    assert response.status_code == 200


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": "Token xyz"},
        {"Authorization": "Basic dXNlcjpwYXNz"},
        {"Authorization": "Bearer"},
        {"Authorization": "Bearer "},
    ],
)
def test_rejeita_credencial_ausente_ou_mal_formada(
    client_com_service_token: ClienteComToken, headers: dict[str, str]
) -> None:
    client = client_com_service_token(TOKEN)

    response = client.get("/metrics", headers=headers)

    assert response.status_code == 401


@pytest.mark.parametrize("token_recebido", ["errado", "segred"])
def test_rejeita_token_incorreto_ou_prefixo_do_token_correto(
    client_com_service_token: ClienteComToken, token_recebido: str
) -> None:
    client = client_com_service_token(TOKEN)

    response = client.get("/metrics", headers={"Authorization": f"Bearer {token_recebido}"})

    assert response.status_code == 401


def test_aceita_token_correto(client_com_service_token: ClienteComToken) -> None:
    client = client_com_service_token(TOKEN)

    response = client.get("/metrics", headers={"Authorization": f"Bearer {TOKEN}"})

    assert response.status_code == 200


def test_aceita_esquema_bearer_em_caixa_baixa(client_com_service_token: ClienteComToken) -> None:
    client = client_com_service_token(TOKEN)

    response = client.get("/metrics", headers={"Authorization": f"bearer {TOKEN}"})

    assert response.status_code == 200


def test_resposta_401_traz_www_authenticate_bearer(
    client_com_service_token: ClienteComToken,
) -> None:
    client = client_com_service_token(TOKEN)

    response = client.get("/metrics", headers={"Authorization": "Bearer errado"})

    assert response.headers["www-authenticate"] == "Bearer"


def test_token_nao_vaza_no_log_quando_credencial_e_invalida(
    client_com_service_token: ClienteComToken,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = client_com_service_token(TOKEN)

    with caplog.at_level(logging.WARNING, logger="app.core.security"):
        client.get("/metrics", headers={"Authorization": "Bearer errado"})

    assert TOKEN not in caplog.text
    assert "errado" not in caplog.text


def test_log_service_token_status_avisa_quando_token_ausente(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger="app.core.security"):
        log_service_token_status(Settings(service_token=[]))

    assert "ML_SERVICE_TOKEN" in caplog.text


def test_log_service_token_status_nao_avisa_quando_token_configurado(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING, logger="app.core.security"):
        log_service_token_status(Settings(service_token=[TOKEN]))

    assert caplog.text == ""


def test_aceita_token_acentuado_recebido_como_bytes_utf8_decodificados_em_latin1() -> None:
    settings = Settings(service_token=["segredé"])
    authorization = b"Bearer segred\xc3\xa9".decode("latin-1")

    asyncio.run(require_service_token(settings=settings, authorization=authorization))


def test_compara_com_todos_os_tokens_mesmo_quando_o_primeiro_ja_acertou(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    comparacoes_feitas = []
    original_compare_digest = hmac.compare_digest

    def compare_digest_espiao(a: bytes, b: bytes) -> bool:
        comparacoes_feitas.append((a, b))
        return original_compare_digest(a, b)

    monkeypatch.setattr(hmac, "compare_digest", compare_digest_espiao)
    settings = Settings(service_token=["primeiro", "segundo", "terceiro"])

    asyncio.run(require_service_token(settings=settings, authorization="Bearer primeiro"))

    assert len(comparacoes_feitas) == 3
