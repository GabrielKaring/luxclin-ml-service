# ADR 0020 — Modelo de próximo procedimento por coorte etária

- **Status:** Aceito, emendado em 2026-11-04 (ver item 7, "Resultado medido sobre seed sintético")
- **Data:** 2026-09-23
- **Atualizado por:**
  - o ADR [0021](0021-contrato-das-unidades-de-avaliacao.md), no item 7, que deixou em aberto de onde a
    unidade de avaliação vem e como o gate é calculado;
  - o ADR [0022](0022-lista-da-faixa-completada-pela-coorte-geral.md), nos itens 1 e 5, cuja rota do
    paciente passa a montar a lista com duas coortes; no item 4, cuja frase do geral passa a valer por
    sugestão; no item 6, cuja conferência de identidade passa a valer também para o agregado do geral;
    e no `model_version` das duas rotas;
  - o ADR [0023](0023-criterio-duplo-em-massa-sorteada-e-tres-tentativas.md), no item 7, para as
    versões medidas em massa sintética pelo protocolo dele: o corte de aceite deixa de ser o gate de
    razão e passa a ser o critério de captura, e o gate continua calculado e reportado. A medição
    sobre dado real continua com o corte do item 7;
  - o ADR [0024](0024-transicao-para-o-dia-seguinte-de-atendimento.md), na definição das contagens
    do Contexto, usada nos itens 1 e 2; no item 1, cuja base do `lift` muda; no item 4, cuja frase
    da evidência muda; no item 6, que ganha a recusa pela `feature_version`; e no `model_version`,
    que muda no item 3 do 0022;
  - o ADR [0025](0025-modelo-treinado-do-proximo-procedimento.md), para a rota do paciente servida
    pelo modelo treinado, e só para ela: no item 1, cuja `confidence` passa a ser a probabilidade do
    modelo e cujo `lift` passa a ser nulo; no item 2, cujo piso de robustez não vale para o modelo
    treinado; no item 4, cuja frase da evidência ganha um prefixo; e no `model_version` dessa rota.

## Contexto

A US-ML-007 pede, para uma paciente, o procedimento que as pacientes da mesma faixa etária costumam
fazer depois do último procedimento dela, e em que janela de tempo. A resposta alimenta o painel de
Análise Preditiva: quem opera a clínica decide a quem ligar e quando.

O dado não sai daqui. O snapshot de features só guarda a contagem e os dias desde a **última**
ocorrência de cada procedimento, e com isso não se reconstrói a ordem entre dois procedimentos. As
contagens de sequência são materializadas no Laravel e servidas pela rota interna
`procedure-sequences`, que devolve, para um procedimento X, uma faixa (ou o geral) e uma data de
corte:

- `cohort_size`: pacientes distintos que fizeram X e puderam ser observados pelo horizonte inteiro;
- `band_size`: pacientes distintos da faixa observáveis no mesmo corte;
- por procedimento Y: `patients_count` (quem fez X e depois Y), `band_count` (quem da faixa fez Y
  depois do primeiro atendimento, na mesma janela) e os percentis p25, mediana e p75 dos dias entre
  a primeira X e a primeira Y seguinte;
- `horizon_days`, hoje 180.

As regras de contagem estão fixadas no produtor e documentadas do lado de lá: âncora na **primeira**
ocorrência de X de cada paciente, paciente distinto por par, X→X contando, censura de quem não pôde
ser observado pelo horizonte, nada depois da `feature_date`. A fonte responde `404` quando não há
linha para (procedimento, faixa) na data vigente, o que inclui a faixa sem ninguém elegível, e quando
X não está no catálogo da clínica. O produtor não suprime nada: devolve contagens brutas e deixa a
decisão de divulgação para este serviço.

O "modelo" desta primeira versão é uma regra de associação por contagem, e não algo treinado. O ADR
[0006](0006-metrica-de-aceite-antes-do-treino.md) vale assim mesmo: regra também é aprovada ou
reprovada contra um baseline, e o número de corte tem de estar escrito antes de alguém olhar o
resultado. Este ADR é esse registro, e também fixa as regras de cálculo que as rotas vão seguir.

## Decisão

### 1. A regra

