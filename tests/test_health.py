from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_retorna_200() -> None:
    response = client.get("/health")

    assert response.status_code == 200


def test_health_retorna_metadados_do_servico() -> None:
    body = client.get("/health").json()

    assert body["status"] == "ok"
    assert body["service"] == "luxclin-ml-service"
    assert body["version"]
