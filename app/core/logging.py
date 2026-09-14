import json
import logging
import sys
from datetime import UTC, datetime

from app.core.config import Settings

# Allowlist, e não lista de bloqueio: um campo só chega ao log se estiver
# declarado aqui. Assim um `extra` esquecido em alguma chamada não vira
# vazamento de PII, que é o risco que a LGPD nos impõe neste serviço.
ALLOWED_CONTEXT_FIELDS = ("request_id", "tenant_id")


class JsonLogFormatter(logging.Formatter):
    """Formata cada registro como uma única linha JSON."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }

        for field in ALLOWED_CONTEXT_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)

        return json.dumps(payload, ensure_ascii=False, default=str)


def configure_logging(settings: Settings) -> None:
    """Instala o formato JSON no logger raiz e nos loggers do uvicorn.

    Os loggers do uvicorn têm handler próprio; sem limpá-los, cada linha sairia
    duas vezes, uma em JSON e outra no formato padrão dele.
    """
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLogFormatter())

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(settings.log_level)

    for name in ("uvicorn", "uvicorn.access", "uvicorn.error"):
        uvicorn_logger = logging.getLogger(name)
        uvicorn_logger.handlers = []
        uvicorn_logger.propagate = True
        # O uvicorn fixa esses loggers em INFO. Como o logger filtra antes de
        # propagar, sem esta linha um ML_LOG_LEVEL=DEBUG nunca veria o DEBUG dele.
        uvicorn_logger.setLevel(settings.log_level)
