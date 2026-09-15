import asyncio
from collections.abc import Iterator
from datetime import date, timedelta
from typing import ClassVar

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.api.routes.features import get_feature_source
from app.core.config import Settings, get_settings
from app.gateways.feature_store import (
    ClientNotFoundError,
    FeatureStoreError,
    FeatureStoreTimeoutError,
    FeatureStoreUnavailableError,
    HttpFeatureStoreGateway,
    InvalidIdentifierError,
)
from app.main import app as fastapi_app
from app.models.features import FeatureSnapshot

TENANT_HEADER = {"X-Tenant-Id": "clinica-1"}
SERVICE_TOKEN = "token-de-servico-valido"  # noqa: S105
AUTH_HEADER = {"Authorization": f"Bearer {SERVICE_TOKEN}"}
CLIENT_ID = "cliente-opaco-123"


class FakeFeatureSource:
    """Duplo do gateway: distingue por `client_id`, não por tenant_id.

    A prova anti-cross-tenant depende de capturar o `tenant_id` recebido, não
    de o duplo reagir a ele; por isso o duplo grava a chamada em vez de variar
    a resposta por tenant.
    """

    chamadas: ClassVar[list[tuple[str, str]]] = []

    def __init__(
        self,
        snapshot: FeatureSnapshot | None = None,
        error: Exception | None = None,
    ) -> None:
        self._snapshot = snapshot
        self._error = error

    async def fetch_snapshot(
        self, *, tenant_id: str, client_id: str, feature_date: date | None = None
    ) -> FeatureSnapshot:
        FakeFeatureSource.chamadas.append((tenant_id, client_id))
        if self._error is not None:
            raise self._error
        assert self._snapshot is not None
        return self._snapshot


def snapshot_valido(
    history_days: int = 120, *, tenant_id: str = "clinica-1", client_id: str = CLIENT_ID
) -> FeatureSnapshot:
    return FeatureSnapshot(
        tenant_id=tenant_id,
        client_id=client_id,
        feature_date=date(2026, 9, 1),
        feature_version="v1",
        history_days=history_days,
        values={"idade": 30.0, "ticket_medio": 150.5},
    )


@pytest.fixture(autouse=True)
def limpa_chamadas_do_duplo() -> Iterator[None]:
    FakeFeatureSource.chamadas = []
    yield
    FakeFeatureSource.chamadas = []


@pytest.fixture
def client_autenticado() -> Iterator[TestClient]:
    fastapi_app.dependency_overrides[get_settings] = lambda: Settings(service_token=SERVICE_TOKEN)
    with TestClient(fastapi_app) as client:
        yield client
    fastapi_app.dependency_overrides.clear()


def sobrescreve_fonte(source: FakeFeatureSource) -> None:
    fastapi_app.dependency_overrides[get_feature_source] = lambda: source


