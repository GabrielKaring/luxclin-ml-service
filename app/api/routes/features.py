from datetime import date
from typing import Annotated, Any

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.core.config import Settings, get_settings
from app.core.security import require_service_token
from app.core.tenancy import require_tenant_id
from app.gateways.feature_store import (
    ClientNotFoundError,
    FeatureStoreTimeoutError,
    FeatureStoreUnavailableError,
    HttpFeatureStoreGateway,
    InvalidIdentifierError,
)
from app.models.features import FeatureVector
from app.services.feature_service import (
    FeatureDateNotHonoredError,
    FeatureSource,
    FutureFeatureDateError,
    SnapshotIdentityMismatchError,
    get_feature_vector,
)

router = APIRouter(
    prefix="/api/ml",
    tags=["features"],
    dependencies=[Depends(require_service_token)],
)


async def get_feature_source(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> FeatureSource:
    """Entrega a fonte de features já ligada ao cliente HTTP da aplicação.

    O retorno anotado como `FeatureSource` é o que faz o `mypy` conferir que o
    gateway satisfaz o protocolo: sem herança, a conformidade só existe onde
    alguém declara o contrato.

    A ausência do cliente é erro, não caminho alternativo: o pool é
    infraestrutura do próprio processo, então faltar significa app montada sem
    o `lifespan`, e não uma fonte indisponível.
    """
    client: httpx.AsyncClient | None = getattr(request.app.state, "http_client", None)
    if client is None:
        raise RuntimeError(
            "Cliente HTTP ausente em app.state: a aplicação subiu sem o lifespan de app.main."
        )
    return HttpFeatureStoreGateway(settings, client=client)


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
    source: Annotated[FeatureSource, Depends(get_feature_source)],
    settings: Annotated[Settings, Depends(get_settings)],
    feature_date: Annotated[
        date | None,
        Query(description="Data de corte do snapshot. Omitida, devolve o vigente."),
    ] = None,
) -> FeatureVector:
    try:
        return await get_feature_vector(
            source=source,
            settings=settings,
            tenant_id=tenant_id,
            client_id=client_id,
            feature_date=feature_date,
        )
    except FutureFeatureDateError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="feature_date não pode ser posterior a hoje.",
        ) from exc
    except FeatureDateNotHonoredError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Feature store não respeitou a data de corte pedida.",
        ) from exc
    except SnapshotIdentityMismatchError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Feature store devolveu dado que não corresponde ao pedido.",
        ) from exc
    except ClientNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Cliente sem features nesta clínica.",
        ) from exc
    except InvalidIdentifierError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Identificador inválido na requisição.",
        ) from exc
    except FeatureStoreTimeoutError as exc:
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="Feature store excedeu o tempo de espera.",
        ) from exc
    except FeatureStoreUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Feature store indisponível.",
        ) from exc
