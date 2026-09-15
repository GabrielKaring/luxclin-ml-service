import asyncio
import logging
from collections.abc import Callable
from datetime import date

import httpx
import pytest

from app.core.config import Settings
from app.gateways.feature_store import (
    ClientNotFoundError,
    FeatureStoreUnavailableError,
    HttpFeatureStoreGateway,
    InvalidIdentifierError,
    log_feature_store_token_status,
)
from app.models.features import FeatureSnapshot

Handler = Callable[[httpx.Request], httpx.Response]

TOKEN_VALIDO = "token-valido"  # noqa: S105


class TransporteContado(httpx.MockTransport):
    """Conta as requisições recebidas, para provar que casos inválidos não tocam a rede."""

    def __init__(self, handler: Handler) -> None:
        super().__init__(handler)
        self.chamadas: list[httpx.Request] = []

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        self.chamadas.append(request)
        return await super().handle_async_request(request)


def gateway_com_transporte(
    handler: Handler, settings: Settings | None = None
) -> tuple[HttpFeatureStoreGateway, TransporteContado]:
    transporte = TransporteContado(handler)
    client = httpx.AsyncClient(transport=transporte)
    settings = settings or Settings()
    return HttpFeatureStoreGateway(settings, client=client), transporte


def resposta_json(status_code: int, payload: dict[str, object]) -> Handler:
    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status_code, json=payload)

    return _handler


def buscar(
    gateway: HttpFeatureStoreGateway,
    tenant_id: str,
    client_id: str,
    feature_date: date | None = None,
) -> FeatureSnapshot:
    return asyncio.run(
        gateway.fetch_snapshot(tenant_id=tenant_id, client_id=client_id, feature_date=feature_date)
    )


SNAPSHOT_VALIDO: dict[str, object] = {
    "tenant_id": "tenant-1",
    "client_id": "cliente-1",
    "feature_date": "2026-09-01",
    "feature_version": "v1",
    "history_days": 120,
    "values": {"idade": 30.0},
}


@pytest.mark.parametrize("identificador", ["..", ".", "a/b", "", "a" * 65])
def test_rejeita_tenant_id_invalido_sem_fazer_chamada_http(identificador: str) -> None:
    gateway, transporte = gateway_com_transporte(resposta_json(200, SNAPSHOT_VALIDO))

    with pytest.raises(InvalidIdentifierError):
        buscar(gateway, identificador, "cliente-1")

    assert transporte.chamadas == []


@pytest.mark.parametrize("identificador", ["..", ".", "a/b", "", "a" * 65])
def test_rejeita_client_id_invalido_sem_fazer_chamada_http(identificador: str) -> None:
    gateway, transporte = gateway_com_transporte(resposta_json(200, SNAPSHOT_VALIDO))

    with pytest.raises(InvalidIdentifierError):
        buscar(gateway, "tenant-1", identificador)

    assert transporte.chamadas == []


@pytest.mark.parametrize("identificador", ["a" * 64, "cli.123"])
def test_aceita_identificador_valido_no_limite_ou_com_ponto(identificador: str) -> None:
    gateway, transporte = gateway_com_transporte(resposta_json(200, SNAPSHOT_VALIDO))

    snapshot = buscar(gateway, identificador, identificador)

    assert isinstance(snapshot, FeatureSnapshot)
    assert len(transporte.chamadas) == 1


def test_resposta_404_vira_client_not_found_e_nao_indisponibilidade() -> None:
    gateway, _ = gateway_com_transporte(resposta_json(404, {"detail": "not found"}))

    with pytest.raises(ClientNotFoundError):
        buscar(gateway, "tenant-1", "cliente-1")


def test_resposta_500_vira_indisponibilidade_com_status_no_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    gateway, _ = gateway_com_transporte(resposta_json(500, {"detail": "boom"}))

    with caplog.at_level(logging.WARNING), pytest.raises(FeatureStoreUnavailableError):
        buscar(gateway, "tenant-1", "cliente-1")

    assert any("500" in registro.getMessage() for registro in caplog.records)


def test_timeout_do_cliente_vira_indisponibilidade() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("tempo esgotado", request=request)

    gateway, _ = gateway_com_transporte(_handler)

    with pytest.raises(FeatureStoreUnavailableError):
        buscar(gateway, "tenant-1", "cliente-1")


def test_falha_de_transporte_que_nao_e_timeout_vira_indisponibilidade() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("conexão recusada", request=request)

    gateway, _ = gateway_com_transporte(_handler)

    with pytest.raises(FeatureStoreUnavailableError):
        buscar(gateway, "tenant-1", "cliente-1")


def test_corpo_com_campo_faltando_vira_indisponibilidade_sem_expor_causa(
    caplog: pytest.LogCaptureFixture,
) -> None:
    payload_incompleto: dict[str, object] = {
        "feature_date": "2026-09-01",
        "feature_version": "v1",
        "values": {"nome_paciente": "Fulana de Tal"},
    }
    gateway, _ = gateway_com_transporte(resposta_json(200, payload_incompleto))

    with caplog.at_level(logging.WARNING), pytest.raises(FeatureStoreUnavailableError) as excinfo:
        buscar(gateway, "tenant-1", "cliente-1")

    assert excinfo.value.__cause__ is None
    assert "Fulana de Tal" not in caplog.text


