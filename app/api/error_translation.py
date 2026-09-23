from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import HTTPException, status

from app.gateways.feature_store import (
    ClientNotFoundError,
    FeatureStoreTimeoutError,
    FeatureStoreUnavailableError,
    InvalidIdentifierError,
)
from app.services.cohort import AggregateIdentityMismatchError, UnknownAgeBandError
from app.services.feature_service import (
    FeatureDateNotHonoredError,
    FutureFeatureDateError,
    SnapshotIdentityMismatchError,
)
from app.services.next_procedure_service import ProcedureSequenceNotFoundError
from app.services.propensity_service import AgeBandAggregateNotFoundError

DOMAIN_ERROR_STATUS: dict[type[Exception], tuple[int, str]] = {
    FutureFeatureDateError: (
        status.HTTP_400_BAD_REQUEST,
        "feature_date não pode ser posterior a hoje.",
    ),
    InvalidIdentifierError: (
        status.HTTP_400_BAD_REQUEST,
        "Identificador inválido na requisição.",
    ),
    UnknownAgeBandError: (
        status.HTTP_400_BAD_REQUEST,
        "Faixa etária não configurada neste serviço.",
    ),
    AgeBandAggregateNotFoundError: (
        status.HTTP_404_NOT_FOUND,
        "Clínica sem agregado para essa faixa etária.",
    ),
    ProcedureSequenceNotFoundError: (
        status.HTTP_404_NOT_FOUND,
        "Clínica sem sequência para esse procedimento.",
    ),
    ClientNotFoundError: (
        status.HTTP_404_NOT_FOUND,
        "Cliente sem features nesta clínica.",
    ),
    FeatureDateNotHonoredError: (
        status.HTTP_502_BAD_GATEWAY,
        "Feature store não respeitou a data de corte pedida.",
    ),
    SnapshotIdentityMismatchError: (
        status.HTTP_502_BAD_GATEWAY,
        "Feature store devolveu dado que não corresponde ao pedido.",
    ),
    AggregateIdentityMismatchError: (
        status.HTTP_502_BAD_GATEWAY,
        "Feature store devolveu agregado que não corresponde ao pedido.",
    ),
    FeatureStoreTimeoutError: (
        status.HTTP_504_GATEWAY_TIMEOUT,
        "Feature store excedeu o tempo de espera.",
    ),
    FeatureStoreUnavailableError: (
        status.HTTP_502_BAD_GATEWAY,
        "Feature store indisponível.",
    ),
}


@contextmanager
def translate_domain_errors() -> Iterator[None]:
    """Traduz o erro de domínio no status que o ADR 0011 fixa, e deixa passar o que não é dele."""
    try:
        yield
    except Exception as exc:
        translated = _status_for(exc)
        if translated is None:
            raise
        status_code, detail = translated
        raise HTTPException(status_code=status_code, detail=detail) from exc


def _status_for(exc: Exception) -> tuple[int, str] | None:
    """Percorre o MRO para o tipo mais específico ganhar: timeout é um caso de indisponível."""
    return next(
        (
            DOMAIN_ERROR_STATUS[ancestor]
            for ancestor in type(exc).__mro__
            if ancestor in DOMAIN_ERROR_STATUS
        ),
        None,
    )
