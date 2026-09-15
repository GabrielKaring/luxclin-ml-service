import time

from app.core.config import Settings
from app.models.metrics import ServiceMetrics

_started_at = time.monotonic()


def build_service_metrics(settings: Settings) -> ServiceMetrics:
    """Métricas do processo, para o coletor de monitoramento."""
    return ServiceMetrics(
        service=settings.app_name,
        version=settings.version,
        environment=settings.environment,
        uptime_seconds=round(time.monotonic() - _started_at, 3),
    )
