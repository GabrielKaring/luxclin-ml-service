from fastapi import APIRouter, Depends

from app.core.config import Settings, get_settings
from app.models.health import HealthStatus
from app.services.health_service import build_health_status

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthStatus)
async def health(settings: Settings = Depends(get_settings)) -> HealthStatus:
    return build_health_status(settings)
