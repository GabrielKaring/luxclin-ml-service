from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencies import get_feature_store_gateway, get_next_procedure_model
from app.api.error_translation import translate_domain_errors
from app.core.config import Settings, get_settings
from app.core.security import require_service_token
from app.core.tenancy import require_tenant_id
from app.models.next_procedure import PatientNextProcedure, ProcedureRules
from app.services.next_procedure_models import NextProcedureModel
from app.services.next_procedure_service import (
    NextProcedureSource,
    PatientNextProcedureSource,
    get_patient_next_procedure,
    get_procedure_rules,
)

router = APIRouter(
    prefix="/api/ml",
    tags=["next-procedure"],
    dependencies=[Depends(require_service_token)],
)

PROCEDURE_RULES_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    status.HTTP_400_BAD_REQUEST: {
        "description": (
            "Header `X-Tenant-Id` ausente ou fora de forma, `procedure_id` fora de forma, "
            "faixa etária fora de `ML_AGE_BANDS`, ou `feature_date` posterior a hoje."
        )
    },
    status.HTTP_401_UNAUTHORIZED: {"description": "Credencial de serviço ausente ou inválida."},
    status.HTTP_404_NOT_FOUND: {
        "description": "Clínica sem sequência para esse procedimento, nem na faixa nem no geral."
    },
    status.HTTP_502_BAD_GATEWAY: {
        "description": (
            "Feature store falhou, respondeu fora do contrato, ignorou a data de corte pedida, "
            "ou devolveu sequências que não correspondem ao pedido."
        )
    },
    status.HTTP_503_SERVICE_UNAVAILABLE: {
        "description": "`ML_SERVICE_TOKEN` não configurado no serviço."
    },
    status.HTTP_504_GATEWAY_TIMEOUT: {"description": "Feature store excedeu o tempo de espera."},
}

PATIENT_ERROR_RESPONSES: dict[int | str, dict[str, Any]] = PROCEDURE_RULES_ERROR_RESPONSES | {
    status.HTTP_400_BAD_REQUEST: {
        "description": (
            "Header `X-Tenant-Id` ausente, identificador fora de forma, "
            "ou `feature_date` posterior a hoje."
        )
    },
    status.HTTP_404_NOT_FOUND: {"description": "Cliente sem features nesta clínica."},
    status.HTTP_502_BAD_GATEWAY: {
        "description": (
            "Feature store falhou, respondeu fora do contrato, ignorou a data de corte pedida, "
            "ou devolveu snapshot ou sequências que não correspondem ao pedido ou ao snapshot."
        )
    },
}


@router.get(
    "/next-procedure",
    response_model=ProcedureRules,
    responses=PROCEDURE_RULES_ERROR_RESPONSES,
)
async def read_procedure_rules(
    procedure_id: Annotated[str, Query(description="Procedimento de partida das sequências.")],
    age_band: Annotated[str, Query(description="Faixa etária configurada em `ML_AGE_BANDS`.")],
    tenant_id: Annotated[str, Depends(require_tenant_id)],
    source: Annotated[NextProcedureSource, Depends(get_feature_store_gateway)],
    settings: Annotated[Settings, Depends(get_settings)],
    feature_date: Annotated[
        date | None,
        Query(description="Data de corte das sequências. Omitida, devolve a vigente."),
    ] = None,
) -> ProcedureRules:
    with translate_domain_errors():
        return await get_procedure_rules(
            source=source,
            settings=settings,
            tenant_id=tenant_id,
            procedure_id=procedure_id,
            age_band=age_band,
            feature_date=feature_date,
        )


@router.get(
    "/next-procedure/{client_id}",
    response_model=PatientNextProcedure,
    responses=PATIENT_ERROR_RESPONSES,
)
async def read_patient_next_procedure(
    client_id: str,
    tenant_id: Annotated[str, Depends(require_tenant_id)],
    source: Annotated[PatientNextProcedureSource, Depends(get_feature_store_gateway)],
    settings: Annotated[Settings, Depends(get_settings)],
    model: Annotated[NextProcedureModel, Depends(get_next_procedure_model)],
    feature_date: Annotated[
        date | None,
        Query(description="Data de corte do snapshot. Omitida, devolve o vigente."),
    ] = None,
) -> PatientNextProcedure:
    with translate_domain_errors():
        return await get_patient_next_procedure(
            source=source,
            settings=settings,
            tenant_id=tenant_id,
            client_id=client_id,
            feature_date=feature_date,
            model=model,
        )
