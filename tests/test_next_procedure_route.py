from collections.abc import Iterator
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_feature_store_gateway
from app.core.config import Settings, get_settings
from app.main import app as fastapi_app
from app.models.next_procedure import ProcedureSequenceSnapshot, ProcedureTransition

TENANT_HEADER = {"X-Tenant-Id": "clinica-1"}
SERVICE_TOKEN = "token-de-servico-valido"  # noqa: S105
AUTH_HEADER = {"Authorization": f"Bearer {SERVICE_TOKEN}"}
PROCEDURE_ID = "proc-1"
AGE_BAND = "25-34"
FEATURE_DATE = date(2026, 9, 1)
PATH = "/api/ml/next-procedure"


class FakeNextProcedureSource:
    """Duplo de `NextProcedureSource`: distingue o agregado só pela faixa pedida."""

    def __init__(
        self, agregados: dict[str | None, ProcedureSequenceSnapshot | None] | None = None
    ) -> None:
        self._agregados = agregados or {}

    async def fetch_procedure_sequences(
        self,
        *,
        tenant_id: str,
        procedure_id: str,
        age_band: str | None,
        feature_date: date | None,
    ) -> ProcedureSequenceSnapshot | None:
        return self._agregados.get(age_band)


def agregado_valido(
    *,
    tenant_id: str = "clinica-1",
    age_band: str | None = AGE_BAND,
    feature_date: date = FEATURE_DATE,
    cohort_size: int = 50,
) -> ProcedureSequenceSnapshot:
    return ProcedureSequenceSnapshot(
        tenant_id=tenant_id,
        age_band=age_band,
        procedure_id=PROCEDURE_ID,
        procedure_name="Peeling",
        feature_date=feature_date,
        feature_version="v1",
        horizon_days=180,
        cohort_size=cohort_size,
        band_size=200,
        next_procedures=[
            ProcedureTransition(
                procedure_id="proc-2",
                procedure_name="Botox",
                patients_count=25,
                band_count=100,
                days_p25=30.0,
                days_median=60.0,
                days_p75=90.0,
            )
        ],
    )


@pytest.fixture
def client_autenticado() -> Iterator[TestClient]:
    fastapi_app.dependency_overrides[get_settings] = lambda: Settings(service_token=[SERVICE_TOKEN])
    with TestClient(fastapi_app) as client:
        yield client
    fastapi_app.dependency_overrides.clear()


def sobrescreve_fonte(source: FakeNextProcedureSource) -> None:
    fastapi_app.dependency_overrides[get_feature_store_gateway] = lambda: source


def parametros(**overrides: str) -> dict[str, str]:
    params = {"procedure_id": PROCEDURE_ID, "age_band": AGE_BAND}
    params.update(overrides)
    return params


def test_devolve_200_com_os_tres_eixos_de_identidade_e_as_regras_da_faixa(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(FakeNextProcedureSource({AGE_BAND: agregado_valido()}))

    resposta = client_autenticado.get(
        PATH, params=parametros(), headers={**TENANT_HEADER, **AUTH_HEADER}
    )

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["procedure_id"] == PROCEDURE_ID
    assert corpo["age_band"] == AGE_BAND
    assert corpo["feature_date"] == "2026-09-01"
    assert corpo["feature_version"] == "v1"
    assert corpo["model_version"] == "age-band-sequence-0.1.0"
    assert corpo["low_confidence"] is False
    assert corpo["cohort_size"] == 50
    assert corpo["rules"][0]["procedure_id"] == "proc-2"


def test_rejeita_requisicao_sem_tenant(client_autenticado: TestClient) -> None:
    sobrescreve_fonte(FakeNextProcedureSource({AGE_BAND: agregado_valido()}))

    resposta = client_autenticado.get(PATH, params=parametros(), headers=AUTH_HEADER)

    assert resposta.status_code == 400


def test_rejeita_requisicao_sem_credencial_de_servico(client_autenticado: TestClient) -> None:
    sobrescreve_fonte(FakeNextProcedureSource({AGE_BAND: agregado_valido()}))

    resposta = client_autenticado.get(PATH, params=parametros(), headers=TENANT_HEADER)

    assert resposta.status_code == 401


def test_faixa_etaria_fora_de_ml_age_bands_responde_400_sem_chamar_a_fonte(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(FakeNextProcedureSource({AGE_BAND: agregado_valido()}))

    resposta = client_autenticado.get(
        PATH,
        params=parametros(age_band="30-39"),
        headers={**TENANT_HEADER, **AUTH_HEADER},
    )

    assert resposta.status_code == 400


def test_feature_date_no_futuro_responde_400(client_autenticado: TestClient) -> None:
    sobrescreve_fonte(FakeNextProcedureSource({AGE_BAND: agregado_valido()}))
    amanha = (date.today() + timedelta(days=1)).isoformat()

    resposta = client_autenticado.get(
        PATH,
        params=parametros(feature_date=amanha),
        headers={**TENANT_HEADER, **AUTH_HEADER},
    )

    assert resposta.status_code == 400


def test_geral_tambem_sem_sequencia_responde_404(client_autenticado: TestClient) -> None:
    sobrescreve_fonte(FakeNextProcedureSource({}))

    resposta = client_autenticado.get(
        PATH, params=parametros(), headers={**TENANT_HEADER, **AUTH_HEADER}
    )

    assert resposta.status_code == 404


def test_agregado_de_outra_clinica_responde_502(client_autenticado: TestClient) -> None:
    sobrescreve_fonte(
        FakeNextProcedureSource({AGE_BAND: agregado_valido(tenant_id="outra-clinica")})
    )

    resposta = client_autenticado.get(
        PATH, params=parametros(), headers={**TENANT_HEADER, **AUTH_HEADER}
    )

    assert resposta.status_code == 502