O `model_version` que este ADR decidiu é `age-band-sequence-0.1.0`. O servido em 2026-11-05 é o
`age-band-sequence-0.3.0`, pelo ADR [0024](0024-transicao-para-o-dia-seguinte-de-atendimento.md),
depois do `age-band-sequence-0.2.0` do ADR [0022](0022-lista-da-faixa-completada-pela-coorte-geral.md).
Para um procedimento X e uma coorte, cada Y vira uma regra X→Y com:

- **`confidence`** = `patients_count ÷ cohort_size`: das pacientes que fizeram X, a fração que fez Y
  depois, dentro do horizonte;
- **`lift`** = `confidence ÷ (band_count ÷ band_size)`: quanto ter feito X aumenta a chance de fazer
  Y, comparado com a chance de qualquer paciente da faixa fazer Y na mesma janela depois de chegar à
  clínica. As duas janelas são simétricas no produtor, e é isso que deixa a divisão honesta;
- **`support_count`** = `patients_count`.

As regras saem ordenadas por `confidence` decrescente, com desempate pelo `procedure_id`, para que a
mesma entrada devolva sempre a mesma lista.

`lift` é **nulo** quando a base não sustenta o número: `band_count` zero, em que a divisão não
existe, ou `band_count` abaixo do piso de privacidade do item 3. A regra continua saindo; só o `lift`
fica de fora. Tirar a regra inteira seria punir a sugestão por um problema do denominador.
`band_size` não precisa de guarda própria: toda paciente da coorte de X está na base, porque a
primeira X nunca é anterior ao primeiro atendimento, então `band_size ≥ cohort_size`, e uma coorte
que gera regra já passou dos dois pisos.

### 2. Piso de robustez, recuo para o geral e ausência de agregado

`ML_NEXT_PROCEDURE_MIN_SUPPORT` (default `20`) é o piso de robustez, contado em pacientes distintos:

- par com `support_count` abaixo do piso **não gera regra**;
- faixa com `cohort_size` abaixo do piso **recai no agregado geral** da clínica para aquele X, com
  `low_confidence = true` e `age_band = null` na resposta. Vale para as duas rotas, a da faixa e a
  do paciente. Faixa sem linha na fonte (`404`) é o caso extremo do mesmo problema, e recai da mesma
  forma;
- o geral abaixo do piso é servido assim mesmo, marcado da mesma forma, e sai **sem regra nenhuma**:
  todo par dele tem `patients_count ≤ cohort_size`, ou seja, também fica abaixo do piso.

O recuo é declarado, não silencioso: `low_confidence` e o `age_band` nulo dizem que a resposta não é
da faixa pedida. Sem essa marcação ele seria a imputação pela média que o item 5 do ADR
[0004](0004-validacao-temporal-sem-vazamento.md) proíbe.

O mesmo número serve para o par e para a coorte porque as duas perguntas são a mesma: há pacientes
distintas o bastante para a proporção não ser ruído? O `ML_PROPENSITY_MIN_SAMPLE` não foi
reaproveitado: ele mede a amostra de uma faixa inteira na propensão, e não o suporte de um par.

Quando nem o geral existe na fonte (`404` também para o geral, ou X fora do catálogo da clínica):

- a **rota da faixa** responde `404`, como a de propensão: não há agregado para (procedimento, faixa);
- a **rota do paciente** responde `200` com o `last_procedure` preenchido pelo que o snapshot diz —
  `procedure_id` e `days_since` —, `procedure_name` nulo, porque o nome só chega pelo agregado,
  `suggestions` vazia e `age_band` nulo, porque nenhuma coorte foi servida. O último procedimento
  continua sendo o último: procedimento removido do catálogo segue gerando chave no snapshot, e pular
  para o penúltimo mudaria o que a resposta diz sem que o painel soubesse.

### 3. Piso de privacidade

`ML_PROPENSITY_MIN_DISCLOSURE_SAMPLE` vale aqui pela mesma regra do ADR
[0015](0015-supressao-de-celula-pequena.md), e continua independente do piso de robustez:

- coorte servida com `cohort_size` abaixo do piso: **nenhuma regra sai**, nem `confidence`, nem
  dias, nem evidência;
- par com `patients_count` abaixo do piso: aquela regra não sai.

