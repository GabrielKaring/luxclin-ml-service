from collections.abc import Iterator
from datetime import date, timedelta
from typing import ClassVar, Protocol, runtime_checkable

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_feature_store_gateway
from app.core.config import Settings, get_settings
from app.gateways.feature_store import (
    ClientNotFoundError,
    FeatureStoreTimeoutError,
    FeatureStoreUnavailableError,
    HttpFeatureStoreGateway,
)
from app.main import app as fastapi_app
from app.models.features import FeatureSnapshot
from app.models.propensity import AgeBandPropensitySnapshot, ProcedureShare
from app.services.propensity_service import MODEL_VERSION

TENANT_HEADER = {"X-Tenant-Id": "clinica-1"}
SERVICE_TOKEN = "token-de-servico-valido"  # noqa: S105
AUTH_HEADER = {"Authorization": f"Bearer {SERVICE_TOKEN}"}
CLIENT_ID = "cliente-opaco-123"
FEATURE_DATE = date(2026, 9, 1)
AGE_BAND = "25-34"
PATIENT_PATH = f"/api/ml/procedure-propensity/{CLIENT_ID}"
AGE_BAND_PATH = "/api/ml/procedure-propensity"


class FakePropensitySource:
    """Duplo do gateway de propensão: distingue por `client_id` e por `age_band`, não por tenant."""

    chamadas_snapshot: ClassVar[list[tuple[str, str]]] = []
    chamadas_agregado: ClassVar[list[tuple[str, str | None]]] = []

    def __init__(
        self,
        snapshot: FeatureSnapshot | None = None,
        snapshot_error: Exception | None = None,
        band_aggregate: AgeBandPropensitySnapshot | None = None,
        baseline_aggregate: AgeBandPropensitySnapshot | None = None,
        aggregate_error: Exception | None = None,
    ) -> None:
        self._snapshot = snapshot
        self._snapshot_error = snapshot_error
        self._band_aggregate = band_aggregate
        self._baseline_aggregate = baseline_aggregate
        self._aggregate_error = aggregate_error

    async def fetch_snapshot(
        self, *, tenant_id: str, client_id: str, feature_date: date | None = None
    ) -> FeatureSnapshot:
        FakePropensitySource.chamadas_snapshot.append((tenant_id, client_id))
        if self._snapshot_error is not None:
            raise self._snapshot_error
        assert self._snapshot is not None
        return self._snapshot

    async def fetch_age_band_propensity(
        self, *, tenant_id: str, age_band: str | None, feature_date: date | None = None
    ) -> AgeBandPropensitySnapshot | None:
        FakePropensitySource.chamadas_agregado.append((tenant_id, age_band))
        if self._aggregate_error is not None:
            raise self._aggregate_error
        return self._baseline_aggregate if age_band is None else self._band_aggregate


def snapshot_valido(
    *,
    tenant_id: str = "clinica-1",
    client_id: str = CLIENT_ID,
    feature_date: date = FEATURE_DATE,
    feature_version: str = "v1",
    age_band_years: float | None = 25.0,
) -> FeatureSnapshot:
    values: dict[str, float | None] = (
        {} if age_band_years is None else {"age_band_years": age_band_years}
    )
    return FeatureSnapshot(
        tenant_id=tenant_id,
        client_id=client_id,
        feature_date=feature_date,
        feature_version=feature_version,
        history_days=120,
        values=values,
    )


def agregado_valido(
    *,
    tenant_id: str = "clinica-1",
    age_band: str | None = "25-34",
    feature_date: date = FEATURE_DATE,
    feature_version: str = "v1",
    sample_size: int = 30,
) -> AgeBandPropensitySnapshot:
    return AgeBandPropensitySnapshot(
        tenant_id=tenant_id,
        age_band=age_band,
        feature_date=feature_date,
        feature_version=feature_version,
        sample_size=sample_size,
        procedures=[ProcedureShare(procedure_id="p1", procedure_name="Botox", share=0.8)],
    )


@pytest.fixture(autouse=True)
def limpa_chamadas_do_duplo() -> Iterator[None]:
    FakePropensitySource.chamadas_snapshot = []
    FakePropensitySource.chamadas_agregado = []
    yield
    FakePropensitySource.chamadas_snapshot = []
    FakePropensitySource.chamadas_agregado = []


@pytest.fixture
def client_autenticado() -> Iterator[TestClient]:
    fastapi_app.dependency_overrides[get_settings] = lambda: Settings(service_token=[SERVICE_TOKEN])
    with TestClient(fastapi_app) as client:
        yield client
    fastapi_app.dependency_overrides.clear()


