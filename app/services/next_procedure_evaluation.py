import logging
import math
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from app.core.config import Settings
from app.models.evaluation import (
    ClinicEvaluation,
    ClinicStatus,
    EvaluationUnit,
    EvaluationUnitsSnapshot,
    GateResult,
)
from app.models.features import FeatureSnapshot
from app.models.next_procedure import ProcedureSequenceSnapshot
from app.models.propensity import AgeBandPropensitySnapshot
from app.services import next_procedure_service, propensity_service
from app.services.next_procedure_service import NextProcedureSource, get_patient_next_procedure
from app.services.propensity_service import PropensitySource, get_patient_propensity

logger = logging.getLogger(__name__)

MIN_EVALUABLE_UNITS = 30
TOP_K = 3
GATE_PERCENTILE = 10
GATE_THRESHOLD = 1.3
BASELINE_PARITY = 1.0


class EvaluationIdentityMismatchError(RuntimeError):
    """A fonte devolveu unidades de outra clínica ou de outra data de corte."""


class EvaluationSource(NextProcedureSource, PropensitySource, Protocol):
    """A fonte das rotas do paciente, mais as unidades de avaliação de uma clínica."""

    async def fetch_evaluation_units(
        self, *, tenant_id: str, feature_date: date
    ) -> EvaluationUnitsSnapshot: ...


class _MemoizedAggregates:
    """Busca cada agregado uma vez por execução, guardando também a ausência dele."""

    def __init__(self, source: EvaluationSource) -> None:
        self._source = source
        self._sequences: dict[
            tuple[str, str, str | None, date | None], ProcedureSequenceSnapshot | None
        ] = {}
        self._propensity: dict[
            tuple[str, str | None, date | None], AgeBandPropensitySnapshot | None
        ] = {}

    async def fetch_procedure_sequences(
        self,
        *,
        tenant_id: str,
        procedure_id: str,
        age_band: str | None,
        feature_date: date | None,
    ) -> ProcedureSequenceSnapshot | None:
        key = (tenant_id, procedure_id, age_band, feature_date)
        if key not in self._sequences:
            self._sequences[key] = await self._source.fetch_procedure_sequences(
                tenant_id=tenant_id,
                procedure_id=procedure_id,
                age_band=age_band,
                feature_date=feature_date,
            )
        return self._sequences[key]

    async def fetch_age_band_propensity(
        self, *, tenant_id: str, age_band: str | None, feature_date: date | None
    ) -> AgeBandPropensitySnapshot | None:
        key = (tenant_id, age_band, feature_date)
        if key not in self._propensity:
            self._propensity[key] = await self._source.fetch_age_band_propensity(
                tenant_id=tenant_id, age_band=age_band, feature_date=feature_date
            )
        return self._propensity[key]


@dataclass(frozen=True)
class _UnitSource:
    """A fonte vista por uma unidade: o snapshot é o dela, e os agregados são os da clínica."""

    snapshot: FeatureSnapshot
    aggregates: _MemoizedAggregates

    async def fetch_snapshot(
        self, *, tenant_id: str, client_id: str, feature_date: date | None
    ) -> FeatureSnapshot:
        return self.snapshot

    async def fetch_procedure_sequences(
        self,
        *,
        tenant_id: str,
        procedure_id: str,
        age_band: str | None,
        feature_date: date | None,
    ) -> ProcedureSequenceSnapshot | None:
        return await self.aggregates.fetch_procedure_sequences(
            tenant_id=tenant_id,
            procedure_id=procedure_id,
            age_band=age_band,
            feature_date=feature_date,
        )

    async def fetch_age_band_propensity(
        self, *, tenant_id: str, age_band: str | None, feature_date: date | None
    ) -> AgeBandPropensitySnapshot | None:
        return await self.aggregates.fetch_age_band_propensity(
            tenant_id=tenant_id, age_band=age_band, feature_date=feature_date
        )


@dataclass
class _Tally:
    evaluated: int = 0
    excluded_without_last_procedure: int = 0
    model_hits: int = 0
    baseline_hits: int = 0
    model_low_confidence: int = 0
    baseline_low_confidence: int = 0


async def evaluate_clinic(
    source: EvaluationSource, settings: Settings, tenant_id: str, feature_date: date
) -> ClinicEvaluation:
    """Mede o hit@3 do modelo e do baseline nas unidades da clínica em T, como são servidos."""
    units = await source.fetch_evaluation_units(tenant_id=tenant_id, feature_date=feature_date)
    _require_matching_units(units, tenant_id=tenant_id, feature_date=feature_date)
    tally = _Tally()
    if not units.suppressed:
        aggregates = _MemoizedAggregates(source)
        for unit in units.units:
            await _evaluate_unit(
                unit,
                _UnitSource(_snapshot_of(unit, units), aggregates),
                settings,
                tally,
                tenant_id=tenant_id,
                feature_date=feature_date,
            )
    status = _status_of(units, tally.evaluated)
    _log_clinic(status, tally, units)
    return ClinicEvaluation(
        tenant_id=units.tenant_id,
        feature_date=units.feature_date,
        feature_version=units.feature_version,
        horizon_days=units.horizon_days,
        model_version=next_procedure_service.MODEL_VERSION,
        baseline_model_version=propensity_service.MODEL_VERSION,
        status=status,
        evaluated_units=tally.evaluated,
        excluded_without_last_procedure=tally.excluded_without_last_procedure,
        model_hits=tally.model_hits,
        baseline_hits=tally.baseline_hits,
        model_hit_rate=_rate(tally.model_hits, tally.evaluated),
        baseline_hit_rate=_rate(tally.baseline_hits, tally.evaluated),
        model_low_confidence=tally.model_low_confidence,
        baseline_low_confidence=tally.baseline_low_confidence,
        ratio=_ratio(tally.model_hits, tally.baseline_hits) if status == "avaliavel" else None,
    )


