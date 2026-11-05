import logging
import math
import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TYPE_CHECKING, Protocol

from app.core.config import Settings
from app.models.features import FeatureSnapshot, FeatureValues
from app.models.next_procedure import (
    LastProcedure,
    NextProcedureRule,
    NextProcedureSuggestion,
    PatientNextProcedure,
    ProcedureRules,
    ProcedureSequenceSnapshot,
    ProcedureTransition,
    WindowStatus,
)
from app.models.propensity import MAX_PLAUSIBLE_AGE, AgeBand, PropensityEvidence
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

if TYPE_CHECKING:
    from app.services.next_procedure_models import NextProcedureModel

logger = logging.getLogger(__name__)

MODEL_VERSION = "age-band-sequence-0.3.0"
SEQUENCES_FEATURE_VERSION = "v3"

_UUID = r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
_DAYS_SINCE_LAST_KEY = re.compile(rf"procedure_({_UUID})_days_since_last")
_PROCEDURE_KEY = re.compile(rf"procedure_({_UUID})_(?:days_since_last|count_lifetime)")
_DAYS_SINCE_LAST_KEY_OF = "procedure_{}_days_since_last"
_COUNT_KEY = "procedure_{}_count_lifetime"
_MAX_PLAUSIBLE_DAYS_SINCE = MAX_PLAUSIBLE_AGE * 366
_FULL_LIST_LENGTH = 3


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


class PatientNextProcedureSource(NextProcedureSource, FeatureSource, Protocol):
    """A rota do paciente também lê o snapshot, de onde saem a idade e o último procedimento."""


@dataclass(frozen=True)
class ProcedureHistory:
    procedure_id: str
    raw_days_since: float
    count: float

    @property
    def days_since(self) -> int:
        return round_half_up(self.raw_days_since)


@dataclass(frozen=True)
class ServedSuggestions:
    """O que um modelo serviu para a paciente, e a coorte que o sustenta.

    `aggregate` é o da coorte servida, de onde sai o nome do último procedimento; nulo quando
    nenhuma coorte foi servida. `served_band` é a faixa servida, ou nulo quando foi o geral.
    """

    aggregate: ProcedureSequenceSnapshot | None
    served_band: str | None
    suggestions: tuple[NextProcedureSuggestion, ...]


NOTHING_SERVED = ServedSuggestions(aggregate=None, served_band=None, suggestions=())


async def get_patient_next_procedure(
    source: PatientNextProcedureSource,
    settings: Settings,
    tenant_id: str,
    client_id: str,
    feature_date: date | None = None,
    model: "NextProcedureModel | None" = None,
) -> PatientNextProcedure:
    """Sugere o próximo procedimento da paciente pelo modelo dado, ou pela regra sem modelo."""
    reject_future_date(feature_date)
    snapshot = await source.fetch_snapshot(
        tenant_id=tenant_id, client_id=client_id, feature_date=feature_date
    )
    require_matching_identity(snapshot, tenant_id=tenant_id, client_id=client_id)
    require_honored_date(snapshot.feature_date, feature_date)
    if model is not None:
        model.require_compatible(snapshot)
    model_version = model.model_version if model is not None else MODEL_VERSION
    age = age_of(snapshot)
    below_minimum_age = is_below_minimum_age(age, settings.propensity_min_age)
    band = band_containing(age, settings.age_bands)
    last = last_procedure_of(snapshot.values)
    served = NOTHING_SERVED
    if last is not None and not below_minimum_age:
        suggest = model.suggest if model is not None else rule_suggestions
        served = await suggest(
            source,
            settings,
            snapshot,
            tenant_id=tenant_id,
            last=last,
            band=band,
            feature_date=feature_date,
        )
    aggregate, served_band, suggestions = served.aggregate, served.served_band, served.suggestions
    _log_identity(model_version, snapshot.feature_version, snapshot.feature_date)
    return PatientNextProcedure(
        client_id=snapshot.client_id,
        feature_date=snapshot.feature_date,
        feature_version=snapshot.feature_version,
        model_version=model_version,
        age_band=served_band,
        missing_age=age is None,
        below_minimum_age=below_minimum_age,
        low_confidence=aggregate is not None
        and (served_band is None or any(item.age_band is None for item in suggestions)),
        last_procedure=None
        if last is None
        else LastProcedure(
            procedure_id=last.procedure_id,
            procedure_name=aggregate.procedure_name if aggregate is not None else None,
            days_since=last.days_since,
        ),
        suggestions=list(suggestions),
    )


