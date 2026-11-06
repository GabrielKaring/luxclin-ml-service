"""O conjunto de treino do próximo procedimento de uma clínica, nas transições da data pedida.

Cada transição (faixa, último X → próximo Y) do agregado `procedure-sequences` da clínica é um
exemplo, com peso `patients_count` (ADR 0025, itens 1 a 3 emendados).
"""

import hashlib
import json
import logging
from dataclasses import dataclass
from datetime import date

from app.core.config import Settings
from app.models.next_procedure import ProcedureSequenceSnapshot
from app.models.propensity import AgeBandPropensitySnapshot
from app.services.cohort import reject_diverged_aggregate
from app.services.next_procedure_service import SEQUENCES_FEATURE_VERSION, AggregateSource
from app.services.next_procedure_vector import feature_vector

logger = logging.getLogger(__name__)


@dataclass(frozen=True, order=True)
class _Transition:
    age_band: str
    last_procedure_id: str
    next_procedure_id: str
    patients_count: int


@dataclass(frozen=True)
class TrainingSet:
    """As linhas de treino de uma clínica, uma por transição, em ordem canônica.

    `rows`, `labels` e `weights` são paralelas: o vetor da faixa e do último, o próximo
    procedimento e o `patients_count` da transição.
    """

    catalog: list[str]
    feature_version: str
    feature_date: date
    rows: list[list[float]]
    labels: list[str]
    weights: list[int]
    sha256: str


async def build_training_set(
    source: AggregateSource,
    settings: Settings,
    *,
    tenant_id: str,
    feature_date: date,
) -> TrainingSet:
    """Lê as transições da clínica em `feature_date` e as converte em linhas com peso.

    Os X são os procedimentos da propensão geral da clínica; para cada X e cada faixa configurada,
    o agregado de sequências dá as transições. O geral não entra, para não contar duas vezes quem
    está nas faixas. Agregado ausente não tem transição, e transição sem paciente não vira linha.
    Agregado de outra clínica, de outro recorte, de outra data ou de outra `feature_version`
    recusa a clínica inteira.
    """
    propensity = await source.fetch_age_band_propensity(
        tenant_id=tenant_id, age_band=None, feature_date=feature_date
    )
    transitions: list[_Transition] = []
    if propensity is not None:
        _require_matching_propensity(propensity, tenant_id=tenant_id, feature_date=feature_date)
        for procedure_id in sorted({share.procedure_id for share in propensity.procedures}):
            for band in settings.age_bands:
                transitions += await _band_transitions(
                    source,
                    tenant_id=tenant_id,
                    procedure_id=procedure_id,
                    age_band=band.label,
                    feature_date=feature_date,
                )
    transitions.sort()
    catalog = sorted(
        {item.last_procedure_id for item in transitions}
        | {item.next_procedure_id for item in transitions}
    )
    _log_training_set(transitions, feature_date=feature_date)
    return TrainingSet(
        catalog=catalog,
        feature_version=SEQUENCES_FEATURE_VERSION,
        feature_date=feature_date,
        rows=[
            feature_vector(
                item.age_band, item.last_procedure_id, catalog, age_bands=settings.age_bands
            )
            for item in transitions
        ],
        labels=[item.next_procedure_id for item in transitions],
        weights=[item.patients_count for item in transitions],
        sha256=_canonical_sha256(transitions, catalog=catalog, feature_date=feature_date),
    )


async def _band_transitions(
    source: AggregateSource,
    *,
    tenant_id: str,
    procedure_id: str,
    age_band: str,
    feature_date: date,
) -> list[_Transition]:
    aggregate = await source.fetch_procedure_sequences(
        tenant_id=tenant_id,
        procedure_id=procedure_id,
        age_band=age_band,
        feature_date=feature_date,
    )
    if aggregate is None:
        return []
    _require_matching_sequences(
        aggregate,
        tenant_id=tenant_id,
        procedure_id=procedure_id,
        age_band=age_band,
        feature_date=feature_date,
    )
    return [
        _Transition(
            age_band=age_band,
            last_procedure_id=procedure_id,
            next_procedure_id=transition.procedure_id,
            patients_count=transition.patients_count,
        )
        for transition in aggregate.next_procedures
        if transition.patients_count > 0
    ]


def _require_matching_propensity(
    aggregate: AgeBandPropensitySnapshot, *, tenant_id: str, feature_date: date
) -> None:
    """A lista dos X tem de ser da clínica inteira, da data e da contagem pedidas."""
    reject_diverged_aggregate(
        [
            field
            for field, requested, received in (
                ("tenant_id", tenant_id, aggregate.tenant_id),
                ("age_band", None, aggregate.age_band),
                ("feature_date", feature_date, aggregate.feature_date),
                ("feature_version", SEQUENCES_FEATURE_VERSION, aggregate.feature_version),
            )
            if requested != received
        ]
    )


def _require_matching_sequences(
    aggregate: ProcedureSequenceSnapshot,
    *,
    tenant_id: str,
    procedure_id: str,
    age_band: str,
    feature_date: date,
) -> None:
    """As transições têm de ser da clínica, do X, da faixa, da data e da contagem pedidos.

    A `feature_version` aceita é a da contagem que a rota lê ao servir o modelo: outra treinaria
    sobre uma contagem e serviria ao lado de outra.
    """
    reject_diverged_aggregate(
        [
            field
            for field, requested, received in (
                ("tenant_id", tenant_id, aggregate.tenant_id),
                ("procedure_id", procedure_id, aggregate.procedure_id),
                ("age_band", age_band, aggregate.age_band),
                ("feature_date", feature_date, aggregate.feature_date),
                ("feature_version", SEQUENCES_FEATURE_VERSION, aggregate.feature_version),
            )
            if requested != received
        ]
    )


def _canonical_sha256(
    transitions: list[_Transition], *, catalog: list[str], feature_date: date
) -> str:
    """O hash da contagem, da data, do catálogo e das transições já ordenadas."""
    payload = json.dumps(
        {
            "feature_version": SEQUENCES_FEATURE_VERSION,
            "feature_date": feature_date.isoformat(),
            "catalog": catalog,
            "transitions": [
                [item.age_band, item.last_procedure_id, item.next_procedure_id, item.patients_count]
                for item in transitions
            ],
        },
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def _log_training_set(transitions: list[_Transition], *, feature_date: date) -> None:
    """Registra as contagens e a data de referência, nada de transição."""
    logger.info(
        "Conjunto de treino montado: transicoes=%d soma_dos_pesos=%d feature_version=%s "
        "feature_date=%s.",
        len(transitions),
        sum(item.patients_count for item in transitions),
        SEQUENCES_FEATURE_VERSION,
        feature_date.isoformat(),
    )