def evaluate_gate(clinics: list[ClinicEvaluation]) -> GateResult:
    """Aplica o percentil 10 pelo nearest-rank à razão das clínicas avaliáveis."""
    ratios = [
        (clinic.tenant_id, clinic.ratio)
        for clinic in clinics
        if clinic.status == "avaliavel" and clinic.ratio is not None
    ]
    if not ratios:
        return GateResult(
            status="nao_avaliado",
            threshold=GATE_THRESHOLD,
            evaluable_clinics=0,
            p10=None,
            below_threshold=[],
            below_baseline=[],
        )
    ordered = sorted(ratio for _, ratio in ratios)
    p10 = ordered[_nearest_rank(len(ordered), GATE_PERCENTILE) - 1]
    return GateResult(
        status="aprovado" if p10 >= GATE_THRESHOLD else "reprovado",
        threshold=GATE_THRESHOLD,
        evaluable_clinics=len(ordered),
        p10=p10,
        below_threshold=[tenant for tenant, ratio in ratios if ratio < GATE_THRESHOLD],
        below_baseline=[tenant for tenant, ratio in ratios if ratio < BASELINE_PARITY],
    )


async def _evaluate_unit(
    unit: EvaluationUnit,
    source: _UnitSource,
    settings: Settings,
    tally: _Tally,
    *,
    tenant_id: str,
    feature_date: date,
) -> None:
    """Serve a unidade pelos dois lados e conta o acerto de cada um nos três primeiros."""
    served = await get_patient_next_procedure(
        source, settings, tenant_id, unit.unit_id, feature_date
    )
    if served.last_procedure is None:
        tally.excluded_without_last_procedure += 1
        return
    baseline = await get_patient_propensity(source, settings, tenant_id, unit.unit_id, feature_date)
    tally.evaluated += 1
    if _is_hit(unit, [item.procedure_id for item in served.suggestions]):
        tally.model_hits += 1
    if _is_hit(unit, [item.procedure_id for item in baseline.recommendations]):
        tally.baseline_hits += 1
    tally.model_low_confidence += int(served.low_confidence)
    tally.baseline_low_confidence += int(baseline.low_confidence)


def _snapshot_of(unit: EvaluationUnit, units: EvaluationUnitsSnapshot) -> FeatureSnapshot:
    """Lê a unidade como o snapshot de uma paciente, com a identidade da resposta."""
    return FeatureSnapshot(
        tenant_id=units.tenant_id,
        client_id=unit.unit_id,
        feature_date=units.feature_date,
        feature_version=units.feature_version,
        history_days=unit.history_days,
        values=unit.values,
    )


def _is_hit(unit: EvaluationUnit, ranked_procedure_ids: list[str]) -> bool:
    return not set(unit.outcome_procedure_ids).isdisjoint(ranked_procedure_ids[:TOP_K])


def _status_of(units: EvaluationUnitsSnapshot, evaluated: int) -> ClinicStatus:
    if units.suppressed:
        return "suprimida"
    if not units.units:
        return "sem_unidade"
    if evaluated < MIN_EVALUABLE_UNITS:
        return "sem_avaliacao"
    return "avaliavel"


def _rate(hits: int, evaluated: int) -> float | None:
    return hits / evaluated if evaluated else None


def _ratio(model_hits: int, baseline_hits: int) -> float:
    """Divide os acertos, que têm o mesmo denominador nos dois lados.

    Baseline zerado com o modelo acertando fica acima de qualquer corte; os dois zerados, abaixo.
    """
    if baseline_hits == 0:
        return math.inf if model_hits > 0 else 0.0
    return model_hits / baseline_hits


def _nearest_rank(count: int, percentile: int) -> int:
    """A posição, contada de 1, do percentil sem interpolação: ⌈percentil·n/100⌉, sem float."""
    return -(-count * percentile // 100)


def _require_matching_units(
    units: EvaluationUnitsSnapshot, *, tenant_id: str, feature_date: date
) -> None:
    """Confere que as unidades são da clínica e do corte pedidos, sem escrever o valor recebido."""
    diverged = [
        field
        for field, requested, received in (
            ("tenant_id", tenant_id, units.tenant_id),
            ("feature_date", feature_date, units.feature_date),
        )
        if requested != received
    ]
    if diverged:
        logger.warning(
            "A fonte devolveu unidades que não correspondem ao pedido: %s.", ", ".join(diverged)
        )
        raise EvaluationIdentityMismatchError(
            "A fonte devolveu unidades que não correspondem ao pedido."
        )


def _log_clinic(status: ClinicStatus, tally: _Tally, units: EvaluationUnitsSnapshot) -> None:
    """Registra as contagens da clínica e os eixos de identidade, nada de unidade."""
    logger.info(
        "Clínica avaliada: status=%s unidades=%d excluidas=%d acertos_modelo=%d "
        "acertos_baseline=%d model_version=%s baseline_model_version=%s feature_version=%s "
        "feature_date=%s.",
        status,
        tally.evaluated,
        tally.excluded_without_last_procedure,
        tally.model_hits,
        tally.baseline_hits,
        next_procedure_service.MODEL_VERSION,
        propensity_service.MODEL_VERSION,
        units.feature_version,
        units.feature_date.isoformat(),
    )
