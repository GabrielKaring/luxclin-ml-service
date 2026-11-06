from collections.abc import Mapping
from typing import Any, TypeVar

import sentry_sdk
from sentry_sdk.types import Breadcrumb, BreadcrumbHint, Event, Hint

from app.core.config import Settings
from app.core.logging import ALLOWED_CONTEXT_FIELDS

HEALTH_TRANSACTION = "/health"
HTTP_CLIENT_SPAN_OP = "http.client"
UNMATCHED_ROUTE_TRANSACTION = "<rota não casada>"
# Só o nome que o SDK tira do template da rota ou do nome do endpoint; com origem `url`, o nome é o
# path cru da requisição, com o `client_id` dentro.
TEMPLATED_TRANSACTION_SOURCES = ("route", "component")

_ContextValue = TypeVar("_ContextValue")


def configure_sentry(settings: Settings) -> None:
    """Liga o envio ao Sentry quando há DSN, com os filtros do serviço em todo evento."""
    if not settings.sentry_dsn:
        return
    sentry_sdk.init(
        dsn=settings.sentry_dsn,
        send_default_pii=False,
        environment=settings.environment,
        release=settings.release or None,
        traces_sample_rate=settings.traces_sample_rate,
        before_send=before_send,
        before_send_transaction=before_send_transaction,
        before_breadcrumb=before_breadcrumb,
    )


def before_send(event: Event, hint: Hint) -> Event | None:
    """Descarta o erro do `/health` e tira do evento o que pode carregar dado de paciente."""
    if event.get("transaction") == HEALTH_TRANSACTION:
        return None
    _scrub_event(event)
    return event


def before_send_transaction(event: Event, hint: Hint) -> Event | None:
    """Descarta a transação do `/health` e limpa a das outras rotas como um erro."""
    if event.get("transaction") == HEALTH_TRANSACTION:
        return None
    _scrub_event(event)
    _scrub_spans(event)
    return event


def before_breadcrumb(crumb: Breadcrumb, hint: BreadcrumbHint) -> Breadcrumb | None:
    """Mantém o breadcrumb sem o `data`, onde ficam a URL chamada e o contexto do log."""
    crumb.pop("data", None)
    return crumb


def _scrub_event(event: Event) -> None:
    """Remove a requisição e o usuário, e deixa tags e extra só com o contexto da allowlist.

    A `url` sai junto com o resto da requisição porque as rotas levam o `client_id` no path.
    """
    event.pop("request", None)
    event.pop("user", None)
    if "transaction" in event and not _is_templated_transaction(event):
        event["transaction"] = UNMATCHED_ROUTE_TRANSACTION
    if "tags" in event:
        event["tags"] = _allowed_context(event["tags"])
    if "extra" in event:
        event["extra"] = _allowed_context(event["extra"])
    for stacktrace in _stacktraces(event):
        for frame in stacktrace.get("frames") or []:
            frame.pop("vars", None)


def _is_templated_transaction(event: Event) -> bool:
    info = event.get("transaction_info")
    return isinstance(info, Mapping) and info.get("source") in TEMPLATED_TRANSACTION_SOURCES


def _allowed_context(values: Mapping[str, _ContextValue]) -> dict[str, _ContextValue]:
    return {field: values[field] for field in ALLOWED_CONTEXT_FIELDS if field in values}


def _stacktraces(event: Event) -> list[dict[str, Any]]:
    """Os stacktraces do evento: o de cada exceção, o de cada thread e o do próprio evento."""
    stacktraces: list[dict[str, Any]] = []
    for container in (event.get("exception"), event.get("threads")):
        for value in (container or {}).get("values") or []:
            if value.get("stacktrace"):
                stacktraces.append(value["stacktrace"])
    if event.get("stacktrace"):
        stacktraces.append(event["stacktrace"])
    return stacktraces


def _scrub_spans(event: Event) -> None:
    """Tira o `data` de cada span, e da chamada HTTP de saída deixa só o método e o destino.

    O path da feature store leva o `client_id`, e ele aparece na descrição e no `data` do span.
    """
    spans = event.get("spans")
    if not isinstance(spans, list):
        return
    for span in spans:
        data = span.pop("data", None)
        if span.get("op") == HTTP_CLIENT_SPAN_OP:
            span["description"] = _http_client_description(data)


def _http_client_description(data: object) -> str | None:
    """`GET http://host:porta`, sem credencial, path, query nem fragmento da URL chamada."""
    if not isinstance(data, dict):
        return None
    method = data.get("http.method")
    url = data.get("url")
    parts = [method] if isinstance(method, str) else []
    destination = _destination(url) if isinstance(url, str) else None
    if destination is not None:
        parts.append(destination)
    return " ".join(parts) or None


def _destination(url: str) -> str | None:
    """`scheme://host:porta` da URL, ou `None` quando ela não tem autoridade.

    O corte é por separador, e não pelo `urlsplit`: o SDK entrega a URL com a credencial trocada
    por `[Filtered]:[Filtered]@`, e o `urlsplit` lê o colchete como endereço IPv6 e levanta
    `ValueError`, o que faria o SDK descartar a transação inteira.
    """
    scheme, separator, rest = url.partition("://")
    if not separator:
        return None
    authority = rest
    for delimiter in ("/", "?", "#"):
        authority = authority.partition(delimiter)[0]
    host = authority.rpartition("@")[2]
    return f"{scheme}://{host}" if host else None
