import logging
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

from app.core.config import Settings
from app.models.evaluation import (
    BandHits,
    ClinicEvaluation,
    ClinicStatus,
    ComparedModel,
    EvaluationUnit,
    EvaluationUnitsSnapshot,
    GateResult,
    GateStatus,
    ModelName,
    RuleParityResult,
    UnfilteredHits,
)
from app.models.features import FeatureSnapshot
from app.models.next_procedure import PatientNextProcedure, ProcedureSequenceSnapshot
from app.models.propensity import AgeBandPropensitySnapshot
from app.services import propensity_service
from app.services.cohort import AGE_FEATURE, band_containing
from app.services.next_procedure_models import (
    RULE_MODEL,
    RULE_ONLY,
    NextProcedureModel,
    NextProcedureModels,
    TrainedModel,
)
from app.services.next_procedure_service import (
    TOP_K,
    NextProcedureSource,
    get_patient_next_procedure,
    last_procedure_of,
)
from app.services.propensity_service import PropensitySource, get_patient_propensity

logger = logging.getLogger(__name__)

MIN_EVALUABLE_UNITS = 30
GATE_PERCENTILE = 10
GATE_THRESHOLD = 1.3
BASELINE_PARITY = 1.0
RULE_PARITY_THRESHOLD = 0.97
WITHOUT_AGE_LABEL = "sem idade"
OUTSIDE_BANDS_LABEL = "fora das faixas"

RULE_MODEL_NAME: ModelName = "rule-0.3"
TRAINED_MODEL_NAME: ModelName = "trained"
MODEL_NAMES: tuple[ModelName, ...] = (RULE_MODEL_NAME, TRAINED_MODEL_NAME)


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


@dataclass(frozen=True)
class ModelSelection:
    """O modelo medido, o primeiro nome, e os de comparação, com os artefatos carregados.

    O nome `trained` serve a clínica pelo artefato dela, e a sem artefato pela regra v0.3.
    """

    names: tuple[ModelName, ...] = (RULE_MODEL_NAME,)
    trained: NextProcedureModels = RULE_ONLY

    def models_for(self, tenant_id: str) -> dict[ModelName, NextProcedureModel]:
        """Os modelos da clínica por nome, sempre com a regra v0.3, que é o denominador da razão."""
        models: dict[ModelName, NextProcedureModel] = {RULE_MODEL_NAME: RULE_MODEL}
        if TRAINED_MODEL_NAME in self.names:
            models[TRAINED_MODEL_NAME] = self.trained.model_for(tenant_id)
        return models

    def trained_for(self, tenant_id: str) -> TrainedModel | None:
        """O artefato da clínica quando o treinado está entre os modelos e ela tem um."""
        if TRAINED_MODEL_NAME not in self.names:
            return None
        return self.trained.trained.get(tenant_id)


RULE_SELECTION = ModelSelection()
RULE_PARITY_NOT_APPLICABLE = RuleParityResult(
    status="nao_avaliado",
    threshold=RULE_PARITY_THRESHOLD,
    evaluable_clinics=0,
    p10=None,
    below_threshold=[],
    applicable=False,
)


@dataclass
class _Hits:
    units: int = 0
    baseline_hits: int = 0
    model_hits: dict[ModelName, int] = field(default_factory=dict)


@dataclass
class _Tally:
    excluded_without_last_procedure: int = 0
    low_confidence: dict[ModelName, int] = field(default_factory=dict)
    baseline_low_confidence: int = 0
    unfiltered_trained_hits: int = 0
    total: _Hits = field(default_factory=_Hits)
    bands: dict[str, _Hits] = field(default_factory=dict)


