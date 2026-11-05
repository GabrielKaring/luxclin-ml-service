from collections.abc import Iterator
from datetime import date, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.dependencies import get_feature_store_gateway
from app.core.config import Settings, get_settings
from app.gateways.feature_store import (
    ClientNotFoundError,
    FeatureStoreTimeoutError,
    InvalidIdentifierError,
)
from app.main import app as fastapi_app
from app.models.features import FeatureSnapshot
from app.models.next_procedure import ProcedureSequenceSnapshot, ProcedureTransition
from tests.test_feature_store_gateway import gateway_com_transporte

TENANT_HEADER = {"X-Tenant-Id": "clinica-1"}
SERVICE_TOKEN = "token-de-servico-valido"  # noqa: S105
AUTH_HEADER = {"Authorization": f"Bearer {SERVICE_TOKEN}"}
PROCEDURE_ID = "proc-1"
AGE_BAND = "25-34"
FEATURE_DATE = date(2026, 9, 1)
PATH = "/api/ml/next-procedure"
CLIENT_ID = "cliente-1"
LAST_PROCEDURE_UUID = "11111111-1111-1111-1111-111111111111"
CLIENT_PATH = f"{PATH}/{CLIENT_ID}"


class FakeNextProcedureSource:
    """Duplo de `NextProcedureSource`: distingue o agregado só pela faixa pedida."""

    def __init__(
        self,
        agregados: dict[str | None, ProcedureSequenceSnapshot | None] | None = None,
        erro: Exception | None = None,
    ) -> None:
        self._agregados = agregados or {}
        self._erro = erro

    async def fetch_procedure_sequences(
        self,
        *,
        tenant_id: str,
        procedure_id: str,
        age_band: str | None,
        feature_date: date | None,
    ) -> ProcedureSequenceSnapshot | None:
        if self._erro is not None:
            raise self._erro
        return self._agregados.get(age_band)


