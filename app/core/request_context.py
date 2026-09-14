import logging
import re
from contextvars import ContextVar, Token

REQUEST_ID_HEADER = "X-Request-Id"

# Sem âncoras, porque a checagem é `fullmatch`: com `^...$`, o `$` casaria
# também logo antes de um "\n" final e deixaria passar valor com quebra de linha.
_SAFE_CONTEXT_VALUE = re.compile(r"[A-Za-z0-9._-]{1,64}")

_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)
_tenant_id: ContextVar[str | None] = ContextVar("tenant_id", default=None)


RequestContextTokens = tuple[Token[str | None], Token[str | None]]


def sanitize_context_value(value: str | None) -> str | None:
    """Devolve o valor recebido quando ele é seguro para logar, ou `None`."""
    if value is None or not _SAFE_CONTEXT_VALUE.fullmatch(value):
        return None
    return value


def get_request_id() -> str | None:
    """Id da requisição em curso. Somente observabilidade."""
    return _request_id.get()


def _get_tenant_id() -> str | None:
    """Tenant da requisição em curso, para o log e nada mais.

    Deliberadamente privada. O valor vem do header cru, sem passar por
    `require_tenant_id`, e existe até numa requisição que a dependência vai
    rejeitar: quem decidisse acesso por ele faria uma clínica ler o dado de
    outra. Mantendo a função privada, não há API pública a usar errado, e
    autorização continua sendo `require_tenant_id` e só ela.
    """
    return _tenant_id.get()


def bind_request_context(request_id: str, tenant_id: str | None) -> RequestContextTokens:
    """Publica o contexto da requisição e devolve o que desfaz a publicação."""
    return _request_id.set(request_id), _tenant_id.set(tenant_id)


def reset_request_context(tokens: RequestContextTokens) -> None:
    """Desfaz a publicação, para que o contexto não vaze de uma requisição para a seguinte."""
    request_token, tenant_token = tokens
    _request_id.reset(request_token)
    _tenant_id.reset(tenant_token)


class RequestContextFilter(logging.Filter):
    """Injeta o contexto da requisição em todo registro que passar pelo handler.

    Sem isto, `request_id` e `tenant_id` só apareceriam onde alguém lembrasse de
    passar `extra=`, e o log do uvicorn (que ninguém instrumenta) nunca os teria.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        for field, value in (
            ("request_id", get_request_id()),
            ("tenant_id", _get_tenant_id()),
        ):
            if getattr(record, field, None) is None and value is not None:
                setattr(record, field, value)
        return True