async def evaluate_clinic(
    source: EvaluationSource,
    settings: Settings,
    tenant_id: str,
    feature_date: date,
    selection: ModelSelection = RULE_SELECTION,
) -> ClinicEvaluation:
    """Mede o hit@3 dos modelos e do baseline nas unidades da clínica em T, como são servidos.

    Todos os modelos são medidos nas mesmas unidades, e a regra v0.3 sempre, para a razão sobre ela.
    """
    units = await source.fetch_evaluation_units(tenant_id=tenant_id, feature_date=feature_date)
    _require_matching_units(units, tenant_id=tenant_id, feature_date=feature_date)
    models = selection.models_for(tenant_id)
    trained = selection.trained_for(tenant_id)
    measured = selection.names[0]
    tally = _Tally()
    aggregates = _MemoizedAggregates(source)
    for unit in units.units:
        await _evaluate_unit(
            unit,
            _UnitSource(_snapshot_of(unit, units), aggregates),
            settings,
            tally,
            models=models,
            measured=measured,
            trained=trained,
            tenant_id=tenant_id,
            feature_date=feature_date,
        )
    total = tally.total
    status = _status_of(units, total.units)
    model_version = models[measured].model_version
    model_hits = total.model_hits.get(measured, 0)
    rule_hits = total.model_hits.get(RULE_MODEL_NAME, 0)
    compared_names = selection.names[1:]
    _log_clinic(status, tally, units, model_hits=model_hits, model_version=model_version)
    evaluable = status == "avaliavel"
    unfiltered_hits = tally.unfiltered_trained_hits if trained is not None else None
    rule_ratio = (
        _ratio(model_hits, rule_hits) if evaluable and measured != RULE_MODEL_NAME else None
    )
    unfiltered_trained: UnfilteredHits | None = None
    if TRAINED_MODEL_NAME in selection.names:
        unfiltered_hit_rate = (
            _rate(unfiltered_hits, total.units) if unfiltered_hits is not None else None
        )
        unfiltered_trained = UnfilteredHits(hits=unfiltered_hits, hit_rate=unfiltered_hit_rate)
    return ClinicEvaluation(
        tenant_id=units.tenant_id,
        feature_date=units.feature_date,
        feature_version=units.feature_version,
        horizon_days=units.horizon_days,
        model_version=model_version,
        baseline_model_version=propensity_service.MODEL_VERSION,
        status=status,
        evaluated_units=total.units,
        excluded_without_last_procedure=tally.excluded_without_last_procedure,
        model_hits=model_hits,
        baseline_hits=total.baseline_hits,
        model_hit_rate=_rate(model_hits, total.units),
        baseline_hit_rate=_rate(total.baseline_hits, total.units),
        model_low_confidence=tally.low_confidence.get(measured, 0),
        baseline_low_confidence=tally.baseline_low_confidence,
        ratio=_ratio(model_hits, total.baseline_hits) if evaluable else None,
        compared=[
            ComparedModel(
                name=name,
                model_version=models[name].model_version,
                hits=total.model_hits.get(name, 0),
                hit_rate=_rate(total.model_hits.get(name, 0), total.units),
                ratio=_ratio(total.model_hits.get(name, 0), total.baseline_hits)
                if evaluable
                else None,
                low_confidence=tally.low_confidence.get(name, 0),
            )
            for name in compared_names
        ],
        rule_ratio=rule_ratio,
        unfiltered_trained=unfiltered_trained,
        bands=[
            BandHits(
                label=label,
                evaluated_units=hits.units,
                model_hits=hits.model_hits.get(measured, 0),
                compared_hits=[hits.model_hits.get(name, 0) for name in compared_names],
                baseline_hits=hits.baseline_hits,
            )
            for label, hits in _ordered_bands(tally.bands, settings)
        ],
    )


def evaluate_gate(clinics: list[ClinicEvaluation]) -> GateResult:
    """Aplica o percentil 10 pelo nearest-rank à razão das clínicas avaliáveis."""
    ratios = _evaluable_ratios(clinics, lambda clinic: clinic.ratio)
    p10 = _p10_of(ratios)
    if p10 is None:
        return GateResult(
            status="nao_avaliado",
            threshold=GATE_THRESHOLD,
            evaluable_clinics=0,
            p10=None,
            below_threshold=[],
            below_baseline=[],
        )
    return GateResult(
        status="aprovado" if p10 >= GATE_THRESHOLD else "reprovado",
        threshold=GATE_THRESHOLD,
        evaluable_clinics=len(ratios),
        p10=p10,
        below_threshold=[tenant for tenant, ratio in ratios if ratio < GATE_THRESHOLD],
        below_baseline=[tenant for tenant, ratio in ratios if ratio < BASELINE_PARITY],
    )


def evaluate_rule_parity(clinics: list[ClinicEvaluation]) -> RuleParityResult:
    """Não perder para a v0.3: o percentil 10 da razão do modelo sobre ela, pelo nearest-rank."""
    ratios = _evaluable_ratios(clinics, lambda clinic: clinic.rule_ratio)
    p10 = _p10_of(ratios)
    if p10 is None:
        status: GateStatus = "nao_avaliado"
    else:
        status = "aprovado" if p10 >= RULE_PARITY_THRESHOLD else "reprovado"
    return RuleParityResult(
        status=status,
        threshold=RULE_PARITY_THRESHOLD,
        evaluable_clinics=len(ratios),
        p10=p10,
        below_threshold=[tenant for tenant, ratio in ratios if ratio < RULE_PARITY_THRESHOLD],
    )


def _evaluable_ratios(
    clinics: list[ClinicEvaluation], ratio_of: Callable[[ClinicEvaluation], float | None]
) -> list[tuple[str, float]]:
    return [
        (clinic.tenant_id, ratio)
        for clinic in clinics
        if clinic.status == "avaliavel" and (ratio := ratio_of(clinic)) is not None
    ]


