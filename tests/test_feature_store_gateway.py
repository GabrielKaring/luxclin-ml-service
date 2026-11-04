import asyncio
import contextlib
import json
import logging
from collections.abc import Callable
from datetime import date

import httpx
import pytest

from app.core.config import Settings, parse_age_bands
from app.gateways.feature_store import (
    ClientNotFoundError,
    EvaluationRequestRejectedError,
    FeatureDateNotMaterializedError,
    FeatureStoreRateLimitedError,
    FeatureStoreTimeoutError,
    FeatureStoreUnavailableError,
    HttpFeatureStoreGateway,
    InvalidIdentifierError,
    log_feature_store_token_status,
)
from app.models.evaluation import EvaluationUnitsSnapshot
from app.models.features import FeatureSnapshot
from app.models.next_procedure import MAX_HORIZON_DAYS, ProcedureSequenceSnapshot
from app.models.propensity import AgeBand, AgeBandPropensitySnapshot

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


def buscar_propensao_por_faixa(
    gateway: HttpFeatureStoreGateway,
    tenant_id: str,
    age_band: str,
    feature_date: date | None = None,
) -> AgeBandPropensitySnapshot | None:
    return asyncio.run(
        gateway.fetch_age_band_propensity(
            tenant_id=tenant_id, age_band=age_band, feature_date=feature_date
        )
    )


def buscar_sequencias(
    gateway: HttpFeatureStoreGateway,
    tenant_id: str,
    procedure_id: str,
    age_band: str | None = None,
    feature_date: date | None = None,
) -> ProcedureSequenceSnapshot | None:
    return asyncio.run(
        gateway.fetch_procedure_sequences(
            tenant_id=tenant_id,
            procedure_id=procedure_id,
            age_band=age_band,
            feature_date=feature_date,
        )
    )


PROCEDURE_SEQUENCE_SNAPSHOT_VALIDO: dict[str, object] = {
    "tenant_id": "tenant-1",
    "age_band": "18-24",
    "procedure_id": "proc-1",
    "procedure_name": "Peeling",
    "feature_date": "2026-09-01",
    "feature_version": "v1",
    "horizon_days": 180,
    "cohort_size": 50,
    "band_size": 200,
    "next_procedures": [
        {
            "procedure_id": "proc-2",
            "procedure_name": "Botox",
            "patients_count": 10,
            "band_count": 40,
            "days_p25": 30.0,
            "days_median": 60.0,
            "days_p75": 90.0,
        }
    ],
}


AGE_BAND_SNAPSHOT_VALIDO: dict[str, object] = {
    "tenant_id": "tenant-1",
    "age_band": "18-24",
    "feature_date": "2026-09-01",
    "feature_version": "v1",
    "sample_size": 42,
    "procedures": [{"procedure_id": "proc-1", "procedure_name": "Peeling", "share": 0.5}],
}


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


def test_fetch_age_band_propensity_monta_url_query_e_header_de_tenant() -> None:
    requisicoes: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        requisicoes.append(request)
        return httpx.Response(200, json=AGE_BAND_SNAPSHOT_VALIDO)

    gateway, _ = gateway_com_transporte(_handler)

    buscar_propensao_por_faixa(gateway, "tenant-abc", "18-24", feature_date=date(2026, 3, 5))

    requisicao = requisicoes[0]
    assert requisicao.url.path.endswith("/procedure-propensity")
    assert dict(requisicao.url.params) == {"age_band": "18-24", "feature_date": "2026-03-05"}
    assert requisicao.headers["X-Tenant-Id"] == "tenant-abc"


def test_fetch_age_band_propensity_sem_feature_date_nao_envia_query_de_data() -> None:
    requisicoes: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        requisicoes.append(request)
        return httpx.Response(200, json=AGE_BAND_SNAPSHOT_VALIDO)

    gateway, _ = gateway_com_transporte(_handler)

    buscar_propensao_por_faixa(gateway, "tenant-1", "18-24")

    assert dict(requisicoes[0].url.params) == {"age_band": "18-24"}


