import hmac
import logging
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

BEARER_SCHEME = "bearer"


def log_service_token_status(settings: Settings) -> None:
    """Avisa, uma vez na subida, que a rota protegida está indisponível.

    O aviso mora aqui e não na dependência porque a condição é do processo, não
    da requisição: dentro da dependência, um coletor de métricas a cada quinze
    segundos viraria uma linha de erro a cada quinze segundos para dizer sempre
    a mesma coisa.
    """
    if not settings.service_token:
        logger.warning("ML_SERVICE_TOKEN não configurado: a rota protegida responderá 503.")


async def require_service_token(
    settings: Annotated[Settings, Depends(get_settings)],
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    """Exige o token de serviço no header `Authorization: Bearer <token>`.

    Vale para rota consumida por outro serviço, não por pessoa. Quando
    `ML_SERVICE_TOKEN` não está configurado, a rota é **negada** em vez de
    liberada: esquecer a variável em produção abriria o endpoint em silêncio, e
    esse é justamente o acidente que esta dependência existe para impedir.
    """
    expected = settings.service_token
    if not expected:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Autenticação de serviço não configurada.",
        )

    received = _bearer_value(authorization)
    if received is None:
        raise _invalid_credential("Credencial de serviço ausente.")
    if not hmac.compare_digest(received.encode("latin-1"), expected.encode("utf-8")):
        logger.warning("Credencial de serviço inválida.")
        raise _invalid_credential("Credencial de serviço inválida.")


def _bearer_value(authorization: str | None) -> str | None:
    """Extrai o token do header, ou `None` quando ele não é um Bearer utilizável.

    O nome do esquema é comparado sem caixa porque a RFC 6750 o define assim.
    """
    if authorization is None:
        return None
    scheme, _, value = authorization.partition(" ")
    if scheme.lower() != BEARER_SCHEME or not value:
        return None
    return value


def _invalid_credential(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )
