import hmac
import logging
from typing import Annotated

from fastapi import Depends, Header, HTTPException, status

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

BEARER_SCHEME = "bearer"


def log_service_token_status(settings: Settings) -> None:
    """Avisa, uma vez na subida, que a rota protegida está indisponível."""
    if not settings.service_token:
        logger.warning("ML_SERVICE_TOKEN não configurado: a rota protegida responderá 503.")


async def require_service_token(
    settings: Annotated[Settings, Depends(get_settings)],
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    """Exige o token de serviço no header `Authorization: Bearer <token>`."""
    accepted = settings.service_token
    if not accepted:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Autenticação de serviço não configurada.",
        )

    received = _bearer_value(authorization)
    if received is None:
        raise _invalid_credential("Credencial de serviço ausente.")
    if not _matches_any_token(received, accepted):
        logger.warning("Credencial de serviço inválida.")
        raise _invalid_credential("Credencial de serviço inválida.")


def _matches_any_token(received: str, accepted: list[str]) -> bool:
    """Diz se o token recebido é um dos aceitos.

    Percorre a lista inteira mesmo depois de encontrar o par: parar no acerto faria o tempo
    de resposta denunciar qual token bateu e quantos foram comparados até ele.
    """
    candidate = received.encode("latin-1")
    matched = False
    for token in accepted:
        matched |= hmac.compare_digest(candidate, token.encode("utf-8"))
    return matched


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