def test_resposta_404_em_propensao_por_faixa_devolve_none_sem_levantar_erro() -> None:
    gateway, _ = gateway_com_transporte(resposta_json(404, {"detail": "not found"}))

    resultado = buscar_propensao_por_faixa(gateway, "tenant-1", "18-24")

    assert resultado is None


def test_resposta_404_em_fetch_snapshot_continua_client_not_found_apos_o_refactor() -> None:
    gateway, _ = gateway_com_transporte(resposta_json(404, {"detail": "not found"}))

    with pytest.raises(ClientNotFoundError):
        buscar(gateway, "tenant-1", "cliente-1")


def test_resposta_500_em_propensao_por_faixa_vira_indisponibilidade() -> None:
    gateway, _ = gateway_com_transporte(resposta_json(500, {"detail": "boom"}))

    with pytest.raises(FeatureStoreUnavailableError):
        buscar_propensao_por_faixa(gateway, "tenant-1", "18-24")


def test_timeout_em_propensao_por_faixa_vira_timeout() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("tempo esgotado", request=request)

    gateway, _ = gateway_com_transporte(_handler)

    with pytest.raises(FeatureStoreTimeoutError):
        buscar_propensao_por_faixa(gateway, "tenant-1", "18-24")


def test_corpo_fora_do_contrato_em_propensao_por_faixa_vira_indisponibilidade() -> None:
    payload_incompleto: dict[str, object] = {
        "age_band": "18-24",
        "feature_version": "v1",
    }
    gateway, _ = gateway_com_transporte(resposta_json(200, payload_incompleto))

    with pytest.raises(FeatureStoreUnavailableError):
        buscar_propensao_por_faixa(gateway, "tenant-1", "18-24")


def test_rejeita_tenant_id_invalido_em_propensao_por_faixa_sem_fazer_chamada_http() -> None:
    gateway, transporte = gateway_com_transporte(resposta_json(200, AGE_BAND_SNAPSHOT_VALIDO))

    with pytest.raises(InvalidIdentifierError):
        buscar_propensao_por_faixa(gateway, "..", "18-24")

    assert transporte.chamadas == []


@pytest.mark.parametrize("rotulo", ["18-24", "65+", "0-17"])
def test_aceita_rotulo_de_faixa_etaria_valido(rotulo: str) -> None:
    gateway, transporte = gateway_com_transporte(resposta_json(200, AGE_BAND_SNAPSHOT_VALIDO))

    buscar_propensao_por_faixa(gateway, "tenant-1", rotulo)

    assert len(transporte.chamadas) == 1


@pytest.mark.parametrize(
    "rotulo",
    ["18a24", "18-", "+65", "65", "65-", "018-024", "1000+", "", "65 ", " 18-24"],
)
def test_rejeita_rotulo_de_faixa_etaria_invalido_sem_chamada_http_nem_eco_do_valor(
    rotulo: str,
) -> None:
    gateway, transporte = gateway_com_transporte(resposta_json(200, AGE_BAND_SNAPSHOT_VALIDO))

    with pytest.raises(InvalidIdentifierError) as excinfo:
        buscar_propensao_por_faixa(gateway, "tenant-1", rotulo)

    assert transporte.chamadas == []
    if rotulo:
        assert rotulo not in str(excinfo.value)


@pytest.mark.parametrize("faixa", parse_age_bands("18-24,25-34,35-44,45-54,55-64,65+,0-17,99+"))
def test_rotulo_aceito_pelo_settings_nao_e_recusado_pelo_gateway(faixa: AgeBand) -> None:
    gateway, transporte = gateway_com_transporte(resposta_json(200, AGE_BAND_SNAPSHOT_VALIDO))

    buscar_propensao_por_faixa(gateway, "tenant-1", faixa.label)

    assert len(transporte.chamadas) == 1


def test_fetch_procedure_sequences_monta_url_query_e_header_de_tenant() -> None:
    requisicoes: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        requisicoes.append(request)
        return httpx.Response(200, json=PROCEDURE_SEQUENCE_SNAPSHOT_VALIDO)

    gateway, _ = gateway_com_transporte(_handler)

    buscar_sequencias(
        gateway, "tenant-abc", "proc-1", age_band="18-24", feature_date=date(2026, 3, 5)
    )

    requisicao = requisicoes[0]
    assert requisicao.url.path.endswith("/procedure-sequences")
    assert dict(requisicao.url.params) == {
        "procedure_id": "proc-1",
        "age_band": "18-24",
        "feature_date": "2026-03-05",
    }
    assert requisicao.headers["X-Tenant-Id"] == "tenant-abc"


def test_fetch_procedure_sequences_sem_age_band_nao_envia_query_de_faixa() -> None:
    requisicoes: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        requisicoes.append(request)
        return httpx.Response(200, json=PROCEDURE_SEQUENCE_SNAPSHOT_VALIDO)

    gateway, _ = gateway_com_transporte(_handler)

    buscar_sequencias(gateway, "tenant-1", "proc-1")

    assert dict(requisicoes[0].url.params) == {"procedure_id": "proc-1"}


def test_resposta_404_em_sequencias_de_procedimento_devolve_none_sem_levantar_erro() -> None:
    gateway, _ = gateway_com_transporte(resposta_json(404, {"detail": "not found"}))

    resultado = buscar_sequencias(gateway, "tenant-1", "proc-1")

    assert resultado is None


def test_resposta_500_em_sequencias_de_procedimento_vira_indisponibilidade() -> None:
    gateway, _ = gateway_com_transporte(resposta_json(500, {"detail": "boom"}))

    with pytest.raises(FeatureStoreUnavailableError):
        buscar_sequencias(gateway, "tenant-1", "proc-1")


def test_timeout_em_sequencias_de_procedimento_vira_timeout() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("tempo esgotado", request=request)

    gateway, _ = gateway_com_transporte(_handler)

    with pytest.raises(FeatureStoreTimeoutError):
        buscar_sequencias(gateway, "tenant-1", "proc-1")


def test_rejeita_procedure_id_invalido_em_sequencias_sem_fazer_chamada_http() -> None:
    gateway, transporte = gateway_com_transporte(
        resposta_json(200, PROCEDURE_SEQUENCE_SNAPSHOT_VALIDO)
    )

    with pytest.raises(InvalidIdentifierError):
        buscar_sequencias(gateway, "tenant-1", "a/b")

    assert transporte.chamadas == []


def test_rejeita_tenant_id_invalido_em_sequencias_sem_fazer_chamada_http() -> None:
    gateway, transporte = gateway_com_transporte(
        resposta_json(200, PROCEDURE_SEQUENCE_SNAPSHOT_VALIDO)
    )

    with pytest.raises(InvalidIdentifierError):
        buscar_sequencias(gateway, "..", "proc-1")

    assert transporte.chamadas == []


def test_rejeita_age_band_invalido_em_sequencias_sem_fazer_chamada_http() -> None:
    gateway, transporte = gateway_com_transporte(
        resposta_json(200, PROCEDURE_SEQUENCE_SNAPSHOT_VALIDO)
    )

    with pytest.raises(InvalidIdentifierError):
        buscar_sequencias(gateway, "tenant-1", "proc-1", age_band="18a24")

    assert transporte.chamadas == []


def test_percentis_fora_de_ordem_em_sequencias_de_procedimento_vira_indisponibilidade() -> None:
    payload_invalido = {
        **PROCEDURE_SEQUENCE_SNAPSHOT_VALIDO,
        "next_procedures": [
            {
                "procedure_id": "proc-2",
                "procedure_name": "Botox",
                "patients_count": 10,
                "band_count": 40,
                "days_p25": 90.0,
                "days_median": 60.0,
                "days_p75": 30.0,
            }
        ],
    }
    gateway, _ = gateway_com_transporte(resposta_json(200, payload_invalido))

    with pytest.raises(FeatureStoreUnavailableError):
        buscar_sequencias(gateway, "tenant-1", "proc-1")


