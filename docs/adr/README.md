# Decisões de arquitetura (ADR)

Cada arquivo registra **uma decisão**: o contexto que a exigiu, a decisão em si, as alternativas
descartadas e as consequências, inclusive as ruins. ADR não é documentação de código: ele pode
registrar decisão sobre o que ainda não foi escrito, e é isso que o separa de
[`../arquitetura/`](../arquitetura/README.md), que só descreve o que existe.

Um ADR aceito não é reescrito quando a realidade muda: ele é **substituído** por outro, que o cita e
o marca como superado. O histórico da decisão é parte do valor.

| # | Decisão | Tema |
|---|---------|------|
| 0001 | [Serviço de ML em repositório separado](0001-servico-de-ml-em-repositorio-separado.md) | Microsserviço Python, fora do monólito Laravel |
| 0002 | [Acesso a dado externo isolado em gateway](0002-acesso-a-dado-externo-isolado-em-gateway.md) | Onde a chamada à feature store pode viver |
| 0003 | [Identidade de um resultado e reprodutibilidade](0003-reprodutibilidade-de-treino-e-inferencia.md) | `model_version`, `feature_version` e `feature_date` |
| 0004 | [Validação temporal e proibição de vazamento](0004-validacao-temporal-sem-vazamento.md) | Split para frente, sem informação do futuro |
| 0005 | [Rastreabilidade de modelo](0005-rastreabilidade-de-modelo.md) | Os três eixos na resposta e no log |
| 0006 | [Métrica de aceite declarada antes do treino](0006-metrica-de-aceite-antes-do-treino.md) | Corte definido antes, sempre contra baseline |

Os ADRs 0002 a 0006 decidem sobre código que **ainda não existe**: hoje o serviço tem duas rotas
de processo, `/health` e `/metrics`, e nenhum modelo. Eles valem como contrato para as histórias de
ML que vierem, e é contra eles que o review vai cobrar.
