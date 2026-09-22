# 07 — Dicionário de features: o que o vetor carrega

Este documento descreve o vetor de features como ele existe no código: o tipo dos valores e o
significado de cada campo. Ele **não lista as features**, porque este serviço não calcula nenhuma —
quem materializa é o Laravel, pela fronteira do ADR
[`0001`](../adr/0001-servico-de-ml-em-repositorio-separado.md), e aqui só chega o snapshot pronto.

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
propensão enquanto não houver modelo treinado. O vetor de features não o carrega, porque ele
identifica a inferência, não o dado de entrada.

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
derruba a fração em todo cliente. É também uma exceção ao conjunto aberto descrito acima, como o
`AGE_FEATURE` de `app/services/propensity_service.py`: renomear uma dessas cinco do lado Laravel
exige mudança aqui, no mesmo movimento.

A linha **não nomeia** a feature que veio nula, e a omissão é deliberada: nome de feature isolado é
esquema, mas "esta veio nula para este cliente" é propriedade da paciente, correlacionável ao
`client_id` pelo `request_id`. O motivo inteiro está em [05-lgpd-e-logs.md](05-lgpd-e-logs.md).

## A tabela que ainda não existe

Um dicionário completo teria uma linha por feature, com definição, janela de agregação, unidade e
fonte. Ela depende do contrato da materialização, que hoje não existe — a feature store não aceita
nem a data de corte, como registra o ADR
[`0012`](../adr/0012-data-de-corte-como-parametro-de-saida.md). Quando o conjunto existir, a tabela
entra aqui, e cada linha vai precisar apontar para a feature que a materialização de fato calcula.