def _p10_of(ratios: list[tuple[str, float]]) -> float | None:
    if not ratios:
        return None
    ordered = sorted(ratio for _, ratio in ratios)
    return ordered[_nearest_rank(len(ordered), GATE_PERCENTILE) - 1]


async def _evaluate_unit(
    unit: EvaluationUnit,
    source: _UnitSource,
    settings: Settings,
    tally: _Tally,
    *,
    models: dict[ModelName, NextProcedureModel],
    measured: ModelName,
    trained: TrainedModel | None,
    tenant_id: str,
    feature_date: date,
) -> None:
    """Serve a unidade por cada modelo e pelo baseline e conta os acertos nos três primeiros.

    O modelo que serve mais de um nome, como a regra no recuo do treinado, é servido uma vez só, e a
    idade fora da faixa possível é avisada só pelo primeiro modelo servido.
    """
    served_by_model: dict[int, PatientNextProcedure] = {}
    for model in models.values():
        if id(model) not in served_by_model:
            served_by_model[id(model)] = await get_patient_next_procedure(
                source,
                settings,
                tenant_id,
                unit.unit_id,
                feature_date,
                model=model,
                warn_implausible_age=not served_by_model,
            )
    served = {name: served_by_model[id(model)] for name, model in models.items()}
    if served[measured].last_procedure is None:
        tally.excluded_without_last_procedure += 1
        return
    baseline = await get_patient_propensity(source, settings, tenant_id, unit.unit_id, feature_date)
    baseline_hit = _is_hit(unit, [item.procedure_id for item in baseline.recommendations])
    model_hits = {
        name: _is_hit(unit, [item.procedure_id for item in response.suggestions])
        for name, response in served.items()
    }
    band_hits = tally.bands.setdefault(_band_label(unit, settings), _Hits())
    for hits in (tally.total, band_hits):
        hits.units += 1
        hits.baseline_hits += int(baseline_hit)
        for name, hit in model_hits.items():
            hits.model_hits[name] = hits.model_hits.get(name, 0) + int(hit)
    for name, response in served.items():
        tally.low_confidence[name] = tally.low_confidence.get(name, 0) + int(
            response.low_confidence
        )
    tally.baseline_low_confidence += int(baseline.low_confidence)
    if trained is not None:
        unfiltered = _unfiltered_order(
            trained, source.snapshot, settings, served[TRAINED_MODEL_NAME]
        )
        tally.unfiltered_trained_hits += int(_is_hit(unit, unfiltered))


def _unfiltered_order(
    trained: TrainedModel,
    snapshot: FeatureSnapshot,
    settings: Settings,
    served: PatientNextProcedure,
) -> list[str]:
    """A ordem do treinado para a unidade, antes do filtro do par, onde a rota a consultaria."""
    last = last_procedure_of(snapshot.values)
    if last is None or served.below_minimum_age:
        return []
    return [
        procedure_id
        for procedure_id, _ in trained.ranking_after(snapshot.values, settings.age_bands, last)
    ]


def _band_label(unit: EvaluationUnit, settings: Settings) -> str:
    """A faixa configurada da unidade; sem idade, ou fora de toda faixa, tem rótulo próprio."""
    age = unit.values.get(AGE_FEATURE)
    if age is None:
        return WITHOUT_AGE_LABEL
    band = band_containing(age, settings.age_bands)
    return band.label if band is not None else OUTSIDE_BANDS_LABEL


def _ordered_bands(bands: dict[str, _Hits], settings: Settings) -> list[tuple[str, _Hits]]:
    """As faixas com unidade, na ordem configurada, e depois as sem faixa."""
    order = [band.label for band in settings.age_bands] + [OUTSIDE_BANDS_LABEL, WITHOUT_AGE_LABEL]
    return [(label, bands[label]) for label in order if label in bands]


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


def _log_clinic(
    status: ClinicStatus,
    tally: _Tally,
    units: EvaluationUnitsSnapshot,
    *,
    model_hits: int,
    model_version: str,
) -> None:
    """Registra as contagens da clínica e os eixos de identidade, nada de unidade."""
    logger.info(
        "Clínica avaliada: status=%s unidades=%d excluidas=%d acertos_modelo=%d "
        "acertos_baseline=%d model_version=%s baseline_model_version=%s feature_version=%s "
        "feature_date=%s.",
        status,
        tally.total.units,
        tally.excluded_without_last_procedure,
        model_hits,
        tally.total.baseline_hits,
        model_version,
        propensity_service.MODEL_VERSION,
        units.feature_version,
        units.feature_date.isoformat(),
    )
