from app.core.config import Settings
from app.models.health import HealthStatus


def build_health_status(settings: Settings) -> HealthStatus:
    """Estado de saúde do serviço."""
    return HealthStatus(
        status="ok",
        service=settings.app_name,
        version=settings.version,
        environment=settings.environment,
    )
