import logging

from app.models.features import FeatureValues

logger = logging.getLogger(__name__)

ALWAYS_FILLED_FEATURES: tuple[str, ...] = (
    "appointments_count_lifetime",
    "appointments_count_365d",
    "completed_appointments_count_lifetime",
    "revenue_365d",
    "distinct_procedures_lifetime",
)


def completeness(values: FeatureValues) -> float:
    """Fração das features sempre preenchidas que chegaram com valor, entre 0.0 e 1.0."""
    return _count_filled(values) / len(ALWAYS_FILLED_FEATURES)


def log_completeness(
    values: FeatureValues,
    minimum: float,
    *,
    history_is_sufficient: bool,
    history_days: int,
    minimum_history_days: int,
) -> None:
    """Registra quanto do vetor veio preenchido, e a janela que o qualificou."""
    ratio = completeness(values)
    unexpected_gap = history_is_sufficient and ratio < minimum
    level = logging.WARNING if unexpected_gap else logging.INFO

    if not values:
        logger.log(
            level,
            "Vetor sem nenhuma feature: não há completude a medir. "
            "Histórico de %d dias para janela mínima de %d.",
            history_days,
            minimum_history_days,
        )
        return

    logger.log(
        level,
        "Completude do vetor: %.2f (mínimo %.2f), %d de %d features sempre preenchidas, "
        "histórico de %d dias para janela mínima de %d.",
        ratio,
        minimum,
        _count_filled(values),
        len(ALWAYS_FILLED_FEATURES),
        history_days,
        minimum_history_days,
    )


def _count_filled(values: FeatureValues) -> int:
    return sum(1 for name in ALWAYS_FILLED_FEATURES if values.get(name) is not None)
