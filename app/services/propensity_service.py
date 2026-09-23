import logging
from datetime import date
from typing import Protocol

from app.core.config import Settings
from app.models.propensity import (
    AgeBand,
    AgeBandPropensity,
    AgeBandPropensitySnapshot,
    PatientPropensity,
    ProcedurePropensity,
    ProcedureShare,
    PropensityEvidence,
)
from app.services.cohort import (
    age_of,
    band_containing,
    cohort_phrase,
    configured_band,
    is_allowed_for,
    is_below_minimum_age,
    reject_diverged_aggregate,
    require_compatible_axes,
)
from app.services.feature_service import (
    FeatureSource,
    reject_future_date,
    require_honored_date,
    require_matching_identity,
)

logger = logging.getLogger(__name__)

MODEL_VERSION = "age-band-popularity-0.1.0"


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
    age = age_of(snapshot)
    below_minimum_age = is_below_minimum_age(age, settings.propensity_min_age)
    band = band_containing(age, settings.age_bands)
    aggregate: AgeBandPropensitySnapshot | None = None
    served_band: str | None = None
    if not below_minimum_age:
        aggregate, served_band = await _aggregate_for(
            source, settings, tenant_id=tenant_id, band=band, feature_date=feature_date
        )
    recommendations: list[ProcedurePropensity] = []
    if aggregate is not None:
        require_compatible_axes(
            snapshot,
            feature_version=aggregate.feature_version,
            feature_date=aggregate.feature_date,
        )
        procedures = aggregate.procedures
        if settings.propensity_clinical_filter_enabled:
            procedures = [item for item in procedures if is_allowed_for(band, item)]
        recommendations = rank_procedures(
            procedures,
            age_band=served_band,
            sample_size=aggregate.sample_size,
            min_disclosure_sample=settings.propensity_min_disclosure_sample,
        )
    _log_identity(snapshot.feature_version, snapshot.feature_date)
    return PatientPropensity(
        client_id=snapshot.client_id,
        feature_date=snapshot.feature_date,
        feature_version=snapshot.feature_version,
        model_version=MODEL_VERSION,
        age_band=served_band,
        missing_age=age is None,
        below_minimum_age=below_minimum_age,
        low_confidence=not below_minimum_age and served_band is None,
        recommendations=recommendations,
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
    band = configured_band(age_band, settings.age_bands)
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
        recommendations=rank_procedures(
            aggregate.procedures,
            age_band=band.label,
            sample_size=aggregate.sample_size,
            min_disclosure_sample=settings.propensity_min_disclosure_sample,
        ),
    )


def rank_procedures(
    procedures: list[ProcedureShare],
    *,
    age_band: str | None,
    sample_size: int,
    min_disclosure_sample: int,
) -> list[ProcedurePropensity]:
    """Ordena por propensão, desempatando pelo identificador para o resultado ser reproduzível.

    Célula abaixo do piso de divulgação não sai de forma alguma. Suprimir só a evidência não
    bastaria: o `propensity_score` é o mesmo `share`, e de `k/n` em ponto flutuante se recupera o
    `n` por fração contínua, então o número reconstruído diria o que a frase omitida dizia.
    """
    if sample_size < min_disclosure_sample:
        return []
    ordered = sorted(procedures, key=lambda item: (-item.share, item.procedure_id))
    return [
        ProcedurePropensity(
            procedure_id=item.procedure_id,
            procedure_name=item.procedure_name,
            propensity_score=item.share,
            evidence=_evidence_for(item, age_band=age_band, sample_size=sample_size),
        )
        for item in ordered
    ]


def _evidence_for(
    procedure: ProcedureShare, *, age_band: str | None, sample_size: int
) -> PropensityEvidence:
    """Explica a recomendação só com o agregado: percentual, recorte e tamanho da amostra."""
    share_percent = round(procedure.share * 100, 1)
    return PropensityEvidence(
        share_percent=share_percent,
        sample_size=sample_size,
        summary=(
            f"{share_percent:.1f}% das {sample_size} pacientes "
            f"{cohort_phrase(age_band)} nesta clínica realizaram {procedure.procedure_name}."
        ),
    )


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


def _require_matching_aggregate(
    aggregate: AgeBandPropensitySnapshot, *, tenant_id: str, age_band: str | None
) -> None:
    """Confere que o agregado recebido é da clínica e do recorte que foram pedidos."""
    reject_diverged_aggregate(
        [
            field
            for field, requested, received in (
                ("tenant_id", tenant_id, aggregate.tenant_id),
                ("age_band", age_band, aggregate.age_band),
            )
            if requested != received
        ]
    )


def _log_identity(feature_version: str, feature_date: date) -> None:
    """Registra os três eixos de identidade do resultado servido."""
    logger.info(
        "Propensão servida: model_version=%s feature_version=%s feature_date=%s.",
        MODEL_VERSION,
        feature_version,
        feature_date.isoformat(),
    )