async def rule_suggestions(
    source: NextProcedureSource,
    settings: Settings,
    snapshot: FeatureSnapshot,
    *,
    tenant_id: str,
    last: ProcedureHistory,
    band: AgeBand | None,
    feature_date: date | None,
) -> ServedSuggestions:
    """O que a coorte da paciente costuma fazer depois do último procedimento dela."""
    aggregate, served_band = await _cohort_for(
        source,
        settings,
        tenant_id=tenant_id,
        procedure_id=last.procedure_id,
        age_band=band.label if band is not None else None,
        feature_date=feature_date,
    )
    if aggregate is None:
        return NOTHING_SERVED
    suggestions = _suggestions_from(
        snapshot, aggregate, settings, last=last, band=band, served_band=served_band
    )
    if served_band is not None and len(suggestions) < _FULL_LIST_LENGTH:
        suggestions += await _general_completion(
            source,
            snapshot,
            settings,
            tenant_id=tenant_id,
            band_aggregate=aggregate,
            served=suggestions,
            last=last,
            band=band,
            feature_date=feature_date,
        )
    return ServedSuggestions(
        aggregate=aggregate, served_band=served_band, suggestions=tuple(suggestions)
    )


async def _general_completion(
    source: NextProcedureSource,
    snapshot: FeatureSnapshot,
    settings: Settings,
    *,
    tenant_id: str,
    band_aggregate: ProcedureSequenceSnapshot,
    served: list[NextProcedureSuggestion],
    last: ProcedureHistory,
    band: AgeBand | None,
    feature_date: date | None,
) -> list[NextProcedureSuggestion]:
    """Completa a lista curta da faixa com as regras do geral que ela ainda não trouxe.

    O geral só entra quando a diferença entre as duas coortes alcança o piso de divulgação: abaixo
    dele, os dois `sample_size` na mesma resposta diriam quantas pacientes de fora da faixa fizeram
    o procedimento.
    """
    general = await fetch_sequences(
        source,
        tenant_id=tenant_id,
        procedure_id=last.procedure_id,
        age_band=None,
        feature_date=feature_date,
    )
    if general is None:
        return []
    require_compatible_axes(
        snapshot,
        feature_version=general.feature_version,
        feature_date=general.feature_date,
    )
    difference = general.cohort_size - band_aggregate.cohort_size
    if difference < settings.propensity_min_disclosure_sample:
        return []
    taken = {item.procedure_id for item in served}
    return [
        item
        for item in _suggestions_from(
            snapshot, general, settings, last=last, band=band, served_band=None
        )
        if item.procedure_id not in taken
    ]


def _suggestions_from(
    snapshot: FeatureSnapshot,
    aggregate: ProcedureSequenceSnapshot,
    settings: Settings,
    *,
    last: ProcedureHistory,
    band: AgeBand | None,
    served_band: str | None,
) -> list[NextProcedureSuggestion]:
    """Confere o agregado contra o snapshot, aplica o filtro clínico e põe as regras em datas."""
    require_compatible_axes(
        snapshot,
        feature_version=aggregate.feature_version,
        feature_date=aggregate.feature_date,
    )
    if settings.propensity_clinical_filter_enabled:
        aggregate = aggregate.model_copy(
            update={
                "next_procedures": [
                    item for item in aggregate.next_procedures if is_allowed_for(band, item)
                ]
            }
        )
    last_date = snapshot.feature_date - timedelta(days=last.days_since)
    return [
        suggestion_for(
            rule, age_band=served_band, last_date=last_date, feature_date=snapshot.feature_date
        )
        for rule in build_rules(
            aggregate,
            age_band=served_band,
            min_support=settings.next_procedure_min_support,
            min_disclosure_sample=settings.propensity_min_disclosure_sample,
        )
    ]


def last_procedure_of(values: FeatureValues) -> ProcedureHistory | None:
    """O procedimento feito há menos dias; no empate, o mais repetido, e depois o menor id.

    Só conta chave cujo trecho do meio é UUID: uma feature de nome fixo que começasse com
    `procedure_` e terminasse no mesmo sufixo passaria por procedimento (ADR 0016). Valor ausente é
    procedimento nunca feito. Valor não finito, negativo ou acima de uma vida inteira é corrompido:
    fica de fora, com aviso, em vez de virar número ou de estourar a conta das datas. O aviso conta
    os descartes e não nomeia a chave: ela carrega o procedimento, e só existe para quem o fez.
    """
    history: list[ProcedureHistory] = []
    discarded = 0
    for key, value in values.items():
        match = _DAYS_SINCE_LAST_KEY.fullmatch(key)
        if match is None or value is None:
            continue
        if not is_plausible_days_since(value):
            discarded += 1
            continue
        procedure_id = match[1]
        history.append(
            ProcedureHistory(
                procedure_id=procedure_id,
                raw_days_since=value,
                count=count_of(values, procedure_id),
            )
        )
    if discarded:
        logger.warning(
            "A fonte devolveu %d valor(es) de dias desde o último procedimento fora da faixa "
            "possível: ficam fora do histórico.",
            discarded,
        )
    return min(
        history,
        key=lambda item: (item.raw_days_since, -item.count, item.procedure_id),
        default=None,
    )


def procedure_ids_in(values: FeatureValues) -> set[str]:
    """Os procedimentos que têm chave de histórico no snapshot, com valor ou sem."""
    return {match[1] for key in values if (match := _PROCEDURE_KEY.fullmatch(key)) is not None}


