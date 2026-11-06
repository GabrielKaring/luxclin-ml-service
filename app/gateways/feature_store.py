import contextlib
import logging
import re
from collections.abc import AsyncIterator
from datetime import date
from typing import TypeVar
from urllib.parse import quote

import httpx
from pydantic import BaseModel

from app.core.config import Settings
from app.models.evaluation import EvaluationUnitsSnapshot
from app.models.features import FeatureSnapshot
from app.models.next_procedure import ProcedureSequenceSnapshot
from app.models.propensity import AGE_BAND_PATTERN, AgeBandPropensitySnapshot

logger = logging.getLogger(__name__)

FEATURE_STORE_TENANT_HEADER = "X-Tenant-Id"

_SAFE_IDENTIFIER = re.compile(r"(?!\.+$)[A-Za-z0-9._-]{1,64}")
_SAFE_AGE_BAND = re.compile(AGE_BAND_PATTERN)
_RETRY_AFTER_SECONDS = re.compile(r"[0-9]+")
_RETRY_AFTER_MAX_DIGITS = 9
_RETRY_AFTER_SATURATED_SECONDS = 999_999_999

_SnapshotT = TypeVar("_SnapshotT", bound=BaseModel)


def log_feature_store_token_status(settings: Settings) -> None:
    """Avisa, uma vez na subida, que a chamada de saída vai sem credencial."""
    if not settings.feature_store_token:
        logger.warning(
            "ML_FEATURE_STORE_TOKEN não configurado: a chamada à feature store sai sem credencial."
        )


class FeatureStoreError(RuntimeError):
    """Falha ao obter o snapshot de features."""


class FeatureStoreUnavailableError(FeatureStoreError):
    """A fonte não respondeu a tempo, ou respondeu algo que não é um snapshot."""


class FeatureStoreTimeoutError(FeatureStoreUnavailableError):
    """A fonte não respondeu dentro do teto de espera."""


class FeatureStoreRateLimitedError(FeatureStoreUnavailableError):
    """A fonte recusou a chamada pelo limite de taxa; o Retry-After vem em segundos, se veio.

    Um Retry-After com mais de nove dígitos significativos chega saturado em 999.999.999 s.
    """

    def __init__(self, retry_after_seconds: int | None) -> None:
        super().__init__("Feature store limitou a taxa de chamadas.")
        self.retry_after_seconds = retry_after_seconds


class ClientNotFoundError(FeatureStoreError):
    """A fonte não conhece esse cliente nesta clínica."""


class FeatureDateNotMaterializedError(FeatureStoreError):
    """A fonte não tem snapshot da clínica materializado nessa data de corte."""


class EvaluationRequestRejectedError(FeatureStoreError):
    """A fonte recusou o pedido de unidades: janela do desfecho aberta ou tenant inválido."""


class InvalidIdentifierError(FeatureStoreError):
    """Um valor recebido do pedido não tem a forma esperada."""


