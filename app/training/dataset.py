"""O conjunto de treino do próximo procedimento de uma clínica, extraído de cortes anteriores a T.

Cada unidade da rota de avaliação num corte de treino é um exemplo: o snapshot dela no corte vira
o vetor, e os procedimentos do primeiro dia de retorno viram os rótulos (ADR 0025, itens 1 a 3).
"""

import hashlib
import json
import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Protocol

from app.core.config import DEFAULT_AGE_BANDS, Settings, parse_age_bands
from app.gateways.feature_store import FeatureDateNotMaterializedError
from app.models.evaluation import EvaluationUnit, EvaluationUnitsSnapshot
from app.models.features import FeatureValues
from app.models.propensity import AgeBand
from app.services.cohort import AGE_FEATURE, band_containing, is_below_minimum_age
from app.services.next_procedure_evaluation import (
    EvaluationIdentityMismatchError,
    require_matching_units,
)
from app.services.next_procedure_service import (
    ProcedureHistory,
    count_of,
    days_since_of,
    last_procedure_of,
    procedure_ids_in,
)

logger = logging.getLogger(__name__)

VOLUME_FEATURES = ("appointments_count_lifetime", "distinct_procedures_lifetime")
_DEFAULT_AGE_BANDS = tuple(parse_age_bands(DEFAULT_AGE_BANDS))


class TrainingLeakageError(ValueError):
    """Um corte de treino teria desfecho depois da data de avaliação."""


class NoTrainingUnitsError(RuntimeError):
    """Nenhum corte de treino trouxe unidade que a rota serviria."""


class TrainingSource(Protocol):
    """O que o treino precisa da fonte: as unidades de uma clínica num corte."""

    async def fetch_evaluation_units(
        self, *, tenant_id: str, feature_date: date
    ) -> EvaluationUnitsSnapshot: ...


@dataclass(frozen=True)
class TrainingSet:
    """As linhas de treino de uma clínica, em ordem canônica, e o que aconteceu com cada corte.

    `rows`, `labels` e `weights` são paralelas: uma linha por procedimento do dia de retorno.
    """

    catalog: list[str]
    feature_version: str
    rows: list[list[float]]
    labels: list[str]
    weights: list[float]
    sha256: str
    used_cutoffs: list[date]
    suppressed_cutoffs: list[date]
    missing_cutoffs: list[date]


def build_feature_vector(
    values: FeatureValues,
    catalog: Sequence[str],
    *,
    age_bands: Sequence[AgeBand] = _DEFAULT_AGE_BANDS,
) -> list[float]:
    """Monta o vetor pela lista fechada de chaves, na ordem das colunas que o catálogo fixa.

    As colunas são: a faixa etária em one-hot com "sem idade" no fim; o último procedimento em
    one-hot; a interação da faixa com o último procedimento; por procedimento, a contagem, o
    `log1p` dos dias desde a última vez e o indicador de nunca feito; e os volumes de atendimento.
    Chave fora da lista é ignorada, e procedimento fora do catálogo não tem coluna.
    """
    return _feature_vector(values, catalog, age_bands=age_bands, last=last_procedure_of(values))


def _feature_vector(
    values: FeatureValues,
    catalog: Sequence[str],
    *,
    age_bands: Sequence[AgeBand],
    last: ProcedureHistory | None,
) -> list[float]:
    """O vetor com o último procedimento já escolhido, para não escolhê-lo duas vezes."""
    band = band_containing(values.get(AGE_FEATURE), list(age_bands))
    band_columns = [
        float(band is not None and band.label == candidate.label) for candidate in age_bands
    ]
    band_columns.append(float(band is None))
    last_columns = [
        float(last is not None and last.procedure_id == procedure_id) for procedure_id in catalog
    ]
    interaction = [
        band_column * last_column for band_column in band_columns for last_column in last_columns
    ]
    history: list[float] = []
    for procedure_id in catalog:
        days_since = days_since_of(values, procedure_id)
        history += [
            count_of(values, procedure_id),
            math.log1p(days_since) if days_since is not None else 0.0,
            float(days_since is None),
        ]
    volumes = [_finite_or_zero(values.get(feature)) for feature in VOLUME_FEATURES]
    return band_columns + last_columns + interaction + history + volumes


