"""O vetor do modelo treinado do próximo procedimento, o mesmo no treino e na inferência.

A montagem fica fora do pacote de treino para que a rota a use sem carregar o treino (ADR 0025,
item 3; ADR 0003).
"""

import math
from collections.abc import Sequence

from app.core.config import DEFAULT_AGE_BANDS, parse_age_bands
from app.models.features import FeatureValues
from app.models.propensity import AgeBand
from app.services.cohort import AGE_FEATURE, band_containing
from app.services.next_procedure_service import (
    ProcedureHistory,
    count_of,
    days_since_of,
    last_procedure_of,
)

VOLUME_FEATURES = ("appointments_count_lifetime", "distinct_procedures_lifetime")
_DEFAULT_AGE_BANDS = tuple(parse_age_bands(DEFAULT_AGE_BANDS))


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
    return feature_vector_with_last(
        values, catalog, age_bands=age_bands, last=last_procedure_of(values)
    )


def feature_vector_with_last(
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


def _finite_or_zero(value: float | None) -> float:
    return value if value is not None and math.isfinite(value) else 0.0
