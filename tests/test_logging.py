import logging

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.logging import configure_logging
from app.core.request_context import bind_request_context, reset_request_context
from tests.conftest import CapturaDeLogger, ultima_linha_json


class Insserializavel:
    def __str__(self) -> str:
        return "insserializavel-em-json"


def test_registro_sem_contexto_nao_inclui_request_id_nem_tenant_id(
    fabrica_logger_json_capturado: CapturaDeLogger,
) -> None:
    logger, stream = fabrica_logger_json_capturado("teste.logging.sem_contexto")

    logger.info("mensagem sem contexto")

    payload = ultima_linha_json(stream.getvalue())
    assert "request_id" not in payload
    assert "tenant_id" not in payload


def test_campo_fora_da_allowlist_nao_aparece_no_log(
    fabrica_logger_json_capturado: CapturaDeLogger,
) -> None:
    logger, stream = fabrica_logger_json_capturado("teste.logging.allowlist")

    logger.info(
        "requisicao processada",
        extra={"request_id": "req-1", "tenant_id": "clinica-42", "cpf": "111.111.111-11"},
    )

    linha_bruta = stream.getvalue()
    payload = ultima_linha_json(linha_bruta)

    assert payload["request_id"] == "req-1"
    assert payload["tenant_id"] == "clinica-42"
    assert "cpf" not in payload
    assert "111.111.111-11" not in linha_bruta


def test_exc_info_inclui_campo_exception(
    fabrica_logger_json_capturado: CapturaDeLogger,
) -> None:
    logger, stream = fabrica_logger_json_capturado("teste.logging.exc_info")

    try:
        raise ValueError("falha proposital")
    except ValueError:
        logger.error("erro ao processar", exc_info=True)

    payload = ultima_linha_json(stream.getvalue())
    assert "exception" in payload
    assert "ValueError" in str(payload["exception"])


def test_valor_nao_serializavel_em_campo_de_contexto_nao_quebra_o_formato(
    fabrica_logger_json_capturado: CapturaDeLogger,
) -> None:
    logger, stream = fabrica_logger_json_capturado("teste.logging.nao_serializavel")

    logger.info("contexto com valor exotico", extra={"request_id": Insserializavel()})

    payload = ultima_linha_json(stream.getvalue())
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


def test_configure_logging_remove_handler_proprio_dos_loggers_do_uvicorn(
    loggers_uvicorn_restaurados: None,
) -> None:
    logger_acesso = logging.getLogger("uvicorn.access")
    logger_acesso.handlers = [logging.StreamHandler()]

    configure_logging(Settings(log_level="DEBUG"))

    assert logger_acesso.handlers == []
    assert logger_acesso.propagate is True
    assert logger_acesso.level == logging.DEBUG


def test_handler_instalado_por_configure_logging_injeta_request_id_e_tenant_id(
    loggers_uvicorn_restaurados: None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    configure_logging(Settings(log_level="INFO"))
    logger = logging.getLogger("teste.logging.wiring_configure_logging")

    tokens = bind_request_context("req-wiring-configure-logging", "tenant-wiring-configure-logging")
    try:
        logger.info("mensagem via handler real")
    finally:
        reset_request_context(tokens)

    saida = capsys.readouterr().out
    payload = ultima_linha_json(saida)
    assert payload["request_id"] == "req-wiring-configure-logging"
    assert payload["tenant_id"] == "tenant-wiring-configure-logging"