def sobrescreve_fonte(source: FakePropensitySource) -> None:
    fastapi_app.dependency_overrides[get_feature_store_gateway] = lambda: source


@pytest.fixture
def client_com_filtro_clinico_ligado() -> Iterator[TestClient]:
    fastapi_app.dependency_overrides[get_settings] = lambda: Settings(
        service_token=[SERVICE_TOKEN], propensity_clinical_filter_enabled=True
    )
    with TestClient(fastapi_app) as client:
        yield client
    fastapi_app.dependency_overrides.clear()


def test_devolve_200_com_os_tres_eixos_de_identidade_faixa_etaria_e_evidencia(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(
        FakePropensitySource(snapshot=snapshot_valido(), band_aggregate=agregado_valido())
    )

    resposta = client_autenticado.get(PATIENT_PATH, headers={**TENANT_HEADER, **AUTH_HEADER})

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["model_version"] == MODEL_VERSION
    assert corpo["feature_version"] == "v1"
    assert corpo["feature_date"] == "2026-09-01"
    assert corpo["age_band"] == "25-34"
    assert corpo["below_minimum_age"] is False
    assert corpo["low_confidence"] is False
    assert corpo["recommendations"] == [
        {
            "procedure_id": "p1",
            "procedure_name": "Botox",
            "propensity_score": 0.8,
            "evidence": {
                "share_percent": 80.0,
                "sample_size": 30,
                "summary": "80.0% das 30 pacientes de 25-34 anos nesta clínica realizaram Botox.",
            },
        }
    ]


def test_flag_de_filtro_clinico_ligada_remove_da_resposta_procedimento_sem_restricao_declarada(
    client_com_filtro_clinico_ligado: TestClient,
) -> None:
    sobrescreve_fonte(
        FakePropensitySource(snapshot=snapshot_valido(), band_aggregate=agregado_valido())
    )

    resposta = client_com_filtro_clinico_ligado.get(
        PATIENT_PATH, headers={**TENANT_HEADER, **AUTH_HEADER}
    )

    assert resposta.status_code == 200
    assert resposta.json()["recommendations"] == []


def test_flag_de_filtro_clinico_ligada_mantem_apenas_procedimento_com_faixa_compativel(
    client_com_filtro_clinico_ligado: TestClient,
) -> None:
    agregado = AgeBandPropensitySnapshot(
        tenant_id="clinica-1",
        age_band=AGE_BAND,
        feature_date=FEATURE_DATE,
        feature_version="v1",
        sample_size=30,
        procedures=[
            ProcedureShare(
                procedure_id="proc-compativel",
                procedure_name="Peeling",
                share=0.5,
                min_age=18,
                max_age=40,
            ),
            ProcedureShare(
                procedure_id="proc-sem-restricao-declarada",
                procedure_name="Botox",
                share=0.8,
                min_age=None,
            ),
        ],
    )
    sobrescreve_fonte(FakePropensitySource(snapshot=snapshot_valido(), band_aggregate=agregado))

    resposta = client_com_filtro_clinico_ligado.get(
        PATIENT_PATH, headers={**TENANT_HEADER, **AUTH_HEADER}
    )

    assert resposta.status_code == 200
    corpo = resposta.json()
    procedimentos_devolvidos = [item["procedure_id"] for item in corpo["recommendations"]]
    assert procedimentos_devolvidos == ["proc-compativel"]
    assert "min_age" not in corpo["recommendations"][0]
    assert "max_age" not in corpo["recommendations"][0]


def test_rejeita_requisicao_sem_tenant(client_autenticado: TestClient) -> None:
    sobrescreve_fonte(FakePropensitySource(snapshot=snapshot_valido()))

    resposta = client_autenticado.get(PATIENT_PATH, headers=AUTH_HEADER)

    assert resposta.status_code == 400
    assert FakePropensitySource.chamadas_snapshot == []


def test_rejeita_requisicao_sem_credencial_de_servico(client_autenticado: TestClient) -> None:
    sobrescreve_fonte(FakePropensitySource(snapshot=snapshot_valido()))

    resposta = client_autenticado.get(PATIENT_PATH, headers=TENANT_HEADER)

    assert resposta.status_code == 401
    assert FakePropensitySource.chamadas_snapshot == []


def test_rejeita_requisicao_com_credencial_de_servico_invalida(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(FakePropensitySource(snapshot=snapshot_valido()))

    resposta = client_autenticado.get(
        PATIENT_PATH,
        headers={**TENANT_HEADER, "Authorization": "Bearer token-errado"},
    )

    assert resposta.status_code == 401
    assert FakePropensitySource.chamadas_snapshot == []


def test_feature_date_no_futuro_responde_400_sem_chamar_a_fonte(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(FakePropensitySource(snapshot=snapshot_valido()))
    amanha = date.today() + timedelta(days=1)

    resposta = client_autenticado.get(
        PATIENT_PATH,
        params={"feature_date": amanha.isoformat()},
        headers={**TENANT_HEADER, **AUTH_HEADER},
    )

    assert resposta.status_code == 400
    assert FakePropensitySource.chamadas_snapshot == []


def test_agregado_de_outra_clinica_responde_502_com_detail_fixo(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(
        FakePropensitySource(
            snapshot=snapshot_valido(),
            band_aggregate=agregado_valido(tenant_id="outra-clinica"),
        )
    )

    resposta = client_autenticado.get(PATIENT_PATH, headers={**TENANT_HEADER, **AUTH_HEADER})

    assert resposta.status_code == 502
    assert (
        resposta.json()["detail"]
        == "Feature store devolveu agregado que não corresponde ao pedido."
    )


def test_cliente_desconhecido_responde_404(client_autenticado: TestClient) -> None:
    sobrescreve_fonte(FakePropensitySource(snapshot_error=ClientNotFoundError("sem registro")))

    resposta = client_autenticado.get(PATIENT_PATH, headers={**TENANT_HEADER, **AUTH_HEADER})

    assert resposta.status_code == 404


def test_sem_agregado_algum_devolve_200_com_recomendacoes_vazias_e_baixa_confianca(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(
        FakePropensitySource(
            snapshot=snapshot_valido(), band_aggregate=None, baseline_aggregate=None
        )
    )

    resposta = client_autenticado.get(PATIENT_PATH, headers={**TENANT_HEADER, **AUTH_HEADER})

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["recommendations"] == []
    assert corpo["low_confidence"] is True
    assert corpo["age_band"] is None


def test_tenant_id_recebido_no_header_e_o_que_chega_ao_duplo(
    client_autenticado: TestClient,
) -> None:
    tenant = "clinica-especifica-42"
    sobrescreve_fonte(
        FakePropensitySource(
            snapshot=snapshot_valido(tenant_id=tenant, age_band_years=None),
            baseline_aggregate=agregado_valido(tenant_id=tenant, age_band=None),
        )
    )

    resposta = client_autenticado.get(
        PATIENT_PATH,
        headers={"X-Tenant-Id": tenant, **AUTH_HEADER},
    )

    assert resposta.status_code == 200
    assert FakePropensitySource.chamadas_snapshot == [(tenant, CLIENT_ID)]
    assert FakePropensitySource.chamadas_agregado == [(tenant, None)]


def test_recaida_no_geral_usa_frase_atendidas_no_summary(client_autenticado: TestClient) -> None:
    sobrescreve_fonte(
        FakePropensitySource(
            snapshot=snapshot_valido(age_band_years=None),
            baseline_aggregate=agregado_valido(age_band=None),
        )
    )

    resposta = client_autenticado.get(PATIENT_PATH, headers={**TENANT_HEADER, **AUTH_HEADER})

    assert resposta.status_code == 200
    summary = resposta.json()["recommendations"][0]["evidence"]["summary"]
    assert "atendidas" in summary


def test_abaixo_da_idade_minima_devolve_below_minimum_age_sem_consultar_agregado(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(
        FakePropensitySource(
            snapshot=snapshot_valido(age_band_years=0.0), band_aggregate=agregado_valido()
        )
    )

    resposta = client_autenticado.get(PATIENT_PATH, headers={**TENANT_HEADER, **AUTH_HEADER})

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["below_minimum_age"] is True
    assert corpo["low_confidence"] is False
    assert corpo["recommendations"] == []
    assert FakePropensitySource.chamadas_agregado == []


@pytest.mark.parametrize(("sample_size", "divulga"), [(10, True), (9, False)])
def test_recaida_no_geral_respeita_o_piso_de_divulgacao(
    client_autenticado: TestClient, sample_size: int, divulga: bool
) -> None:
    sobrescreve_fonte(
        FakePropensitySource(
            snapshot=snapshot_valido(),
            band_aggregate=agregado_valido(sample_size=5),
            baseline_aggregate=agregado_valido(age_band=None, sample_size=sample_size),
        )
    )

    resposta = client_autenticado.get(PATIENT_PATH, headers={**TENANT_HEADER, **AUTH_HEADER})

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert bool(corpo["recommendations"]) is divulga
    assert ("propensity_score" in resposta.text) is divulga


def test_faixa_etaria_devolve_200_com_os_tres_eixos_de_identidade_e_ranking(
    client_autenticado: TestClient,
) -> None:
    aggregate = AgeBandPropensitySnapshot(
        tenant_id="clinica-1",
        age_band=AGE_BAND,
        feature_date=FEATURE_DATE,
        feature_version="v1",
        sample_size=100,
        procedures=[
            ProcedureShare(procedure_id="p-baixo", procedure_name="A", share=0.2),
            ProcedureShare(procedure_id="p-alto", procedure_name="B", share=0.9),
        ],
    )
    sobrescreve_fonte(FakePropensitySource(band_aggregate=aggregate))

    resposta = client_autenticado.get(
        AGE_BAND_PATH,
        params={"age_band": AGE_BAND},
        headers={**TENANT_HEADER, **AUTH_HEADER},
    )

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["age_band"] == AGE_BAND
    assert corpo["model_version"] == MODEL_VERSION
    assert corpo["feature_version"] == "v1"
    assert corpo["feature_date"] == "2026-09-01"
    assert corpo["low_confidence"] is False
    assert [item["procedure_id"] for item in corpo["recommendations"]] == ["p-alto", "p-baixo"]


def test_faixa_aberta_usa_frase_de_65_anos_ou_mais_no_summary(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(FakePropensitySource(band_aggregate=agregado_valido(age_band="65+")))

    resposta = client_autenticado.get(
        AGE_BAND_PATH,
        params={"age_band": "65+"},
        headers={**TENANT_HEADER, **AUTH_HEADER},
    )

    assert resposta.status_code == 200
    summary = resposta.json()["recommendations"][0]["evidence"]["summary"]
    assert "de 65 anos ou mais" in summary


def test_faixa_etaria_sem_o_parametro_responde_422(client_autenticado: TestClient) -> None:
    sobrescreve_fonte(FakePropensitySource(band_aggregate=agregado_valido()))

    resposta = client_autenticado.get(AGE_BAND_PATH, headers={**TENANT_HEADER, **AUTH_HEADER})

    assert resposta.status_code == 422
    assert FakePropensitySource.chamadas_agregado == []


def test_rejeita_requisicao_de_faixa_etaria_sem_tenant(client_autenticado: TestClient) -> None:
    sobrescreve_fonte(FakePropensitySource(band_aggregate=agregado_valido()))

    resposta = client_autenticado.get(
        AGE_BAND_PATH, params={"age_band": AGE_BAND}, headers=AUTH_HEADER
    )

    assert resposta.status_code == 400
    assert FakePropensitySource.chamadas_agregado == []


def test_rejeita_requisicao_de_faixa_etaria_sem_credencial_de_servico(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(FakePropensitySource(band_aggregate=agregado_valido()))

    resposta = client_autenticado.get(
        AGE_BAND_PATH, params={"age_band": AGE_BAND}, headers=TENANT_HEADER
    )

    assert resposta.status_code == 401
    assert FakePropensitySource.chamadas_agregado == []


def test_rejeita_requisicao_de_faixa_etaria_com_credencial_invalida(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(FakePropensitySource(band_aggregate=agregado_valido()))

    resposta = client_autenticado.get(
        AGE_BAND_PATH,
        params={"age_band": AGE_BAND},
        headers={**TENANT_HEADER, "Authorization": "Bearer token-errado"},
    )

    assert resposta.status_code == 401
    assert FakePropensitySource.chamadas_agregado == []


def test_tenant_id_da_faixa_etaria_recebido_no_header_e_o_que_chega_ao_duplo(
    client_autenticado: TestClient,
) -> None:
    tenant = "clinica-especifica-42"
    sobrescreve_fonte(FakePropensitySource(band_aggregate=agregado_valido(tenant_id=tenant)))

    resposta = client_autenticado.get(
        AGE_BAND_PATH,
        params={"age_band": AGE_BAND},
        headers={"X-Tenant-Id": tenant, **AUTH_HEADER},
    )

    assert resposta.status_code == 200
    assert FakePropensitySource.chamadas_agregado == [(tenant, AGE_BAND)]


def test_faixa_etaria_fora_de_ml_age_bands_responde_400_sem_chamar_a_fonte(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(FakePropensitySource(band_aggregate=agregado_valido()))

    resposta = client_autenticado.get(
        AGE_BAND_PATH,
        params={"age_band": "30-39"},
        headers={**TENANT_HEADER, **AUTH_HEADER},
    )

    assert resposta.status_code == 400
    assert resposta.json()["detail"] == "Faixa etária não configurada neste serviço."
    assert FakePropensitySource.chamadas_agregado == []


def test_faixa_aberta_percent_encoded_na_query_e_aceita(client_autenticado: TestClient) -> None:
    sobrescreve_fonte(FakePropensitySource(band_aggregate=agregado_valido(age_band="65+")))

    resposta = client_autenticado.get(
        f"{AGE_BAND_PATH}?age_band=65%2B",
        headers={**TENANT_HEADER, **AUTH_HEADER},
    )

    assert resposta.status_code == 200
    assert resposta.json()["age_band"] == "65+"


def test_faixa_aberta_sem_percent_encoding_na_query_vira_espaco_e_responde_400(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(FakePropensitySource(band_aggregate=agregado_valido(age_band="65+")))

    resposta = client_autenticado.get(
        f"{AGE_BAND_PATH}?age_band=65+",
        headers={**TENANT_HEADER, **AUTH_HEADER},
    )

    assert resposta.status_code == 400
    assert FakePropensitySource.chamadas_agregado == []


def test_faixa_etaria_sem_agregado_na_clinica_responde_404(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(FakePropensitySource(band_aggregate=None))

    resposta = client_autenticado.get(
        AGE_BAND_PATH, params={"age_band": AGE_BAND}, headers={**TENANT_HEADER, **AUTH_HEADER}
    )

    assert resposta.status_code == 404
    assert resposta.json()["detail"] == "Clínica sem agregado para essa faixa etária."


def test_faixa_etaria_feature_date_no_futuro_responde_400_sem_chamar_a_fonte(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(FakePropensitySource(band_aggregate=agregado_valido()))
    amanha = date.today() + timedelta(days=1)

    resposta = client_autenticado.get(
        AGE_BAND_PATH,
        params={"age_band": AGE_BAND, "feature_date": amanha.isoformat()},
        headers={**TENANT_HEADER, **AUTH_HEADER},
    )

    assert resposta.status_code == 400
    assert FakePropensitySource.chamadas_agregado == []


@pytest.mark.parametrize(
    ("fonte", "status_esperado"),
    [
        (
            FakePropensitySource(band_aggregate=agregado_valido(feature_date=FEATURE_DATE)),
            502,
        ),
        (
            FakePropensitySource(band_aggregate=agregado_valido(tenant_id="outra-clinica")),
            502,
        ),
        (
            FakePropensitySource(band_aggregate=agregado_valido(age_band="35-44")),
            502,
        ),
        (
            FakePropensitySource(aggregate_error=FeatureStoreTimeoutError("sem resposta")),
            504,
        ),
        (
            FakePropensitySource(aggregate_error=FeatureStoreUnavailableError("fora do ar")),
            502,
        ),
    ],
)
def test_erros_da_fonte_na_rota_de_faixa_etaria_traduzem_no_status_do_contrato(
    client_autenticado: TestClient, fonte: FakePropensitySource, status_esperado: int
) -> None:
    sobrescreve_fonte(fonte)

    resposta = client_autenticado.get(
        AGE_BAND_PATH,
        params={"age_band": AGE_BAND, "feature_date": "2026-07-01"},
        headers={**TENANT_HEADER, **AUTH_HEADER},
    )

    assert resposta.status_code == status_esperado


@pytest.mark.parametrize(("sample_size", "divulga"), [(10, True), (9, False)])
def test_faixa_etaria_respeita_o_piso_de_divulgacao_sem_expor_o_score(
    client_autenticado: TestClient, sample_size: int, divulga: bool
) -> None:
    sobrescreve_fonte(FakePropensitySource(band_aggregate=agregado_valido(sample_size=sample_size)))

    resposta = client_autenticado.get(
        AGE_BAND_PATH, params={"age_band": AGE_BAND}, headers={**TENANT_HEADER, **AUTH_HEADER}
    )

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert bool(corpo["recommendations"]) is divulga
    assert ("propensity_score" in resposta.text) is divulga


@runtime_checkable
class _FetchSnapshotCapable(Protocol):
    async def fetch_snapshot(
        self, *, tenant_id: str, client_id: str, feature_date: date | None
    ) -> FeatureSnapshot: ...


@runtime_checkable
class _FetchAgeBandPropensityCapable(Protocol):
    async def fetch_age_band_propensity(
        self, *, tenant_id: str, age_band: str | None, feature_date: date | None
    ) -> AgeBandPropensitySnapshot | None: ...


def test_http_feature_store_gateway_satisfaz_feature_source_e_propensity_source() -> None:
    gateway = HttpFeatureStoreGateway(Settings(), client=httpx.AsyncClient())

    assert isinstance(gateway, _FetchSnapshotCapable)
    assert isinstance(gateway, _FetchAgeBandPropensityCapable)
