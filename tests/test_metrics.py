import pytest
from fastapi.testclient import TestClient

from app.services import metrics_service
from tests.conftest import ClienteComToken

TOKEN = "token-de-teste-metrics"  # noqa: S105
AUTH_HEADER = {"Authorization": f"Bearer {TOKEN}"}


@pytest.fixture
def client(client_com_service_token: ClienteComToken) -> TestClient:
    return client_com_service_token(TOKEN)


def test_metrics_retorna_200_com_metadados_das_settings(client: TestClient) -> None:
    response = client.get("/metrics", headers=AUTH_HEADER)

    assert response.status_code == 200
    body = response.json()
    assert body["service"] == "luxclin-ml-service"
    assert body["version"]
    assert body["environment"]


def test_corpo_da_resposta_traz_apenas_os_quatro_campos_esperados(client: TestClient) -> None:
    body = client.get("/metrics", headers=AUTH_HEADER).json()

    assert set(body.keys()) == {"service", "version", "environment", "uptime_seconds"}


def test_uptime_seconds_e_float_nao_negativo(client: TestClient) -> None:
    uptime = client.get("/metrics", headers=AUTH_HEADER).json()["uptime_seconds"]

    assert isinstance(uptime, float)
    assert uptime >= 0


def test_uptime_seconds_cresce_entre_chamadas_consecutivas(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(metrics_service, "_started_at", metrics_service._started_at - 5)

    primeira = client.get("/metrics", headers=AUTH_HEADER).json()["uptime_seconds"]
    segunda = client.get("/metrics", headers=AUTH_HEADER).json()["uptime_seconds"]

    assert segunda > primeira


def test_metrics_responde_200_sem_header_de_tenant(client: TestClient) -> None:
    response = client.get("/metrics", headers=AUTH_HEADER)

    assert response.status_code == 200
