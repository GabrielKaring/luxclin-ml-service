from typing import Annotated

import httpx
from fastapi import Depends, Request

from app.core.config import Settings, get_settings
from app.gateways.feature_store import HttpFeatureStoreGateway
from app.services.next_procedure_service import (
    NextProcedureSource,
    PatientNextProcedureSource,
)
from app.services.propensity_service import PropensitySource

_SATISFIES_PROPENSITY_SOURCE: type[PropensitySource] = HttpFeatureStoreGateway
_SATISFIES_NEXT_PROCEDURE_SOURCE: type[NextProcedureSource] = HttpFeatureStoreGateway
_SATISFIES_PATIENT_NEXT_PROCEDURE_SOURCE: type[PatientNextProcedureSource] = HttpFeatureStoreGateway


async def get_feature_store_gateway(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> HttpFeatureStoreGateway:
    """Entrega o gateway ligado ao cliente único do `lifespan`, que satisfaz todos os protocolos."""
    client: httpx.AsyncClient | None = getattr(request.app.state, "http_client", None)
    if client is None:
        raise RuntimeError(
            "Cliente HTTP ausente em app.state: a aplicação subiu sem o lifespan de app.main."
        )
    return HttpFeatureStoreGateway(settings, client=client)
