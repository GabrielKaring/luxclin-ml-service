# 07 — Dicionário de features: o que o vetor carrega

Este documento descreve o vetor de features como ele existe no código: o tipo dos valores e o
significado de cada campo. Ele **não lista as features**, porque este serviço não calcula nenhuma —
quem materializa é o Laravel, pela fronteira do ADR
[`0001`](../adr/0001-servico-de-ml-em-repositorio-separado.md), e aqui só chega o snapshot pronto. A
exceção é o vetor do modelo treinado do próximo procedimento, montado aqui a partir da idade e do
último procedimento do snapshot, e descrito no fim.

As regras que uma feature futura tem de respeitar para entrar no vetor são decisão, não descrição, e
ficam no ADR [`0013`](../adr/0013-contrato-do-vetor-antes-do-conjunto-de-features.md).

## O tipo dos valores

Em [`app/models/features.py`](../../app/models/features.py):

```python
FeatureValues = dict[str, float | None]
```

O conjunto é aberto: nem o `FeatureSnapshot` nem o `FeatureVector` enumeram nomes. Acrescentar uma
feature do lado da materialização não exige mudança neste serviço, e um nome que este serviço nunca
viu atravessa sem quebrar. O preço é que nenhum nome errado é pego aqui — uma chave cujo significado
mude sem o nome mudar passa direto, e é para isso que serve o `feature_version`.

No tipo, `None` significa ausência e não zero medido — a regra está na
[`0013`](../adr/0013-contrato-do-vetor-antes-do-conjunto-de-features.md), e quem conta as ausências
é [`feature_completeness.py`](../../app/services/feature_completeness.py).

## Os campos do vetor, além dos valores

| Campo | O que significa |
|---|---|
| `client_id` | O identificador interno do cliente, o que a fonte declarou — conferido contra o pedido, não copiado dele |
| `feature_date` | A data de corte do snapshot, sempre a que a fonte informou, nunca a que foi pedida |
| `feature_version` | A definição de feature vigente naquele snapshot, propagada da fonte sem ser calculada aqui |
| `insufficient_data` | Verdadeiro quando o histórico do cliente não alcança a janela mínima; então `values` vem vazio |

A forma do `client_id` é imposta pelo gateway, não descrita em prosa: `_SAFE_IDENTIFIER` em
[`app/gateways/feature_store.py`](../../app/gateways/feature_store.py) aceita `[A-Za-z0-9._-]{1,64}`
e recusa o resto antes de qualquer chamada HTTP, o que a rota traduz em `400`. A regex também recusa
`.` e `..`, que escapariam do `quote` e resolveriam a chamada para a raiz da fonte.

`feature_date` e `feature_version` são dois dos três eixos de identidade do ADR
[`0005`](../adr/0005-rastreabilidade-de-modelo.md). O terceiro, `model_version`, passou a existir com
a propensão por faixa etária: `app/services/propensity_service.py` declara
`MODEL_VERSION = "age-band-popularity-0.1.0"`, o baseline de popularidade que serve as duas rotas de
propensão enquanto não houver modelo treinado, e `app/services/next_procedure_service.py` declara
`MODEL_VERSION = "age-band-sequence-0.3.0"`, a regra de associação do próximo procedimento. O vetor
de features não o carrega, porque ele identifica a inferência, não o dado de entrada.

## A janela mínima de histórico

`insufficient_data` é decidido em
[`app/services/feature_service.py`](../../app/services/feature_service.py), comparando o
`history_days` que a fonte informou com `settings.feature_min_history_days`. A comparação é `>=`,
então a janela configurada é suficiente e um dia abaixo dela não é. O valor vem de
`ML_FEATURE_MIN_HISTORY_DAYS`, cujo padrão é 90 — o número é configuração, não regra fixa, e a
tabela de variáveis do [`README.md`](../../README.md) é onde ele está declarado.

Quando a janela não alcança, `values` vem **vazio**: os valores do snapshot são descartados em vez
de servidos com a flag ligada. Não existe vetor meio servido.

## Completude

[`feature_completeness.py`](../../app/services/feature_completeness.py) registra em log a **fração
preenchida** do vetor contra o mínimo de `ML_FEATURE_MIN_COMPLETENESS`, com as contagens, mais o
histórico em dias que veio do snapshot e a janela mínima aplicada. A linha sobe a aviso apenas
quando há histórico suficiente e a fração fica abaixo do mínimo, que é o sintoma de materialização
quebrada; cliente novo ou esparso fica no nível informativo.

