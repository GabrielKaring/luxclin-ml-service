from datetime import date

from pydantic import BaseModel, Field

FeatureValues = dict[str, float | None]


class FeatureSnapshot(BaseModel):
    """O que a feature store devolve para um cliente numa data de corte.

    É a tradução da resposta externa para dentro do serviço, feita pelo gateway:
    nenhum dicionário cru atravessa essa fronteira, de modo que um campo
    renomeado do outro lado quebre em um arquivo só. `history_days` vem de lá
    porque só a fonte sabe desde quando existe histórico do cliente; quem decide
    se essa janela é suficiente é a camada de serviço.

    `tenant_id` e `client_id` existem para que o snapshot diga **de quem ele é**,
    e não para serem lidos: são conferidos contra o que foi pedido e nunca
    servidos sem conferência. Sem eles a resposta é indistinguível de uma sobre
    outra clínica ou outra paciente.
    """

    tenant_id: str
    client_id: str
    feature_date: date
    feature_version: str
    history_days: int = Field(ge=0)
    values: FeatureValues


class FeatureVector(BaseModel):
    """O vetor de features servido pela rota interna.

    Carrega `feature_date` e `feature_version` porque um vetor sem eles não é
    reconstituível depois, e nenhuma resposta calculada sobre ele seria
    explicável. Histórico abaixo do mínimo configurado chega aqui como
    `insufficient_data` verdadeiro e `values` vazio: dado insuficiente é uma
    resposta declarada, nunca um número imputado sobre a média da população.

    Nenhum dos dois campos tem padrão de propósito. Um padrão faria o vetor
    nascer se declarando suficiente, e quem esquecesse de propagar a decisão de
    janela serviria cold start como se fosse dado bom, sem nada quebrar.
    """

    client_id: str
    feature_date: date
    feature_version: str
    insufficient_data: bool
    values: FeatureValues
