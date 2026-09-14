from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.core.security import require_service_token
from app.models.metrics import ServiceMetrics
from app.services.metrics_service import build_service_metrics

router = APIRouter(tags=["metrics"], dependencies=[Depends(require_service_token)])


@router.get("/metrics", response_model=ServiceMetrics)
async def metrics(settings: Settings = Depends(get_settings)) -> ServiceMetrics:
    return build_service_metrics(settings)
