from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencies import get_feature_store_gateway
from app.api.error_translation import translate_domain_errors
from app.core.config import Settings, get_settings
from app.core.security import require_service_token
from app.core.tenancy import require_tenant_id
from app.models.propensity import AgeBandPropensity, PatientPropensity
from app.services.propensity_service import (
    PropensitySource,
    get_age_band_propensity,
    get_patient_propensity,
)

router = APIRouter(
    prefix="/api/ml",
    tags=["propensity"],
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
            "ou devolveu snapshot ou agregado que não corresponde ao pedido."
        )
    },
    status.HTTP_503_SERVICE_UNAVAILABLE: {
        "description": "`ML_SERVICE_TOKEN` não configurado no serviço."
    },
    status.HTTP_504_GATEWAY_TIMEOUT: {"description": "Feature store excedeu o tempo de espera."},
}


AGE_BAND_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = ERROR_RESPONSES | {
    status.HTTP_400_BAD_REQUEST: {
        "description": (
            "Header `X-Tenant-Id` ausente ou fora de forma, faixa etária fora de `ML_AGE_BANDS`, "
            "ou `feature_date` posterior a hoje."
        )
    },
    status.HTTP_404_NOT_FOUND: {"description": "Clínica sem agregado para essa faixa etária."},
}


@router.get(
    "/procedure-propensity/{client_id}",
    response_model=PatientPropensity,
    responses=ERROR_RESPONSES,
)
async def read_patient_propensity(
    client_id: str,
    tenant_id: Annotated[str, Depends(require_tenant_id)],
    source: Annotated[PropensitySource, Depends(get_feature_store_gateway)],
    settings: Annotated[Settings, Depends(get_settings)],
    feature_date: Annotated[
        date | None,
        Query(description="Data de corte do agregado. Omitida, devolve o vigente."),
    ] = None,
) -> PatientPropensity:
    with translate_domain_errors():
        return await get_patient_propensity(
            source=source,
            settings=settings,
            tenant_id=tenant_id,
            client_id=client_id,
            feature_date=feature_date,
        )


@router.get(
    "/procedure-propensity",
    response_model=AgeBandPropensity,
    responses=AGE_BAND_ERROR_RESPONSES,
)
async def read_age_band_propensity(
    age_band: Annotated[str, Query(description="Faixa etária configurada em `ML_AGE_BANDS`.")],
    tenant_id: Annotated[str, Depends(require_tenant_id)],
    source: Annotated[PropensitySource, Depends(get_feature_store_gateway)],
    settings: Annotated[Settings, Depends(get_settings)],
    feature_date: Annotated[
        date | None,
        Query(description="Data de corte do agregado. Omitida, devolve o vigente."),
    ] = None,
) -> AgeBandPropensity:
    with translate_domain_errors():
        return await get_age_band_propensity(
            source=source,
            settings=settings,
            tenant_id=tenant_id,
            age_band=age_band,
            feature_date=feature_date,
        )