def test_cohort_size_maior_que_band_size_em_sequencias_de_procedimento_vira_indisponibilidade() -> (
    None
):
    payload_invalido = {
        **PROCEDURE_SEQUENCE_SNAPSHOT_VALIDO,
        "cohort_size": 201,
        "band_size": 200,
    }
    gateway, _ = gateway_com_transporte(resposta_json(200, payload_invalido))

    with pytest.raises(FeatureStoreUnavailableError):
        buscar_sequencias(gateway, "tenant-1", "proc-1")


UNIT_ID_SENSIVEL = "4f1c2a9e-unidade-sensivel"
VALOR_SENSIVEL = 4242.5


def unidades_validas(**sobrescritas: object) -> dict[str, object]:
    unidade: dict[str, object] = {
        "unit_id": UNIT_ID_SENSIVEL,
        "history_days": 412,
        "values": {"age_band_years": 35, "procedure_p1_days_since_last": VALOR_SENSIVEL},
        "outcome_procedure_ids": ["proc-2", "proc-3"],
    }
    payload: dict[str, object] = {
        "tenant_id": "tenant-1",
        "feature_date": "2026-04-01",
        "feature_version": "v2",
        "horizon_days": 180,
        "suppressed": False,
        "units": [unidade],
    }
    for chave, valor in sobrescritas.items():
        if chave in unidade:
            unidade[chave] = valor
        else:
            payload[chave] = valor
    return payload


def sem_campo(payload: dict[str, object], campo: str) -> dict[str, object]:
    return {chave: valor for chave, valor in payload.items() if chave != campo}


def buscar_unidades(
    gateway: HttpFeatureStoreGateway,
    tenant_id: str = "tenant-1",
    feature_date: date = date(2026, 4, 1),
) -> EvaluationUnitsSnapshot:
    return asyncio.run(
        gateway.fetch_evaluation_units(tenant_id=tenant_id, feature_date=feature_date)
    )


@pytest.mark.parametrize(
    ("token", "authorization_esperado"),
    [("segredo-123", "Bearer segredo-123"), ("", None)],
    ids=["com_token", "sem_token"],
)
def test_unidades_de_avaliacao_pede_a_rota_com_tenant_token_e_feature_date(
    token: str, authorization_esperado: str | None
) -> None:
    requisicoes: list[httpx.Request] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        requisicoes.append(request)
        return httpx.Response(200, json=unidades_validas())

    gateway, _ = gateway_com_transporte(
        _handler,
        settings=Settings(
            feature_store_url="http://fonte.test/api/internal/feature-store/",
            feature_store_token=token,
        ),
    )

    buscar_unidades(gateway, "tenant-abc", date(2026, 3, 5))

    requisicao = requisicoes[0]
    assert requisicao.method == "GET"
    assert requisicao.url.copy_with(query=None) == httpx.URL(
        "http://fonte.test/api/internal/feature-store/evaluation-units"
    )
    assert dict(requisicao.url.params) == {"feature_date": "2026-03-05"}
    assert requisicao.headers["X-Tenant-Id"] == "tenant-abc"
    assert requisicao.headers.get("Authorization") == authorization_esperado


def test_unidades_de_avaliacao_traduzem_o_200_e_valores_inteiros_viram_float() -> None:
    gateway, _ = gateway_com_transporte(resposta_json(200, unidades_validas()))

    snapshot = buscar_unidades(gateway)

    assert snapshot.tenant_id == "tenant-1"
    assert snapshot.feature_date == date(2026, 4, 1)
    assert snapshot.feature_version == "v2"
    assert snapshot.horizon_days == 180
    assert snapshot.suppressed is False
    assert len(snapshot.units) == 1
    unidade = snapshot.units[0]
    assert unidade.unit_id == UNIT_ID_SENSIVEL
    assert unidade.history_days == 412
    assert unidade.outcome_procedure_ids == ["proc-2", "proc-3"]
    assert unidade.values == {
        "age_band_years": 35.0,
        "procedure_p1_days_since_last": VALOR_SENSIVEL,
    }
    assert type(unidade.values["age_band_years"]) is float