def agregado_valido(
    *,
    tenant_id: str = "clinica-1",
    age_band: str | None = AGE_BAND,
    feature_date: date = FEATURE_DATE,
    cohort_size: int = 50,
    procedure_id: str = PROCEDURE_ID,
    feature_version: str = "v3",
) -> ProcedureSequenceSnapshot:
    return ProcedureSequenceSnapshot(
        tenant_id=tenant_id,
        age_band=age_band,
        procedure_id=procedure_id,
        procedure_name="Peeling",
        feature_date=feature_date,
        feature_version=feature_version,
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
    assert corpo["feature_version"] == "v3"
    assert corpo["model_version"] == "age-band-sequence-0.3.0"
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


def test_procedure_id_malformado_na_rota_agregada_responde_400(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(
        FakeNextProcedureSource(erro=InvalidIdentifierError("identificador fora de forma"))
    )

    resposta = client_autenticado.get(
        PATH, params=parametros(), headers={**TENANT_HEADER, **AUTH_HEADER}
    )

    assert resposta.status_code == 400


def test_timeout_da_fonte_na_rota_agregada_responde_504(client_autenticado: TestClient) -> None:
    sobrescreve_fonte(FakeNextProcedureSource(erro=FeatureStoreTimeoutError("sem resposta")))

    resposta = client_autenticado.get(
        PATH, params=parametros(), headers={**TENANT_HEADER, **AUTH_HEADER}
    )

    assert resposta.status_code == 504


def test_devolve_503_na_rota_agregada_quando_service_token_nao_esta_configurado() -> None:
    fastapi_app.dependency_overrides[get_settings] = lambda: Settings(service_token=[])
    sobrescreve_fonte(FakeNextProcedureSource({AGE_BAND: agregado_valido()}))

    with TestClient(fastapi_app) as client:
        resposta = client.get(PATH, params=parametros(), headers={**TENANT_HEADER, **AUTH_HEADER})

    fastapi_app.dependency_overrides.clear()

    assert resposta.status_code == 503


def test_filtro_clinico_ligado_nao_remove_sugestao_da_rota_agregada(
    client_autenticado: TestClient,
) -> None:
    fastapi_app.dependency_overrides[get_settings] = lambda: Settings(
        service_token=[SERVICE_TOKEN], propensity_clinical_filter_enabled=True
    )
    agregado_com_restricao = ProcedureSequenceSnapshot(
        tenant_id="clinica-1",
        age_band=AGE_BAND,
        procedure_id=PROCEDURE_ID,
        procedure_name="Peeling",
        feature_date=FEATURE_DATE,
        feature_version="v3",
        horizon_days=180,
        cohort_size=50,
        band_size=200,
        next_procedures=[
            ProcedureTransition(
                procedure_id="proc-restrito",
                procedure_name="Botox",
                patients_count=25,
                band_count=100,
                days_p25=30.0,
                days_median=60.0,
                days_p75=90.0,
                min_age=45,
                max_age=None,
            )
        ],
    )
    sobrescreve_fonte(FakeNextProcedureSource({AGE_BAND: agregado_com_restricao}))

    with TestClient(fastapi_app) as client:
        resposta = client.get(PATH, params=parametros(), headers={**TENANT_HEADER, **AUTH_HEADER})

    fastapi_app.dependency_overrides.clear()

    assert resposta.status_code == 200
    procedimentos = [item["procedure_id"] for item in resposta.json()["rules"]]
    assert "proc-restrito" in procedimentos


class FakePatientNextProcedureSource:
    """Duplo de `PatientNextProcedureSource`: snapshot fixo e agregado só pelo geral da clínica."""

    def __init__(
        self,
        snapshot: FeatureSnapshot | None = None,
        erro_snapshot: Exception | None = None,
        agregados: dict[str | None, ProcedureSequenceSnapshot | None] | None = None,
    ) -> None:
        self._snapshot = snapshot
        self._erro_snapshot = erro_snapshot
        self._agregados = agregados or {}

    async def fetch_snapshot(
        self, *, tenant_id: str, client_id: str, feature_date: date | None = None
    ) -> FeatureSnapshot:
        if self._erro_snapshot is not None:
            raise self._erro_snapshot
        assert self._snapshot is not None
        return self._snapshot

    async def fetch_procedure_sequences(
        self,
        *,
        tenant_id: str,
        procedure_id: str,
        age_band: str | None,
        feature_date: date | None,
    ) -> ProcedureSequenceSnapshot | None:
        return self._agregados.get(age_band)


def snapshot_paciente_valido(
    *, tenant_id: str = "clinica-1", client_id: str = CLIENT_ID, feature_version: str = "v3"
) -> FeatureSnapshot:
    return FeatureSnapshot(
        tenant_id=tenant_id,
        client_id=client_id,
        feature_date=FEATURE_DATE,
        feature_version=feature_version,
        history_days=120,
        values={
            f"procedure_{LAST_PROCEDURE_UUID}_days_since_last": 5.0,
            f"procedure_{LAST_PROCEDURE_UUID}_count_lifetime": 1.0,
            "age_band_years": 25.0,
        },
    )


def sobrescreve_fonte_do_paciente(source: FakePatientNextProcedureSource) -> None:
    fastapi_app.dependency_overrides[get_feature_store_gateway] = lambda: source


def test_devolve_200_com_ultimo_procedimento_e_sugestoes_da_paciente(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte_do_paciente(
        FakePatientNextProcedureSource(
            snapshot_paciente_valido(),
            agregados={None: agregado_valido(age_band=None, procedure_id=LAST_PROCEDURE_UUID)},
        )
    )

    resposta = client_autenticado.get(CLIENT_PATH, headers={**TENANT_HEADER, **AUTH_HEADER})

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["client_id"] == CLIENT_ID
    assert corpo["feature_date"] == "2026-09-01"
    assert corpo["model_version"] == "age-band-sequence-0.3.0"
    assert corpo["last_procedure"]["procedure_id"] == LAST_PROCEDURE_UUID
    assert corpo["last_procedure"]["days_since"] == 5
    assert corpo["suggestions"][0]["procedure_id"] == "proc-2"


def test_rota_do_paciente_serializa_a_faixa_de_cada_sugestao_e_nulo_na_que_vem_do_geral(
    client_autenticado: TestClient,
) -> None:
    geral = agregado_valido(
        age_band=None, procedure_id=LAST_PROCEDURE_UUID, cohort_size=200
    ).model_copy(
        update={
            "next_procedures": [
                ProcedureTransition(
                    procedure_id="proc-3",
                    procedure_name="Preenchimento",
                    patients_count=100,
                    band_count=100,
                    days_p25=30.0,
                    days_median=60.0,
                    days_p75=90.0,
                )
            ]
        }
    )
    sobrescreve_fonte_do_paciente(
        FakePatientNextProcedureSource(
            snapshot_paciente_valido(),
            agregados={
                AGE_BAND: agregado_valido(procedure_id=LAST_PROCEDURE_UUID),
                None: geral,
            },
        )
    )

    resposta = client_autenticado.get(CLIENT_PATH, headers={**TENANT_HEADER, **AUTH_HEADER})

    assert resposta.status_code == 200
    sugestoes = resposta.json()["suggestions"]
    assert [(item["procedure_id"], item["age_band"]) for item in sugestoes] == [
        ("proc-2", AGE_BAND),
        ("proc-3", None),
    ]


def test_rejeita_requisicao_sem_tenant_na_rota_do_paciente(client_autenticado: TestClient) -> None:
    sobrescreve_fonte_do_paciente(FakePatientNextProcedureSource(snapshot_paciente_valido()))

    resposta = client_autenticado.get(CLIENT_PATH, headers=AUTH_HEADER)

    assert resposta.status_code == 400


def test_rejeita_requisicao_sem_credencial_de_servico_na_rota_do_paciente(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte_do_paciente(FakePatientNextProcedureSource(snapshot_paciente_valido()))

    resposta = client_autenticado.get(CLIENT_PATH, headers=TENANT_HEADER)

    assert resposta.status_code == 401


def test_cliente_sem_features_responde_404(client_autenticado: TestClient) -> None:
    sobrescreve_fonte_do_paciente(
        FakePatientNextProcedureSource(erro_snapshot=ClientNotFoundError("cliente sem registro"))
    )

    resposta = client_autenticado.get(CLIENT_PATH, headers={**TENANT_HEADER, **AUTH_HEADER})

    assert resposta.status_code == 404


def test_client_id_malformado_na_rota_do_paciente_responde_400(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte_do_paciente(
        FakePatientNextProcedureSource(
            erro_snapshot=InvalidIdentifierError("identificador fora de forma")
        )
    )

    resposta = client_autenticado.get(CLIENT_PATH, headers={**TENANT_HEADER, **AUTH_HEADER})

    assert resposta.status_code == 400


def test_timeout_da_fonte_na_rota_do_paciente_responde_504(client_autenticado: TestClient) -> None:
    sobrescreve_fonte_do_paciente(
        FakePatientNextProcedureSource(erro_snapshot=FeatureStoreTimeoutError("sem resposta"))
    )

    resposta = client_autenticado.get(CLIENT_PATH, headers={**TENANT_HEADER, **AUTH_HEADER})

    assert resposta.status_code == 504


def test_devolve_503_na_rota_do_paciente_quando_service_token_nao_esta_configurado() -> None:
    fastapi_app.dependency_overrides[get_settings] = lambda: Settings(service_token=[])
    sobrescreve_fonte_do_paciente(FakePatientNextProcedureSource(snapshot_paciente_valido()))

    with TestClient(fastapi_app) as client:
        resposta = client.get(CLIENT_PATH, headers={**TENANT_HEADER, **AUTH_HEADER})

    fastapi_app.dependency_overrides.clear()

    assert resposta.status_code == 503


@pytest.mark.parametrize(
    "agregado_divergente",
    [
        agregado_valido(tenant_id="outra-clinica", age_band=None, procedure_id=LAST_PROCEDURE_UUID),
        agregado_valido(age_band=None, procedure_id="proc-outro"),
        agregado_valido(age_band="35-44", procedure_id=LAST_PROCEDURE_UUID),
    ],
    ids=["tenant_id", "procedure_id", "age_band"],
)
def test_agregado_divergente_na_rota_do_paciente_responde_502(
    client_autenticado: TestClient, agregado_divergente: ProcedureSequenceSnapshot
) -> None:
    sobrescreve_fonte_do_paciente(
        FakePatientNextProcedureSource(
            snapshot_paciente_valido(), agregados={None: agregado_divergente}
        )
    )

    resposta = client_autenticado.get(CLIENT_PATH, headers={**TENANT_HEADER, **AUTH_HEADER})

    assert resposta.status_code == 502


def test_agregado_da_contagem_v2_responde_502_sem_regras_na_rota_da_faixa(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(FakeNextProcedureSource({AGE_BAND: agregado_valido(feature_version="v2")}))

    resposta = client_autenticado.get(
        PATH, params=parametros(), headers={**TENANT_HEADER, **AUTH_HEADER}
    )

    assert resposta.status_code == 502
    assert "rules" not in resposta.json()


def test_agregado_v2_com_snapshot_v2_responde_502_sem_sugestoes_na_rota_do_paciente(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte_do_paciente(
        FakePatientNextProcedureSource(
            snapshot_paciente_valido(feature_version="v2"),
            agregados={
                None: agregado_valido(
                    age_band=None, procedure_id=LAST_PROCEDURE_UUID, feature_version="v2"
                )
            },
        )
    )

    resposta = client_autenticado.get(CLIENT_PATH, headers={**TENANT_HEADER, **AUTH_HEADER})

    assert resposta.status_code == 502
    assert "suggestions" not in resposta.json()


def test_dias_desde_o_ultimo_absurdamente_grande_nao_derruba_a_rota_do_paciente(
    client_autenticado: TestClient,
) -> None:
    snapshot = FeatureSnapshot(
        tenant_id="clinica-1",
        client_id=CLIENT_ID,
        feature_date=FEATURE_DATE,
        feature_version="v3",
        history_days=120,
        values={f"procedure_{LAST_PROCEDURE_UUID}_days_since_last": 1_000_000_000.0},
    )
    sobrescreve_fonte_do_paciente(FakePatientNextProcedureSource(snapshot))

    resposta = client_autenticado.get(CLIENT_PATH, headers={**TENANT_HEADER, **AUTH_HEADER})

    assert resposta.status_code == 200
    assert resposta.json()["last_procedure"] is None


def test_feature_date_no_futuro_na_rota_do_paciente_responde_400(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte_do_paciente(FakePatientNextProcedureSource(snapshot_paciente_valido()))
    amanha = (date.today() + timedelta(days=1)).isoformat()

    resposta = client_autenticado.get(
        CLIENT_PATH,
        params={"feature_date": amanha},
        headers={**TENANT_HEADER, **AUTH_HEADER},
    )

    assert resposta.status_code == 400


@pytest.mark.parametrize(
    ("caminho", "params"),
    [(PATH, parametros()), (CLIENT_PATH, {})],
    ids=["rota_da_faixa", "rota_do_paciente"],
)
def test_429_da_feature_store_nas_rotas_do_painel_responde_502_sem_nova_tentativa(
    client_autenticado: TestClient, caminho: str, params: dict[str, str]
) -> None:
    gateway, transporte = gateway_com_transporte(
        lambda _request: httpx.Response(429, headers={"Retry-After": "1"})
    )
    fastapi_app.dependency_overrides[get_feature_store_gateway] = lambda: gateway

    resposta = client_autenticado.get(
        caminho, params=params, headers={**TENANT_HEADER, **AUTH_HEADER}
    )

    assert resposta.status_code == 502
    assert len(transporte.chamadas) == 1