class HttpFeatureStoreGateway:
    """Acesso HTTP à feature store, o único ponto do repositório que a conhece."""

    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        self._settings = settings
        self._client = client

    async def fetch_snapshot(
        self, *, tenant_id: str, client_id: str, feature_date: date | None
    ) -> FeatureSnapshot:
        _require_identifier(tenant_id, "tenant_id")
        _require_identifier(client_id, "client_id")
        response = await self._request(
            self._snapshot_url(client_id), self._headers(tenant_id), self._params(feature_date)
        )
        if response.status_code == httpx.codes.NOT_FOUND:
            raise ClientNotFoundError("Cliente sem registro na feature store.")
        return self._to_model(response, FeatureSnapshot)

    async def fetch_age_band_propensity(
        self, *, tenant_id: str, age_band: str | None, feature_date: date | None
    ) -> AgeBandPropensitySnapshot | None:
        _require_identifier(tenant_id, "tenant_id")
        params = self._params(feature_date)
        if age_band is not None:
            _require_age_band(age_band)
            params |= {"age_band": age_band}
        response = await self._request(self._propensity_url(), self._headers(tenant_id), params)
        if response.status_code == httpx.codes.NOT_FOUND:
            return None
        return self._to_model(response, AgeBandPropensitySnapshot)

    async def fetch_procedure_sequences(
        self,
        *,
        tenant_id: str,
        procedure_id: str,
        age_band: str | None,
        feature_date: date | None,
    ) -> ProcedureSequenceSnapshot | None:
        _require_identifier(tenant_id, "tenant_id")
        _require_identifier(procedure_id, "procedure_id")
        params = self._params(feature_date) | {"procedure_id": procedure_id}
        if age_band is not None:
            _require_age_band(age_band)
            params |= {"age_band": age_band}
        response = await self._request(self._sequences_url(), self._headers(tenant_id), params)
        if response.status_code == httpx.codes.NOT_FOUND:
            return None
        return self._to_model(response, ProcedureSequenceSnapshot)

    async def fetch_evaluation_units(
        self, *, tenant_id: str, feature_date: date
    ) -> EvaluationUnitsSnapshot:
        _require_identifier(tenant_id, "tenant_id")
        response = await self._request(
            self._evaluation_units_url(), self._headers(tenant_id), self._params(feature_date)
        )
        if response.status_code == httpx.codes.NOT_FOUND:
            raise FeatureDateNotMaterializedError(
                "Feature store sem snapshot da clínica materializado nessa data."
            )
        if response.status_code == httpx.codes.UNPROCESSABLE_ENTITY:
            logger.warning("Feature store recusou o pedido de unidades de avaliação: status 422.")
            raise EvaluationRequestRejectedError(
                "Feature store recusou o pedido de unidades de avaliação."
            )
        return self._to_model(response, EvaluationUnitsSnapshot)

    async def _request(
        self, url: str, headers: dict[str, str], params: dict[str, str]
    ) -> httpx.Response:
        try:
            return await self._get(url, headers, params)
        except httpx.TimeoutException as exc:
            logger.warning("Feature store excedeu o tempo de espera.")
            raise FeatureStoreTimeoutError("Feature store excedeu o tempo de espera.") from exc
        except (httpx.HTTPError, httpx.InvalidURL, httpx.CookieConflict) as exc:
            logger.warning("Falha de transporte com a feature store: %s.", type(exc).__name__)
            raise FeatureStoreUnavailableError("Feature store indisponível.") from exc

    def _to_model(self, response: httpx.Response, model: type[_SnapshotT]) -> _SnapshotT:
        if response.is_error:
            logger.warning("Feature store respondeu com falha: status %s.", response.status_code)
            if response.status_code == httpx.codes.TOO_MANY_REQUESTS:
                raise FeatureStoreRateLimitedError(_retry_after_seconds(response))
            raise FeatureStoreUnavailableError("Feature store indisponível.")

        try:
            return model.model_validate(response.json())
        except ValueError:
            logger.warning("Resposta da feature store fora do contrato esperado.")
            raise FeatureStoreUnavailableError("Resposta da feature store inválida.") from None

    async def _get(
        self, url: str, headers: dict[str, str], params: dict[str, str]
    ) -> httpx.Response:
        timeout = self._settings.feature_store_timeout_seconds
        return await self._client.get(url, headers=headers, params=params, timeout=timeout)

    def _snapshot_url(self, client_id: str) -> str:
        base = self._settings.feature_store_url.rstrip("/")
        return f"{base}/clients/{quote(client_id, safe='')}"

    def _propensity_url(self) -> str:
        base = self._settings.feature_store_url.rstrip("/")
        return f"{base}/procedure-propensity"

    def _sequences_url(self) -> str:
        base = self._settings.feature_store_url.rstrip("/")
        return f"{base}/procedure-sequences"

    def _evaluation_units_url(self) -> str:
        base = self._settings.feature_store_url.rstrip("/")
        return f"{base}/evaluation-units"

    def _params(self, feature_date: date | None) -> dict[str, str]:
        if feature_date is None:
            return {}
        return {"feature_date": feature_date.isoformat()}

    def _headers(self, tenant_id: str) -> dict[str, str]:
        headers = {FEATURE_STORE_TENANT_HEADER: tenant_id}
        token = self._settings.feature_store_token
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers


def is_safe_identifier(value: str) -> bool:
    """Diz se o valor pode ir para a URL e para um nome de diretório sem escapar de onde deve."""
    return _SAFE_IDENTIFIER.fullmatch(value) is not None


@contextlib.asynccontextmanager
async def http_feature_store(settings: Settings) -> AsyncIterator[HttpFeatureStoreGateway]:
    """Abre um cliente HTTP para a execução inteira de um comando e entrega o gateway."""
    async with httpx.AsyncClient() as client:
        yield HttpFeatureStoreGateway(settings, client)


def _require_identifier(value: str, field: str) -> None:
    if not is_safe_identifier(value):
        raise InvalidIdentifierError(f"Valor inválido para {field}.")


def _retry_after_seconds(response: httpx.Response) -> int | None:
    raw = response.headers.get("Retry-After", "").strip()
    if not _RETRY_AFTER_SECONDS.fullmatch(raw):
        return None
    significant = raw.lstrip("0") or "0"
    if len(significant) > _RETRY_AFTER_MAX_DIGITS:
        return _RETRY_AFTER_SATURATED_SECONDS
    return int(significant)


def _require_age_band(value: str) -> None:
    if not _SAFE_AGE_BAND.fullmatch(value):
        raise InvalidIdentifierError("Valor inválido para age_band.")
