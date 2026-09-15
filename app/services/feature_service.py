from datetime import date
from typing import Protocol

from app.core.config import Settings
from app.models.features import FeatureSnapshot, FeatureVector
from app.services.feature_completeness import log_completeness


class FutureFeatureDateError(ValueError):
    """Pediram o vetor de uma data que ainda não aconteceu.

    Erro de regra, e não de transporte: a fonte poderia até responder algo, e é
    justamente isso que não pode acontecer. Nenhuma feature pode usar informação
    posterior à data de corte, e uma data futura torna a pergunta inteira
    impossível de responder sem vazamento temporal.
    """


class FeatureDateNotHonoredError(RuntimeError):
    """A fonte devolveu um snapshot posterior à data de corte pedida.

    Não é falha de transporte: a resposta chegou inteira e bem formada, e é o
    conteúdo dela que viola o pedido. Entregar esse vetor seria servir feature
    calculada sobre informação posterior ao corte, que é vazamento temporal sem
    nada quebrar — o modo de falha mais caro, porque o número sai plausível.
    """


class FeatureSource(Protocol):
    """O que esta camada precisa de uma fonte de features, e nada além disso.

    O contrato vive junto de quem consome, não junto da implementação: o
    gateway HTTP o satisfaz por forma, sem herdar nada, e o teste passa um duplo
    sem subir servidor. É o que permite a mesma regra servir inferência online e
    processamento em lote, que leem de lugares diferentes.
    """

    async def fetch_snapshot(
        self, *, tenant_id: str, client_id: str, feature_date: date | None
    ) -> FeatureSnapshot: ...


async def get_feature_vector(
    source: FeatureSource,
    settings: Settings,
    tenant_id: str,
    client_id: str,
    feature_date: date | None = None,
) -> FeatureVector:
    """Monta o vetor vigente de um cliente, ou declara que não há base para ele.

    Histórico abaixo de `feature_min_history_days` devolve `insufficient_data`
    verdadeiro e nenhum valor. A alternativa seria imputar a média da população
    e apresentar o resultado como personalizado, que é o que o ADR 0004 proíbe:
    a incerteza sumiria para dentro do número, onde ninguém mais a enxerga.

    Os dois eixos de identidade acompanham as duas respostas. Vetor sem
    `feature_date` e `feature_version` não é reconstituível depois, e o de dado
    insuficiente precisa deles tanto quanto o outro, porque a resposta também
    foi calculada sobre uma data de corte e uma definição de feature.

    Sem `feature_date`, a resposta é o snapshot vigente. Com ela, é o snapshot
    daquela data, e o `feature_date` devolvido é sempre o que a fonte informou,
    nunca o que foi pedido: quem responde de qual corte veio o dado é quem o
    materializou.
    """
    _reject_future_date(feature_date)
    snapshot = await source.fetch_snapshot(
        tenant_id=tenant_id, client_id=client_id, feature_date=feature_date
    )
    _require_honored_date(snapshot, feature_date)
    has_enough_history = snapshot.history_days >= settings.feature_min_history_days
    log_completeness(
        snapshot.values,
        settings.feature_min_completeness,
        history_is_sufficient=has_enough_history,
    )
    return FeatureVector(
        client_id=client_id,
        feature_date=snapshot.feature_date,
        feature_version=snapshot.feature_version,
        insufficient_data=not has_enough_history,
        values=snapshot.values if has_enough_history else {},
    )


def _reject_future_date(feature_date: date | None) -> None:
    """Recusa data posterior a hoje, sendo "hoje" o dia do relógio do processo.

    O serviço não injeta relógio em lugar nenhum, então a borda é o fuso do
    container: com ele em UTC e a clínica mais atrás, existe uma janela no fim
    do dia local em que D+1 já é hoje aqui e ainda é amanhã lá. Nessa janela o
    pedido passa pela recusa, e passa também pela guarda de honra do corte,
    porque o snapshot que a fonte devolve não é posterior a um corte que está
    no futuro dela: a resposta é o vetor vigente, com o `feature_date` da
    fonte. Ninguém recebe dado do futuro nem `feature_date` mentido, e é
    desfecho aceitável para uma borda de horas.
    """
    if feature_date is not None and feature_date > date.today():
        raise FutureFeatureDateError("feature_date não pode ser posterior a hoje.")


def _require_honored_date(snapshot: FeatureSnapshot, feature_date: date | None) -> None:
    """Confere que o snapshot recebido respeita o corte pedido.

    A comparação é `>`, e não `!=`: o vigente numa data pode legitimamente ser
    anterior a ela, porque nem todo dia gera materialização. O que não pode é
    ser posterior. Sem esta guarda, uma fonte que ignore o parâmetro devolve o
    snapshot mais recente e o serviço o serve como se fosse do corte pedido.
    """
    if feature_date is not None and snapshot.feature_date > feature_date:
        raise FeatureDateNotHonoredError("A fonte não respeitou a data de corte pedida.")
