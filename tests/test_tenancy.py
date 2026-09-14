import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.core.tenancy import TENANT_HEADER, require_tenant_id


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()

    @app.get("/protegido")
    async def protegido(tenant_id: str = Depends(require_tenant_id)) -> dict[str, str]:
        return {"tenant_id": tenant_id}

    return TestClient(app)


def test_rejeita_requisicao_sem_tenant(client: TestClient) -> None:
    assert client.get("/protegido").status_code == 400


def test_aceita_requisicao_com_tenant(client: TestClient) -> None:
    response = client.get("/protegido", headers={TENANT_HEADER: "clinica-42"})

    assert response.status_code == 200
    assert response.json() == {"tenant_id": "clinica-42"}
