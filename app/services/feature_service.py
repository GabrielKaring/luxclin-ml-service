import logging
from datetime import date
from typing import Protocol

from app.core.config import Settings
from app.models.features import FeatureSnapshot, FeatureVector
from app.services.feature_completeness import log_completeness

logger = logging.getLogger(__name__)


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


class SnapshotIdentityMismatchError(RuntimeError):
    """A fonte devolveu o snapshot de outra clínica ou de outra pessoa.

    Mesma natureza de `FeatureDateNotHonoredError`, e consequência pior: uma
    data errada estraga a resposta, uma identidade errada a atribui a quem não
    é. Servir esse vetor é entregar o histórico de uma paciente rotulado com o
    nome de outra, sem que nada quebre e sem que o número pareça estranho.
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
    _require_matching_identity(snapshot, tenant_id=tenant_id, client_id=client_id)
    _require_honored_date(snapshot, feature_date)
    has_enough_history = snapshot.history_days >= settings.feature_min_history_days
    log_completeness(
        snapshot.values,
        settings.feature_min_completeness,
        history_is_sufficient=has_enough_history,
        history_days=snapshot.history_days,
        minimum_history_days=settings.feature_min_history_days,
    )
    return FeatureVector(
        client_id=snapshot.client_id,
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


def _require_matching_identity(
    snapshot: FeatureSnapshot, *, tenant_id: str, client_id: str
) -> None:
    """Confere que o snapshot recebido é da clínica e da pessoa que foram pedidas.

    É a mesma guarda que `_require_honored_date` faz para a data, no eixo que
    importa mais. A comparação aqui é de igualdade, e não de ordem: não existe
    snapshot legitimamente de outra clínica ou de outro cliente, como existe
    snapshot legitimamente anterior à data pedida.

    Só o consumidor pode fazer esta conferência, porque só ele sabe o que foi
    pedido. A mensagem não cita nenhum dos dois valores: o `detail` da rota vira
    resposta, e um identificador de paciente não vai para o corpo de um erro.

    A recusa é logada porque é o único modo de falha que pode significar dado
    de uma clínica chegando a outra, e o operador precisa saber que aconteceu.
    Não é a única que loga — o gateway registra timeout, falha de transporte,
    status de erro e corpo fora do contrato —, mas sem esta linha ela ficaria
    indistinguível do `502` de corte não honrado, que o `README` manda esperar
    enquanto a fonte não aceitar data. A linha nomeia o eixo que divergiu, e só
    o eixo: `tenant_id` trocado é dado cruzando clínica, `client_id` trocado é
    a paciente errada dentro da mesma clínica, e responder a essas duas com a
    mesma linha obrigaria a investigar a mais grave sem saber que ela
    aconteceu. Nome de campo é esquema; nenhum dos valores é escrito.

    A correlação vem do `request_id`, que está sempre no registro. O `tenant_id`
    entra quando passa pela sanitização do contexto, e a requisição com tenant
    fora de forma é justamente a que tem mais chance de não o ter no log.
    """
    mismatched_fields = [
        field
        for field, requested, received in (
            ("tenant_id", tenant_id, snapshot.tenant_id),
            ("client_id", client_id, snapshot.client_id),
        )
        if requested != received
    ]
    if mismatched_fields:
        logger.warning(
            "A fonte devolveu snapshot que não corresponde ao pedido: %s.",
            ", ".join(mismatched_fields),
        )
        raise SnapshotIdentityMismatchError(
            "A fonte devolveu snapshot que não corresponde ao pedido."
        )


def _require_honored_date(snapshot: FeatureSnapshot, feature_date: date | None) -> None:
    """Confere que o snapshot recebido respeita o corte pedido.

    Roda depois da conferência de identidade, de propósito: conferir a data de um
    documento antes de conferir que o documento é da pessoa certa é a ordem
    invertida da pergunta, e faria a suspeita de vazamento entre clínicas sair
    com a mensagem de data.

    A comparação é `>`, e não `!=`: o vigente numa data pode legitimamente ser
    anterior a ela, porque nem todo dia gera materialização. O que não pode é
    ser posterior. Sem esta guarda, uma fonte que ignore o parâmetro devolve o
    snapshot mais recente e o serviço o serve como se fosse do corte pedido.
    """
    if feature_date is not None and snapshot.feature_date > feature_date:
        raise FeatureDateNotHonoredError("A fonte não respeitou a data de corte pedida.")
