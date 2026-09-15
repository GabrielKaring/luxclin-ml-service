import logging

from app.models.features import FeatureValues

logger = logging.getLogger(__name__)


def completeness(values: FeatureValues) -> float:
    """Fração das features que chegaram com valor, entre 0.0 e 1.0.

    Vetor sem nenhuma feature devolve 0.0: ausência total é o pior caso de
    completude, e não um caso perfeito por vacuidade.
    """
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
    """Registra quanto do vetor veio preenchido, e a janela que o qualificou.

    Quais features vieram nulas fica fora da linha de propósito. Nome de feature
    isolado é esquema, mas "esta veio nula para este cliente" é propriedade da
    paciente, e o `request_id` liga essa linha à requisição que carrega o
    `client_id`. Num domínio clínico, saber que a clínica não tem determinado
    registro de alguém é dado de saúde inferido sem que valor nenhum tenha sido
    escrito. Quais features faltam se investiga na fonte, não pelo log.

    O aviso é reservado ao vetor furado **apesar** de haver histórico
    suficiente, que é o sintoma de materialização quebrada. Cliente novo ou
    esparso cai no caminho normal, porque avisar sobre ele em toda requisição
    ensinaria a equipe a filtrar o nível inteiro.

    A janela entra na linha nos dois lados, o histórico que veio e o mínimo
    aplicado, porque é a comparação entre eles que decide `insufficient_data`, e
    o `feature_version` do snapshot não cobre nenhum dos dois: ele descreve a
    definição de features da origem, não a configuração deste processo. Sem os
    dois números, um vetor arquivado não é reconstituível — a mesma entrada, na
    mesma data, com a mesma versão de feature, pode ter sido servida ou recusada
    dependendo de uma variável de ambiente que ninguém registrou. Nenhum dos
    dois escreve valor de feature, que é a linha que este módulo não cruza.
    """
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