async def build_training_set(
    source: TrainingSource,
    settings: Settings,
    *,
    tenant_id: str,
    evaluation_cutoff: date,
    cutoffs: Sequence[date],
    horizon_days: int,
) -> TrainingSet:
    """Extrai as unidades de uma clínica nos cortes de treino e as converte em linhas com peso.

    Recusa o corte cujo desfecho passaria de `evaluation_cutoff` antes de pedir qualquer dado. Corte
    suprimido ou não materializado fica registrado e não interrompe, desde que algum corte traga
    unidade. Só entra a unidade que a rota do paciente serviria: com último procedimento e sem
    estar abaixo da idade mínima. Os cortes usados têm de ter a mesma `feature_version`.
    """
    _require_positive_horizon(horizon_days)
    ordered_cutoffs = sorted(set(cutoffs))
    _reject_leakage(ordered_cutoffs, evaluation_cutoff=evaluation_cutoff, horizon_days=horizon_days)
    used: list[date] = []
    suppressed: list[date] = []
    missing: list[date] = []
    versions: set[str] = set()
    served: list[tuple[EvaluationUnit, ProcedureHistory]] = []
    for cutoff in ordered_cutoffs:
        try:
            snapshot = await source.fetch_evaluation_units(tenant_id=tenant_id, feature_date=cutoff)
        except FeatureDateNotMaterializedError:
            missing.append(cutoff)
            continue
        require_matching_units(snapshot, tenant_id=tenant_id, feature_date=cutoff)
        _require_requested_horizon(snapshot, horizon_days=horizon_days)
        if snapshot.suppressed:
            suppressed.append(cutoff)
            continue
        used.append(cutoff)
        versions.add(snapshot.feature_version)
        served += _served_units(snapshot, settings)
    if not served:
        raise NoTrainingUnitsError("Nenhum corte de treino trouxe unidade da clínica.")
    feature_version = _common_feature_version(versions)
    catalog = sorted(
        {procedure_id for unit, _ in served for procedure_id in procedure_ids_in(unit.values)}
    )
    examples = sorted(
        (row, label, weight)
        for unit, last in served
        for row in [_feature_vector(unit.values, catalog, age_bands=settings.age_bands, last=last)]
        for label, weight in _weighted_labels(unit)
    )
    _log_training_set(
        examples,
        feature_version=feature_version,
        used=used,
        suppressed=suppressed,
        missing=missing,
    )
    return TrainingSet(
        catalog=catalog,
        feature_version=feature_version,
        rows=[row for row, _, _ in examples],
        labels=[label for _, label, _ in examples],
        weights=[weight for _, _, weight in examples],
        sha256=_canonical_sha256(feature_version, catalog, examples),
        used_cutoffs=used,
        suppressed_cutoffs=suppressed,
        missing_cutoffs=missing,
    )


def _require_positive_horizon(horizon_days: int) -> None:
    if horizon_days <= 0:
        raise ValueError("O horizonte do desfecho tem de ser positivo.")


def _reject_leakage(cutoffs: list[date], *, evaluation_cutoff: date, horizon_days: int) -> None:
    if any(cutoff + timedelta(days=horizon_days) > evaluation_cutoff for cutoff in cutoffs):
        raise TrainingLeakageError("Corte de treino com desfecho depois da data de avaliação.")


def _require_requested_horizon(snapshot: EvaluationUnitsSnapshot, *, horizon_days: int) -> None:
    """O horizonte que a trava de vazamento conferiu tem de ser o dos rótulos que chegaram."""
    if snapshot.horizon_days != horizon_days:
        logger.warning("A fonte devolveu unidades que não correspondem ao pedido: horizon_days.")
        raise EvaluationIdentityMismatchError(
            "A fonte devolveu unidades que não correspondem ao pedido."
        )


def _served_units(
    snapshot: EvaluationUnitsSnapshot, settings: Settings
) -> list[tuple[EvaluationUnit, ProcedureHistory]]:
    """As unidades que a rota do paciente serviria, cada uma com o último procedimento dela."""
    served: list[tuple[EvaluationUnit, ProcedureHistory]] = []
    for unit in snapshot.units:
        last = last_procedure_of(unit.values)
        if last is not None and not is_below_minimum_age(
            unit.values.get(AGE_FEATURE), settings.propensity_min_age
        ):
            served.append((unit, last))
    return served


def _common_feature_version(versions: set[str]) -> str:
    """A versão comum dos cortes usados; divergência recusa sem escrever as versões recebidas."""
    if len(versions) != 1:
        logger.warning("A fonte devolveu unidades que não correspondem ao pedido: feature_version.")
        raise EvaluationIdentityMismatchError(
            "A fonte devolveu unidades que não correspondem ao pedido."
        )
    (version,) = versions
    return version


def _weighted_labels(unit: EvaluationUnit) -> list[tuple[str, float]]:
    """Um rótulo por procedimento do dia de retorno, e a unidade inteira pesa 1."""
    labels = sorted(set(unit.outcome_procedure_ids))
    return [(label, 1 / len(labels)) for label in labels]


def _canonical_sha256(
    feature_version: str, catalog: list[str], examples: list[tuple[list[float], str, float]]
) -> str:
    """O hash da versão, do catálogo e das linhas já ordenadas, sem nada da ordem de chegada."""
    payload = json.dumps(
        {"feature_version": feature_version, "catalog": catalog, "examples": examples},
        allow_nan=False,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def _finite_or_zero(value: float | None) -> float:
    return value if value is not None and math.isfinite(value) else 0.0


def _log_training_set(
    examples: list[tuple[list[float], str, float]],
    *,
    feature_version: str,
    used: list[date],
    suppressed: list[date],
    missing: list[date],
) -> None:
    """Registra as contagens e os cortes, nada de unidade."""
    logger.info(
        "Conjunto de treino montado: linhas=%d unidades=%.0f feature_version=%s cortes_usados=%s "
        "cortes_suprimidos=%s cortes_ausentes=%s.",
        len(examples),
        sum(weight for _, _, weight in examples),
        feature_version,
        _dates(used),
        _dates(suppressed),
        _dates(missing),
    )


def _dates(cutoffs: list[date]) -> str:
    return ",".join(cutoff.isoformat() for cutoff in cutoffs) or "nenhum"
