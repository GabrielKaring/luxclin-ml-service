import asyncio
import logging

import pytest
from fastapi import HTTPException

from app.core.config import Settings
from app.core.security import require_service_token
from tests.conftest import ClienteComToken

TOKEN_ANTIGO = "token-de-servico-antigo"  # noqa: S105
TOKEN_NOVO = "token-de-servico-novo"  # noqa: S105
TOKENS_EM_ROTACAO = f"{TOKEN_ANTIGO},{TOKEN_NOVO}"


def test_aceita_o_primeiro_token_da_lista_em_rotacao(
    client_com_service_token: ClienteComToken,
) -> None:
    client = client_com_service_token(TOKENS_EM_ROTACAO)

    response = client.get("/metrics", headers={"Authorization": f"Bearer {TOKEN_ANTIGO}"})

    assert response.status_code == 200


def test_aceita_o_segundo_token_da_lista_em_rotacao(
    client_com_service_token: ClienteComToken,
) -> None:
    client = client_com_service_token(TOKENS_EM_ROTACAO)

    response = client.get("/metrics", headers={"Authorization": f"Bearer {TOKEN_NOVO}"})

    assert response.status_code == 200


def test_recusa_token_fora_da_lista_configurada(
    client_com_service_token: ClienteComToken,
) -> None:
    client = client_com_service_token(TOKENS_EM_ROTACAO)

    response = client.get("/metrics", headers={"Authorization": "Bearer token-nunca-emitido"})

    assert response.status_code == 401


def test_lista_so_com_virgulas_e_espacos_equivale_a_token_nao_configurado(
    client_com_service_token: ClienteComToken,
) -> None:
    client = client_com_service_token(" , , ")

    response = client.get("/metrics", headers={"Authorization": "Bearer qualquer"})

    assert response.status_code == 503


def test_token_nao_vaza_no_log_nem_no_corpo_quando_lista_esta_vazia(
    client_com_service_token: ClienteComToken,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = client_com_service_token("")

    with caplog.at_level(logging.WARNING, logger="app.core.security"):
        response = client.get(
            "/metrics", headers={"Authorization": "Bearer segredo-enviado-por-engano"}
        )

    assert "segredo-enviado-por-engano" not in response.text
    assert "segredo-enviado-por-engano" not in caplog.text


def test_token_nao_vaza_no_log_quando_lista_tem_mais_de_um_token(
    client_com_service_token: ClienteComToken,
    caplog: pytest.LogCaptureFixture,
) -> None:
    client = client_com_service_token(TOKENS_EM_ROTACAO)

    with caplog.at_level(logging.WARNING, logger="app.core.security"):
        client.get("/metrics", headers={"Authorization": "Bearer token-invalido"})

    assert TOKEN_ANTIGO not in caplog.text
    assert TOKEN_NOVO not in caplog.text
    assert "token-invalido" not in caplog.text


def test_variavel_de_ambiente_separada_por_virgula_preserva_ordem_e_descarta_entradas_em_branco(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ML_SERVICE_TOKEN", " token-um ,,token-dois, ,token-tres")

    settings = Settings(_env_file=None)

    assert settings.service_token == ["token-um", "token-dois", "token-tres"]


def test_variavel_de_ambiente_ausente_resulta_em_lista_vazia(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ML_SERVICE_TOKEN", raising=False)

    settings = Settings(_env_file=None)

    assert settings.service_token == []


def test_lista_passada_direto_ao_construtor_so_com_brancos_vira_lista_vazia() -> None:
    settings = Settings(service_token=["", " "])

    assert settings.service_token == []


def test_lista_passada_direto_ao_construtor_aplica_strip_e_preserva_ordem() -> None:
    settings = Settings(service_token=[" a ", "b"])

    assert settings.service_token == ["a", "b"]


def test_lista_construida_so_de_brancos_responde_503_na_rota_protegida() -> None:
    settings = Settings(service_token=["", " "])

    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(require_service_token(settings=settings, authorization="Bearer qualquer"))

    assert excinfo.value.status_code == 503
