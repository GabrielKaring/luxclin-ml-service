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
| 0007 | [Sem análise estática externa](0007-sem-analise-estatica-externa.md) | **Substituído pelo 0026.** `ruff`, `mypy` e cobertura no lugar do SonarCloud |
| 0008 | [Métricas em JSON próprio](0008-metricas-em-json-proprio.md) | Sem Prometheus, e o que fazer com o path `/metrics`. **Atualizado pelo 0027**, que admite o Sentry como coletor de erros e transações |
| 0009 | [PII fora do log por allowlist e revisão](0009-pii-em-log-por-revisao.md) | Sem mascaramento por regex, e por quê |
| 0010 | [Credencial de serviço no `/metrics`](0010-credencial-de-servico-no-metrics.md) | Token de serviço, e por que o `/health` fica aberto |
| 0011 | [Erro de domínio para status HTTP](0011-erro-de-dominio-para-status-http.md) | O mapa de 400, 404, 502 e 504 na rota de negócio |
| 0012 | [Data de corte como parâmetro de saída](0012-data-de-corte-como-parametro-de-saida.md) | Pedir snapshot por data antes de a fonte aceitar, e a guarda que torna isso seguro |
| 0013 | [Contrato do vetor antes do conjunto de features](0013-contrato-do-vetor-antes-do-conjunto-de-features.md) | O que qualquer feature tem de respeitar para entrar no vetor |
| 0014 | [Identidade conferida na resposta da fonte](0014-identidade-conferida-na-resposta-da-fonte.md) | O snapshot diz de quem é, e é conferido contra o pedido |
| 0015 | [Supressão de célula pequena na propensão](0015-supressao-de-celula-pequena.md) | Ranking sobre poucos casos identifica paciente, e por isso não é divulgado |
| 0016 | [Contrato do histórico no vetor de propensão](0016-contrato-do-historico-no-vetor-de-propensao.md) | O que o histórico do paciente tem de respeitar para entrar no vetor |
| 0017 | [Contrato da restrição clínica por procedimento](0017-contrato-da-restricao-clinica-por-procedimento.md) | Como a contraindicação por idade atravessa, e por que a falha é fechada |
| 0018 | [Tradução de erro extraída para a borda](0018-traducao-de-erro-extraida-para-a-borda.md) | O mapa do 0011 saiu da rota, e a errata do que isso envelheceu |
| 0019 | [Lista de tokens para rotação sem janela](0019-lista-de-tokens-para-rotacao-sem-janela.md) | Mais de um token de serviço aceito, e o formato do segredo |
| 0020 | [Modelo de próximo procedimento por coorte etária](0020-modelo-de-proximo-procedimento-por-coorte.md) | Confiança, lift, os dois pisos e o corte hit@3 contra a popularidade da faixa |
| 0021 | [Contrato das unidades de avaliação e procedimento do hit@3](0021-contrato-das-unidades-de-avaliacao.md) | A rota que entrega a paciente em T sem identificá-la, e como o gate do 0020 é calculado |
| 0022 | [Próximo procedimento v0.2: a lista da faixa completada pela coorte geral](0022-lista-da-faixa-completada-pela-coorte-geral.md) | A origem de cada sugestão, o `low_confidence` com duas coortes e o holdout que mede a v0.2 |
| 0023 | [Próximo procedimento: critério duplo, massa sorteada e até três tentativas](0023-criterio-duplo-em-massa-sorteada-e-tres-tentativas.md) | Captura do ganho possível sobre a popularidade e não perder para ela, o gerador v2 com padrão sorteado, o oráculo de cada massa e as sementes fixas |
| 0024 | [Próximo procedimento v0.3: a transição para o dia seguinte de atendimento](0024-transicao-para-o-dia-seguinte-de-atendimento.md) | A contagem nova de `procedure-sequences`, com a `feature_version` `v3`, e o desenho e o resultado medido da primeira tentativa do 0023 |
| 0025 | [Próximo procedimento v0.4: um modelo supervisionado treinado por clínica](0025-modelo-treinado-do-proximo-procedimento.md) | O desenho da segunda tentativa do 0023, emendado antes da massa 202: o treino nas transições do `procedure-sequences` em T, a regressão logística com hiperparâmetros fixos, o filtro do par divulgável, o artefato, a condição para ser servido e o resultado medido |
| 0026 | [SonarCloud no serviço de ML](0026-sonarcloud-no-servico-de-ml.md) | O scan no CI com espera do quality gate, a cobertura do job de qualidade e os gates locais que continuam; substitui o 0007 |
| 0027 | [Sentry no serviço de ML, e o que o evento leva](0027-sentry-no-servico-de-ml.md) | O envio só com DSN, sem PII padrão, e o que os hooks tiram do evento; atualiza o 0008 |

