import logging

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import Settings
from app.core.request_context import get_request_id

logger = logging.getLogger(__name__)

GENERIC_ERROR_DETAIL = "Erro interno no serviço."


class ErrorHandlingMiddleware:
    """Converte exceção não tratada em `500` sem vazar o interior do serviço.

    Fica **dentro** do `RequestContextMiddleware` de propósito: o contexto ainda
    está publicado quando a exceção chega aqui, então o `request_id` entra no log
    e no corpo, e a resposta ainda sobe pelo middleware de contexto, que escreve
    o header. Tratar isso mais acima, onde o Starlette responde o `500` padrão,
    pegaria o contexto já desfeito.
    """

    def __init__(self, app: ASGIApp, settings: Settings) -> None:
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        response_started = False

        async def send_tracking_start(message: Message) -> None:
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, send_tracking_start)
        except Exception as exc:
            logger.exception("Erro não tratado ao processar a requisição.")
            if response_started:
                raise
            await self._error_response(exc)(scope, receive, send)

    def _error_response(self, exc: Exception) -> JSONResponse:
        content: dict[str, str | None] = {
            "detail": GENERIC_ERROR_DETAIL,
            "request_id": get_request_id(),
        }
        if self.settings.environment == "local":
            content["error"] = repr(exc)
        return JSONResponse(status_code=500, content=content)
