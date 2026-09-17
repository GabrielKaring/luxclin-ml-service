import logging
import math
from datetime import date
from typing import Protocol

from app.core.config import Settings
from app.models.features import FeatureSnapshot
from app.models.propensity import (
    MAX_PLAUSIBLE_AGE,
    AgeBand,
    AgeBandPropensity,
    AgeBandPropensitySnapshot,
    PatientPropensity,
    ProcedurePropensity,
    ProcedureShare,
)
from app.services.feature_service import (
    FeatureSource,
    reject_future_date,
    require_honored_date,
    require_matching_identity,
)

logger = logging.getLogger(__name__)

MODEL_VERSION = "age-band-popularity-0.1.0"
AGE_FEATURE = "age_years"


class AggregateIdentityMismatchError(RuntimeError):
    """A fonte devolveu agregado de outra clínica, de outra faixa ou de outra versão."""


class UnknownAgeBandError(RuntimeError):
    """A faixa pedida não está entre as configuradas em `ML_AGE_BANDS`."""


class AgeBandAggregateNotFoundError(RuntimeError):
    """A clínica não tem agregado para a faixa pedida."""


class PropensitySource(FeatureSource, Protocol):
    """O que esta camada precisa de uma fonte, além do snapshot que a de features já pede."""

    async def fetch_age_band_propensity(
        self, *, tenant_id: str, age_band: str | None, feature_date: date | None
    ) -> AgeBandPropensitySnapshot | None: ...


async def get_patient_propensity(
    source: PropensitySource,
    settings: Settings,
    tenant_id: str,
    client_id: str,
    feature_date: date | None = None,
) -> PatientPropensity:
    """Ranqueia os procedimentos de um paciente pela propensão da faixa etária dele."""
    reject_future_date(feature_date)
    snapshot = await source.fetch_snapshot(
        tenant_id=tenant_id, client_id=client_id, feature_date=feature_date
    )
    require_matching_identity(snapshot, tenant_id=tenant_id, client_id=client_id)
    require_honored_date(snapshot.feature_date, feature_date)
    age = _age_of(snapshot)
    band = _band_containing(age, settings.age_bands)
    aggregate, served_band = await _aggregate_for(
        source, settings, tenant_id=tenant_id, band=band, feature_date=feature_date
    )
    if aggregate is not None:
        _require_compatible_axes(snapshot, aggregate)
    _log_identity(snapshot.feature_version, snapshot.feature_date)
    return PatientPropensity(
        client_id=snapshot.client_id,
        feature_date=snapshot.feature_date,
        feature_version=snapshot.feature_version,
        model_version=MODEL_VERSION,
        age_band=served_band,
        missing_age=age is None,
        low_confidence=served_band is None,
        recommendations=rank_procedures(aggregate.procedures) if aggregate is not None else [],
    )


async def get_age_band_propensity(
    source: PropensitySource,
    settings: Settings,
    tenant_id: str,
    age_band: str,
    feature_date: date | None = None,
) -> AgeBandPropensity:
    """Ranqueia os procedimentos de uma faixa etária na clínica, sem recorte por paciente."""
    reject_future_date(feature_date)
    band = _configured_band(age_band, settings.age_bands)
    aggregate = await _fetch(
        source, tenant_id=tenant_id, age_band=band.label, feature_date=feature_date
    )
    if aggregate is None:
        raise AgeBandAggregateNotFoundError("A clínica não tem agregado para a faixa pedida.")
    require_honored_date(aggregate.feature_date, feature_date)
    _log_identity(aggregate.feature_version, aggregate.feature_date)
    return AgeBandPropensity(
        age_band=band.label,
        feature_date=aggregate.feature_date,
        feature_version=aggregate.feature_version,
        model_version=MODEL_VERSION,
        low_confidence=aggregate.sample_size < settings.propensity_min_sample,
        recommendations=rank_procedures(aggregate.procedures),
    )


def _configured_band(age_band: str, bands: list[AgeBand]) -> AgeBand:
    """Aceita só rótulo configurado: faixa livre viraria consulta que a fonte nunca conheceu."""
    match = next((band for band in bands if band.label == age_band), None)
    if match is None:
        raise UnknownAgeBandError("Faixa etária não configurada neste serviço.")
    return match


def rank_procedures(procedures: list[ProcedureShare]) -> list[ProcedurePropensity]:
    """Ordena por propensão, desempatando pelo identificador para o resultado ser reproduzível."""
    ordered = sorted(procedures, key=lambda item: (-item.share, item.procedure_id))
    return [
        ProcedurePropensity(
            procedure_id=item.procedure_id,
            procedure_name=item.procedure_name,
            propensity_score=item.share,
        )
        for item in ordered
    ]