def test_devolve_200_com_feature_date_e_feature_version(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(FakeFeatureSource(snapshot=snapshot_valido()))

    resposta = client_autenticado.get(
        f"/api/ml/features/{CLIENT_ID}", headers={**TENANT_HEADER, **AUTH_HEADER}
    )

    assert resposta.status_code == 200
    corpo = resposta.json()
    assert corpo["client_id"] == CLIENT_ID
    assert corpo["feature_date"] == "2026-09-01"
    assert corpo["feature_version"] == "v1"
    assert corpo["insufficient_data"] is False
    assert corpo["values"] == {"idade": 30.0, "ticket_medio": 150.5}


@pytest.mark.parametrize(
    ("erro", "status_esperado"),
    [
        (ClientNotFoundError("sem registro"), 404),
        (InvalidIdentifierError("identificador fora de forma"), 400),
        (FeatureStoreTimeoutError("tempo esgotado"), 504),
        (FeatureStoreUnavailableError("fora do ar"), 502),
    ],
)
def test_traduz_erro_de_dominio_do_gateway_em_status_http(
    client_autenticado: TestClient, erro: Exception, status_esperado: int
) -> None:
    sobrescreve_fonte(FakeFeatureSource(error=erro))

    resposta = client_autenticado.get(
        f"/api/ml/features/{CLIENT_ID}", headers={**TENANT_HEADER, **AUTH_HEADER}
    )

    assert resposta.status_code == status_esperado


def test_detail_da_falha_de_gateway_nao_expoe_a_mensagem_original_da_excecao(
    client_autenticado: TestClient,
) -> None:
    url_com_client_id = f"https://feature-store.interna/clients/{CLIENT_ID}"
    sobrescreve_fonte(FakeFeatureSource(error=FeatureStoreUnavailableError(url_com_client_id)))

    resposta = client_autenticado.get(
        f"/api/ml/features/{CLIENT_ID}", headers={**TENANT_HEADER, **AUTH_HEADER}
    )

    assert resposta.status_code == 502
    assert url_com_client_id not in resposta.text
    assert resposta.json()["detail"] == "Feature store indisponível."


def test_erro_de_dominio_sem_folha_especifica_vira_500(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(FakeFeatureSource(error=FeatureStoreError("falha genérica")))

    resposta = client_autenticado.get(
        f"/api/ml/features/{CLIENT_ID}", headers={**TENANT_HEADER, **AUTH_HEADER}
    )

    assert resposta.status_code == 500


def test_historico_abaixo_do_minimo_devolve_insufficient_data_e_values_vazio(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(FakeFeatureSource(snapshot=snapshot_valido(history_days=89)))

    resposta = client_autenticado.get(
        f"/api/ml/features/{CLIENT_ID}", headers={**TENANT_HEADER, **AUTH_HEADER}
    )

    corpo = resposta.json()
    assert resposta.status_code == 200
    assert corpo["insufficient_data"] is True
    assert corpo["values"] == {}


def test_historico_exatamente_no_minimo_ja_e_suficiente(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(FakeFeatureSource(snapshot=snapshot_valido(history_days=90)))

    resposta = client_autenticado.get(
        f"/api/ml/features/{CLIENT_ID}", headers={**TENANT_HEADER, **AUTH_HEADER}
    )

    corpo = resposta.json()
    assert resposta.status_code == 200
    assert corpo["insufficient_data"] is False
    assert corpo["values"] != {}


def test_rejeita_requisicao_sem_tenant(client_autenticado: TestClient) -> None:
    sobrescreve_fonte(FakeFeatureSource(snapshot=snapshot_valido()))

    resposta = client_autenticado.get(f"/api/ml/features/{CLIENT_ID}", headers=AUTH_HEADER)

    assert resposta.status_code == 400
    assert FakeFeatureSource.chamadas == []


def test_rejeita_requisicao_sem_credencial_de_servico(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(FakeFeatureSource(snapshot=snapshot_valido()))

    resposta = client_autenticado.get(f"/api/ml/features/{CLIENT_ID}", headers=TENANT_HEADER)

    assert resposta.status_code == 401
    assert FakeFeatureSource.chamadas == []


def test_devolve_503_quando_service_token_nao_esta_configurado() -> None:
    fastapi_app.dependency_overrides[get_settings] = lambda: Settings(service_token="")
    sobrescreve_fonte(FakeFeatureSource(snapshot=snapshot_valido()))

    with TestClient(fastapi_app) as client:
        resposta = client.get(
            f"/api/ml/features/{CLIENT_ID}", headers={**TENANT_HEADER, **AUTH_HEADER}
        )

    fastapi_app.dependency_overrides.clear()

    assert resposta.status_code == 503
    assert FakeFeatureSource.chamadas == []


def test_sem_credencial_nao_revela_nada_sobre_tenant_ausente(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(FakeFeatureSource(snapshot=snapshot_valido()))

    resposta = client_autenticado.get(f"/api/ml/features/{CLIENT_ID}")

    assert resposta.status_code == 401
    assert "tenant" not in resposta.text.lower()


def test_tenant_id_recebido_no_header_e_o_que_chega_ao_gateway(
    client_autenticado: TestClient,
) -> None:
    fonte = FakeFeatureSource(snapshot=snapshot_valido(tenant_id="clinica-especifica-42"))
    sobrescreve_fonte(fonte)

    resposta = client_autenticado.get(
        f"/api/ml/features/{CLIENT_ID}",
        headers={"X-Tenant-Id": "clinica-especifica-42", **AUTH_HEADER},
    )

    assert resposta.status_code == 200
    assert FakeFeatureSource.chamadas == [("clinica-especifica-42", CLIENT_ID)]


def test_get_feature_source_devolve_gateway_ligado_ao_cliente_do_lifespan() -> None:
    with TestClient(fastapi_app) as client:
        request = Request({"type": "http", "app": client.app, "headers": []})

        source = asyncio.run(get_feature_source(request, Settings(service_token=SERVICE_TOKEN)))

    assert isinstance(source, HttpFeatureStoreGateway)
    assert source._client is fastapi_app.state.http_client


@pytest.fixture
def http_client_do_lifespan_restaurado() -> Iterator[None]:
    yield
    with TestClient(fastapi_app):
        pass


def test_get_feature_source_levanta_runtime_error_sem_http_client_no_lifespan(
    http_client_do_lifespan_restaurado: None,
) -> None:
    with TestClient(fastapi_app, raise_server_exceptions=False) as client:
        del fastapi_app.state.http_client
        fastapi_app.dependency_overrides[get_settings] = lambda: Settings(
            service_token=SERVICE_TOKEN
        )

        resposta = client.get(
            f"/api/ml/features/{CLIENT_ID}", headers={**TENANT_HEADER, **AUTH_HEADER}
        )

        fastapi_app.dependency_overrides.clear()

    assert resposta.status_code == 500


def test_feature_date_no_futuro_responde_400_sem_chamar_a_fonte(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(FakeFeatureSource(snapshot=snapshot_valido()))
    amanha = date.today() + timedelta(days=1)

    resposta = client_autenticado.get(
        f"/api/ml/features/{CLIENT_ID}",
        params={"feature_date": amanha.isoformat()},
        headers={**TENANT_HEADER, **AUTH_HEADER},
    )

    assert resposta.status_code == 400
    assert FakeFeatureSource.chamadas == []


def test_snapshot_posterior_ao_corte_pedido_responde_502(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(FakeFeatureSource(snapshot=snapshot_valido()))

    resposta = client_autenticado.get(
        f"/api/ml/features/{CLIENT_ID}",
        params={"feature_date": "2026-08-01"},
        headers={**TENANT_HEADER, **AUTH_HEADER},
    )

    assert resposta.status_code == 502


def test_snapshot_de_outra_clinica_ou_paciente_responde_502_sem_expor_identificadores(
    client_autenticado: TestClient,
) -> None:
    sobrescreve_fonte(
        FakeFeatureSource(
            snapshot=snapshot_valido(tenant_id="outra-clinica", client_id="outra-paciente")
        )
    )

    resposta = client_autenticado.get(
        f"/api/ml/features/{CLIENT_ID}", headers={**TENANT_HEADER, **AUTH_HEADER}
    )

    assert resposta.status_code == 502
    corpo = resposta.json()
    assert corpo["detail"] == "Feature store devolveu dado que não corresponde ao pedido."
    assert "outra-clinica" not in resposta.text
    assert "outra-paciente" not in resposta.text


@pytest.mark.parametrize("feature_date_invalido", ["ontem", "2026-13-40"])
def test_feature_date_com_formato_invalido_responde_422(
    client_autenticado: TestClient, feature_date_invalido: str
) -> None:
    sobrescreve_fonte(FakeFeatureSource(snapshot=snapshot_valido()))

    resposta = client_autenticado.get(
        f"/api/ml/features/{CLIENT_ID}",
        params={"feature_date": feature_date_invalido},
        headers={**TENANT_HEADER, **AUTH_HEADER},
    )

    assert resposta.status_code == 422
