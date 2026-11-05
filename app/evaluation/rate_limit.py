import logging
from collections.abc import Awaitable, Callable
from datetime import date
from typing import Protocol, TypeVar

from app.gateways.feature_store import FeatureStoreRateLimitedError
from app.models.evaluation import EvaluationUnitsSnapshot
from app.models.features import FeatureSnapshot
from app.models.next_procedure import ProcedureSequenceSnapshot
from app.models.propensity import AgeBandPropensitySnapshot
from app.services.next_procedure_evaluation import EvaluationSource

logger = logging.getLogger(__name__)

DEFAULT_RETRY_AFTER_SECONDS = 60
MAX_RETRY_AFTER_SECONDS = 300
DEFAULT_MAX_RATE_LIMIT_RETRIES = 5

Sleep = Callable[[float], Awaitable[None]]

_ResultT = TypeVar("_ResultT")


class RateLimitRetriesExhaustedError(RuntimeError):
    """A feature store seguiu limitando a taxa depois de todas as novas tentativas da chamada."""

    def __init__(self, max_retries: int) -> None:
        super().__init__("Limite de taxa da feature store persistiu após as novas tentativas.")
        self.max_retries = max_retries


class RetryAfterAboveCeilingError(RuntimeError):
    """A feature store pediu uma espera maior que o teto, e esperar menos só traria outro 429."""

    def __init__(self, ceiling_seconds: int) -> None:
        super().__init__("Retry-After da feature store acima do teto de espera.")
        self.ceiling_seconds = ceiling_seconds


class EvaluationUnitsSource(Protocol):
    """A fonte que só entrega as unidades de avaliação de uma clínica num corte."""

    async def fetch_evaluation_units(
        self, *, tenant_id: str, feature_date: date
    ) -> EvaluationUnitsSnapshot: ...


def rate_limit_failure_reason(
    exc: RateLimitRetriesExhaustedError | RetryAfterAboveCeilingError,
) -> str:
    """Explica por que a chamada desistiu do limite de taxa, sem repetir o que a fonte devolveu."""
    if isinstance(exc, RetryAfterAboveCeilingError):
        return (
            "a feature store respondeu com o limite de taxa (429) e pediu para esperar mais que o "
            f"teto de {exc.ceiling_seconds} s."
        )
    if exc.max_retries == 0:
        return (
            "a feature store respondeu com o limite de taxa (429), e as novas tentativas estão "
            "desligadas por --rate-limit-retries 0."
        )
    retries = "1 nova tentativa" if exc.max_retries == 1 else f"{exc.max_retries} novas tentativas"
    return (
        "a feature store seguiu respondendo com o limite de taxa (429) depois de "
        f"{retries} da mesma chamada."
    )


class RateLimitRetryingUnitsSource:
    """Repete a busca de unidades que a feature store recusou pelo limite de taxa."""

    def __init__(self, source: EvaluationUnitsSource, *, max_retries: int, sleep: Sleep) -> None:
        self._source = source
        self._max_retries = max_retries
        self._sleep = sleep

    async def fetch_evaluation_units(
        self, *, tenant_id: str, feature_date: date
    ) -> EvaluationUnitsSnapshot:
        return await _retrying(
            tenant_id,
            lambda: self._source.fetch_evaluation_units(
                tenant_id=tenant_id, feature_date=feature_date
            ),
            max_retries=self._max_retries,
            sleep=self._sleep,
        )


class RateLimitRetryingSource:
    """Repete a chamada que a feature store recusou pelo limite de taxa, depois do Retry-After."""

    def __init__(self, source: EvaluationSource, *, max_retries: int, sleep: Sleep) -> None:
        self._source = source
        self._max_retries = max_retries
        self._sleep = sleep

    async def fetch_evaluation_units(
        self, *, tenant_id: str, feature_date: date
    ) -> EvaluationUnitsSnapshot:
        return await self._retrying(
            tenant_id,
            lambda: self._source.fetch_evaluation_units(
                tenant_id=tenant_id, feature_date=feature_date
            ),
        )

    async def fetch_snapshot(
        self, *, tenant_id: str, client_id: str, feature_date: date | None
    ) -> FeatureSnapshot:
        return await self._retrying(
            tenant_id,
            lambda: self._source.fetch_snapshot(
                tenant_id=tenant_id, client_id=client_id, feature_date=feature_date
            ),
        )

    async def fetch_procedure_sequences(
        self,
        *,
        tenant_id: str,
        procedure_id: str,
        age_band: str | None,
        feature_date: date | None,
    ) -> ProcedureSequenceSnapshot | None:
        return await self._retrying(
            tenant_id,
            lambda: self._source.fetch_procedure_sequences(
                tenant_id=tenant_id,
                procedure_id=procedure_id,
                age_band=age_band,
                feature_date=feature_date,
            ),
        )

    async def fetch_age_band_propensity(
        self, *, tenant_id: str, age_band: str | None, feature_date: date | None
    ) -> AgeBandPropensitySnapshot | None:
        return await self._retrying(
            tenant_id,
            lambda: self._source.fetch_age_band_propensity(
                tenant_id=tenant_id, age_band=age_band, feature_date=feature_date
            ),
        )

    async def _retrying(self, tenant_id: str, call: Callable[[], Awaitable[_ResultT]]) -> _ResultT:
        return await _retrying(tenant_id, call, max_retries=self._max_retries, sleep=self._sleep)


async def _retrying(
    tenant_id: str, call: Callable[[], Awaitable[_ResultT]], *, max_retries: int, sleep: Sleep
) -> _ResultT:
    """Chama de novo depois do Retry-After, até `max_retries` vezes e sem passar do teto."""
    retry = 0
    while True:
        try:
            return await call()
        except FeatureStoreRateLimitedError as exc:
            retry += 1
            if retry > max_retries:
                raise RateLimitRetriesExhaustedError(max_retries) from exc
            wait = _wait_seconds(exc)
            if wait > MAX_RETRY_AFTER_SECONDS:
                raise RetryAfterAboveCeilingError(MAX_RETRY_AFTER_SECONDS) from exc
            logger.warning(
                "Feature store limitou a taxa: aguardando %d s antes da nova tentativa %d de %d.",
                wait,
                retry,
                max_retries,
                extra={"tenant_id": tenant_id},
            )
            await sleep(wait)


def _wait_seconds(exc: FeatureStoreRateLimitedError) -> int:
    if exc.retry_after_seconds is None:
        return DEFAULT_RETRY_AFTER_SECONDS
    return exc.retry_after_seconds
