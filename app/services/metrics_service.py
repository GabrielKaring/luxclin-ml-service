import time

from app.core.config import Settings
from app.models.metrics import ServiceMetrics

_started_at = time.monotonic()


def build_service_metrics(settings: Settings) -> ServiceMetrics:
    """Métricas do processo, para o coletor de monitoramento.

    Só metadados e tempo de vida: nenhum dado de paciente e nenhum PII passa por
    aqui, como no `/health`. O relógio é o monotônico, porque ajuste de hora do
    sistema não pode fazer o uptime andar para trás, e a contagem começa no
    import do módulo, que é a subida do processo: contar do primeiro request
    mediria tempo desde o primeiro tráfego e devolveria quase zero num processo
    ocioso há horas.
    """
    return ServiceMetrics(
        service=settings.app_name,
        version=settings.version,
        environment=settings.environment,
        uptime_seconds=round(time.monotonic() - _started_at, 3),
    )