@pytest.mark.parametrize("suprimida", [True, False], ids=["suprimida", "sem_unidade"])
def test_unidades_de_avaliacao_vazias_preservam_o_suppressed_da_fonte(suprimida: bool) -> None:
    gateway, _ = gateway_com_transporte(
        resposta_json(200, unidades_validas(suppressed=suprimida, units=[]))
    )

    snapshot = buscar_unidades(gateway)

    assert snapshot.units == []
    assert snapshot.suppressed is suprimida


def test_unidades_de_avaliacao_aceitam_horizonte_igual_ao_teto() -> None:
    gateway, _ = gateway_com_transporte(
        resposta_json(200, unidades_validas(horizon_days=MAX_HORIZON_DAYS))
    )

    snapshot = buscar_unidades(gateway)

    assert snapshot.horizon_days == MAX_HORIZON_DAYS


@pytest.mark.parametrize(
    "corpo",
    [
        json.dumps(unidades_validas(outcome_procedure_ids=[])).encode(),
        json.dumps(unidades_validas(history_days=-1)).encode(),
        json.dumps(unidades_validas(horizon_days=0)).encode(),
        json.dumps(unidades_validas(horizon_days=MAX_HORIZON_DAYS + 1)).encode(),
        json.dumps(unidades_validas(suppressed=True)).encode(),
        json.dumps(sem_campo(unidades_validas(), "tenant_id")).encode(),
        json.dumps(sem_campo(unidades_validas(), "units")).encode(),
        json.dumps(sem_campo(unidades_validas(), "suppressed")).encode(),
        b"nao e json",
    ],
    ids=[
        "desfecho_vazio",
        "history_days_negativo",
        "horizonte_zero",
        "horizonte_acima_do_teto",
        "suprimida_com_unidades",
        "sem_tenant_id",
        "sem_units",
        "sem_suppressed",
        "corpo_nao_json",
    ],
)
def test_unidades_de_avaliacao_fora_do_contrato_viram_indisponibilidade(corpo: bytes) -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=corpo)

    gateway, _ = gateway_com_transporte(_handler)

    with pytest.raises(FeatureStoreUnavailableError):
        buscar_unidades(gateway)


def test_unidades_de_avaliacao_com_404_viram_data_nao_materializada() -> None:
    gateway, _ = gateway_com_transporte(resposta_json(404, {"code": "NOT_FOUND"}))

    with pytest.raises(FeatureDateNotMaterializedError):
        buscar_unidades(gateway)


@pytest.mark.parametrize("status", [401, 500, 503])
def test_unidades_de_avaliacao_com_erro_http_que_nao_e_404_nem_422_viram_indisponibilidade(
    status: int,
) -> None:
    gateway, _ = gateway_com_transporte(resposta_json(status, {"code": "ERRO"}))

    with pytest.raises(FeatureStoreUnavailableError):
        buscar_unidades(gateway)


def resposta_429(retry_after: str | None) -> Handler:
    def _handler(request: httpx.Request) -> httpx.Response:
        headers = {} if retry_after is None else {"Retry-After": retry_after}
        return httpx.Response(429, json={"code": "TOO_MANY_REQUESTS"}, headers=headers)

    return _handler


@pytest.mark.parametrize(
    "buscar_na_rota",
    [
        lambda gateway: buscar_unidades(gateway),
        lambda gateway: buscar(gateway, "tenant-1", "cliente-1"),
        lambda gateway: buscar_propensao_por_faixa(gateway, "tenant-1", "18-24"),
        lambda gateway: buscar_sequencias(gateway, "tenant-1", "proc-1"),
    ],
    ids=["evaluation_units", "clients", "procedure_propensity", "procedure_sequences"],
)
def test_429_em_cada_rota_vira_limite_de_taxa_com_retry_after_e_segue_sendo_indisponibilidade(
    buscar_na_rota: Callable[[HttpFeatureStoreGateway], object],
) -> None:
    gateway, _ = gateway_com_transporte(resposta_429("17"))

    with pytest.raises(FeatureStoreRateLimitedError) as erro:
        buscar_na_rota(gateway)

    assert erro.value.retry_after_seconds == 17
    assert isinstance(erro.value, FeatureStoreUnavailableError)