O denominador **não** é o total de chaves recebidas. É `ALWAYS_FILLED_FEATURES`, as cinco features
que a materialização preenche para qualquer cliente:

| Feature |
|---|
| `appointments_count_lifetime` |
| `appointments_count_365d` |
| `completed_appointments_count_lifetime` |
| `revenue_365d` |
| `distinct_procedures_lifetime` |

O numerador é quantas delas vieram com valor, e a ausência da chave conta igual a `None`. As chaves
esparsas por procedimento, `procedure_<uuid>_*`, só existem para procedimento que a cliente de fato
realizou. Contadas no denominador, elas fariam a completude subir com o repertório da cliente e não
com a qualidade do dado, e por isso ficam fora da conta, nulas ou preenchidas.

É o mesmo divisor do produtor: no `luxclin-backend`, o `FeatureCompletenessService` divide por
`FeatureName::alwaysFilled()`. As duas pontas medem a mesma coisa, então o aviso daqui e a falha do
job de materialização de lá contam a mesma história sobre o mesmo vetor. Na prática, a medida é
**canário de regressão da materialização**, não medida de qualidade da base: essas cinco features
são sempre numéricas quando a materialização funciona.

A lista é **cópia manual** do produtor, e esse é o acoplamento que ela carrega. Ela não depende de
`feature_version`, e nada neste serviço percebe se `alwaysFilled()` mudar do lado Laravel: uma
feature nova ali fica fora da conta aqui, e uma removida passa a contar como sempre ausente e
derruba a fração em todo cliente. É também uma exceção ao conjunto aberto descrito acima, como as
chaves da seção seguinte: renomear uma dessas cinco do lado Laravel exige mudança aqui, no mesmo
movimento.

A linha **não nomeia** a feature que veio nula, e a omissão é deliberada: nome de feature isolado é
esquema, mas "esta veio nula para este cliente" é propriedade da paciente, correlacionável ao
`client_id` pelo `request_id`. O motivo inteiro está em [05-lgpd-e-logs.md](05-lgpd-e-logs.md).

## As chaves que este serviço nomeia

O conjunto aberto tem exceções: chaves cujo nome está escrito no código deste serviço, e que por isso
quebram em silêncio se mudarem do lado Laravel. Além das cinco de completude, acima, são estas:

| Chave | Quem lê | O que o valor significa |
|---|---|---|
| `age_band_years` | `AGE_FEATURE`, em [`cohort.py`](../../app/services/cohort.py) | O **limite inferior** da faixa etária da paciente na `feature_date` — 0 para menor de idade, 18, 25, 35, 45, 55 ou 65 —, e não a idade em anos |
| `procedure_<uuid>_days_since_last` | `last_procedure_of`, em [`next_procedure_service.py`](../../app/services/next_procedure_service.py) | Dias entre a última ocorrência daquele procedimento e a `feature_date`; ausente ou nulo para procedimento que a paciente nunca fez |
| `procedure_<uuid>_count_lifetime` | `last_procedure_of`, só no desempate | Quantas vezes a paciente fez aquele procedimento até a `feature_date` |

A propensão e o próximo procedimento casam esse limite com `ML_AGE_BANDS` e o comparam com
`ML_PROPENSITY_MIN_AGE` como se fosse a idade. Os dois efeitos disso estão no
[`README.md`](../../README.md): casar é exato enquanto todo limite inferior configurado for também
limite da fonte, e a idade mínima erra para o lado seguro.

O significado do valor muda com a `feature_version` da fonte, e este serviço não confere qual veio
antes de ler a idade. Na `v1` do produtor a mesma chave carregava o decênio (`floor(idade/10)*10`);
lido como limite de faixa, um snapshot `v1` segmentaria errado — uma paciente de 29 anos, com valor
20, cairia em `18-24` —, sem nunca deixar menor de idade passar, porque o decênio abaixo de 18 é 0
ou 10. A única conferência de versão que existe é `require_compatible_axes`, que recusa snapshot e
agregado de `feature_version` diferentes: um snapshot `v1` com agregado `v2` dá erro em vez de
segmentar errado. A segmentação errada exige as duas pontas em `v1`, e a guarda de idade mínima
roda antes dessa conferência. Do lado do produtor há só a instrução de rematerializar o histórico
`v1`, num comentário de `config/ml.php` no `luxclin-backend`, não um mecanismo.