O critério do 0015 é o de quais campos, juntos, permitem reconstruir `k` e `n`, e aqui ele alcança
mais um campo: com `confidence` e `lift` na mesma resposta, `band_count ÷ band_size` sai por divisão,
e uma fração em ponto flutuante denuncia o denominador. Por isso o `lift` fica nulo quando
`band_count` está abaixo do piso. Os dias também são dado da célula: com o par abaixo do piso, eles
são suprimidos junto com o resto.

Com os defaults, o piso de robustez (`20`) fica acima do de privacidade (`10`), e o segundo só age
quando alguém baixa o primeiro. Os dois continuam existindo porque respondem a perguntas diferentes,
e afrouxar a robustez não pode afrouxar a privacidade em silêncio.

### 4. Evidência

`evidence.summary` é montada só com o agregado, no formato "de N pacientes de 35-44 anos que fizeram
X nesta clínica, P% fizeram Y em cerca de D dias", em que N é o `cohort_size`, P é a `confidence` em
percentual com uma casa e D é a mediana arredondada pela mesma regra do item 5, para que a frase e o
`expected_on` falem do mesmo dia. Quando a resposta é do geral, a frase diz "atendidas" no lugar da
faixa, como na propensão. O intervalo exibido, quando exibido, é sempre p25–p75; mínimo e máximo não
chegam a este serviço.

### 5. Rota do paciente

- **Último procedimento:** o de menor `procedure_<id>_days_since_last` no snapshot. Empate: o de
  maior `procedure_<id>_count_lifetime`, depois o menor `procedure_id`. Sem nenhuma dessas chaves,
  `last_procedure` é nulo e `suggestions` vem vazia.
- **Faixa e idade:** as mesmas da propensão, lidas de `age_band_years`. Sem idade, `missing_age` e o
  agregado geral. Abaixo de `ML_PROPENSITY_MIN_AGE`, `below_minimum_age` e nenhuma sugestão.
- **`low_confidence`:** verdadeiro quando o que foi servido é o geral, por recuo ou por falta de
  idade. Falso quando nada foi servido — abaixo da idade mínima, sem último procedimento ou sem
  agregado para ele: não há confiança a qualificar numa lista que não existe. Isso **difere** da
  propensão, em que a clínica sem agregado nenhum sai com `low_confidence` verdadeiro; lá ele diz
  que não há base, e aqui essa informação já está no `procedure_name` nulo com a lista vazia.
- **Restrição clínica:** com `ML_PROPENSITY_CLINICAL_FILTER_ENABLED` ligado, Y fora da idade da
  paciente não é sugerido, pela regra do ADR [0017](0017-contrato-da-restricao-clinica-por-procedimento.md).
  A rota da faixa não filtra: ela descreve a coorte, não recomenda para alguém.
- **Janela em datas:** a data do último procedimento é `feature_date − days_since_last`, contada a
  partir da `feature_date` do snapshot e nunca do relógio. `expected_from`, `expected_on` e
  `expected_to` são essa data mais `days_p25`, `days_median` e `days_p75`, arredondados para o dia
  mais próximo com o meio dia para cima (30,5 dias viram 31). O `round` do Python, que arredonda o
  meio para o par, faria percentis iguais na parte fracionária caírem em dias diferentes conforme a
  paridade. `window_status` também é contado contra a `feature_date`: `upcoming` antes de
  `expected_from`, `open` de `expected_from` a `expected_to` inclusive, `overdue` depois. Sugestão
  `overdue` continua saindo: a paciente que passou da janela é justamente a que mais vale a ligação.

### 6. Identidade

As duas rotas devolvem e registram em log `model_version`, `feature_version` e `feature_date`. Na
rota da faixa, a `feature_date` devolvida é a do agregado; na do paciente, a do snapshot, que é o
teto do que entrou no resultado, como na propensão. Pela regra do ADR
[0014](0014-identidade-conferida-na-resposta-da-fonte.md), agregado com `tenant_id`, `age_band` ou
`procedure_id` diferente do pedido é recusado com `502`. Na rota do paciente, também o agregado com
`feature_version` diferente da do snapshot, ou com `feature_date` posterior à dele.

### 7. Métrica de aceite, baseline e gate

