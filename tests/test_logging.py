import io
import json
import logging
from collections.abc import Iterator

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.logging import JsonLogFormatter, configure_logging


class Insserializavel:
    def __str__(self) -> str:
        return "insserializavel-em-json"


@pytest.fixture
def logger_json() -> Iterator[tuple[logging.Logger, io.StringIO]]:
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonLogFormatter())

    logger = logging.getLogger("teste.logging.json")
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    logger.handlers = [handler]

    yield logger, stream

    logger.handlers = []


def _ultima_linha(stream: io.StringIO) -> dict[str, object]:
    linhas = [linha for linha in stream.getvalue().splitlines() if linha]
    return dict(json.loads(linhas[-1]))


def test_registro_sem_contexto_nao_inclui_request_id_nem_tenant_id(
    logger_json: tuple[logging.Logger, io.StringIO],
) -> None:
    logger, stream = logger_json

    logger.info("mensagem sem contexto")

    payload = _ultima_linha(stream)
    assert "request_id" not in payload
    assert "tenant_id" not in payload


def test_campo_fora_da_allowlist_nao_aparece_no_log(
    logger_json: tuple[logging.Logger, io.StringIO],
) -> None:
    logger, stream = logger_json

    logger.info(
        "requisicao processada",
        extra={"request_id": "req-1", "tenant_id": "clinica-42", "cpf": "111.111.111-11"},
    )

    linha_bruta = stream.getvalue()
    payload = _ultima_linha(stream)

    assert payload["request_id"] == "req-1"
    assert payload["tenant_id"] == "clinica-42"
    assert "cpf" not in payload
    assert "111.111.111-11" not in linha_bruta


def test_exc_info_inclui_campo_exception(
    logger_json: tuple[logging.Logger, io.StringIO],
) -> None:
    logger, stream = logger_json

    try:
        raise ValueError("falha proposital")
    except ValueError:
        logger.error("erro ao processar", exc_info=True)

    payload = _ultima_linha(stream)
    assert "exception" in payload
    assert "ValueError" in str(payload["exception"])


def test_valor_nao_serializavel_em_campo_de_contexto_nao_quebra_o_formato(
    logger_json: tuple[logging.Logger, io.StringIO],
) -> None:
    logger, stream = logger_json

    logger.info("contexto com valor exotico", extra={"request_id": Insserializavel()})

    payload = _ultima_linha(stream)
    assert payload["request_id"] == "insserializavel-em-json"


@pytest.mark.parametrize(
    ("valor_bruto", "esperado"),
    [("info", "INFO"), ("Debug", "DEBUG"), ("WARNING", "WARNING")],
)
def test_normaliza_log_level_para_caixa_alta(valor_bruto: str, esperado: str) -> None:
    settings = Settings(log_level=valor_bruto)  # type: ignore[arg-type]

    assert settings.log_level == esperado


def test_rejeita_log_level_invalido() -> None:
    with pytest.raises(ValidationError):
        Settings(log_level="verbose")  # type: ignore[arg-type]


@pytest.fixture
def loggers_uvicorn_restaurados() -> Iterator[None]:
    nomes = ("uvicorn", "uvicorn.access", "uvicorn.error")
    root = logging.getLogger()
    estado_root = (root.handlers[:], root.level)
    estado_uvicorn = {}
    for nome in nomes:
        logger = logging.getLogger(nome)
        estado_uvicorn[nome] = (logger.handlers[:], logger.propagate, logger.level)

    yield

    root.handlers, root.level = estado_root
    for nome, (handlers, propagate, level) in estado_uvicorn.items():
        logger = logging.getLogger(nome)
        logger.handlers = handlers
        logger.propagate = propagate
        logger.level = level


def test_configure_logging_remove_handler_proprio_dos_loggers_do_uvicorn(
    loggers_uvicorn_restaurados: None,
) -> None:
    logger_acesso = logging.getLogger("uvicorn.access")
    logger_acesso.handlers = [logging.StreamHandler()]

    configure_logging(Settings(log_level="DEBUG"))

    assert logger_acesso.handlers == []
    assert logger_acesso.propagate is True
    assert logger_acesso.level == logging.DEBUG
