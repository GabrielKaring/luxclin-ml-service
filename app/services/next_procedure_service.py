import logging
import math
from datetime import date
from typing import Protocol

from app.core.config import Settings
from app.models.next_procedure import (
    NextProcedureRule,
    ProcedureRules,
    ProcedureSequenceSnapshot,
    ProcedureTransition,
)
from app.models.propensity import PropensityEvidence
from app.services.feature_service import reject_future_date, require_honored_date
from app.services.propensity_service import (
    AggregateIdentityMismatchError,
    cohort_phrase,
    configured_band,
)

logger = logging.getLogger(__name__)

MODEL_VERSION = "age-band-sequence-0.1.0"


class ProcedureSequenceNotFoundError(RuntimeError):
    """A clínica não tem sequência para o procedimento, nem na faixa nem no geral."""


class NextProcedureSource(Protocol):
    """O que esta camada precisa da fonte para montar as sequências de um procedimento."""

    async def fetch_procedure_sequences(
        self,
        *,
        tenant_id: str,
        procedure_id: str,
        age_band: str | None,
        feature_date: date | None,
    ) -> ProcedureSequenceSnapshot | None: ...


async def get_procedure_rules(
    source: NextProcedureSource,
    settings: Settings,
    tenant_id: str,
    procedure_id: str,
    age_band: str,
    feature_date: date | None = None,
) -> ProcedureRules:
    """Devolve o que as pacientes da faixa fazem depois do procedimento, recaindo no geral."""
    reject_future_date(feature_date)
    band = configured_band(age_band, settings.age_bands)
    aggregate, served_band = await _cohort_for(
        source,
        settings,
        tenant_id=tenant_id,
        procedure_id=procedure_id,
        age_band=band.label,
        feature_date=feature_date,
    )
    if aggregate is None:
        raise ProcedureSequenceNotFoundError("A clínica não tem sequência para esse procedimento.")
    require_honored_date(aggregate.feature_date, feature_date)
    _log_identity(aggregate.feature_version, aggregate.feature_date)
    disclosed = aggregate.cohort_size >= settings.propensity_min_disclosure_sample
    return ProcedureRules(
        procedure_id=aggregate.procedure_id,
        procedure_name=aggregate.procedure_name,
        age_band=served_band,
        feature_date=aggregate.feature_date,
        feature_version=aggregate.feature_version,
        model_version=MODEL_VERSION,
        horizon_days=aggregate.horizon_days,
        cohort_size=aggregate.cohort_size if disclosed else None,
        low_confidence=served_band is None,
        rules=build_rules(
            aggregate,
            age_band=served_band,
            min_support=settings.next_procedure_min_support,
            min_disclosure_sample=settings.propensity_min_disclosure_sample,
        ),
    )


async def _cohort_for(
    source: NextProcedureSource,
    settings: Settings,
    *,
    tenant_id: str,
    procedure_id: str,
    age_band: str | None,
    feature_date: date | None,
) -> tuple[ProcedureSequenceSnapshot | None, str | None]:
    """Serve a faixa quando a coorte dela alcança o piso de robustez, e o geral quando não."""
    if age_band is not None:
        aggregate = await _fetch(
            source,
            tenant_id=tenant_id,
            procedure_id=procedure_id,
            age_band=age_band,
            feature_date=feature_date,
        )
        if aggregate is not None and aggregate.cohort_size >= settings.next_procedure_min_support:
            return aggregate, age_band
    general = await _fetch(
        source,
        tenant_id=tenant_id,
        procedure_id=procedure_id,
        age_band=None,
        feature_date=feature_date,
    )
    return general, None


async def _fetch(
    source: NextProcedureSource,
    *,
    tenant_id: str,
    procedure_id: str,
    age_band: str | None,
    feature_date: date | None,
) -> ProcedureSequenceSnapshot | None:
    """Busca as sequências e confere a identidade delas antes de deixá-las entrar na regra."""
    aggregate = await source.fetch_procedure_sequences(
        tenant_id=tenant_id,
        procedure_id=procedure_id,
        age_band=age_band,
        feature_date=feature_date,
    )
    if aggregate is not None:
        _require_matching_sequences(
            aggregate, tenant_id=tenant_id, procedure_id=procedure_id, age_band=age_band
        )
    return aggregate