def days_since_of(values: FeatureValues, procedure_id: str) -> float | None:
    """Os dias desde a última vez do procedimento; nunca feito ou corrompido é ausente."""
    value = values.get(_DAYS_SINCE_LAST_KEY_OF.format(procedure_id))
    return value if value is not None and is_plausible_days_since(value) else None


def count_of(values: FeatureValues, procedure_id: str) -> float:
    """Quantas vezes a paciente fez o procedimento; ausente ou não finito conta como nenhuma."""
    count = values.get(_COUNT_KEY.format(procedure_id))
    return count if count is not None and math.isfinite(count) else 0.0


def is_plausible_days_since(value: float) -> bool:
    """Finito, não negativo e dentro de uma vida inteira."""
    return math.isfinite(value) and 0 <= value <= _MAX_PLAUSIBLE_DAYS_SINCE


def suggestion_for(
    rule: NextProcedureRule, *, age_band: str | None, last_date: date, feature_date: date
) -> NextProcedureSuggestion:
    """Converte os dias da regra em datas contadas do último procedimento, nunca do relógio."""
    expected_from = last_date + timedelta(days=round_half_up(rule.days_p25))
    expected_on = last_date + timedelta(days=round_half_up(rule.days_median))
    expected_to = last_date + timedelta(days=round_half_up(rule.days_p75))
    return NextProcedureSuggestion(
        procedure_id=rule.procedure_id,
        procedure_name=rule.procedure_name,
        age_band=age_band,
        confidence=rule.confidence,
        lift=rule.lift,
        expected_from=expected_from,
        expected_on=expected_on,
        expected_to=expected_to,
        window_status=_window_status(feature_date, expected_from, expected_to),
        evidence=rule.evidence,
    )


def _window_status(feature_date: date, expected_from: date, expected_to: date) -> WindowStatus:
    """Situa a `feature_date` na janela: antes dela, dentro, ou depois."""
    if feature_date < expected_from:
        return "upcoming"
    if feature_date <= expected_to:
        return "open"
    return "overdue"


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
    _log_identity(MODEL_VERSION, aggregate.feature_version, aggregate.feature_date)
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
        aggregate = await fetch_sequences(
            source,
            tenant_id=tenant_id,
            procedure_id=procedure_id,
            age_band=age_band,
            feature_date=feature_date,
        )
        if aggregate is not None and aggregate.cohort_size >= settings.next_procedure_min_support:
            return aggregate, age_band
    general = await fetch_sequences(
        source,
        tenant_id=tenant_id,
        procedure_id=procedure_id,
        age_band=None,
        feature_date=feature_date,
    )
    return general, None


async def fetch_sequences(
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
        evidence=evidence_for(transition, aggregate, confidence=confidence, age_band=age_band),
    )


def _lift(
    confidence: float,
    transition: ProcedureTransition,
    aggregate: ProcedureSequenceSnapshot,
    *,
    min_disclosure_sample: int,
) -> float | None:
    """Compara com a chance de ter Y no atendimento seguinte a qualquer dia, se a base se sustenta.

    A base é a pergunta da `confidence` sem a condição de ter feito X: quantas pacientes da coorte,
    depois de um dia de atendimento qualquer, tiveram Y no dia de atendimento seguinte. Com
    `confidence` e `lift` na mesma resposta, `band_count / band_size` sai por divisão: base abaixo
    do piso de divulgação deixa o `lift` nulo pelo mesmo motivo que suprime a célula.
    """
    if transition.band_count == 0 or transition.band_count < min_disclosure_sample:
        return None
    return confidence / (transition.band_count / aggregate.band_size)


def evidence_for(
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
            f"{aggregate.procedure_name} nesta clínica e voltaram, {share_percent:.1f}% fizeram "
            f"{transition.procedure_name} no atendimento seguinte, em cerca de "
            f"{round_half_up(transition.days_median)} dias."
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
    """Confere que as sequências são da clínica, do procedimento, do recorte e da contagem pedidos.

    A `feature_version` aceita é a da contagem que esta versão lê (ADR 0024): outra seria servida
    com a regra de uma contagem e o `model_version` de outra.
    """
    diverged = [
        field
        for field, requested, received in (
            ("tenant_id", tenant_id, aggregate.tenant_id),
            ("procedure_id", procedure_id, aggregate.procedure_id),
            ("age_band", age_band, aggregate.age_band),
            ("feature_version", SEQUENCES_FEATURE_VERSION, aggregate.feature_version),
        )
        if requested != received
    ]
    reject_diverged_aggregate(diverged)


def _log_identity(model_version: str, feature_version: str, feature_date: date) -> None:
    """Registra os três eixos de identidade do resultado servido."""
    logger.info(
        "Próximo procedimento servido: model_version=%s feature_version=%s feature_date=%s.",
        model_version,
        feature_version,
        feature_date.isoformat(),
    )