Os valores abaixo são o corte que a avaliação tem de cumprir, escritos antes de qualquer medição, e
nenhum resultado os muda (ADR [0006](0006-metrica-de-aceite-antes-do-treino.md)). O único resultado
medido até aqui foi sobre dado de seed sintético, e está registrado no fim deste item, em "Resultado
medido sobre seed sintético".

- **Unidade de avaliação:** a paciente que, numa data de corte T, tem um último procedimento X
  concluído até T, e que concluiu algum procedimento em `(T, T + horizon_days]`. A pergunta é "o que
  ela fez depois", não "se ela voltou": quem não voltou não entra no denominador.
- **Métrica:** hit@3. Acerto é o primeiro procedimento concluído depois de T estar entre as três
  primeiras sugestões calculadas com dado até T. Se o primeiro dia de retorno tem mais de um
  procedimento concluído, basta um deles estar no top-3: a contagem de dias do produtor é por data,
  e a ordem dentro do mesmo dia não é informação. A validação é temporal, nos termos do ADR
  [0004](0004-validacao-temporal-sem-vazamento.md): as regras enxergam só o que aconteceu até T, e o
  desfecho só o que aconteceu depois.
- **Lista curta conta como servida.** O modelo e o baseline são avaliados com as mesmas regras com
  que são servidos — pisos, recuo, supressão e guarda de idade —, porque a pergunta é o que o painel
  mostraria. Unidade cuja lista sai com menos de três itens continua no denominador, e lista vazia é
  erro. Tirar essas unidades premiaria o lado que se cala mais.
- **Baseline:** `age-band-popularity`, a propensão da US-ML-006: os três procedimentos mais realizados
  pela faixa da paciente, sem olhar o último procedimento dela. É o que o painel já mostraria sem
  este modelo, e é contra ele que a sequência tem de se pagar.
- **Gate:** razão `hit@3 do modelo ÷ hit@3 do baseline ≥ 1.3` no **percentil 10** das clínicas
  avaliáveis, na forma de gate por distribuição do item 6 do ADR 0006. Clínica em que o baseline
  zera não tem razão: ela conta como acima do corte se o modelo acertou alguma unidade. Se os dois
  zeraram, ela conta como **abaixo** do corte e é listada com as avaliáveis abaixo do baseline: há
  amostra, e o sinal é que nenhum dos dois serve. Tirá-la da distribuição afrouxaria o percentil 10
  sem aviso.
- **Amostra mínima de avaliação:** 30 unidades de avaliação por clínica no recorte. O "30 pacientes
  com X no recorte" do card é lido assim, contando só quem entra no denominador, porque o que o
  mínimo protege é a razão não ser calculada sobre poucas dezenas de casos. Abaixo disso a clínica é
  declarada **sem avaliação**.
- **Limiar de cold start:** distinto da amostra de avaliação, como o ADR 0006 exige. Para a clínica
  é o piso de robustez do item 2, abaixo do qual nenhuma regra sai; para a paciente, não ter último
  procedimento, e aí a resposta declara `last_procedure` nulo em vez de sugerir a partir da média.
- **Clínica avaliável abaixo do baseline:** não exibe a sugestão. A avaliação lista essas clínicas, e
  o painel deixa de mostrar o card de próximo procedimento para elas. A rota continua respondendo,
  porque este serviço não conhece o resultado da avaliação; ligar o resultado à exibição é trabalho
  da jornada do painel (LUX-124).
- **Erro priorizado:** sugerir um procedimento inútil custa uma ligação e a confiança de quem liga,
  e é esse o erro que a métrica no topo da lista mede. Sugerir um procedimento contraindicado é o
  caro, e não fica por conta da métrica: a guarda de idade e o filtro do ADR 0017 o tiram antes.

Rodar essa avaliação sobre dados reais não faz parte da entrega das rotas. É condição para o painel
exibir o card, e fica registrada aqui para que o corte não seja escolhido depois do resultado.

#### Resultado medido sobre seed sintético

**Medido sobre dado de seed sintético, não representa clínica real.** O número diz como o modelo e o
baseline se saem numa massa com padrão conhecido, medidos pelo procedimento do ADR
[0021](0021-contrato-das-unidades-de-avaliacao.md). Ele não aprova nem reprova o modelo para clínica
nenhuma.