def build_rules(
    aggregate: ProcedureSequenceSnapshot,
    *,
    age_band: str | None,
    min_support: int,
    min_disclosure_sample: int,
) -> list[NextProcedureRule]:
    """Transforma as contagens da coorte em regras, ordenadas pela confiança.

    Coorte abaixo do piso de divulgação não sai de forma alguma, e par abaixo de qualquer um dos
    dois pisos também não: a `confidence` é `k/n` em ponto flutuante, e dela se recupera a célula.
    """
    if aggregate.cohort_size < min_disclosure_sample:
        return []
    floor = max(min_support, min_disclosure_sample)
    rules = [
        _rule_for(
            transition, aggregate, age_band=age_band, min_disclosure_sample=min_disclosure_sample
        )
        for transition in aggregate.next_procedures
        if transition.patients_count >= floor
    ]
    return sorted(rules, key=lambda rule: (-rule.confidence, rule.procedure_id))


def _rule_for(
    transition: ProcedureTransition,
    aggregate: ProcedureSequenceSnapshot,
    *,
    age_band: str | None,
    min_disclosure_sample: int,
) -> NextProcedureRule:
    confidence = transition.patients_count / aggregate.cohort_size
    return NextProcedureRule(
        procedure_id=transition.procedure_id,
        procedure_name=transition.procedure_name,
        support_count=transition.patients_count,
        confidence=confidence,
        lift=_lift(confidence, transition, aggregate, min_disclosure_sample=min_disclosure_sample),
        days_p25=transition.days_p25,
        days_median=transition.days_median,
        days_p75=transition.days_p75,
        evidence=_evidence_for(transition, aggregate, confidence=confidence, age_band=age_band),
    )


def _lift(
    confidence: float,
    transition: ProcedureTransition,
    aggregate: ProcedureSequenceSnapshot,
    *,
    min_disclosure_sample: int,
) -> float | None:
    """Compara com a chance de qualquer paciente da faixa fazer Y, quando essa base se sustenta.

    Com `confidence` e `lift` na mesma resposta, `band_count / band_size` sai por divisão: base
    abaixo do piso de divulgação deixa o `lift` nulo pelo mesmo motivo que suprime a célula.
    """
    if transition.band_count == 0 or transition.band_count < min_disclosure_sample:
        return None
    return confidence / (transition.band_count / aggregate.band_size)


def _evidence_for(
    transition: ProcedureTransition,
    aggregate: ProcedureSequenceSnapshot,
    *,
    confidence: float,
    age_band: str | None,
) -> PropensityEvidence:
    """Explica a regra só com o agregado: tamanho da coorte, percentual e mediana dos dias."""
    share_percent = round(confidence * 100, 1)
    return PropensityEvidence(
        share_percent=share_percent,
        sample_size=aggregate.cohort_size,
        summary=(
            f"De {aggregate.cohort_size} pacientes {cohort_phrase(age_band)} que fizeram "
            f"{aggregate.procedure_name} nesta clínica, {share_percent:.1f}% fizeram "
            f"{transition.procedure_name} em cerca de {round_half_up(transition.days_median)} dias."
        ),
    )


def round_half_up(value: float) -> int:
    """Arredonda o meio para cima: o `round` do Python leva o meio ao par e mudaria o dia."""
    return math.floor(value + 0.5)


def _require_matching_sequences(
    aggregate: ProcedureSequenceSnapshot,
    *,
    tenant_id: str,
    procedure_id: str,
    age_band: str | None,
) -> None:
    """Confere que as sequências recebidas são da clínica, do procedimento e do recorte pedidos."""
    diverged = [
        field
        for field, requested, received in (
            ("tenant_id", tenant_id, aggregate.tenant_id),
            ("procedure_id", procedure_id, aggregate.procedure_id),
            ("age_band", age_band, aggregate.age_band),
        )
        if requested != received
    ]
    if diverged:
        logger.warning(
            "A fonte devolveu sequências que não correspondem ao pedido: %s.", ", ".join(diverged)
        )
        raise AggregateIdentityMismatchError(
            "A fonte devolveu agregado que não corresponde ao pedido."
        )


def _log_identity(feature_version: str, feature_date: date) -> None:
    """Registra os três eixos de identidade do resultado servido."""
    logger.info(
        "Próximo procedimento servido: model_version=%s feature_version=%s feature_date=%s.",
        MODEL_VERSION,
        feature_version,
        feature_date.isoformat(),
    )
