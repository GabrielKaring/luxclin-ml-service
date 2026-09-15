import logging

from app.models.features import FeatureValues

logger = logging.getLogger(__name__)


def completeness(values: FeatureValues) -> float:
    """Fração das features que chegaram com valor, entre 0.0 e 1.0."""
    if not values:
        return 0.0
    return _count_filled(values) / len(values)


def log_completeness(
    values: FeatureValues,
    minimum: float,
    *,
    history_is_sufficient: bool,
    history_days: int,
    minimum_history_days: int,
) -> None:
    """Registra quanto do vetor veio preenchido, e a janela que o qualificou."""
    total = len(values)
    filled = _count_filled(values)
    ratio = completeness(values)
    unexpected_gap = history_is_sufficient and ratio < minimum
    level = logging.WARNING if unexpected_gap else logging.INFO

    if not total:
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
        "Completude do vetor: %.2f (mínimo %.2f), %d de %d features preenchidas, "
        "histórico de %d dias para janela mínima de %d.",
        ratio,
        minimum,
        filled,
        total,
        history_days,
        minimum_history_days,
    )


def _count_filled(values: FeatureValues) -> int:
    return sum(1 for value in values.values() if value is not None)
