from app.core.config import Settings
from app.models.health import HealthStatus


def build_health_status(settings: Settings) -> HealthStatus:
    """Estado de saúde do serviço.

    Mantém apenas metadados do próprio processo — nenhum dado de paciente ou
    PII trafega por aqui.
    """
    return HealthStatus(
        status="ok",
        service=settings.app_name,
        version=settings.version,
        environment=settings.environment,
    )