- **Medição:** em 2026-11-04, pelo comando de `app/evaluation/` no commit `9d5fe63` deste serviço.
- **Massa:** o `MlEvaluationHistorySeeder` do `luxclin-backend`, no commit `a95bbe6`, servido pela rota
  de unidades do commit `d2951dc`. São três clínicas sintéticas: Alfa
  (`555c7b6f-e56f-4e7e-a1ff-cae4422f371b`), Beta (`d76508da-ae0d-4144-bf0d-3516cdea13a2`) e Gama
  (`24bc4513-c6a5-4cfa-854c-e57f1496f2e6`).
- **Recorte:** T = 2026-04-18, `horizon_days` 180 e desfecho em `(2026-04-18, 2026-10-15]`.
- **Identidade:** `model_version` `age-band-sequence-0.1.0`, `baseline_model_version`
  `age-band-popularity-0.1.0`, `feature_version` `v2` e `feature_date` 2026-04-18.
- **Volume:** 3 clínicas, das quais 2 avaliáveis e 1 sem avaliação, a Gama, com 18 unidades, abaixo
  das 30. São 663 unidades no denominador, 0 excluídas por não terem último procedimento, e nenhuma
  clínica suprimida ou sem unidade.

| Clínica | Status | Unidades | hit@3 do modelo | hit@3 do baseline | Razão | `low_confidence` (modelo / baseline) |
|---|---|---|---|---|---|---|
| Alfa | `avaliavel` | 376 | 0,6436 (242/376) | 0,4601 (173/376) | 1,3988 | 84 / 53 |
| Beta | `avaliavel` | 269 | 0,5799 (156/269) | 0,5204 (140/269) | 1,1143 | 79 / 52 |
| Gama | `sem_avaliacao` | 18 | 0,0000 (0/18) | 0,6111 (11/18) | sem razão | 18 / 18 |

**Gate: reprovado.** O p10 pelo nearest-rank, sobre n = 2 clínicas avaliáveis, é o ⌈0,1·n⌉-ésimo
menor valor; como ⌈0,2⌉ = 1, é a menor razão: 1,1143, abaixo de 1,3. A Beta é a clínica abaixo do
corte. Nenhuma clínica avaliável ficou abaixo do baseline.

O que o número diz, e só sobre esta massa:

- **Por que reprova.** Com duas clínicas avaliáveis, o p10 é a pior delas, que é a consequência
  negativa que o ADR 0021 assume para dez clínicas ou menos. A Alfa passa sozinha, com 1,3988. Na
  Beta o modelo supera o baseline, mas não pela margem do corte.
- **O peso do recuo.** Das respostas do modelo, 84 de 376 na Alfa e 79 de 269 na Beta saíram com
  `low_confidence`, servidas pelo geral da clínica, por recuo ou por falta de idade (item 5), e não
  pela faixa da paciente.
- **A Gama.** O modelo zera, com 0 de 18, e as 18 respostas saem com `low_confidence`, servidas
  pelo geral da clínica. A leitura coerente com o item 2 é que nenhuma regra saiu do geral, seja
  porque ele ficou abaixo do piso de robustez, seja porque, acima dele, nenhum par alcançou o suporte
  mínimo. O relatório não diz qual dos dois foi. É o caso da clínica pequena das consequências. A
  clínica é declarada sem avaliação e fica fora do gate, e o 11 de 18 do baseline não entra em
  nenhuma razão.

**Limitações.**

- As do ADR 0021: o status e a exclusão dos atendimentos lidos no estado de hoje, não no de T, que
  é viés de seleção; a regra da primeira X da coorte aplicada à última X da unidade; só entra quem
  voltou no horizonte; um `feature_version` só por resposta, o da última linha escrita em T; e o
  corte único, sem janela deslizante.
- A massa é sintética e tem padrão plantado: cada procedimento tem um sucessor preferido, que muda a
  partir dos 35 anos, e a paciente o segue em 60% das visitas. O resultado mede se a regra recupera
  um sinal que foi posto ali, e não se esse sinal existe numa clínica.
- O atendimento concluído sem procedimento não existe na massa, porque `appointments.procedure_id` é
  `NOT NULL` no backend.
