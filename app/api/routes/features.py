from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencies import get_feature_store_gateway
from app.api.error_translation import translate_domain_errors
from app.core.config import Settings, get_settings
from app.core.security import require_service_token
from app.core.tenancy import require_tenant_id
from app.models.features import FeatureVector
from app.services.feature_service import FeatureSource, get_feature_vector

router = APIRouter(
    prefix="/api/ml",
    tags=["features"],
    dependencies=[Depends(require_service_token)],
)


ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_400_BAD_REQUEST: {
        "description": (
            "Header `X-Tenant-Id` ausente, identificador fora de forma, "
            "ou `feature_date` posterior a hoje."
        )
    },
    status.HTTP_401_UNAUTHORIZED: {"description": "Credencial de serviço ausente ou inválida."},
    status.HTTP_404_NOT_FOUND: {"description": "Cliente sem features nesta clínica."},
    status.HTTP_502_BAD_GATEWAY: {
        "description": (
            "Feature store falhou, respondeu fora do contrato, ignorou a data de corte pedida, "
            "ou devolveu snapshot que não corresponde ao pedido."
        )
    },
    status.HTTP_503_SERVICE_UNAVAILABLE: {
        "description": "`ML_SERVICE_TOKEN` não configurado no serviço."
    },
    status.HTTP_504_GATEWAY_TIMEOUT: {"description": "Feature store excedeu o tempo de espera."},
}


@router.get("/features/{client_id}", response_model=FeatureVector, responses=ERROR_RESPONSES)
async def read_features(
    client_id: str,
    tenant_id: Annotated[str, Depends(require_tenant_id)],
    source: Annotated[FeatureSource, Depends(get_feature_store_gateway)],
    settings: Annotated[Settings, Depends(get_settings)],
    feature_date: Annotated[
        date | None,
        Query(description="Data de corte do snapshot. Omitida, devolve o vigente."),
    ] = None,
) -> FeatureVector:
    with translate_domain_errors():
        return await get_feature_vector(
            source=source,
            settings=settings,
            tenant_id=tenant_id,
            client_id=client_id,
            feature_date=feature_date,
        )