@pytest.mark.parametrize(
    ("retry_after", "segundos_esperados"),
    [
        ("999999999", 999999999),
        ("1000000", 1000000),
        ("0000000000005", 5),
        ("1234567890", 999999999),
        (None, None),
        ("", None),
        ("daqui-a-pouco", None),
        ("-5", None),
        ("1.5", None),
        ("Wed, 21 Oct 2026 07:28:00 GMT", None),
    ],
    ids=[
        "nove_digitos",
        "sete_digitos",
        "zeros_a_esquerda",
        "dez_digitos_satura",
        "ausente",
        "vazio",
        "texto",
        "negativo",
        "fracionario",
        "data_http",
    ],
)
def test_retry_after_so_vira_segundos_quando_e_inteiro_ascii_e_satura_acima_de_nove_digitos(
    retry_after: str | None, segundos_esperados: int | None
) -> None:
    gateway, _ = gateway_com_transporte(resposta_429(retry_after))

    with pytest.raises(FeatureStoreRateLimitedError) as erro:
        buscar_unidades(gateway)

    assert erro.value.retry_after_seconds == segundos_esperados


def test_unidades_de_avaliacao_com_422_viram_pedido_recusado_e_nao_indisponibilidade() -> None:
    gateway, _ = gateway_com_transporte(resposta_json(422, {"code": "VALIDATION_ERROR"}))

    with pytest.raises(EvaluationRequestRejectedError) as erro:
        buscar_unidades(gateway)

    assert not isinstance(erro.value, FeatureStoreUnavailableError)


@pytest.mark.parametrize(
    "buscar_na_rota_irma",
    [
        lambda gateway: buscar(gateway, "tenant-1", "cliente-1"),
        lambda gateway: buscar_propensao_por_faixa(gateway, "tenant-1", "18-24"),
        lambda gateway: buscar_sequencias(gateway, "tenant-1", "proc-1"),
    ],
    ids=["clients", "procedure_propensity", "procedure_sequences"],
)
def test_422_nas_rotas_irmas_continua_virando_indisponibilidade(
    buscar_na_rota_irma: Callable[[HttpFeatureStoreGateway], object],
) -> None:
    gateway, _ = gateway_com_transporte(resposta_json(422, {"code": "VALIDATION_ERROR"}))

    with pytest.raises(FeatureStoreUnavailableError):
        buscar_na_rota_irma(gateway)


@pytest.mark.parametrize(
    ("falha", "erro_esperado"),
    [
        (httpx.ReadTimeout, FeatureStoreTimeoutError),
        (httpx.ConnectError, FeatureStoreUnavailableError),
    ],
    ids=["timeout", "conexao_recusada"],
)
def test_unidades_de_avaliacao_com_falha_de_transporte_viram_erro_da_fonte(
    falha: type[httpx.TransportError], erro_esperado: type[Exception]
) -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        raise falha("falha", request=request)

    gateway, _ = gateway_com_transporte(_handler)

    with pytest.raises(erro_esperado):
        buscar_unidades(gateway)


def test_rejeita_tenant_id_invalido_em_unidades_de_avaliacao_sem_fazer_chamada_http() -> None:
    gateway, transporte = gateway_com_transporte(resposta_json(200, unidades_validas()))

    with pytest.raises(InvalidIdentifierError):
        buscar_unidades(gateway, "a/b")

    assert transporte.chamadas == []


@pytest.mark.parametrize(
    "resposta",
    [
        (200, unidades_validas()),
        (200, unidades_validas(history_days=-1)),
        (500, unidades_validas()),
    ],
    ids=["no_contrato", "fora_do_contrato", "erro_http"],
)
def test_log_das_unidades_de_avaliacao_nao_carrega_unit_id_nem_values(
    resposta: tuple[int, dict[str, object]], caplog: pytest.LogCaptureFixture
) -> None:
    status, payload = resposta
    gateway, _ = gateway_com_transporte(resposta_json(status, payload))

    with caplog.at_level(logging.DEBUG), contextlib.suppress(FeatureStoreUnavailableError):
        buscar_unidades(gateway)

    assert UNIT_ID_SENSIVEL not in caplog.text
    assert str(VALOR_SENSIVEL) not in caplog.text