async def _aggregate_for(
    source: PropensitySource,
    settings: Settings,
    *,
    tenant_id: str,
    band: AgeBand | None,
    feature_date: date | None,
) -> tuple[AgeBandPropensitySnapshot | None, str | None]:
    """Serve a faixa quando ela sustenta a recomendação, e recai no geral da clínica quando não."""
    if band is not None:
        aggregate = await _fetch(
            source, tenant_id=tenant_id, age_band=band.label, feature_date=feature_date
        )
        if aggregate is not None and aggregate.sample_size >= settings.propensity_min_sample:
            return aggregate, band.label
    baseline = await _fetch(source, tenant_id=tenant_id, age_band=None, feature_date=feature_date)
    if baseline is None:
        logger.warning("A clínica não tem agregado de propensão: a resposta vai sem recomendação.")
    return baseline, None


async def _fetch(
    source: PropensitySource, *, tenant_id: str, age_band: str | None, feature_date: date | None
) -> AgeBandPropensitySnapshot | None:
    """Busca um agregado e confere a identidade dele antes de deixá-lo entrar na regra."""
    aggregate = await source.fetch_age_band_propensity(
        tenant_id=tenant_id, age_band=age_band, feature_date=feature_date
    )
    if aggregate is not None:
        _require_matching_aggregate(aggregate, tenant_id=tenant_id, age_band=age_band)
    return aggregate


def _age_of(snapshot: FeatureSnapshot) -> float | None:
    """Lê a idade do snapshot, e não do vetor, que descarta os valores com histórico curto."""
    if AGE_FEATURE not in snapshot.values:
        logger.warning(
            "A fonte não expõe a feature %s: sem ela toda recomendação cai no geral da clínica.",
            AGE_FEATURE,
        )
        return None
    return snapshot.values[AGE_FEATURE]


def _band_containing(age: float | None, bands: list[AgeBand]) -> AgeBand | None:
    """Casa a idade em anos inteiros, porque as faixas são contíguas em inteiros, não em reais."""
    if age is None:
        return None
    if not math.isfinite(age) or not 0 <= age <= MAX_PLAUSIBLE_AGE:
        logger.warning(
            "A fonte devolveu %s fora da faixa possível: a recomendação cai no geral da clínica.",
            AGE_FEATURE,
        )
        return None
    years = int(age)
    return next(
        (
            band
            for band in bands
            if band.min_age <= years and (band.max_age is None or years <= band.max_age)
        ),
        None,
    )


def _require_matching_aggregate(
    aggregate: AgeBandPropensitySnapshot, *, tenant_id: str, age_band: str | None
) -> None:
    """Confere que o agregado recebido é da clínica e do recorte que foram pedidos."""
    _reject(
        [
            field
            for field, requested, received in (
                ("tenant_id", tenant_id, aggregate.tenant_id),
                ("age_band", age_band, aggregate.age_band),
            )
            if requested != received
        ]
    )


def _require_compatible_axes(
    snapshot: FeatureSnapshot, aggregate: AgeBandPropensitySnapshot
) -> None:
    """Recusa agregado de outra definição, ou posterior ao snapshot, que seria dado do futuro.

    A data servida é a do snapshot, a mais nova das duas: é ela que este teto prova ser o limite
    do que entrou no resultado, e é com ela que um replay devolve os mesmos dois insumos. O teto
    também dispensa conferir o corte pedido no agregado, que o snapshot já respeita.
    """
    diverged: list[str] = []
    if snapshot.feature_version != aggregate.feature_version:
        diverged.append("feature_version")
    if aggregate.feature_date > snapshot.feature_date:
        diverged.append("feature_date")
    _reject(diverged)


def _reject(diverged: list[str]) -> None:
    """Recusa nomeando o eixo que divergiu, sem escrever o valor que veio da fonte."""
    if diverged:
        logger.warning(
            "A fonte devolveu agregado que não corresponde ao pedido: %s.", ", ".join(diverged)
        )
        raise AggregateIdentityMismatchError(
            "A fonte devolveu agregado que não corresponde ao pedido."
        )


def _log_identity(feature_version: str, feature_date: date) -> None:
    """Registra os três eixos de identidade do resultado servido."""
    logger.info(
        "Propensão servida: model_version=%s feature_version=%s feature_date=%s.",
        MODEL_VERSION,
        feature_version,
        feature_date.isoformat(),
    )