@pytest.mark.parametrize("campo_ausente", ["tenant_id", "client_id"])
def test_resposta_sem_identidade_do_snapshot_vira_indisponibilidade_e_nao_erro_interno(
    campo_ausente: str,
) -> None:
    payload_sem_identidade = {
        chave: valor for chave, valor in SNAPSHOT_VALIDO.items() if chave != campo_ausente
    }
    gateway, _ = gateway_com_transporte(resposta_json(200, payload_sem_identidade))

    with pytest.raises(FeatureStoreUnavailableError):
        buscar(gateway, "tenant-1", "cliente-1")


def test_corpo_que_nao_e_json_vira_indisponibilidade_sem_expor_causa() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"nao e json")

    gateway, _ = gateway_com_transporte(_handler)

    with pytest.raises(FeatureStoreUnavailableError) as excinfo:
        buscar(gateway, "tenant-1", "cliente-1")

    assert excinfo.value.__cause__ is None


def test_envia_header_de_tenant_com_o_valor_recebido() -> None:
    requisicoes: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        requisicoes.append(request)
        return httpx.Response(200, json=SNAPSHOT_VALIDO)

    gateway, _ = gateway_com_transporte(_handler)

    buscar(gateway, "tenant-abc", "cliente-1")

    assert requisicoes[0].headers["X-Tenant-Id"] == "tenant-abc"


def test_envia_bearer_quando_token_configurado() -> None:
    requisicoes: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        requisicoes.append(request)
        return httpx.Response(200, json=SNAPSHOT_VALIDO)

    gateway, _ = gateway_com_transporte(
        _handler,
        settings=Settings(feature_store_token="segredo-123"),  # noqa: S106
    )

    buscar(gateway, "tenant-1", "cliente-1")

    assert requisicoes[0].headers["Authorization"] == "Bearer segredo-123"


def test_nao_envia_bearer_quando_token_nao_configurado() -> None:
    requisicoes: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        requisicoes.append(request)
        return httpx.Response(200, json=SNAPSHOT_VALIDO)

    gateway, _ = gateway_com_transporte(_handler, settings=Settings(feature_store_token=""))

    buscar(gateway, "tenant-1", "cliente-1")

    assert "Authorization" not in requisicoes[0].headers


def test_usa_timeout_configurado_em_settings_na_chamada_http() -> None:
    requisicoes: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        requisicoes.append(request)
        return httpx.Response(200, json=SNAPSHOT_VALIDO)

    gateway, _ = gateway_com_transporte(
        _handler, settings=Settings(feature_store_timeout_seconds=12.5)
    )

    buscar(gateway, "tenant-1", "cliente-1")

    assert requisicoes[0].extensions["timeout"] == {
        "connect": 12.5,
        "read": 12.5,
        "write": 12.5,
        "pool": 12.5,
    }


def test_feature_date_omitido_nao_envia_query_nenhuma() -> None:
    requisicoes: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        requisicoes.append(request)
        return httpx.Response(200, json=SNAPSHOT_VALIDO)

    gateway, _ = gateway_com_transporte(_handler)

    buscar(gateway, "tenant-1", "cliente-1")

    assert requisicoes[0].url.query == b""


def test_feature_date_informado_vira_query_no_formato_iso() -> None:
    requisicoes: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        requisicoes.append(request)
        return httpx.Response(200, json=SNAPSHOT_VALIDO)

    gateway, _ = gateway_com_transporte(_handler)

    buscar(gateway, "tenant-1", "cliente-1", feature_date=date(2026, 3, 5))

    assert dict(requisicoes[0].url.params) == {"feature_date": "2026-03-05"}


def test_resposta_200_no_contrato_traduz_campos_para_feature_snapshot() -> None:
    gateway, _ = gateway_com_transporte(resposta_json(200, SNAPSHOT_VALIDO))

    snapshot = buscar(gateway, "tenant-1", "cliente-1")

    assert snapshot.feature_version == "v1"
    assert snapshot.history_days == 120
    assert snapshot.values == {"idade": 30.0}
    assert str(snapshot.feature_date) == "2026-09-01"


def test_avisa_na_subida_quando_token_nao_configurado(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        log_feature_store_token_status(Settings(feature_store_token=""))

    assert any("ML_FEATURE_STORE_TOKEN" in registro.getMessage() for registro in caplog.records)


def test_nao_avisa_na_subida_quando_token_configurado(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with caplog.at_level(logging.WARNING):
        log_feature_store_token_status(Settings(feature_store_token=TOKEN_VALIDO))

    assert not any("ML_FEATURE_STORE_TOKEN" in registro.getMessage() for registro in caplog.records)
