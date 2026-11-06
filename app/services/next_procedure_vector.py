"""O vetor do modelo treinado do próximo procedimento, o mesmo no treino e na inferência.

A montagem fica fora do pacote de treino para que a rota a use sem carregar o treino (ADR 0025,
item 3 emendado; ADR 0003).
"""

from collections.abc import Sequence

from app.core.config import DEFAULT_AGE_BANDS, parse_age_bands
from app.models.features import FeatureValues
from app.models.propensity import AgeBand
from app.services.cohort import AGE_FEATURE, band_containing
from app.services.next_procedure_service import last_procedure_of

_DEFAULT_AGE_BANDS = tuple(parse_age_bands(DEFAULT_AGE_BANDS))
_NO_AGE_BAND = "none"


def feature_column_names(catalog: Sequence[str], *, age_bands: Sequence[AgeBand]) -> list[str]:
    """Os nomes das colunas na ordem do `feature_vector`.

    A faixa etária em one-hot com "sem idade" no fim, o último procedimento em one-hot e a
    interação de cada faixa com cada último procedimento.
    """
    bands = [f"age_band={band.label}" for band in age_bands] + [f"age_band={_NO_AGE_BAND}"]
    last = [f"last_procedure={procedure_id}" for procedure_id in catalog]
    interaction = [f"{band}&{procedure}" for band in bands for procedure in last]
    return bands + last + interaction


def feature_vector(
    age_band: str | None,
    last_procedure_id: str | None,
    catalog: Sequence[str],
    *,
    age_bands: Sequence[AgeBand],
) -> list[float]:
    """O vetor de uma faixa e de um último procedimento, nas colunas de `feature_column_names`.

    No treino, a faixa e o último vêm da transição; na inferência, do snapshot. Faixa nula é "sem
    idade", e último procedimento fora do catálogo deixa zeradas as colunas dele e as da interação.
    """
    band_columns = [float(age_band == candidate.label) for candidate in age_bands]
    band_columns.append(float(age_band is None))
    last_columns = [float(last_procedure_id == procedure_id) for procedure_id in catalog]
    interaction = [
        band_column * last_column for band_column in band_columns for last_column in last_columns
    ]
    return band_columns + last_columns + interaction


def age_band_of(values: FeatureValues, age_bands: Sequence[AgeBand]) -> str | None:
    """O rótulo da faixa que a idade do snapshot casa, ou nulo quando não casa nenhuma."""
    band = band_containing(values.get(AGE_FEATURE), list(age_bands))
    return band.label if band is not None else None


def build_feature_vector(
    values: FeatureValues,
    catalog: Sequence[str],
    *,
    age_bands: Sequence[AgeBand] = _DEFAULT_AGE_BANDS,
) -> list[float]:
    """O vetor do snapshot: a faixa da idade e o último procedimento pela regra da rota.

    Do snapshot só se leem a idade e as chaves que escolhem o último procedimento; qualquer outra
    chave é ignorada.
    """
    last = last_procedure_of(values)
    return feature_vector(
        age_band_of(values, age_bands),
        last.procedure_id if last is not None else None,
        catalog,
        age_bands=age_bands,
    )
