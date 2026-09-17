from typing import Annotated

import httpx
from fastapi import Depends, Request

from app.core.config import Settings, get_settings
from app.gateways.feature_store import HttpFeatureStoreGateway
from app.services.feature_service import FeatureSource
from app.services.propensity_service import PropensitySource

_SATISFIES_FEATURE_SOURCE: type[FeatureSource] = HttpFeatureStoreGateway
_SATISFIES_PROPENSITY_SOURCE: type[PropensitySource] = HttpFeatureStoreGateway


async def get_feature_store_gateway(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> HttpFeatureStoreGateway:
    """Entrega o gateway ligado ao cliente único do `lifespan`, que satisfaz os dois protocolos."""
    client: httpx.AsyncClient | None = getattr(request.app.state, "http_client", None)
    if client is None:
        raise RuntimeError(
            "Cliente HTTP ausente em app.state: a aplicação subiu sem o lifespan de app.main."
        )
    return HttpFeatureStoreGateway(settings, client=client)