As chaves esparsas `procedure_<uuid>_days_since_last` e `procedure_<uuid>_count_lifetime` têm o
formato decidido na emenda do ADR
[`0016`](../adr/0016-contrato-do-historico-no-vetor-de-propensao.md). Só a rota de próximo
procedimento as lê, para achar o último procedimento da paciente: o de menos dias, com empate
decidido pela contagem maior e depois pelo menor `procedure_id`, pelo item 5 do ADR
[`0020`](../adr/0020-modelo-de-proximo-procedimento-por-coorte.md). O trecho do meio precisa ser
UUID, para que uma feature de nome fixo com o mesmo prefixo e sufixo não passe por procedimento.
Valor de dias não finito, negativo ou acima de uma vida inteira fica de fora, com aviso no log. A
propensão não as lê, e o score dela segue sem histórico. No vetor, elas atravessam como qualquer
outra chave, e só ficam de fora da completude.

## O vetor do modelo treinado do próximo procedimento

O modelo treinado do ADR [`0025`](../adr/0025-modelo-treinado-do-proximo-procedimento.md), no item 3
emendado, não lê o vetor de features como ele chega: monta um vetor próprio, só de colunas 0 ou 1,
em [`next_procedure_vector.py`](../../app/services/next_procedure_vector.py). A mesma função,
`feature_vector`, monta o vetor no treino e na inferência, pelo item 3 do ADR
[`0003`](../adr/0003-reprodutibilidade-de-treino-e-inferencia.md).

| Bloco | Colunas | De onde vem, na inferência |
|---|---|---|
| Faixa etária, em one-hot | `age_band=<rótulo>` para cada faixa de `ML_AGE_BANDS`, e `age_band=none` no fim, a categoria "sem idade" | `age_band_years` casado com `ML_AGE_BANDS`; idade ausente, ou que não casa com faixa nenhuma, liga a `age_band=none` |
| Último procedimento, em one-hot | `last_procedure=<procedure_id>` para cada procedimento do catálogo | `last_procedure_of`, a mesma regra da rota; último procedimento fora do catálogo deixa zeradas as colunas dele e as da interação |
| Interação faixa × último | `age_band=<rótulo>&last_procedure=<procedure_id>` para cada par | o produto das duas colunas do par |

Com B faixas e n procedimentos no catálogo, o vetor tem (B + 1) + n + (B + 1)·n colunas. O
**catálogo** da clínica é a união, ordenada por `procedure_id`, dos procedimentos de partida e de
chegada das transições de treino, e fixa a ordem das colunas. Ele e os nomes das colunas ficam no
`manifest.json` do artefato, em `catalog` e `feature_columns`, e a carga recusa o artefato cujas
colunas não são as que as faixas configuradas dão.

Do snapshot, a inferência lê só a idade e as chaves `procedure_<uuid>_*` que escolhem o último
procedimento; qualquer outra chave é ignorada. As contagens por procedimento, os dias e os volumes
de atendimento não entram no vetor: o desenho de 2026-11-05, que os usava, perdeu na medição de
desenvolvimento, e o motivo está na emenda do 0025.

**O exemplo de treino** não é uma paciente: é uma transição do agregado `procedure-sequences` da
clínica, na data de referência do treino, a faixa b, o último procedimento X e o próximo Y. Cada
transição com `patients_count` maior que zero vira uma linha, com o vetor de (b, X), o rótulo Y e o
`patients_count` como peso. As faixas são as de `ML_AGE_BANDS`; o geral da clínica não entra, para
não contar duas vezes quem já está nas faixas. Por isso a coluna "sem idade" e as interações dela
são zero em todas as linhas de treino, e a paciente sem faixa é ordenada só pelo intercepto e pelo
efeito do último procedimento. O agregado não traz linha por paciente, e o treino não lê snapshot
nenhum.

## A tabela que ainda não existe

Um dicionário completo teria uma linha por feature, com definição, janela de agregação, unidade e
fonte. Ela depende de um contrato do conjunto de features com a materialização, que hoje não
existe. A data de corte já faz parte do contrato: o gateway manda `feature_date` na query de toda
chamada que a recebe (`_params`, em
[`app/gateways/feature_store.py`](../../app/gateways/feature_store.py)), a feature store devolve o
snapshot vigente naquela data, e o serviço confere a data que voltou, pelo ADR
[`0012`](../adr/0012-data-de-corte-como-parametro-de-saida.md). Quando o conjunto existir, a tabela
entra aqui, e cada linha vai precisar apontar para a feature que a materialização de fato calcula.
