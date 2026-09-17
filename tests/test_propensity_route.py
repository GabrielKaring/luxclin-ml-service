from collections.abc import Iterator
from datetime import date, timedelta
from typing import ClassVar, Protocol, runtime_checkable

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_feature_store_gateway
from app.core.config import Settings, get_settings
from app.gateways.feature_store import ClientNotFoundError, HttpFeatureStoreGateway
from app.main import app as fastapi_app
from app.models.features import FeatureSnapshot
from app.models.propensity import AgeBandPropensitySnapshot, ProcedureShare
from app.services.propensity_service import MODEL_VERSION

TENANT_HEADER = {"X-Tenant-Id": "clinica-1"}
SERVICE_TOKEN = "token-de-servico-valido"  # noqa: S105
AUTH_HEADER = {"Authorization": f"Bearer {SERVICE_TOKEN}"}
CLIENT_ID = "cliente-opaco-123"
FEATURE_DATE = date(2026, 9, 1)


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
    ) -> None:
        self._snapshot = snapshot
        self._snapshot_error = snapshot_error
        self._band_aggregate = band_aggregate
        self._baseline_aggregate = baseline_aggregate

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
        return self._baseline_aggregate if age_band is None else self._band_aggregate


def snapshot_valido(
    *,
    tenant_id: str = "clinica-1",
    client_id: str = CLIENT_ID,
    feature_date: date = FEATURE_DATE,
    feature_version: str = "v1",
    age_years: float | None = 30.0,
) -> FeatureSnapshot:
    values: dict[str, float | None] = {} if age_years is None else {"age_years": age_years}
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
    fastapi_app.dependency_overrides[get_settings] = lambda: Settings(service_token=SERVICE_TOKEN)
    with TestClient(fastapi_app) as client:
        yield client
    fastapi_app.dependency_overrides.clear()


def sobrescreve_fonte(source: FakePropensitySource) -> None:
    fastapi_app.dependency_overrides[get_feature_store_gateway] = lambda: source


def test_devolve_200_com_os_tres_eixos_de_identidade_e_faixa_etaria(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(
        FakePropensitySource(snapshot=snapshot_valido(), band_aggregate=agregado_valido())
    )

    resposta = client_autenticado.get(
        f"/api/ml/propensity/{CLIENT_ID}", headers={**TENANT_HEADER, **AUTH_HEADER}
    )

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["model_version"] == MODEL_VERSION
    assert corpo["feature_version"] == "v1"
    assert corpo["feature_date"] == "2026-09-01"
    assert corpo["age_band"] == "25-34"
    assert corpo["low_confidence"] is False
    assert corpo["recommendations"] == [
        {"procedure_id": "p1", "procedure_name": "Botox", "propensity_score": 0.8}
    ]


def test_rejeita_requisicao_sem_tenant(client_autenticado: TestClient) -> None:
    sobrescreve_fonte(FakePropensitySource(snapshot=snapshot_valido()))

    resposta = client_autenticado.get(f"/api/ml/propensity/{CLIENT_ID}", headers=AUTH_HEADER)

    assert resposta.status_code == 400
    assert FakePropensitySource.chamadas_snapshot == []


def test_rejeita_requisicao_sem_credencial_de_servico(client_autenticado: TestClient) -> None:
    sobrescreve_fonte(FakePropensitySource(snapshot=snapshot_valido()))

    resposta = client_autenticado.get(f"/api/ml/propensity/{CLIENT_ID}", headers=TENANT_HEADER)

    assert resposta.status_code == 401
    assert FakePropensitySource.chamadas_snapshot == []


def test_rejeita_requisicao_com_credencial_de_servico_invalida(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(FakePropensitySource(snapshot=snapshot_valido()))

    resposta = client_autenticado.get(
        f"/api/ml/propensity/{CLIENT_ID}",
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
        f"/api/ml/propensity/{CLIENT_ID}",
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

    resposta = client_autenticado.get(
        f"/api/ml/propensity/{CLIENT_ID}", headers={**TENANT_HEADER, **AUTH_HEADER}
    )

    assert resposta.status_code == 502
    assert (
        resposta.json()["detail"]
        == "Feature store devolveu agregado que não corresponde ao pedido."
    )


def test_cliente_desconhecido_responde_404(client_autenticado: TestClient) -> None:
    sobrescreve_fonte(FakePropensitySource(snapshot_error=ClientNotFoundError("sem registro")))

    resposta = client_autenticado.get(
        f"/api/ml/propensity/{CLIENT_ID}", headers={**TENANT_HEADER, **AUTH_HEADER}
    )

    assert resposta.status_code == 404


def test_sem_agregado_algum_devolve_200_com_recomendacoes_vazias_e_baixa_confianca(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(
        FakePropensitySource(
            snapshot=snapshot_valido(), band_aggregate=None, baseline_aggregate=None
        )
    )

    resposta = client_autenticado.get(
        f"/api/ml/propensity/{CLIENT_ID}", headers={**TENANT_HEADER, **AUTH_HEADER}
    )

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
            snapshot=snapshot_valido(tenant_id=tenant, age_years=None),
            baseline_aggregate=agregado_valido(tenant_id=tenant, age_band=None),
        )
    )

    resposta = client_autenticado.get(
        f"/api/ml/propensity/{CLIENT_ID}",
        headers={"X-Tenant-Id": tenant, **AUTH_HEADER},
    )

    assert resposta.status_code == 200
    assert FakePropensitySource.chamadas_snapshot == [(tenant, CLIENT_ID)]
    assert FakePropensitySource.chamadas_agregado == [(tenant, None)]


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