- A T depende do dia em que o seeder rodou, que a fixa em hoje − 200 dias. Semeada em outro dia, a
  massa dá outra T, e o número acima vale para a T registrada aqui.
- A medição rodou sobre a massa e a rota dos commits `a95bbe6` e `d2951dc`, num backend com
  mudanças locais não commitadas, entre elas uma no global scope de tenant dos models, a única delas
  no caminho da feature store. As unidades por clínica (376, 269 e 18) batem exatamente com as que o
  seeder anuncia, e essa é a evidência de que a mudança no scope não alterou o recorte por clínica.
  Que ela não teve efeito é inferido da leitura do código, e não foi medido num backend limpo.
- A medição sobre dado real continua pendente até haver produção com a janela do desfecho fechada, e
  é ela, não esta, a condição do parágrafo acima para o painel exibir o card.

**Reprodução.** O comando e a leitura da saída estão no
[README](../../README.md#avaliação-offline-do-próximo-procedimento), seção "Avaliação offline do
próximo procedimento". O roteiro da massa está no `luxclin-backend`, em
`docs/arquitetura/16-feature-store-ml.md`, "Medição local com histórico sintético".

## Alternativas consideradas

- **Ordenar por `lift` em vez de `confidence`.** Descartada para a ordem: lift alto aparece com
  frequência em Y raro, e sugerir o raro na frente do comum custa mais ligações perdidas. O `lift`
  sai em cada regra para quem quiser olhar.
- **Recuo para o geral só na rota do paciente, como na propensão.** Descartada: a rota da faixa com
  coorte abaixo do piso de robustez não teria regra nenhuma, e devolver o geral marcado é mais útil
  que uma lista vazia. A marcação impede que o geral passe pela faixa.
- **Usar `ML_PROPENSITY_MIN_SAMPLE` como piso da coorte.** Descartada pelo item 2: é uma variável de
  outra rota e de outra pergunta.
- **Tirar a regra quando o `lift` não existe.** Descartada pelo item 1: o problema é do denominador,
  não da regra.
- **Pular para o penúltimo procedimento quando o último não tem agregado.** Descartada pelo item 2:
  a sugestão deixaria de ser "depois do último procedimento" sem que a resposta dissesse.
- **Métrica de precisão da janela (acertar o dia).** Adiada: a primeira pergunta é se a sugestão do
  procedimento se paga. A janela é informativa, e medir a calibração dela fica para quando houver
  modelo além da contagem.

## Consequências

**Positivas:** as fórmulas, os pisos e o corte estão escritos antes do código e do resultado; a
regra é explicável em uma frase para quem liga para a paciente; e o baseline é o que o painel já
mostraria, então o gate responde exatamente se esta história acrescenta algo.

**Negativas:** a estatística é medida a partir da **primeira** X de cada paciente da coorte, e é
aplicada à **última** X da paciente consultada. Para quem está repetindo X, a sugestão e a janela
descrevem o comportamento de quem fez X pela primeira vez, e isso é uma aproximação assumida, não
um detalhe. A regra também só enxerga o par (X, Y) e ignora o resto do histórico da paciente.
Clínica pequena passa quase toda pelo recuo para o geral, e a coorte geral é exatamente a média que
o ADR 0004 manda não vender como personalizada — por isso a marcação é obrigatória e não opcional. A
unidade de avaliação exclui quem não voltou, então um hit@3 alto não diz nada sobre quantas pacientes
voltam; essa é outra pergunta, e outra métrica. E o gate por percentil deixa entrar, de propósito,
clínica em que a sequência é pior que a popularidade; o desfecho declarado para ela depende do
painel, que ainda não existe.

**Limitações conhecidas.** Este ADR cobre um lado a mais que o 0015: aqui o piso olha também
numeradores — o par com `patients_count` pequeno não sai, e o `lift` some com `band_count` pequeno —,
então a célula com poucas pacientes que **fizeram** Y está protegida. O lado oposto continua aberto:
`patients_count` perto de `cohort_size` publica que quase todas fizeram Y, e com isso denuncia as
poucas que **não** fizeram. E vale a outra limitação do 0015 sem mudança: a mesma célula consultada
em duas `feature_date` pode ser diferenciada.
