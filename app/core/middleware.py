import uuid

from starlette.datastructures import Headers, MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.request_context import (
    REQUEST_ID_HEADER,
    bind_request_context,
    reset_request_context,
    sanitize_context_value,
)
from app.core.tenancy import TENANT_HEADER


class RequestContextMiddleware:
    """Dá a cada requisição um `request_id` e publica o contexto para o log.

    É middleware ASGI puro, e não `BaseHTTPMiddleware`: aquele envolve a resposta
    num par de tasks para poder inspecioná-la, o que custa no streaming e complica
    o caminho de exceção, sem entregar nada que este caso precise. O contexto aqui
    é publicado antes de chamar o app e desfeito depois, e é só disso que o log
    precisa.

    O `tenant_id` publicado aqui vem do header cru e existe **apenas para
    observabilidade**. Quem autoriza é `require_tenant_id`.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        request_id = sanitize_context_value(headers.get(REQUEST_ID_HEADER)) or str(uuid.uuid4())
        tenant_id = sanitize_context_value(headers.get(TENANT_HEADER))

        tokens = bind_request_context(request_id, tenant_id)

        async def send_with_request_id(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message)[REQUEST_ID_HEADER] = request_id
            await send(message)

        try:
            await self.app(scope, receive, send_with_request_id)
        finally:
            reset_request_context(tokens)