Os ADRs 0013 e 0016 decidem sobre código que **ainda não existe**: o dado que a materialização já
entrega e nenhum score deste serviço lê ainda (o 0016 foi emendado para as chaves que ela grava). Os
ADRs 0003 a 0006, o 0017, o 0020 e o 0022 a 0025 estão a cavalo entre as duas listas. O treino e o
artefato que os 0003 a 0006 previam passaram a existir com o 0025, só para o próximo procedimento:
a semente declarada e a mesma função de vetor no treino e na inferência, do 0003; a trava contra
vazamento, do 0004; o `model_version` do artefato e a recusa de subir com artefato inconsistente, do
0005; e o critério de aceite declarado antes do treino, do 0006. Os três eixos que o 0005 exige
saem também na propensão servida, e o resto desses quatro espera um modelo servido sobre dado real.
O filtro do 0017 existe, desligado, e ligá-lo espera o catálogo declarado e a decisão sobre a
vigência da regra clínica; o modelo do 0020 é servido pelas rotas `/api/ml/next-procedure`, e a
avaliação hit@3 contra a popularidade da faixa, que ele fixou antes das rotas como o 0006 exige, foi
medida só sobre dado de seed sintético, e sobre dado real ainda não foi; a v0.2 do 0022 já é servida
pelas mesmas rotas e foi medida na massa sintética de holdout que o script de `scripts/dev/` gera,
onde reprovou o gate, com o resultado registrado no próprio 0022; sobre dado real, também ainda não
foi; o gerador da massa v2 e o oráculo do 0023 existem em `scripts/dev/holdout_mass_v2.py`, e a
regra de aceite dele já foi aplicada à v0.2 nas massas de desenvolvimento; das três tentativas que o
protocolo dele mede, a primeira, a v0.3, foi medida e reprovada, com o registro no item 9 do 0024, a
segunda, a v0.4 do 0025, também, com o registro no próprio 0025, e resta uma; a v0.3 do 0024 já é
servida pelas mesmas rotas, e a contagem `v3` que ela lê vive no backend, sobre cujo build `v3`, no
commit `95fd759`, ela foi medida; o treino, o artefato, o serving e a avaliação da v0.4 do 0025
existem, em `app/training/`, em `app/services/next_procedure_models.py` e no comando de
`app/evaluation/`, mas o modelo treinado não é servido: o padrão de
`ML_NEXT_PROCEDURE_SERVED_MODEL` continua `rule`. Todos valem como contrato para as histórias de ML
que vierem, e é contra eles que o review vai cobrar — o 0013 e o 0016 endereçam quem estiver do
outro lado da fronteira. O 0002 saiu dessa lista: o gateway que ele previa existe em
`app/gateways/feature_store.py`, consumido pela rota de features. O 0021 também saiu: o consumidor
da rota de unidades está no mesmo gateway, e a avaliação que roda sobre ela, em
`app/services/next_procedure_evaluation.py` e no comando de `app/evaluation/`.

Os ADRs 0008 a 0012, o 0014, o 0015, o 0018, o 0019, o 0026 e o 0027 são de outra natureza: decidem
sobre código que **já existe**. Os 0008 a 0010 vieram da US-INFRA-006, e o 0011, o 0012 e o 0014
da US-ML-001, junto da rota que eles descrevem; o 0015 veio da US-ML-006, com a supressão que
`rank_procedures` aplica; o filtro do 0017 veio da US-ML-007, atrás de
`ML_PROPENSITY_CLINICAL_FILTER_ENABLED`; o 0019 veio da LUX-244, com a lista de tokens que a
rotação do segredo exige; o 0026 e o 0027 vieram da LUX-327, com o job `sonarcloud` do CI e o
envio ao Sentry de `app/core/sentry.py`. Eles registram por que as métricas não são Prometheus, por
que o log não mascara texto, como erro de domínio — do gateway ou da própria camada de serviço —
vira status HTTP, por que a data de corte foi escolhida deste lado antes de a fonte aceitá-la, por
que a identidade declarada pela fonte é conferida contra o pedido em vez de copiada dele, por que o
token de serviço é uma lista, por que o SonarCloud se soma aos gates locais sem substituir nenhum e
o que o evento do Sentry leva e não leva. Cada um nomeia o que obrigaria a revisitá-lo: o 0008 diz o
que o substituiria, e o 0009 nomeia o ponto em que o risco muda de tamanho. O 0007, que recusava a
análise estática externa, nomeava o próprio gatilho de revisão, e foi substituído pelo 0026 quando
ele chegou.
