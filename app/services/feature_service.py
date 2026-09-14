from typing import Protocol

from app.core.config import Settings
from app.models.features import FeatureSnapshot, FeatureVector
from app.services.feature_completeness import log_completeness


class FeatureSource(Protocol):
    """O que esta camada precisa de uma fonte de features, e nada além disso.

    O contrato vive junto de quem consome, não junto da implementação: o
    gateway HTTP o satisfaz por forma, sem herdar nada, e o teste passa um duplo
    sem subir servidor. É o que permite a mesma regra servir inferência online e
    processamento em lote, que leem de lugares diferentes.
    """

    async def fetch_snapshot(self, tenant_id: str, client_id: str) -> FeatureSnapshot: ...


async def get_feature_vector(
    source: FeatureSource,
    settings: Settings,
    tenant_id: str,
    client_id: str,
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
    """
    snapshot = await source.fetch_snapshot(tenant_id=tenant_id, client_id=client_id)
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
