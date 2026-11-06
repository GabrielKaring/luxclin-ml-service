# ADR 0025 — Próximo procedimento v0.4: um modelo supervisionado treinado por clínica

- **Status:** Aceito, emendado em 2026-11-06 (ver "Emenda: a v0.4 treinada nas transições, refeita
  antes da massa 202") e, no mesmo dia, com o registro de M e B na massa 202, antes do oráculo (ver
  "Resultado medido da tentativa 2") e, depois do commit desse registro, com o desfecho (ver
  "Desfecho", na mesma seção)
- **Data:** 2026-11-05
- **Atualiza:** para a rota do paciente servida pelo modelo treinado, e só para ela: o item 1 do
  ADR [0020](0020-modelo-de-proximo-procedimento-por-coorte.md), cuja `confidence` passa a ser a
  probabilidade do modelo e cujo `lift` passa a ser nulo; o item 2 do 0020, cujo piso de robustez
  não vale para o modelo treinado; e o item 4 do 0020, cuja frase da evidência ganha um prefixo. O
  `model_version` dessa rota passa a ser o do artefato da clínica, na forma
  `trained-next-procedure-0.4.0+<sha8>` do item 7, quando o modelo treinado serve, e continua
  `age-band-sequence-0.3.0` quando serve a regra do ADR
  [0024](0024-transicao-para-o-dia-seguinte-de-atendimento.md). A rota da faixa, o piso de
  privacidade do item 3 do 0020, a identidade do item 6 do 0020 e o contrato da resposta não mudam.
  Este ADR é o registro do desenho da segunda tentativa do item 5 do ADR
  [0023](0023-criterio-duplo-em-massa-sorteada-e-tres-tentativas.md), a v0.4, feito antes do código
  e antes de a massa da semente 202 existir. O critério de aceite, as sementes e o protocolo do
  0023 não mudam. O item 8 abaixo acrescenta uma condição para a versão aceita ser servida, e o item
  9 diz como o passo 3 do item 5 do 0023 é cumprido nesta tentativa.

## Contexto

O próximo procedimento é, até aqui, uma regra de associação por contagem. O 0020 diz isso com
todas as letras: "uma regra de associação por contagem, e não algo treinado". As três versões
medidas reprovaram:

- a v0.1, no seed do backend, pelo gate de razão do item 7 do 0020;
- a v0.2, no holdout do ADR [0022](0022-lista-da-faixa-completada-pela-coorte-geral.md), pelo mesmo
  gate;
- a v0.3, na massa da semente 201, pela captura do critério do 0023: 0,4208 no p10, contra 0,50. O
  registro está no item 9 do 0024.

A análise preditiva é parte do trabalho que vai à banca da prova de autoria, e a pergunta "o
modelo aprende alguma coisa, ou só conta?" tem de ter resposta. Este ADR registra a tentativa de
responder com um modelo treinado, medido pelo mesmo critério que reprovou a contagem. A tentativa
vale mesmo que o modelo perca: o treino, a medição e o registro são a entrega, e o resultado entra
como sair.

**O teto das massas de desenvolvimento.** Pela "Referência de desenvolvimento" do 0023, o ganho
possível sobre a popularidade, O − P, vai de 0,0250 a 0,1631 por clínica na massa 101, e de 0,0049
a 0,1315 na 102. Nas nove clínicas elegíveis das duas massas, vai de 0,0525 a 0,1631. É pouco: em
toda clínica, a popularidade da faixa já fica a menos de dezessete pontos de hit@3 do melhor top-3
que a massa permite, e na maior parte delas a menos de dez. Um modelo treinado não tem como
passar desse teto, e a captura de 0,50 pede metade dele, medida contra o desfecho gravado, com o
ruído que o 0023 descreve nas limitações.

**O que um modelo treinado acrescenta.** A regra da v0.3 olha só o par (X, Y), a faixa da paciente
e o geral da clínica. O snapshot traz mais: a contagem e os dias desde a última vez de cada
procedimento que a paciente fez, e o volume de atendimentos dela. Um classificador sobre esse
vetor pode usar o histórico inteiro, e não só o último procedimento, e aprende os pesos com o
desfecho, em vez de recebê-los de uma contagem. Se isso vale alguma coisa nas massas sorteadas do
0023, é o que esta tentativa mede.

**A tentativa 2 de 3.** A v0.3 foi a primeira. Pelo item 5 do 0023, a v0.4 parte do
desenvolvimento, nas massas 101 e 102 e no seed do backend, e não da massa 201: a massa e o
resultado de uma tentativa não entram no desenho da seguinte. Este ADR não usa nada da massa 201
além do que o 0024 já registrou como resultado. Se a v0.4 reprovar, resta a v0.5, com a semente 203.

**Não há dado real.** O serviço ainda não tem clínica em produção com a janela do desfecho fechada.
Os dados de treino e de medição desta tentativa são sintéticos, pelo item 2.

## Decisão

### 1. O exemplo de treino

Um **exemplo de treino** é uma unidade da rota `evaluation-units` do ADR
[0021](0021-contrato-das-unidades-de-avaliacao.md) num **corte de treino** c: as features são os
`values` da unidade, o snapshot dela em c, e o rótulo são os `outcome_procedure_ids`, os
procedimentos do primeiro dia de retorno em `(c, c + 180]`. É a mesma definição de unidade que a
avaliação usa em T, deslocada para trás. A rota já entrega o exemplo, sem nada novo no backend.

Com k procedimentos no primeiro dia de retorno, a unidade vira **k linhas**, uma por procedimento,
cada uma com **peso 1/k**. A soma dos pesos de uma unidade é 1, e a paciente que fez três
procedimentos no dia não vale três vezes a que fez um. É a leitura do item 7 do 0020: a ordem
dentro do mesmo dia não é informação, e acertar qualquer um deles conta como acerto.

Entram as unidades que a rota do paciente serviria, e só elas: a unidade sem último procedimento e
a unidade abaixo de `ML_PROPENSITY_MIN_AGE` ficam fora do treino, porque a rota não sugere nada
para elas.

**Cortes de treino fixos.** Relativos à data de avaliação T, e escritos aqui:

| Corte | Com T = 2026-04-18 | Desfecho até |
|---|---|---|
| T − 180 | 2025-10-20 | 2026-04-18 |
| T − 210 | 2025-09-20 | 2026-03-19 |
| T − 240 | 2025-08-21 | 2026-02-17 |
| T − 270 | 2025-07-22 | 2026-01-18 |

Os quatro cumprem c + 180 ≤ T: o desfecho de todo exemplo de treino termina em T ou antes, e nada
do que acontece depois de T entra no modelo que é medido em T. Os cortes ficam a 30 dias um do
outro para que a mesma paciente apareça em cortes diferentes com históricos diferentes, e param em
T − 270 porque, nas massas do gerador v2, o histórico começa de 30 a 380 dias antes de T, e um corte
mais antigo teria poucas pacientes.

**A trava contra vazamento.** O pipeline de treino recebe T e o horizonte, e **recusa** qualquer
corte com c + horizonte > T, com erro, antes de pedir dado. É a regra do item 2 do ADR
[0004](0004-validacao-temporal-sem-vazamento.md) escrita como código, e não como cuidado de quem
roda.

**O piso de 300.** Se a soma das unidades de treino dos quatro cortes de uma clínica for menor que
300, a clínica **fica sem artefato**, e a rota dela recai na v0.3 pelo item 7. A contagem é em
unidades, que é a soma dos pesos, e não em linhas depois do desdobramento: o dia com três
procedimentos não ajuda a clínica a passar do piso. O número é fixo, escrito antes de qualquer
medição, e é o limiar de cold start da clínica do item 6 do ADR
[0006](0006-metrica-de-aceite-antes-do-treino.md) para o modelo treinado. Ele fica dez vezes acima
da amostra mínima de avaliação de 30 unidades do 0021, porque estimar um classificador com as 75 a
141 colunas do item 3 pede muito mais exemplos que contar acertos.

Um corte suprimido pela rota, ou sem snapshot (`404`), é registrado no manifest do item 6 e não
aborta o treino, desde que sobre ao menos um corte com unidades; a contagem do piso é sobre o que
sobrou.

### 2. Os dados de treino

**De onde vêm.** De duas fontes, as duas sintéticas:

- **a massa do gerador v2** do item 2 do 0023, com o padrão de cada clínica sorteado pela semente:
  as massas 101 e 102 no desenvolvimento, e a massa da semente 202 na medição da tentativa;
- **o seed do backend**, o `MlEvaluationHistorySeeder` do `luxclin-backend`, só no desenvolvimento,
  como o 0023 permite. A T dele depende do dia em que ele roda, como o 0020 registra, e os cortes
  de treino saem dela pela mesma tabela do item 1.

Os dois chegam ao treino pela mesma rota que serve a avaliação, `evaluation-units`, materializada
pelo `ml:build-features --date=c` do backend em cada corte.

**Por que não há dado real.** Nenhuma clínica real tem hoje um histórico em produção com a janela
de 180 dias do desfecho fechada, e o dado de clínica real não sai do backend para fora da rota.
Treinar em dado sintético mede o mecanismo numa família de padrões que quem desenha não escolhe, e
não a assertividade em clínica real, pelo item 6 do 0023.

**O plano para o dado real.** Quando uma clínica tiver histórico de produção com a janela fechada,
o treino roda com o **mesmo pipeline** e os **mesmos cortes relativos** à data de avaliação: T é
uma data cujo desfecho já fechou, pela regra de T + 180 dias antes de hoje que a rota aplica, e os
cortes de treino são T − 180 a T − 270. Nada no pipeline sabe se a clínica é sintética. A medição
sobre dado real continua sendo a do item 7 do 0020, e ligar o modelo em produção depende dela.
Retreino agendado não faz parte desta tentativa.

**Nada de PII.** A rota `evaluation-units` não devolve `client_id`, nome, CPF, nascimento nem data
absoluta. Cada unidade traz um `unit_id` aleatório, gerado a cada resposta e sem relação com o
`client_id`, nem por hash, pelo item 1 do 0021. O `unit_id` serve só para agrupar as linhas da
mesma unidade, e não é gravado no conjunto de treino nem no artefato. A paciente não é ligável
entre cortes: o mesmo `client_id` sai com `unit_id` diferente em cada um. O que entra no treino é:

- a **faixa etária**, lida de `age_band_years`, que é o limite inferior da faixa e não a idade;
- o **histórico de procedimentos**: contagem e dias desde a última vez de cada um;
- o volume de atendimentos e de procedimentos distintos.

O resto do snapshot, como a receita, não entra. A montagem do vetor do item 3 lê uma lista
fechada de chaves, e qualquer chave fora dela é ignorada.

### 3. As features

Só as do snapshot, pela lista fechada abaixo:

- **faixa etária**, em one-hot, pelas faixas de `ML_AGE_BANDS`, com uma categoria "sem idade";
- **último procedimento**, em one-hot, escolhido pela mesma regra da rota, a do item 5 do 0020: o de
  menor `days_since_last`, com desempate pela maior contagem e depois pelo menor `procedure_id`.
  Último procedimento fora do catálogo do treino fica com todas as colunas zeradas;
- **a interação faixa × último procedimento**, em one-hot, uma coluna por par. É ela que deixa a
  logística aprender um sucessor que muda com a faixa. O padrão do gerador v2 muda com o perfil
  etário, e não com a faixa: pelo item 2 do 0023, os cortes dos perfis são idades sorteadas de 25 a
  60, que podem cair dentro de uma faixa do ML, e as pacientes sem data de nascimento têm um perfil
  pela idade que a massa não registra. A faixa é a aproximação do perfil que o snapshot permite;
- **por procedimento do catálogo**: `procedure_<id>_count_lifetime`; `log1p` de
  `procedure_<id>_days_since_last`; e um indicador de ausente, com o `log1p` zerado quando a
  paciente nunca fez o procedimento;
- `appointments_count_lifetime` e `distinct_procedures_lifetime`.

O **catálogo** da clínica é a união, ordenada por `procedure_id`, dos procedimentos que aparecem
nas chaves `procedure_<id>_*` das unidades dos cortes de treino. Ele fixa a ordem das colunas. As
**classes** do modelo são os procedimentos que aparecem como rótulo.

**Quantas colunas.** Com B faixas em `ML_AGE_BANDS` e n procedimentos no catálogo, o vetor tem
(B + 1) + n + (B + 1)·n + 3n + 2 colunas: a faixa com "sem idade", o último procedimento, a
interação, as três por procedimento e os dois volumes. Com as 6 faixas padrão, são 11n + 9. O
catálogo do gerador v2 tem de 6 a 12 procedimentos, pelo item 2 do 0023, e o vetor vai de 75
colunas, com 6, a 141, com 12. O catálogo do treino é o que aparece nas chaves, e pode ser menor
que o da clínica.

**A mesma função** monta o vetor no treino e na inferência, a partir dos `values` de um snapshot e
do catálogo gravado no artefato, pelo item 3 do ADR
[0003](0003-reprodutibilidade-de-treino-e-inferencia.md). Ela é pura: a mesma entrada dá o mesmo
vetor.

### 4. Os candidatos e os hiperparâmetros

Dois algoritmos do scikit-learn concorrem, os dois com os hiperparâmetros fixados aqui, antes de
qualquer medição. Os valores foram escolhidos pelo tamanho do problema, e não por busca: uma
clínica pequena tem de 300 a poucos milhares de unidades de treino, de 6 a 12 classes e de 75 a 141
colunas, pela conta do item 3. Eles **não mudam** depois das medições do desenvolvimento, que
escolhem só o algoritmo.

**Regressão logística multinomial** (`LogisticRegression`):

| Parâmetro | Valor | Por quê |
|---|---|---|
| `penalty` | `"l2"` | encolhe todos os coeficientes sem zerar nenhum, o que mantém a interação faixa × último quando ela tem pouco dado |
| `C` | `0.5` | metade do padrão: regularização um pouco mais forte, porque o número de coeficientes, colunas vezes classes, passa do número de unidades numa clínica perto do piso |
| `solver` | `"lbfgs"` | multinomial com mais de duas classes, e sem sorteio no ajuste, pela hipótese que os testes do treino provam, abaixo |
| `max_iter` | `2000` | folga para convergir com as colunas padronizadas; não convergir é falha, abaixo |
| `class_weight` | `None` | o hit@3 premia acertar o procedimento frequente. Peso balanceado puxaria o raro para cima e trabalharia contra a popularidade que o "não perder" protege |

As colunas numéricas, as contagens, os `log1p` e os volumes, são padronizadas por média e
desvio-padrão **ajustados só nas linhas de treino**, pelo item 3 do 0004, e o padronizador vai
dentro do artefato. As colunas one-hot e os indicadores ficam em 0 e 1. Os pesos 1/k do item 1
entram como `sample_weight`, no padronizador e no classificador: cada unidade pesa 1 também na
média e no desvio-padrão da padronização.

O aviso de não convergência é tratado como **falha de treino da clínica**: ela fica sem artefato,
como abaixo do piso, e a falha é registrada. Um modelo que não convergiu não é servido.

**Gradient boosting por histograma** (`HistGradientBoostingClassifier`):

| Parâmetro | Valor | Por quê |
|---|---|---|
| `learning_rate` | `0.05` | metade do padrão, para que cada árvore corrija pouco |
| `max_iter` | `200` | o dobro do padrão, para compensar a taxa menor. No multiclasse, é uma árvore por classe a cada iteração |
| `max_leaf_nodes` | `15` | metade do padrão: árvores rasas, que não decoram combinações raras |
| `min_samples_leaf` | `40` | o dobro do padrão: nenhuma folha descreve menos de 40 linhas |
| `l2_regularization` | `1.0` | o padrão é zero; uma penalidade nas folhas segura o ajuste em clínica pequena |
| `early_stopping` | `False` | a parada antecipada separa uma validação por sorteio, e o resultado passaria a depender da semente |
| `class_weight` | `None` | pelo mesmo motivo da logística |

O resto fica no padrão da biblioteca, sem amostragem de linhas nem de colunas. O gradient boosting
recebe o mesmo vetor, sem padronização, que árvore não usa, e com os mesmos pesos.

**A semente** é `2026`, passada como `random_state` aos dois, pelo item 2 do 0003. A
reprodutibilidade é **requisito**: com a mesma semente e os mesmos dados, o treino tem de dar o
mesmo artefato. Que os dois algoritmos, com os valores acima, não consumam aleatoriedade nenhuma é
**hipótese**, inferida da documentação e não verificada: o `lbfgs` não sorteia, e o gradient
boosting sem parada antecipada e sem amostragem não deveria sortear. Os testes do treino provam as
duas coisas, por algoritmo:

- **reprodutibilidade:** a mesma semente e os mesmos dados dão o mesmo sha256 do artefato. Se
  falhar, o treino não é reprodutível, o que o 0003 não admite, e o algoritmo não é medido nem
  servido até a causa ser corrigida;
- **semente sem efeito:** sementes diferentes e os mesmos dados dão as mesmas probabilidades. A
  comparação é das probabilidades, e não do sha256, porque a semente fica gravada no estimador e
  muda o arquivo mesmo sem mudar o modelo. Se falhar, o algoritmo consome a semente, e a variância
  de semente que o 0003 manda medir é medida nas massas de desenvolvimento, com sementes
  múltiplas, antes da escolha abaixo, e registrada na emenda da escolha.

Só com os dois passando a variância de semente é nula, e não é medida.

**A escolha entre os dois.** Cada candidato é treinado nos cortes de treino das massas 101 e 102 e
medido pela avaliação completa em T nelas, como o 0023 permite para as massas de desenvolvimento,
com o oráculo delas lido. A medida é a **captura** do item 1 do 0023, (M − B) ÷ (O − P), no **p10
pelo nearest-rank sobre as elegíveis das duas massas juntas**. Com as nove elegíveis registradas
no 0023, ⌈0,9⌉ = 1, e o p10 é a menor captura delas.

- Ganha o candidato de maior p10 da captura.
- Se a diferença entre os dois for de **0,02 ou menos**, ganha a logística: ela é explicável por
  coeficiente, e uma diferença desse tamanho fica dentro do ruído de medição que o 0023 descreve.

A escolha entra **por emenda neste ADR**, com as duas medições, **antes** de a massa da semente 202
ser gerada, e é commitada antes disso. Só o algoritmo escolhido é treinado e medido na 202.

### 5. Como o modelo serve

**Ordenação.** Para a paciente, o modelo dá uma probabilidade a cada classe, e o catálogo é
ordenado por probabilidade decrescente, com desempate pelo menor `procedure_id`, como as regras do
item 1 do 0020. Procedimento do catálogo que nunca apareceu como rótulo tem probabilidade zero e
vai para o fim.

**O filtro do par divulgável.** Cada candidato Y, na ordem, só sai se o par (X → Y), com X o último
procedimento da paciente, existir no agregado `procedure-sequences` em T **acima do piso de
divulgação** do item 3 do 0020 e do ADR [0015](0015-supressao-de-celula-pequena.md):

- primeiro no agregado da faixa da paciente;
- se o par não está na faixa, ou a faixa não sai, no agregado geral da clínica.

É do agregado de onde o par saiu que vêm a janela, `days_p25`, `days_median` e `days_p75`, a frase
de evidência, o `procedure_name` e o `age_band` da sugestão. O que não tem par divulgável é
**pulado**, e o seguinte sobe. A lista para em três; se o catálogo acabar antes, a lista sai curta,
e a lista curta conta como servida na avaliação, como no item 7 do 0020.

O modelo nunca sugere um Y que o agregado não divulgaria. A privacidade continua exatamente a da
v0.3: a sugestão só existe se a célula do par pode ser publicada.

**O piso de robustez não vale para o modelo treinado.** O `ML_NEXT_PROCEDURE_MIN_SUPPORT` do item 2
do 0020 existe para que a proporção de um par não seja ruído. No modelo treinado, a força da
sugestão é a probabilidade aprendida, e a robustez dela é do próprio modelo, pela regularização e
pelo piso de 300 do item 1. Aplicar os dois tiraria do modelo justamente os pares que só ele
sustenta. O piso de privacidade continua valendo, igual.

**Os campos do contrato.** O contrato da resposta não muda:

- `confidence` é a **probabilidade do modelo** para Y, que já está em [0, 1];
- `lift` é **nulo**: ele é uma razão entre contagens da coorte, e não descreve o modelo;
- `expected_from`, `expected_on`, `expected_to` e `window_status` saem da janela do agregado, pelas
  datas do item 5 do 0020;
- a **evidência** ganha o prefixo "Modelo treinado com N retornos desta clínica;", em que N é o
  número de unidades de treino da clínica, e segue com a frase do agregado de onde o par saiu, pelo
  item 5 do 0024. N é uma contagem da clínica inteira, de pelo menos 300, e não de uma célula;
- o `age_band` de cada sugestão e o `low_confidence` da resposta seguem o item 2 do 0022, lidos
  pela origem do par de cada sugestão: faixa ou geral.

**O que não muda na rota.** A escolha do último procedimento, a guarda de idade mínima, o filtro
clínico do ADR [0017](0017-contrato-da-restricao-clinica-por-procedimento.md) quando ligado, a
paciente sem último procedimento, o X sem agregado nenhum e a conferência de identidade do item 6
do 0020 são os mesmos da v0.3. A **rota da faixa** continua na regra: ela descreve a coorte, e não
recomenda para ninguém.

### 6. O artefato

Cada clínica tem o seu, em `ML_NEXT_PROCEDURE_MODEL_DIR/<tenant_id>/`:

- `model.joblib`, o modelo ajustado, com o padronizador quando há;
- `manifest.json`, com:
  - o `tenant_id` da clínica, igual ao nome do diretório;
  - `model_version`, na forma do item 7, o algoritmo, os hiperparâmetros e a semente;
  - T, os cortes de treino pedidos, os que entraram e os que foram registrados como suprimidos ou
    ausentes;
  - o número de unidades e de linhas de treino;
  - o sha256 do conjunto de treino, calculado sobre as linhas canônicas, ordenadas;
  - o catálogo, a ordem das colunas, as classes e a `feature_version` dos snapshots de treino;
  - as métricas internas do treino;
  - o sha256 do `model.joblib`.

**Um modelo por clínica.** Os `procedure_id` são da clínica e o padrão também. Nenhum artefato
mistura dado de duas clínicas, e o diretório de uma clínica só é lido para responder a ela.

**Reprodutibilidade.** Com a mesma semente e os mesmos dados, o treino tem de produzir o mesmo
`model.joblib`, byte a byte, e por isso o mesmo sha256, que é também o que forma o `model_version`
do item 7. É requisito, e não fato verificado: o teste de reprodutibilidade do item 4 o prova, e o
que se faz se ele falhar está lá.

**A carga.** O artefato é lido só de dentro de `ML_NEXT_PROCEDURE_MODEL_DIR`, o diretório de
confiança declarado na configuração. O `manifest.json` é lido e conferido **antes** do
`model.joblib`, e o sha256 do arquivo é conferido antes de desserializá-lo, porque o `joblib`
executa código ao carregar. Na rota, o snapshot com `feature_version` diferente da do manifest é
recusado com `502`, pela regra do ADR [0014](0014-identidade-conferida-na-resposta-da-fonte.md): o
vetor seria montado com uma definição de feature que o modelo não conhece.

O registro de artefatos é carregado na subida do serviço, e cada clínica carregada é declarada em
log com o `model_version` e o sha256 do artefato, pelo item 4 do ADR
[0005](0005-rastreabilidade-de-modelo.md). Um artefato presente e inconsistente, com manifest
inválido, `tenant_id` ausente ou diferente do nome do diretório, sha256 que não bate ou
`model_version` que não corresponde ao sha256, **impede a subida**: é o caso que o item 4 do 0005 manda falhar cedo. A clínica **sem** artefato não é falha,
e recai na v0.3 pelo item 7.

**As métricas internas** do manifest são log-loss e hit@3 **sobre as próprias linhas de treino**,
com os pesos, declaradas como medidas dentro da amostra. Elas não são validação e **não decidem
nada**: nem a escolha do item 4, nem o serving do item 8. Não há partição aleatória de linhas: o
item 1 do 0004 a proíbe em dado com tempo, e a mesma paciente aparece em vários cortes com `unit_id`
diferente, o que faria a partição vazar a paciente de um lado para o outro sem que nada a
detectasse. A validação que vale é a medição em T do item 9.

### 7. Identidade e o modelo servido

O `model_version` do modelo treinado identifica o **artefato**, pelo item 3 do 0005: dois artefatos
diferentes não servem com o mesmo. Ele tem duas partes, na forma
**`trained-next-procedure-0.4.0+<sha8>`**:

- `trained-next-procedure-0.4.0` é o **desenho**: o algoritmo escolhido, as features e os
  hiperparâmetros deste ADR, no mesmo padrão de nome do `age-band-sequence-0.3.0`. Um desenho novo,
  como outras features ou outros hiperparâmetros, muda essa parte;
- `<sha8>` é o **artefato**: os oito primeiros caracteres hexadecimais do sha256 do `model.joblib`
  da clínica. Clínicas diferentes, ou a mesma clínica retreinada com outros dados, dão artefatos
  diferentes, e por isso `model_version` diferente. O mesmo artefato, byte a byte, tem o mesmo
  `model_version`, como o 0005 quer.

O `model_version` é calculado no treino, depois de o `model.joblib` ser gravado, e vai no
`manifest.json`, e não dentro do `model.joblib`, que não pode conter o próprio hash. Na carga, ele é
conferido contra o desenho servido e contra o sha256 do arquivo; o que não bate é o artefato
inconsistente do item 6. A resposta da rota leva o `model_version` do artefato que respondeu, e a
linha de log da subida também, ao lado do sha256 inteiro. O contrato da resposta não muda: o campo
é o mesmo, e só o valor carrega a identidade do artefato. Oito caracteres tornam improvável, e não
impossível, que dois artefatos diferentes saiam com o mesmo `model_version`. Por isso a subida
confere o registro inteiro: dois artefatos com sha256 diferentes e o mesmo `model_version`
**impedem a subida**, como o artefato inconsistente do item 6. Retreinar não resolve, porque o
treino tem de ser reprodutível; a saída é alongar o prefixo, por emenda deste ADR. O hash inteiro
fica no manifest e no log.

`ML_NEXT_PROCEDURE_SERVED_MODEL` escolhe o modelo da rota do paciente:

- `rule`, o **padrão**, serve a v0.3 do 0024;
- `trained` serve o modelo treinado da clínica.

Com `trained` ligado, a clínica sem artefato, por estar abaixo do piso de 300, por falha de
convergência ou por não ter sido treinada, **recai na v0.3**, e o `model_version` da resposta diz
`age-band-sequence-0.3.0`. O recuo é declarado na própria identidade, e não silencioso, pelo item 5
do 0004. O cache de artefatos tem chave por clínica e é só de leitura.

**O padrão só muda para `trained` se a v0.4 for aprovada no aceite do 0023 e na condição de
serving do item 8.** Reprovada, o código do modelo treinado fica no repositório, desligado, como o
filtro do 0017.

### 8. Critério de aceite e condição para ser servido

**O aceite é o critério duplo do item 1 do 0023, sem mudança:** em cada clínica avaliável, a captura
(M − B) ÷ (O − P) `≥ 0.50` no p10 das elegíveis e M ÷ B `≥ 0.97` no p10 de todas as avaliáveis, as
duas pelo nearest-rank, as duas ao mesmo tempo. M é o hit@3 do modelo treinado e B o do baseline
`age-band-popularity`. A massa com menos de três elegíveis declara a tentativa não avaliada, como
lá.

**Para ser servida**, por decisão do Gabriel em 2026-11-05, a versão aceita tem de passar também
em:

- **não piorar a regra servida hoje:** M ÷ M_v0.3 `≥ 0.97` no **p10 pelo nearest-rank** sobre as
  clínicas **avaliáveis**, com M e M_v0.3 da mesma medição;
- com o **mesmo tratamento do denominador zerado** do item 6 do 0021: M_v0.3 zerado com M acima de
  zero conta como acima do corte e entra na ordenação como `+∞`; os dois zerados contam como abaixo
  e entram como `0`.

O 0,97 é o do "não perder" do 0023, pelo mesmo motivo: numa clínica em que a regra já pega quase
tudo o que a massa permite, empatar com ela é o melhor possível, e o corte em 1,0 reprovaria por
empate. Essa condição não muda o aceite. Uma v0.4 aceita e reprovada nela fica registrada como
aceita pelo 0023 e não servida, e o padrão continua `rule`.

**O que a medição traz, por clínica:** o modelo treinado, a v0.2, que o passo 3 do item 5 do 0023
exige, a v0.3 e a popularidade, com o hit@3, os acertos sobre as unidades, a razão sobre a
popularidade e o `low_confidence` de cada um, e a razão M ÷ M_v0.3. Sai também, **só como leitura**,
o hit@3 do modelo treinado **sem o filtro do par divulgável** do item 5, a ordem do modelo tal como
ele a dá: a diferença entre os dois diz quanto a privacidade custa ao modelo. Esse número não decide
nada e não é servível.

Continuam reportados sem corte, pelo item 1 do 0023: M ÷ B no p10 contra 1,3, o hit@3 no p10 contra
0,70 e M ÷ O por clínica.

### 9. A medição da tentativa

A v0.4 é medida pelo item 5 do 0023, na massa da semente 202, **uma vez**. O passo 3 do item 5 do
0023 pede a v0.2 e a versão nova "sobre a mesma massa e o mesmo build". Como na v0.3, pelo item 7
do 0024, o mesmo build não existe: a v0.2 lê a contagem `v2` e o serviço de hoje recusa qualquer
agregado que não seja `v3`. O passo é cumprido nesta ordem, e só se lê o que cada passo diz:

1. **Massa.** A massa da semente 202 é gerada e aplicada uma vez. Lê-se o sha256 do SQL e os volumes
   do resumo do gerador. O arquivo do oráculo não é aberto.
2. **Cortes de treino.** Com o backend na contagem `v3`, o build é feito nos quatro cortes do item 1.
3. **Treino.** O algoritmo escolhido no item 4 é treinado em cada clínica da massa, pelo comando de
   treino, sem que ninguém leia o resultado dele. As métricas internas do manifest não alimentam
   decisão nenhuma. Lê-se só quantas clínicas ficaram com artefato.
4. **Build `v2` em T.** Com o backend na contagem `v2`, o build em T é feito, e a v0.2 é medida
   sobre ele, com o código que a mediu no 0023. O relatório é gravado em arquivo e **não é aberto**.
   Dele se extrai só o número de unidades por clínica.
5. **Build `v3` em T.** Com o backend na contagem `v3`, o build em T é refeito, e o modelo treinado,
   a v0.3 e a popularidade são medidos **num comando só**, sobre ele. O relatório é gravado e não é
   aberto, e dele se extrai só o número de unidades por clínica.
6. **Unidades.** As unidades por clínica dos dois relatórios e do resumo do gerador são comparadas,
   com a regra do passo 4 do item 7 do 0024: divergindo, a medição para, os relatórios são
   descartados sem ser abertos e os builds são refeitos; batendo, os relatórios são abertos.
7. **Registro de M e B.** Pelo formato do item 5 do 0023, com a semente, T, o sha256 do SQL, os
   commits do código medido, os sha256 dos artefatos e o volume. O critério usa M e B do build
   `v3`, da mesma execução, e a condição do item 8 usa M e M_v0.3 também dela. O registro é
   **commitado antes** de o oráculo ser aberto: no 0024, o oráculo foi aberto antes do commit, e o
   commit é a prova da ordem.
8. **Oráculo.** Só depois do commit, o arquivo do oráculo é aberto, e a captura, o desfecho do item
   1 do 0023, a condição de serving do item 8 e o viés do item 11 são calculados e registrados por
   emenda neste ADR.

Nada deste desenho é ajustado depois de olhar a massa 202: nem os cortes, nem o piso, nem as
features, nem os hiperparâmetros, nem o algoritmo escolhido.

### 10. A propensão continua descritiva

A propensão por faixa, do ADR 0015 e da US-ML-006, **não é treinada** nesta tentativa. Ela continua
estatística descritiva, por três motivos:

- ela responde **o que a faixa faz**, e não o que esta paciente vai fazer. É uma pergunta
  descritiva, e a resposta certa a ela é uma contagem;
- ela é o **baseline** do critério do 0023. Treinar a mesma pergunta tiraria da medição o
  contraponto contra o qual o modelo é julgado: o "não perder" passaria a comparar um modelo com
  outro;
- ela já é explicável numa frase, "das N pacientes de 35-44 anos, P% fizeram Y", e é isso que o
  painel mostra ao lado da sugestão.

### 11. Viés por faixa etária

O relatório da medição traz o **hit@3 por faixa etária**, por clínica, do modelo treinado, da v0.3
e da popularidade, com a categoria "sem idade". As faixas de cada clínica somam o total dela.

**Faixa sistematicamente prejudicada**, pela regra escrita aqui, antes da medição:

- uma célula (clínica, faixa) só conta com **30 unidades ou mais**, a amostra mínima do 0021.
  Abaixo disso, a célula sai no relatório e não entra na regra;
- uma faixa é **sistematicamente prejudicada** quando o hit@3 do modelo treinado fica **abaixo do
  da popularidade naquela faixa** em **metade ou mais** das clínicas avaliáveis em que a célula
  conta;
- a faixa com menos de três clínicas em que a célula conta é declarada **sem leitura**, e não é
  julgada.

**O que se faz.** A faixa prejudicada é registrada no resultado, com as células. Nesta tentativa
não há ajuste nenhum: mudar o modelo por faixa depois de olhar a massa 202 é o que o item 5 do 0023
proíbe. Se a v0.4 for aprovada e servida, o recuo para a popularidade naquela faixa fica registrado
como trabalho futuro, a ser avaliado com desenho próprio.

## Alternativas consideradas

- **Uma rota nova `training-examples` no backend.** Uma rota que devolvesse os exemplos de treino
  prontos, inclusive das pacientes que não voltaram. Descartada: a `evaluation-units` num corte
  anterior já entrega o exemplo, com o snapshot, o desfecho e a pseudonimização do 0021, e o rótulo
  desta tentativa é o procedimento do retorno, que só existe para quem voltou. Uma rota nova seria
  um contrato a mais entre dois repositórios, para dado que este desenho não usa. Só volta se um
  modelo futuro precisar de quem não retornou.
- **Um modelo global entre clínicas.** Mais dado por modelo, e a clínica pequena herdaria o padrão
  das grandes. Descartada: os `procedure_id` são de cada clínica, o catálogo e o padrão também, e um
  modelo global misturaria dado de clínicas diferentes num artefato só, contra o isolamento de
  tenant do serviço. Traduzir procedimentos entre clínicas por nome exigiria um catálogo comum que
  não existe.
- **Janela deslizante ou mais cortes.** Mais cortes, ou cortes mais próximos, dariam mais exemplos.
  Descartada para esta tentativa: cada corte é um build a mais por massa, pelo custo das
  Consequências, e cortes a menos de 30 dias repetem quase o mesmo snapshot da mesma paciente, com o
  mesmo rótulo, o que soma linhas sem somar informação. Fica como evolução, nos termos do 0004.
- **Um ranqueador LambdaMART, como o do LightGBM.** Otimiza diretamente a ordem do topo da lista, que
  é o que o hit@3 mede. Descartada: traz uma dependência a mais, nativa, para um problema de 6 a 12
  classes em que o classificador multiclasse já dá uma ordem por probabilidade; e a probabilidade
  vira a `confidence` do contrato, que um escore de ranqueamento não daria sem calibração.
- **Aplicar o piso de robustez ao modelo.** Descartada pelo item 5: a robustez do modelo é a
  regularização e o piso de 300, e o piso de robustez cortaria os pares que só o modelo sustenta,
  reduzindo o modelo à regra. O piso de privacidade continua.
- **Mudar o contrato para aceitar janela nula.** Deixaria o modelo sugerir Y sem par divulgável,
  com `expected_from`, `expected_on` e `expected_to` nulos. Descartada: muda o contrato com o
  backend e com o painel, que usam a janela para decidir quando ligar, e o Y sem par divulgável é,
  por definição, uma célula que o 0015 não deixa publicar. O custo do filtro é medido como leitura
  pelo item 8.
- **Métricas internas sobre uma partição aleatória das linhas.** Descartada pelo item 6: o 0004
  proíbe a partição aleatória em dado com tempo, e a mesma paciente em vários cortes vazaria de um
  lado para o outro.
- **Pesos de classe balanceados.** Descartada pelo item 4: o hit@3 premia o frequente.

## Consequências

**Positivas:** o próximo procedimento passa a ter um modelo supervisionado, treinado sobre o
histórico de cada clínica, e medido pelo mesmo critério que reprovou a contagem, sem afrouxar
nada; os cortes, o piso, as features, os hiperparâmetros, a regra de escolha do algoritmo, a
condição de serving e a regra de viés estão escritos antes do código e da massa 202; o contrato da
resposta não muda, e a privacidade continua a do agregado; e o recuo para a v0.3 é declarado no
`model_version`.

**Negativas:**

- **Dependências de ML na imagem.** O scikit-learn, o numpy e o joblib entram no serviço, com o
  tamanho e as atualizações de segurança que isso traz.
- **Artefato por clínica.** Cada clínica tem um arquivo a treinar, guardar e carregar, e o serviço
  só serve o modelo treinado de quem tem artefato no diretório.
- **Sem retreino.** O artefato é treinado uma vez, numa T. A rota servida com `feature_date`
  posterior usa um modelo que não viu o que veio depois de T, e envelhece até alguém treinar de novo.
- **Dois caminhos de serving.** Enquanto o padrão for `rule`, o modelo treinado é código que só a
  medição exercita em dado de massa.
- **O filtro do par prende o modelo ao agregado.** O modelo só sugere o que a contagem `v3` divulga
  para X, e o que ele sabe a mais sobre a paciente só reordena esses pares.

**Limitações conhecidas.**

- **Só entra quem voltou.** O exemplo de treino é a unidade do 0021, que só existe para a paciente
  que voltou em até 180 dias. O modelo aprende o que fazem as que voltam, e não diz nada sobre quem
  não volta, como a avaliação.
- **O build de data passada usa o estado atual do banco.** O `ml:build-features --date=c` corta os
  atendimentos por data, mas lê o status e a exclusão no estado de hoje, a limitação do 0021, e isso
  vale para os quatro cortes de treino. Nas massas, que não mudam depois de aplicadas, o efeito não
  aparece; numa clínica real, aparece.
- **Os cortes antigos têm menos pacientes.** Em T − 270, só entra quem começou o histórico antes
  dele. O conjunto de treino pende para as pacientes mais antigas da clínica, e a clínica nova pode
  ficar abaixo do piso de 300.
- **A mesma paciente em vários cortes.** Os quatro cortes repetem pacientes com `unit_id`
  diferente, e as linhas não são independentes: quem tem histórico longo e volta com frequência pesa
  mais no treino. Não há como corrigir sem ligar a paciente entre cortes, o que o 0021 impede de
  propósito.
- **O custo de materializar.** Cada massa pede o build em cinco datas, os quatro cortes e T, e a
  medição da tentativa pede ainda o build `v2` em T, pelo item 9. Pelo 0023, uma massa de oito
  clínicas tem perto de 100.000 atendimentos, e o build em T das massas 101 e 102 juntas levou 23 s;
  o tempo dos cortes não foi medido.
- **A variância de semente depende de uma hipótese.** Pelo item 4, ela só deixa de ser medida se os
  testes do treino mostrarem que a semente não muda o modelo; até lá, que os dois algoritmos não
  sorteiam nada com estes valores é inferência. A variância de janela do 0004 não é medida: o modelo
  é medido numa T só.
- **O `joblib` executa código ao carregar.** A conferência do sha256 do manifest protege contra
  arquivo corrompido ou trocado sem o manifest, e não contra quem escreve nos dois. A defesa é o
  diretório de confiança, que só quem faz o deploy escreve.
- **A massa tem quase a forma que o modelo recebe.** O gerador v2 planta um sucessor que depende
  do último procedimento e de um perfil etário. As features do item 3 têm o último procedimento,
  mas não o perfil: têm a faixa do ML, e, pelo item 2 do 0023, os cortes dos perfis são idades
  sorteadas de 25 a 60 que podem cair dentro de uma faixa, e as pacientes sem data de nascimento
  têm um perfil que a massa não registra e caem em "sem idade". Onde faixa e perfil divergem, o
  modelo vê uma mistura de perfis. Passar diz que o modelo recupera essa família de padrões pela
  aproximação da faixa, pelo item 6 do 0023, e não que ela é a de uma clínica real.
- Valem as limitações da avaliação registradas no 0020, no 0021, no 0022, no 0023 e no 0024.

## Emenda: a v0.4 treinada nas transições, refeita antes da massa 202

**Data:** 2026-11-06

O texto acima é o desenho decidido em 2026-11-05, antes do código e antes da massa 202, e fica como
está. Em 2026-11-06, com o código desse desenho pronto, ele foi medido nas massas de
desenvolvimento 101 e 102, e perdeu para a popularidade e para a v0.3. Esta emenda registra a
medição, a causa medida e o desenho que a substitui. O desenho novo é fixado e commitado **antes**
de a massa da semente 202 ser gerada, e é ele, e não o de 2026-11-05, que a tentativa 2 do 0023
mede.

**O que esta emenda quebra, e o que ela não quebra.** O item 4 dizia que os hiperparâmetros não
mudariam depois das medições do desenvolvimento, que escolheriam só o algoritmo. Esta emenda muda
mais do que isso: o exemplo de treino, os dados, as features e o algoritmo, e escolhe o `C` por
medição. A promessa do item 4 não é cumprida, e isso fica dito aqui. A proteção que o 0023 exige
continua: pelo item 5 do 0023, a tentativa parte do desenvolvimento, nas massas 101 e 102, que
existem para isso, e a massa da tentativa não entra no desenho. Nada da massa 201 entra além do
que o 0024 já registrou, e a 202 não existe. Depois que ela existir, nada deste desenho muda.

### A medição de desenvolvimento

**Medição de desenvolvimento, não vale como aceite.** Recorte e versões, comuns a tudo o que segue:

- **Massas:** as 101 e 102 do 0023, com T = 2026-04-18, `horizon_days` 180 e desfecho em
  `(2026-04-18, 2026-10-15]`.
- **Código:** o backend `luxclin-backend` na `develop`, commit `a387c57`, com a contagem `v3`; este
  serviço no commit `e4df465`, com o desenho de 2026-11-05 implementado. Semente `2026`.
- **Cortes de treino materializados:** os quatro do item 1, 2025-10-20, 2025-09-20, 2025-08-21 e
  2025-07-22, e, só para o diagnóstico abaixo, mais nove, de 2025-10-05 a 2025-04-23. As nove datas
  extras não ficam a 15 dias umas das outras: o que vai de 15 em 15 dias, de T − 180 a T − 360, é o
  conjunto dos treze cortes.
- **O oráculo** das duas massas é o já lido na "Referência de desenvolvimento" do 0023, de onde vêm
  O e P das capturas abaixo.

**Duas origens de número, que não se misturam.** A medição do desenho de 2026-11-05, na tabela 1,
saiu do **comando de avaliação** deste serviço, com o filtro do par divulgável do item 5: os hit@3,
as razões por clínica e os p10 das duas massas juntas são os do relatório dele. Os p10 por massa
foram calculados pelo nearest-rank sobre as razões do relatório, e as capturas são **derivadas**,
com o M e o B de quatro casas do comando e o O e o P do 0023. Todo o resto, nas tabelas 2 e 3,
saiu de **diagnósticos** feitos fora do repositório, sobre as mesmas unidades em T: o hit@3 ali é o
do **top-3 bruto** do modelo, sem o filtro do par, e sem a guarda de convergência. Os diagnósticos também não seguem todos os detalhes do desenho novo: a lista dos X
lidos e o catálogo deles vieram das unidades em T, e não do agregado de propensão do item 1
emendado, e o `max_iter` foi 3000. O hit@3 do desenho novo nas massas 101 e 102 **vai ser refeito
pelo comando de avaliação**, com o filtro, depois do código deste desenho e antes da massa 202, com
a regra do item 9 ajustado. Os números de diagnóstico abaixo explicam a decisão, e não são
resultado do modelo servido.

**Tabela 1: o desenho de 2026-11-05, logística, pelo comando de avaliação.** M é o modelo treinado
com o filtro do par, B a popularidade, M_v0.3 a regra do 0024, e "M sem filtro" a leitura do item 8.
A captura só sai nas elegíveis do 0023.

| Massa | Clínica | M | B | M_v0.3 | M sem filtro | M ÷ B | M ÷ M_v0.3 | Captura |
|---|---|---|---|---|---|---|---|---|
| 101 | `9d5ffbf8` | 0,5423 | 0,5456 | 0,6068 | 0,5365 | 0,9940 | 0,8938 | −0,0490 |
| 101 | `3231da22` | 0,7143 | 0,7414 | 0,7424 | 0,7143 | 0,9634 | 0,9621 | — |
| 101 | `57803303` | 0,7882 | 0,7767 | 0,7996 | 0,7882 | 1,0148 | 0,9857 | 0,1355 |
| 101 | `6b2df2d8` | 0,5644 | 0,6000 | 0,6626 | 0,5644 | 0,9407 | 0,8519 | −0,6781 |
| 101 | `fd5ad040` | 0,3833 | 0,3801 | 0,4406 | 0,3833 | 1,0084 | 0,8698 | 0,0241 |
| 101 | `6e0e73b5` | 0,5386 | 0,6084 | 0,6157 | 0,5386 | 0,8852 | 0,8747 | — |
| 101 | `7a9a7457` | 0,5365 | 0,4565 | 0,5672 | 0,5365 | 1,1753 | 0,9460 | 0,4905 |
| 101 | `3f226d72` | 0,6921 | 0,6344 | 0,7106 | 0,6921 | 1,0908 | 0,9739 | 0,5912 |
| 102 | `ac61fba4` | 0,6635 | 0,6823 | 0,7064 | 0,6635 | 0,9725 | 0,9393 | — |
| 102 | `946415d8` | 0,6079 | 0,6705 | 0,6601 | 0,6067 | 0,9066 | 0,9209 | — |
| 102 | `bfd2fbc2` | 0,5917 | 0,6045 | 0,6140 | 0,5885 | 0,9789 | 0,9637 | — |
| 102 | `23a72d66` | 0,6140 | 0,6244 | 0,6414 | 0,6117 | 0,9834 | 0,9572 | — |
| 102 | `1473bddd` | 0,6938 | 0,7461 | 0,7361 | 0,6915 | 0,9299 | 0,9425 | — |
| 102 | `b6660f04` | 0,6277 | 0,6455 | 0,6531 | 0,6277 | 0,9724 | 0,9611 | −0,3032 |
| 102 | `96cee06a` | 0,5713 | 0,5374 | 0,6196 | 0,5713 | 1,0629 | 0,9220 | 0,2892 |
| 102 | `b723d0c0` | 0,4764 | 0,4800 | 0,5840 | 0,4740 | 0,9924 | 0,8157 | −0,0274 |

| p10, nearest-rank | Massa 101 | Massa 102 | As duas juntas |
|---|---|---|---|
| Captura, nas elegíveis | −0,6781 (n = 6) | −0,3032 (n = 3) | −0,6781 (n = 9) |
| M ÷ B | 0,8852 | 0,9066 | 0,9066 |
| M ÷ M_v0.3 | 0,8519 | 0,8157 | 0,8519 |

O modelo fica abaixo da v0.3 nas 16 clínicas, e abaixo da popularidade em onze. Pela regra do item
8, ele reprovaria no aceite e na condição de serving.

**O gradient boosting não foi medido.** Os 16 artefatos foram treinados, mas a avaliação não
terminou: o `predict_proba` por unidade consumiu cerca de 4,5 h de CPU com o OpenMP sem acabar, e,
com `OMP_NUM_THREADS=1`, também não acabou antes de o desenho ser abandonado. A escolha entre os
dois algoritmos do item 4 não chegou a ser feita.

**A causa medida.** O desenho de 2026-11-05 treina em cortes de 180 a 270 dias antes de T, e o
histórico da paciente nesses cortes é muito menor que em T: a média de
`appointments_count_lifetime` das unidades servidas vai de 1,7 a 2,6 nos cortes, e de 4,4 a 4,7 em
T. As contagens, os dias e os volumes do item 3 são aprendidos numa distribuição e aplicados em
outra. No diagnóstico, o mesmo treino nos mesmos cortes, com o vetor reduzido a faixa, último
procedimento e interação, ganhou do vetor inteiro nas 16 clínicas, de +0,0146 a +0,0929 no hit@3
bruto. Os dois números estão na saída gravada dos scripts de diagnóstico locais, fora do
repositório, descritos aqui. E o treino por corte vê, de cada paciente, uma transição por corte, a do corte para o primeiro retorno.

**Tabela 2: variantes por unidade, diagnóstico, top-3 bruto.** Todas com faixa, último
procedimento e interação, logística sobre as unidades dos cortes:

- `bl_c4`: os quatro cortes do item 1, `C` 0,5;
- `bl_c13`: treze cortes, de T − 180 a T − 360, de 15 em 15 dias, `C` 0,5;
- `share_c13`: o `bl_c13` com, por procedimento, a fração dos atendimentos da paciente e o indicador
  de nunca feito, que não crescem com o tamanho do histórico;
- `bl_c13_C2`: o `bl_c13` com `C` 2.

| Massa | Clínica | M_v0.3 | B | `bl_c4` | `bl_c13` | `share_c13` | `bl_c13_C2` |
|---|---|---|---|---|---|---|---|
| 101 | `9d5ffbf8` | 0,6068 | 0,5456 | 0,5618 | 0,5645 | 0,5443 | 0,5658 |
| 101 | `3231da22` | 0,7424 | 0,7414 | 0,7362 | 0,7143 | 0,7132 | 0,7122 |
| 101 | `57803303` | 0,7996 | 0,7767 | 0,8014 | 0,7970 | 0,7979 | 0,7882 |
| 101 | `6b2df2d8` | 0,6626 | 0,6000 | 0,6086 | 0,6061 | 0,5939 | 0,6123 |
| 101 | `fd5ad040` | 0,4406 | 0,3801 | 0,4343 | 0,4406 | 0,4223 | 0,4359 |
| 101 | `6e0e73b5` | 0,6157 | 0,6084 | 0,5822 | 0,5706 | 0,5400 | 0,5590 |
| 101 | `7a9a7457` | 0,5672 | 0,4565 | 0,5609 | 0,5379 | 0,5386 | 0,5358 |
| 101 | `3f226d72` | 0,7106 | 0,6344 | 0,7020 | 0,7026 | 0,7020 | 0,7013 |
| 102 | `ac61fba4` | 0,7064 | 0,6823 | 0,6796 | 0,6890 | 0,6816 | 0,6803 |
| 102 | `946415d8` | 0,6601 | 0,6705 | 0,6671 | 0,6485 | 0,6172 | 0,6404 |
| 102 | `bfd2fbc2` | 0,6140 | 0,6045 | 0,6182 | 0,5938 | 0,5875 | 0,5864 |
| 102 | `23a72d66` | 0,6414 | 0,6244 | 0,6362 | 0,6244 | 0,6162 | 0,6169 |
| 102 | `1473bddd` | 0,7361 | 0,7461 | 0,7227 | 0,7183 | 0,7049 | 0,7116 |
| 102 | `b6660f04` | 0,6531 | 0,6455 | 0,6531 | 0,6557 | 0,6213 | 0,6518 |
| 102 | `96cee06a` | 0,6196 | 0,5374 | 0,6244 | 0,6171 | 0,5737 | 0,6147 |
| 102 | `b723d0c0` | 0,5840 | 0,4800 | 0,5441 | 0,5466 | 0,4958 | 0,5405 |

| p10 das 16, nearest-rank | `bl_c4` | `bl_c13` | `share_c13` | `bl_c13_C2` |
|---|---|---|---|---|
| M ÷ M_v0.3 | 0,9259 | 0,9267 | 0,8771 | 0,9240 |
| M ÷ B | 0,9687 | 0,9627 | 0,9205 | 0,9537 |

Tirar as contagens melhora, mas nenhuma variante por unidade chega a 0,97 sobre a v0.3. Mais cortes
não ajudam, e as frações por procedimento pioram.

**Tabela 3: logística nas transições do agregado em T, diagnóstico, top-3 bruto.** O desenho que
esta emenda adota, nos itens abaixo, com três valores de `C`. A captura é a do `C` 0,5, ao lado da
captura da v0.3 nas mesmas clínicas, só nas elegíveis.

| Massa | Clínica | M_v0.3 | B | `C` 0,5 | `C` 2 | `C` 10 | Captura `C` 0,5 | Captura v0.3 |
|---|---|---|---|---|---|---|---|---|
| 101 | `9d5ffbf8` | 0,6068 | 0,5456 | 0,6055 | 0,6022 | 0,6009 | 0,889 | 0,908 |
| 101 | `3231da22` | 0,7424 | 0,7414 | 0,7362 | 0,7351 | 0,7362 | — | — |
| 101 | `57803303` | 0,7996 | 0,7767 | 0,8111 | 0,8111 | 0,8129 | 0,405 | 0,270 |
| 101 | `6b2df2d8` | 0,6626 | 0,6000 | 0,6528 | 0,6528 | 0,6515 | 1,006 | 1,192 |
| 101 | `fd5ad040` | 0,4406 | 0,3801 | 0,4582 | 0,4582 | 0,4582 | 0,588 | 0,455 |
| 101 | `6e0e73b5` | 0,6157 | 0,6084 | 0,5997 | 0,5968 | 0,5924 | — | — |
| 101 | `7a9a7457` | 0,5672 | 0,4565 | 0,5595 | 0,5595 | 0,5595 | 0,632 | 0,679 |
| 101 | `3f226d72` | 0,7106 | 0,6344 | 0,7225 | 0,7185 | 0,7192 | 0,903 | 0,781 |
| 102 | `ac61fba4` | 0,7064 | 0,6823 | 0,7031 | 0,7011 | 0,6984 | — | — |
| 102 | `946415d8` | 0,6601 | 0,6705 | 0,6682 | 0,6671 | 0,6694 | — | — |
| 102 | `bfd2fbc2` | 0,6140 | 0,6045 | 0,6193 | 0,6172 | 0,6204 | — | — |
| 102 | `23a72d66` | 0,6414 | 0,6244 | 0,6444 | 0,6444 | 0,6407 | — | — |
| 102 | `1473bddd` | 0,7361 | 0,7461 | 0,7327 | 0,7294 | 0,7361 | — | — |
| 102 | `b6660f04` | 0,6531 | 0,6455 | 0,6480 | 0,6493 | 0,6493 | 0,043 | 0,129 |
| 102 | `96cee06a` | 0,6196 | 0,5374 | 0,6256 | 0,6268 | 0,6292 | 0,753 | 0,701 |
| 102 | `b723d0c0` | 0,5840 | 0,4800 | 0,5683 | 0,5574 | 0,5502 | 0,671 | 0,791 |

| p10, nearest-rank | `C` 0,5 | `C` 2 | `C` 10 | v0.3 |
|---|---|---|---|---|
| M ÷ M_v0.3, das 16 | 0,9740 | 0,9693 | 0,9622 | — |
| M ÷ B, das 16 | 0,9857 | 0,9809 | 0,9866 | — |
| Captura, elegíveis da 101 | 0,405 | — | — | 0,270 |
| Captura, elegíveis da 102 | 0,043 | — | — | 0,129 |

As capturas por massa da tabela são a menor das elegíveis de cada uma, como no 0023, calculadas a
partir das capturas por clínica do diagnóstico.

**A captura reprova todas as versões medidas, a v0.3 inclusive.** Nenhuma chega a 0,50 no p10, em
nenhuma das duas massas. Na 102, o motivo é a `b6660f04`, e ele não depende do modelo: lá, O é
0,6740, P é 0,6153 e B é 0,6455. B fica 0,0302 acima de P, e o ganho máximo sobre B, O − B, é
0,0285, para um denominador O − P de 0,0587. Com M ≤ O, a captura dessa clínica não passa de
0,4855, e a 102 reprova a captura por ela qualquer que seja o modelo. M já passou de O, como na
`6b2df2d8` da tabela 3 e na `946415d8` da referência do 0023, pelo ruído que o 0023 descreve, mas
isso não é com o que um desenho conta. A massa 202 é outra, e este limite é das massas de
desenvolvimento.

**O que decidiu a troca.** Nas transições, com `C` 0,5, o modelo fica a 0,974 da v0.3 e a 0,986 da
popularidade no p10, contra 0,85 e 0,91 do desenho de 2026-11-05. É a única forma medida que passa
de 0,97 nas duas razões. A decisão, do Gabriel, foi emendar este ADR e treinar nas transições. A
v0.4 continua sendo a tentativa 2 do 0023, medida na massa 202.

### O desenho novo

Os itens abaixo **substituem** os itens 1, 2, 3 e 4 de 2026-11-05, e são citados como "item 1
emendado" e assim por diante. Os itens 5, 6, 7, 8, 9, 10 e 11 seguem, com os ajustes de "O que muda
nos outros itens".

#### Item 1 emendado: o exemplo de treino

Um **exemplo de treino** é uma **transição** do agregado `procedure-sequences` da clínica, na data
de referência do treino: a faixa b, o último procedimento X e o próximo procedimento Y, com o
sentido de transição do item 2 do ADR [0024](0024-transicao-para-o-dia-seguinte-de-atendimento.md).
Cada transição é **uma linha**, com **peso `patients_count`**: o número de pacientes distintas da
faixa com pelo menos uma transição que tem X num dia de atendimento e Y no seguinte.

- **As faixas** são as de `ML_AGE_BANDS`. O agregado geral da clínica **não entra**, para não contar
  duas vezes as pacientes que já estão nas faixas.
- **Só entram transições com `patients_count > 0`.**
- **Não há corte por unidade nem `evaluation-units` no treino.** O agregado é o mesmo que a rota do
  paciente já lê para servir a v0.3, e respeita o que o backend divulga por essa rota. Nenhum dado
  abaixo da célula (faixa, X, Y) chega ao treino.

**Os X que o treino lê.** A rota `procedure-sequences` é pedida por procedimento, e a lista dos X
vem do agregado `age-band-propensity` da **clínica inteira**, com `age_band` nulo, na **mesma
`feature_date` do treino**: os `procedure_id` da lista `procedures` dele. É a lista de procedimentos
que a clínica divulga naquela data, e ela não passa pela `evaluation-units`. Para cada X dessa lista
e cada faixa, o treino lê o agregado de sequências; X sem agregado na faixa não tem transição ali.
O argumento para a lista bastar é que procedimento abaixo do piso de divulgação não aparece nela, e
as transições dele também não seriam divulgadas, de modo que nada se perde que a v0.3 veria. Essa é
uma premissa sobre o que o backend põe na lista, e não foi conferida deste lado: neste serviço, a
supressão da propensão é pelo tamanho da coorte, e não por procedimento. O que foi conferido é a
cobertura nas massas de desenvolvimento: nas 16 clínicas, um script de diagnóstico local, fora do
repositório, descrito aqui, achou a lista `procedures` em T idêntica aos procedimentos
vistos nas unidades em T, e nenhum último procedimento fora dela. Isso não prova o caso abaixo do
piso, porque as massas sintéticas não têm procedimento abaixo dele. O catálogo do modelo continua
sendo o do item 3 emendado, a união dos X e dos Y das transições lidas.

O conjunto de treino de uma clínica é, assim, a mesma história de transições que a v0.3 conta,
na forma de linhas pesadas.

**O piso.** A clínica **fica sem artefato**, e a rota dela recai na v0.3, declarado no
`model_version` pelo item 7, quando:

- a **soma dos pesos** das transições de treino é **menor que 300**;
- as transições têm **um rótulo só**;
- o ajuste **não converge**.

O número 300 é o de 2026-11-05, e continua sendo o limiar de cold start da clínica do item 6 do ADR
[0006](0006-metrica-de-aceite-antes-do-treino.md) para o modelo treinado. O que ele conta mudou:
antes, unidades; agora, a soma dos `patients_count` das transições das faixas. Uma paciente com
transições para mais de um par conta uma vez em cada par, e por isso a soma não é um número de
pacientes. Quantas clínicas das massas de desenvolvimento passam do piso nesta contagem não foi
medido.

#### Item 2 emendado: os dados de treino e a trava contra vazamento

**De onde vêm.** Das mesmas duas fontes sintéticas de 2026-11-05: a massa do gerador v2 do item 2
do 0023, as 101 e 102 no desenvolvimento e a da semente 202 na medição da tentativa, e o seed do
backend, só no desenvolvimento. O que muda é o caminho: os dois chegam ao treino pelo agregado
`procedure-sequences` em T, materializado pelo build `v3` em T, o mesmo build sobre o qual a
medição roda. Não há build em data de corte.

**O plano para o dado real.** Quando uma clínica tiver histórico de produção com a janela de 180
dias do desfecho fechada, o treino roda com o mesmo pipeline sobre o agregado na data de avaliação
T, e a medição sobre dado real continua sendo a do item 7 do 0020. Ligar o modelo em produção
depende dela, e retreino agendado continua fora desta tentativa.

**Nada de PII.** O agregado não traz `client_id`, nome, CPF, nascimento, data absoluta nem linha
por paciente: só contagens de pacientes distintas por (faixa, X, Y), pela rota que a v0.3 já lê. Na
inferência, do snapshot da paciente o vetor lê só a faixa, de `age_band_years`, e as chaves
`procedure_<id>_*` que escolhem o último procedimento, por uma lista fechada; qualquer outra chave é
ignorada.

**Sem vazamento.** A **data de referência do treino é T**, a mesma `feature_date` da medição.
Pelo item 2 do 0024, o agregado em T só conta transições cujo segundo dia é **até T**, e o desfecho
medido está em `(T, T + 180]`: nada do que acontece depois de T entra no modelo medido em T, que é a
regra do item 2 do ADR [0004](0004-validacao-temporal-sem-vazamento.md). É a mesma história que a
v0.3 lê.

O item 1 de 2026-11-05 sai inteiro: os cortes de T − 180 a T − 270 e a recusa de c + 180 > T. **A
trava passa a ser outra:**

- o treino recebe a data de referência declarada e **recusa**, com erro, o agregado cuja
  `feature_date` não seja ela;
- a avaliação **recusa**, com erro, medir em T um artefato cuja data de referência seja posterior
  a T.

As duas são a regra do item 2 do 0004 escrita como código, como a trava antiga era.

#### Item 3 emendado: as features

Do snapshot da paciente, na inferência, e da transição, no treino:

- **faixa etária**, em one-hot, pelas faixas de `ML_AGE_BANDS`, com a categoria "sem idade";
- **último procedimento**, em one-hot. Na inferência, ele continua escolhido pela mesma
  `last_procedure_of` da rota, a regra do item 5 do 0020. Último procedimento fora do catálogo do
  treino fica com todas as colunas zeradas;
- **a interação faixa × último procedimento**, em one-hot, uma coluna por par.

**Saem** as contagens por procedimento, os `log1p` dos dias, os indicadores de nunca feito e os dois
volumes. O motivo é a diferença de distribuição medida entre o treino e T, na tabela 1 e na causa
acima. No treino nas transições essas colunas nem existiriam: o agregado não tem histórico por
paciente.

O **catálogo** da clínica é a união, ordenada por `procedure_id`, dos X e dos Y das transições de
treino, e fixa a ordem das colunas. As **classes** do modelo são os Y com peso. Com B faixas e n
procedimentos no catálogo, o vetor tem (B + 1) + n + (B + 1)·n colunas; com as 6 faixas padrão, são
8n + 7, de 55 colunas, com 6 procedimentos, a 103, com 12.

**A mesma função** monta o vetor no treino e na inferência, a partir da faixa, do último
procedimento e do catálogo gravado no artefato, pelo item 3 do ADR
[0003](0003-reprodutibilidade-de-treino-e-inferencia.md). No treino, a faixa e o X vêm da
transição; na inferência, do snapshot. A função é pura: a mesma entrada dá o mesmo vetor.

#### Item 4 emendado: o algoritmo e os hiperparâmetros

**Um algoritmo só**, a regressão logística multinomial do scikit-learn (`LogisticRegression`):

| Parâmetro | Valor | Por quê |
|---|---|---|
| `penalty` | `"l2"` | encolhe todos os coeficientes sem zerar nenhum: a interação de uma célula (faixa, X) com pouco peso fica perto do efeito de X, compartilhado entre as faixas |
| `C` | `0.5` | o melhor das três variantes medidas em desenvolvimento, abaixo |
| `solver` | `"lbfgs"` | multinomial com mais de duas classes, e sem sorteio no ajuste, pela hipótese que os testes do treino provam |
| `max_iter` | `2000` | folga para convergir; não convergir é falha, pelo piso do item 1 emendado |
| `class_weight` | `None` | o hit@3 premia acertar o procedimento frequente, pelo mesmo motivo de 2026-11-05 |

**Sem padronização:** todas as colunas são 0 ou 1, e não há o que padronizar. O peso
`patients_count` do item 1 emendado entra como `sample_weight`. A semente é `2026`, como
`random_state`, pelo item 2 do 0003. Os dois testes do treino de 2026-11-05, o da reprodutibilidade
pelo sha256 e o da semente sem efeito sobre as probabilidades, continuam, agora para um algoritmo
só, com o mesmo tratamento de falha.

**Por que `C` 0,5.** Das três variantes medidas nas transições, na tabela 3, o `C` 0,5 tem o maior
p10 de M ÷ M_v0.3, 0,9740, contra 0,9693 do `C` 2 e 0,9622 do `C` 10, e o p10 de M ÷ B dele, 0,9857,
fica a 0,0009 do maior, o do `C` 10. O valor é o mesmo de 2026-11-05; o que muda é que ele passa a
ter medição, e não só o argumento do tamanho do problema. A diferença entre as três é pequena, e foi
medida no diagnóstico de top-3 bruto, com o limite dito acima.

**O gradient boosting sai.** Com um vetor só de one-hot de faixa, último e interação, as árvores
partem o espaço exatamente nas células (faixa, X), e o modelo recai na proporção de Y em cada
célula, que é a tabela que a própria regra conta. Isso é raciocínio, e não medição. O que foi
medido é o custo: na medição de desenvolvimento, o `predict_proba` por unidade não terminou, um
custo de CPU incompatível com serving por requisição. Não há escolha entre algoritmos a medir, e a
regra de escolha do item 4 de 2026-11-05, pela captura com margem de 0,02, sai com ele.

### O que muda nos outros itens

**Item 5, como o modelo serve.** Segue. Onde ele cita "o piso de 300 do item 1", vale o piso do
item 1 emendado. Na evidência, o N de "Modelo treinado com N retornos desta clínica;" passa a ser a
soma dos pesos que esse piso conta, e não o número de unidades: continua sendo uma contagem da
clínica inteira, de pelo menos 300, e não de uma célula. O filtro do par divulgável não muda, e é
ele que mantém a privacidade da saída: as células abaixo do piso de divulgação entram no treino com
o peso delas, como as unidades entravam antes, mas nenhuma sugestão sai de um par que o agregado
não divulgaria.

**Item 6, o artefato.** Segue, com estas trocas no `manifest.json`:

- no lugar de T e dos cortes pedidos, usados, suprimidos e ausentes, entra a **`feature_date` do
  agregado de treino**, que é a data de referência declarada do item 2 emendado;
- no lugar do número de unidades e de linhas, entram a **soma dos pesos** e o **número de
  transições**;
- o sha256 do conjunto de treino passa a ser o das **transições canônicas**, ordenadas;
- a `feature_version` gravada passa a ser a do agregado de treino;
- não há padronizador no `model.joblib`.

As métricas internas continuam medidas sobre as próprias linhas de treino, com os pesos, e
continuam não decidindo nada. Não há partição aleatória pelo item 1 do 0004.

**Item 7, identidade.** Segue. O `model_version` continua
**`trained-next-procedure-0.4.0+<sha8>`**, embora o item 7 diga que um desenho novo muda a primeira
parte. Ela não muda aqui porque nenhum artefato do desenho de 2026-11-05 foi servido, nem medido na
massa 202, e o formato já foi passado ao backend. Os artefatos daquele desenho ficaram no
desenvolvimento, fora do repositório, e o sha8 deles é o de outro `model.joblib`: dois artefatos
diferentes continuam sem servir com o mesmo `model_version`, como o item 3 do ADR
[0005](0005-rastreabilidade-de-modelo.md) exige. A partir desta emenda, `0.4.0` é o desenho
emendado, e um desenho novo depois dele muda essa parte, como o item 7 diz.

**Item 8, critério e condição para ser servido.** Segue sem mudança.

**Item 9, a medição da tentativa.** Segue, com o passo 2, o build nos cortes de treino, retirado: o
treino da 202 usa o agregado em T do build `v3`, e acontece **depois do build `v3` em T e antes da
medição**.

**Antes da massa 202, a medição de desenvolvimento refeita.** Com o código deste desenho, o
comando de avaliação refaz, nas massas 101 e 102, a medição que a tabela 3 fez por diagnóstico, com
o filtro do par. A 202 só é gerada se o modelo passar nos **dois cortes de razão**, sobre as
avaliáveis das duas massas, com o tratamento do denominador zerado do item 6 do 0021, como na
condição do item 8, pelo nearest-rank: p10 de M ÷ M_v0.3 `≥ 0.97` e p10 de M ÷ B `≥ 0.97`.

- **Passando,** a medição segue para a 202 sem ajuste nenhum.
- **Não passando,** a 202 não é gerada, e a divergência volta ao Gabriel. Qualquer mudança nova de
  desenho exige outra emenda neste ADR antes da 202.

A massa 202 não existe em nenhum dos dois casos quando essa medição roda, e por isso ela não
contamina a tentativa, pelo item 5 do 0023. Depois dela, a ordem passa a ser esta, e só se lê o que
cada passo diz:

1. **Massa.** A massa da semente 202 é gerada e aplicada uma vez. Lê-se o sha256 do SQL e os volumes
   do resumo do gerador. O arquivo do oráculo não é aberto.
2. **Build `v2` em T.** Com o backend na contagem `v2`, o build em T é feito, e a v0.2 é medida
   sobre ele, com o código que a mediu no 0023. O relatório é gravado em arquivo e **não é aberto**.
   Dele se extrai só o número de unidades por clínica.
3. **Build `v3` em T.** Com o backend na contagem `v3`, o build em T é refeito.
4. **Treino.** O modelo é treinado em cada clínica da massa sobre o agregado desse build, na data
   de referência T, pelo comando de treino, sem que ninguém leia o resultado dele. Lê-se só quantas
   clínicas ficaram com artefato.
5. **Medição em T.** O modelo treinado, a v0.3 e a popularidade são medidos **num comando só**,
   sobre o mesmo build `v3`. O relatório é gravado e não é aberto, e dele se extrai só o número de
   unidades por clínica.
6. **Unidades.** As unidades por clínica dos dois relatórios e do resumo do gerador são
   comparadas, com a regra do passo 4 do item 7 do 0024. **Divergindo**, a medição para e **tudo
   recomeça do passo 2**, inclusive o treino do passo 4: os relatórios e os artefatos anteriores são
   descartados **sem ser lidos**, porque os artefatos foram treinados sobre um build que foi
   descartado. Batendo, os relatórios são abertos.
7. **Registro de M e B** e 8. **Oráculo**, como nos passos 7 e 8 de 2026-11-05.

A v0.2 é medida antes do build `v3`, como na ordem do item 7 do 0024, para que o build `v3`
sobre o qual o modelo treina seja o mesmo sobre o qual ele é medido. Nada deste desenho é ajustado
depois de olhar a massa 202: nem a data de referência, nem o piso, nem as features, nem os
hiperparâmetros.

**Itens 10 e 11.** Seguem sem mudança.

### O que o modelo aprende, dito com honestidade

O "O que um modelo treinado acrescenta" do Contexto prometia usar o histórico inteiro da paciente,
e não só o último procedimento. O desenho emendado **não faz isso**: o histórico além do último saiu
das features, pela medição. O modelo aprende da **mesma história de transições que a v0.3 conta**.
O que muda é o **ajuste regularizado**, que compartilha força entre as faixas: a célula (faixa, X)
com pouco peso fica perto do efeito de X na clínica toda, em vez de ser a proporção crua da célula
ou o recuo para o geral da v0.3. À pergunta "o modelo aprende alguma coisa, ou só conta?", a
resposta desta tentativa é: ele aprende das contagens, e o que ele acrescenta é o encolhimento entre
faixas.

O hit@3 de desenvolvimento que sustenta a troca é **diagnóstico**, feito por script fora do
repositório, com o top-3 bruto, e vai ser refeito pelo comando de avaliação antes da massa 202. Se
a medição refeita não passar nos dois cortes de razão do item 9 ajustado, a 202 não é gerada.

### Alternativas, à luz da medição

- **Unidades por corte, o desenho de 2026-11-05.** Medida e descartada: p10 de M ÷ M_v0.3 de 0,8519
  e de M ÷ B de 0,9066 nas duas massas juntas, na tabela 1, pela diferença de histórico entre os
  cortes e T.
- **Unidades por corte com o vetor reduzido, mais cortes ou frações por procedimento.** Medidas no
  diagnóstico e descartadas: nenhuma passa de 0,9267 em M ÷ M_v0.3, na tabela 2.
- **O gradient boosting.** Descartado pelo item 4 emendado: no vetor só de one-hot, ele recairia na
  tabela da regra, e o custo de predição medido não cabe no serving.
- **`C` 2 ou `C` 10.** Medidos na tabela 3, com p10 de M ÷ M_v0.3 menor que o do `C` 0,5.
- **Treinar também no agregado geral.** Descartado pelo item 1 emendado: as pacientes das faixas
  contariam duas vezes.

As alternativas de 2026-11-05 seguem como estão, com uma ressalva: a da rota `training-examples`
perdeu o objeto, porque o treino deixou de usar a `evaluation-units`.

### Consequências da emenda

**Positivas:** o treino lê o agregado que o serviço já lê, sem rota nova e sem build nos cortes; a
medição da 202 volta a pedir builds só em T; o vetor é menor, sem padronização, e o treino é barato;
e a medição de desenvolvimento, inclusive a do desenho que perdeu, fica registrada antes da 202.

**Negativas e limitações:**

- **O teto é o da contagem.** O modelo vê o que a v0.3 vê. Na tabela 3, ele fica perto dela,
  acima em algumas clínicas e abaixo em outras, e, nas massas de desenvolvimento, nem a v0.3 passa
  na captura. Que na 202 seja diferente não há como dizer antes.
- **"Sem idade" não tem linha de treino.** Pelo item 1 emendado, as transições vêm só das faixas de
  `ML_AGE_BANDS`, e a coluna "sem idade" e as interações dela são zero em todas as linhas de treino.
  Com a penalidade L2, coeficiente de coluna sempre zero fica zero, e a paciente sem idade é
  ordenada só pelo intercepto e pelo efeito do último procedimento. Como isso se compara com o
  recuo da v0.3 para o geral não foi medido.
- **O peso é por par, e não por transição.** O `patients_count` conta uma vez a paciente que fez
  X → Y várias vezes, e conta de novo a mesma paciente em cada par diferente que ela tem, pelo item
  2 do 0024. A unidade da avaliação, em T, parte de um X só, o último. Os dois recortes diferem, e
  o efeito disso não foi medido separado.
- **A escolha do `C` foi feita nas massas de desenvolvimento.** Ela não usa a 202, mas foi feita
  nas mesmas massas em que o desenho novo vai ser medido de novo antes da 202, e por isso o
  resultado de desenvolvimento dele é otimista por construção. O que vale é a 202.
- **Saem as limitações dos cortes.** A dos cortes antigos com menos pacientes, a da mesma paciente
  em vários cortes e a do build de data passada nos cortes deixam de valer para o treino. O build em
  T continua lendo status e exclusão no estado de hoje, como para a v0.3.
- Continuam valendo as demais limitações de 2026-11-05: só entra quem voltou, a massa tem quase a
  forma que o modelo recebe, o `joblib` executa código ao carregar, e o modelo é medido numa T só.

## Resultado medido da tentativa 2

**Data:** 2026-11-06

**Registro de M e B, antes do oráculo.** A v0.4 foi medida uma vez na massa da semente 202, pela
ordem do item 9 ajustada na emenda. Esta seção é o passo 7: a medição, o "não perder" e a condição
de serving do item 8, e é commitada antes de o arquivo do oráculo ser aberto. O commit é a prova da
ordem. O resto do registro do item 5 do 0023, por clínica O, P, a elegibilidade, a captura, M ÷ O e
o oráculo (ii), e o p10 da captura e o desfecho do item 1 do 0023, sai do arquivo do oráculo, pelo
passo 8, e entra nesta seção por emenda, depois do commit, junto com o viés do item 11 e a
propensão do item 10. Nenhum número dessas partes está aqui.

- **Medição:** em 2026-11-06, entre 10:04 e 10:08, pelos horários dos arquivos gravados. A v0.2 no
  commit `c7bb317` deste serviço, sobre o build `v2` do backend no commit `76ccaa1`; o modelo
  treinado, a v0.3 e a popularidade num comando só, no commit `4f78baf` deste serviço, sobre o
  build `v3` do backend no commit `a387c57`. A ordem foi a da emenda: massa, build `v2` e v0.2,
  build `v3`, treino e medição. Durante a medição do modelo treinado, a feature store respondeu uma
  vez com 429, o comando esperou 27 s e repetiu o pedido, e terminou com sucesso.
- **Código no git antes da massa:** o commit `4f78baf`, com o código medido, é de 10:02:43, e a
  massa foi gerada às 10:04:23. O gerador da massa é o desse mesmo commit.
- **Massa:** gerada por `scripts/dev/holdout_mass_v2.py` com a semente 202 e T = 2026-04-18. O SQL
  gerado tem sha256 `8005c5c7f11dad4ac7d02d2dfdcc7b82a92a46a07a7699e636463862e319a74a`. Foi
  aplicada uma vez no Postgres local do backend, que passou de 28 para 36 clínicas.
- **Recorte:** T = 2026-04-18, `horizon_days` 180 e desfecho em `(2026-04-18, 2026-10-15]`.
- **Treino:** pelo comando de treino, com `--feature-date 2026-04-18` e `--seed 2026`, sobre o
  agregado do build `v3` em T. As 8 clínicas ficaram com artefato. Até os relatórios serem abertos,
  foi a única coisa lida do treino. A leitura das métricas internas, depois disso, está nos desvios
  de procedimento.
- **Identidade:** `model_version` `age-band-sequence-0.2.0` com `feature_version` `v2`; e
  `age-band-sequence-0.3.0` e o `trained-next-procedure-0.4.0+<sha8>` de cada clínica, os dois com
  `feature_version` `v3`. Nas três, `baseline_model_version` `age-band-popularity-0.1.0` e
  `feature_date` 2026-04-18.
- **Volume:** 8 clínicas, as 8 avaliáveis, com 15292 pacientes, 1790 sem data de nascimento, 96166
  atendimentos e 8484 unidades no denominador, pelo resumo do gerador.
- **Unidades:** as unidades do resumo do gerador e dos dois relatórios bateram em todas as 8
  clínicas, e nenhuma unidade foi excluída por não ter último procedimento, nas três versões. O
  passo 6 foi cumprido sem parada, e os relatórios foram abertos depois dele.

As clínicas aparecem nas tabelas pelos oito primeiros caracteres do `tenant_id`, na ordem do resumo
do gerador: `b72fe6f5-fbc4-54c1-8199-f65c13111f2e`, `2203229e-7da6-59ff-bcd7-52118a08e9e7`,
`1f82d1e4-6efb-5009-a25e-ded9d31c9083`, `07a13391-ee14-55bf-bdeb-a3dcb4cbe33f`,
`8abfe7af-4783-5458-ac01-056b829183f1`, `82285827-1447-5096-aab9-caa89ddfdecf`,
`03d9672a-5fb8-51ab-a4f0-3ce3eaebca03` e `2b1d4910-81ef-5c8b-bf4b-4a02aa84d0f2`.

O volume, por clínica:

| Clínica | Pacientes | Sem nascimento | Atendimentos | Unidades em T |
|---|---|---|---|---|
| `b72fe6f5` | 2640 | 310 | 16669 | 1458 |
| `2203229e` | 1381 | 156 | 8736 | 750 |
| `1f82d1e4` | 1226 | 149 | 7501 | 681 |
| `07a13391` | 1894 | 231 | 11654 | 995 |
| `8abfe7af` | 2773 | 291 | 17547 | 1558 |
| `82285827` | 2008 | 231 | 12743 | 1106 |
| `03d9672a` | 2169 | 261 | 13745 | 1250 |
| `2b1d4910` | 1201 | 161 | 7571 | 686 |

Os artefatos treinados, um por clínica, todos com a regressão logística do item 4 emendado, `C`
0,5, semente 2026, `feature_date` 2026-04-18 e `feature_version` `v3`. A soma dos pesos é o
`training_units` do manifest, e as transições, o `training_transitions`:

| Clínica | `model_version` | Soma dos pesos | Transições | sha256 do `model.joblib` | sha256 do conjunto de treino |
|---|---|---|---|---|---|
| `b72fe6f5` | `trained-next-procedure-0.4.0+cf658f4c` | 7847 | 637 | `cf658f4cb703c732cd737627738f743481ea153ba6c814663eb7dddcd0b4f697` | `0c79399520b91273b33cd324619760ddc5e934b67d48fbd799b3af9c27a72979` |
| `2203229e` | `trained-next-procedure-0.4.0+28b42150` | 4010 | 278 | `28b421500ef7a22bb1c1266429b791a020ca0e522b99524e455be44fcfc43cde` | `cf114696e836aa6f5bb151c544b3f1faddad1698a2f97fdac7a0e5653c4b44cf` |
| `1f82d1e4` | `trained-next-procedure-0.4.0+69a53834` | 3031 | 188 | `69a53834d01c2db631bcab212c613c5a38736577d627a0093b55cb3a2a5b1568` | `68c6428e210493ef5be79b16b46d4f1e56ac14646f531117a2398d8f231bec97` |
| `07a13391` | `trained-next-procedure-0.4.0+368a9bac` | 5148 | 213 | `368a9bac144c435a826e19e0e078639e3b9aa68278d1477e0c14f9cd6e4c5e0a` | `bb54b9e3c2002d3ff517a8de2bf56983d688e33f3332d677f51e49354b577f14` |
| `8abfe7af` | `trained-next-procedure-0.4.0+a02ebca3` | 8081 | 288 | `a02ebca3724772090539383902a6529075d368c6fdac893bbb489802a62271de` | `b5eba34071c0fb527d13f92f790de1441cf9076f50efd92460be4eee50122ec6` |
| `82285827` | `trained-next-procedure-0.4.0+f24b540b` | 6067 | 680 | `f24b540b4ff7ae6f15d1926dda7718d9b1f2304d41a8a7f866c1de4320e6f46a` | `cfdd684974ba365e7c0b3250ac91d81ccc5ece0c4b28b4823d8821533d97e4df` |
| `03d9672a` | `trained-next-procedure-0.4.0+5ea80067` | 6278 | 376 | `5ea80067c8a8ba11d6e85841ec22773a2fafc4bfeb11364be2707296d676a670` | `9c8c92d69f36d41600d3457cd2f095cb0b11b112029e196d960f18ed1014bfca` |
| `2b1d4910` | `trained-next-procedure-0.4.0+fcd5f481` | 2936 | 205 | `fcd5f48140202be55b29731ba6556f1f836ea784cae2e48f083790e43e4d8e82` | `665c1442c0e5d387ace015dea1b30545ae6d039dd997c279f8e5006bce0a1ea8` |

As métricas internas dos manifests não decidem nada, pelo item 6, e não entram neste registro.

A medição, por clínica. M e B levam os acertos sobre as unidades entre parênteses. Cada versão traz
o B do próprio build: a v0.2, o do build `v2`; a v0.3 e a v0.4, o do build `v3`, da mesma
execução. A v0.4 é o modelo treinado.

| Clínica | Versão | M | B | M ÷ B | `low_confidence` (modelo / baseline) |
|---|---|---|---|---|---|
| `b72fe6f5` | v0.2 | 0,4849 (707/1458) | 0,4664 (680/1458) | 1,0397 | 749 / 162 |
| `b72fe6f5` | v0.3 | 0,5021 (732/1458) | 0,4664 (680/1458) | 1,0765 | 738 / 162 |
| `b72fe6f5` | v0.4 | 0,5082 (741/1458) | 0,4664 (680/1458) | 1,0897 | 351 / 162 |
| `2203229e` | v0.2 | 0,6333 (475/750) | 0,6147 (461/750) | 1,0304 | 345 / 81 |
| `2203229e` | v0.3 | 0,6760 (507/750) | 0,6147 (461/750) | 1,0998 | 300 / 81 |
| `2203229e` | v0.4 | 0,6707 (503/750) | 0,6147 (461/750) | 1,0911 | 196 / 81 |
| `1f82d1e4` | v0.2 | 0,8576 (584/681) | 0,8399 (572/681) | 1,0210 | 384 / 88 |
| `1f82d1e4` | v0.3 | 0,8664 (590/681) | 0,8399 (572/681) | 1,0315 | 317 / 88 |
| `1f82d1e4` | v0.4 | 0,8605 (586/681) | 0,8399 (572/681) | 1,0245 | 219 / 88 |
| `07a13391` | v0.2 | 0,7729 (769/995) | 0,7397 (736/995) | 1,0448 | 367 / 125 |
| `07a13391` | v0.3 | 0,7719 (768/995) | 0,7397 (736/995) | 1,0435 | 358 / 125 |
| `07a13391` | v0.4 | 0,7729 (769/995) | 0,7397 (736/995) | 1,0448 | 201 / 125 |
| `8abfe7af` | v0.2 | 0,6104 (951/1558) | 0,6207 (967/1558) | 0,9835 | 465 / 159 |
| `8abfe7af` | v0.3 | 0,6309 (983/1558) | 0,6207 (967/1558) | 1,0165 | 355 / 159 |
| `8abfe7af` | v0.4 | 0,6399 (997/1558) | 0,6207 (967/1558) | 1,0310 | 180 / 159 |
| `82285827` | v0.2 | 0,5389 (596/1106) | 0,4439 (491/1106) | 1,2138 | 899 / 108 |
| `82285827` | v0.3 | 0,5552 (614/1106) | 0,4439 (491/1106) | 1,2505 | 791 / 108 |
| `82285827` | v0.4 | 0,5280 (584/1106) | 0,4439 (491/1106) | 1,1894 | 395 / 108 |
| `03d9672a` | v0.2 | 0,5648 (706/1250) | 0,5712 (714/1250) | 0,9888 | 579 / 161 |
| `03d9672a` | v0.3 | 0,5528 (691/1250) | 0,5712 (714/1250) | 0,9678 | 526 / 161 |
| `03d9672a` | v0.4 | 0,5520 (690/1250) | 0,5712 (714/1250) | 0,9664 | 267 / 161 |
| `2b1d4910` | v0.2 | 0,7988 (548/686) | 0,7362 (505/686) | 1,0851 | 460 / 91 |
| `2b1d4910` | v0.3 | 0,8017 (550/686) | 0,7362 (505/686) | 1,0891 | 404 / 91 |
| `2b1d4910` | v0.4 | 0,8090 (555/686) | 0,7362 (505/686) | 1,0990 | 299 / 91 |

**B dos dois builds.** O B do build `v2` e o do build `v3` são iguais em todas as 8 clínicas, nos
acertos e no `low_confidence` do baseline, como no 0024. Não há diferença a registrar como
limitação. O critério usa o B do build `v3`.

A v0.4 contra a regra servida hoje, por clínica, e o hit@3 dela sem o filtro do par divulgável do
item 5, que é só leitura e não decide nada, pelo item 8:

| Clínica | M ÷ M_v0.3 | hit@3 sem o filtro do par (só leitura) |
|---|---|---|
| `b72fe6f5` | 1,0123 | 0,5082 (741/1458) |
| `2203229e` | 0,9921 | 0,6707 (503/750) |
| `1f82d1e4` | 0,9932 | 0,8605 (586/681) |
| `07a13391` | 1,0013 | 0,7729 (769/995) |
| `8abfe7af` | 1,0142 | 0,6399 (997/1558) |
| `82285827` | 0,9511 | 0,5280 (584/1106) |
| `03d9672a` | 0,9986 | 0,5520 (690/1250) |
| `2b1d4910` | 1,0091 | 0,8090 (555/686) |

O hit@3 sem o filtro do par é igual ao servido nas 8 clínicas, nos acertos, inclusive na
`03d9672a`, com 690 de 1250. Nesta massa, o filtro não custou acerto nenhum ao modelo.

Pelo item 1 do 0023, com oito clínicas avaliáveis, o p10 de cada medida é o menor valor dela. O
p10 de M ÷ B e o de M ÷ M_v0.3 são os que o comando de avaliação imprime. O p10 do hit@3 foi
calculado pelo nearest-rank sobre os hit@3 do relatório.

| Medida | v0.4, semente 202 |
|---|---|
| (b) M ÷ B no p10, corte `≥ 0.97`, M e B do build `v3` | 0,9664 (`03d9672a`), reprova |
| Clínicas avaliáveis abaixo do baseline | `03d9672a` |
| (a) Captura no p10, corte `≥ 0.50` | 0,4413 (`b72fe6f5`), reprova, calculado |
| **Desfecho pelo item 1 do 0023** | **reprovada** |
| Serving, item 8: M ÷ M_v0.3 no p10, corte `≥ 0.97` | 0,9511 (`82285827`), reprova |
| Reportado: M ÷ B no p10 contra 1,3 | 0,9664, abaixo |
| Reportado: hit@3 no p10 contra 0,70 | 0,5082 (`b72fe6f5`), abaixo, calculado |
| Reportado: M ÷ O por clínica | de 0,9315 (`2203229e`) a 0,9893, calculado, no "Desfecho" |

Os reportados não decidem nada, pelo item 1 do 0023.

**O que já está medido, sem o oráculo:**

- **O "não perder" reprova.** O p10 de M ÷ B é 0,9664, na `03d9672a`, abaixo de 0,97. O aceite do
  item 1 do 0023 pede as duas medidas ao mesmo tempo, e por isso a v0.4 não é aprovada na massa
  202, qualquer que seja a captura. O desfecho formal, reprovada ou, com menos de três clínicas
  elegíveis, não avaliada, sai com o oráculo.
- **A condição de serving do item 8 reprova.** O p10 de M ÷ M_v0.3 é 0,9511, na `82285827`, abaixo
  de 0,97, com M e M_v0.3 da mesma execução. Pelo item 7, o padrão continua `rule`.
- **A v0.3, na mesma execução,** tem o menor M ÷ B também na `03d9672a`, com 0,9678, abaixo de
  0,97, calculado pelo nearest-rank sobre as razões do relatório. É leitura: a tentativa da v0.3 foi
  a da massa 201, e ela não é julgada aqui.
- **A v0.2** entra só como comparação. No build `v2`, o p10 de M ÷ B que o comando imprime é
  0,9835, com a `8abfe7af` e a `03d9672a` abaixo do baseline.

O comando de avaliação imprime, sobre as 8 clínicas, o gate do item 7 do 0020, reprovado, com p10
em 0,9664, todas abaixo de 1,3 e a `03d9672a` abaixo do baseline, e o "não perder para a v0.3",
reprovado, com p10 em 0,9511 e a `82285827` abaixo do corte.

#### Desvios de procedimento

- **Builds por clínica.** O build em T foi feito clínica a clínica, com `--clinic`, para cada uma
  das 8, nas duas contagens, e não numa chamada só sobre a base inteira, como nas medições do 0023
  e do 0024. A data e as clínicas são as mesmas, e as unidades e o B bateram nas 8, nos dois builds.
  Que o build por clínica materialize o mesmo agregado que o da base inteira não foi conferido à
  parte.
- **A v0.2 fora da árvore da branch.** A v0.2 rodou de uma worktree destacada no commit `c7bb317`,
  com o ambiente Python atual da branch, e não com um ambiente montado do lock daquele commit. O
  código é o que a mediu no 0023; o interpretador e as bibliotecas instaladas são os da branch. O
  `poetry.lock` do `4f78baf` só acrescenta pacotes ao do `c7bb317`, sem mudar versão nenhuma travada
  nele.
- **As métricas internas dos manifests lidas.** O passo 4 do item 9 emendado manda ler do treino só
  quantas clínicas ficaram com artefato. O implementador deste registro leu as `in_sample_metrics`
  dos 8 manifests ao listar os campos deles para montar a tabela de artefatos, entre 10:08 e 10:10,
  pelos horários do registro dos insumos e do primeiro arquivo de sondagem. A leitura aconteceu
  depois de os relatórios terem sido abertos no passo 6 e foi inadvertida. Não teve efeito: as
  métricas internas não decidem nada, pelo item 6, não entram neste registro, e foram vistas com M e
  B já fixados nos relatórios.

#### Arquivos da medição

Os arquivos da medição ficam fora do git, como evidência local. O que o git guarda são os sha256:

| Arquivo | sha256 |
|---|---|
| SQL da massa 202 | `8005c5c7f11dad4ac7d02d2dfdcc7b82a92a46a07a7699e636463862e319a74a` |
| Relatório da v0.2 | `15a5a01e336246dde192c5810ebb9b7b7201ac2e43618dfe1075b946355b28d3` |
| Relatório do modelo treinado, da v0.3 e da popularidade | `509da3ba2d5dcd28029dd246246b266b9a5a89dc0fa9ce784a957e0b9c472979` |
| Oráculo da massa 202 | `60afb65f0711af56a356023598b4dd0765415bf5f92564a3e5b44c3812da4941` |

O arquivo do oráculo da massa 202 foi gravado pelo gerador e não foi aberto antes deste registro.
O sha256 dele foi calculado sem abri-lo, e é a prova de que o oráculo aberto depois do commit é o
mesmo gerado com a massa.

#### Desfecho

Calculado em 2026-11-06, depois do commit `8fdcf36` deste registro, com o arquivo do oráculo da
massa 202, pelo passo 8 do item 9 e pelo item 1 do 0023. Antes de o arquivo ser aberto, o sha256
dele foi conferido de novo e continuava o registrado em "Arquivos da medição". As unidades do
arquivo do oráculo batem com as dos dois relatórios nas 8 clínicas.

O e P vêm do arquivo do oráculo, e O − P sai deles sem arredondar. Nas 8 clínicas, a subtração dos
O e P mostrados dá o mesmo O − P da tabela. M e B são os de quatro casas do relatório, a mesma base
da medição de desenvolvimento da emenda. Com as frações de acertos sobre unidades, a base do
"Desfecho" do 0024, as capturas mudam na quarta casa, e o p10 da v0.4 seria 0,4417, na mesma
clínica. Nenhuma elegibilidade e nenhum desfecho mudam com isso. A captura, M ÷ O e o p10 da
captura são calculados; O, P e (ii) são copiados do oráculo.

Com o oráculo, por clínica, para a v0.4. A captura só é calculada nas elegíveis, como no item 1 do
0023.

| Clínica | O | P | O − P | Elegível | Captura | M ÷ O | (ii) |
|---|---|---|---|---|---|---|---|
| `b72fe6f5` | 0,5430 | 0,4483 | 0,0947 | sim | 0,4413 | 0,9359 | 0,5280 |
| `2203229e` | 0,7200 | 0,6011 | 0,1189 | sim | 0,4709 | 0,9315 | 0,7132 |
| `1f82d1e4` | 0,8698 | 0,8313 | 0,0385 | não | — | 0,9893 | 0,8662 |
| `07a13391` | 0,7913 | 0,7369 | 0,0544 | sim | 0,6106 | 0,9768 | 0,7875 |
| `8abfe7af` | 0,6468 | 0,5975 | 0,0493 | não | — | 0,9893 | 0,6392 |
| `82285827` | 0,5618 | 0,4399 | 0,1219 | sim | 0,6900 | 0,9398 | 0,5618 |
| `03d9672a` | 0,5822 | 0,5572 | 0,0250 | não | — | 0,9482 | 0,5794 |
| `2b1d4910` | 0,8334 | 0,7618 | 0,0716 | sim | 1,0168 | 0,9708 | 0,8272 |

Cinco das oito clínicas são elegíveis, três ou mais, e a massa é avaliada. Com cinco elegíveis,
⌈0,5⌉ = 1, e o p10 da captura é a menor delas: 0,4413, na `b72fe6f5`, abaixo do corte de 0,50. O
"não perder" também reprova, com 0,9664, na `03d9672a`. Pelo item 1 do 0023, a v0.4 é
**reprovada** na massa 202, nas duas medidas.

Das cinco elegíveis, duas ficam abaixo de 0,50, a `b72fe6f5` e a `2203229e`, e três acima, a
`07a13391`, a `82285827` e a `2b1d4910`. Na `2b1d4910`, a captura passa de 1: M − B é maior que o
O − P esperado da massa. Como no 0023, isso é ruído ou diferença de serviço, numa medição contra
um valor esperado, e não é corrigido.

**Não servida.** A condição do item 8 também reprova, com 0,9511, na `82285827`. Pelo item 7, o
padrão continua `rule`, e o código do modelo treinado fica no repositório, desligado. A v0.4 é a
segunda das três tentativas do 0023.

**Comparação, sem decisão.** A v0.3 e a v0.2 na mesma massa, com M da linha `rule-0.3` e B do
build `v3`, para a v0.3, e M e B do relatório do build `v2`, para a v0.2. Nenhuma das duas é
julgada aqui. Valores calculados:

| Clínica | Captura v0.3 | Captura v0.2 | M ÷ O v0.3 | M ÷ O v0.2 |
|---|---|---|---|---|
| `b72fe6f5` | 0,3769 | 0,1953 | 0,9246 | 0,8930 |
| `2203229e` | 0,5155 | 0,1564 | 0,9389 | 0,8795 |
| `1f82d1e4` | — | — | 0,9961 | 0,9859 |
| `07a13391` | 0,5922 | 0,6106 | 0,9755 | 0,9768 |
| `8abfe7af` | — | — | 0,9754 | 0,9437 |
| `82285827` | 0,9131 | 0,7794 | 0,9883 | 0,9593 |
| `03d9672a` | — | — | 0,9496 | 0,9702 |
| `2b1d4910` | 0,9149 | 0,8743 | 0,9620 | 0,9585 |

O p10 da captura é 0,3769, na `b72fe6f5`, para a v0.3, e 0,1564, na `2203229e`, para a v0.2.
Como leitura, e sem decisão nenhuma: das três versões medidas na massa 202, a v0.4 tem a maior
captura no p10, com 0,4413, e ainda assim abaixo do corte.

#### Viés por faixa etária

Pelo item 11, sobre as linhas "hit@3 na faixa" do relatório do modelo treinado, com as seis faixas
de `ML_AGE_BANDS` e "sem idade". O relatório não traz linha de unidade fora das faixas: em cada
clínica, as unidades e os acertos das sete categorias somam o total dela. Todas as 56 células
(clínica, faixa) têm 30 unidades ou mais, a menor com 39, na `2203229e`, em 65+, e todas contam.
Toda faixa tem as 8 clínicas, mais que as três do item 11, e nenhuma fica sem leitura. "Abaixo" é o
hit@3 do modelo menor que o da popularidade, pelos acertos; o empate não conta como abaixo. As
contagens são calculadas sobre o relatório.

| Faixa | Clínicas em que a célula conta | Abaixo da popularidade | Empates | Metade ou mais? |
|---|---|---|---|---|
| 18-24 | 8 | 0 | 1 (`1f82d1e4`) | não |
| 25-34 | 8 | 3 (`07a13391`, `8abfe7af`, `03d9672a`) | 1 (`1f82d1e4`) | não |
| 35-44 | 8 | 1 (`b72fe6f5`) | 1 (`2203229e`) | não |
| 45-54 | 8 | 2 (`82285827`, `03d9672a`) | 0 | não |
| 55-64 | 8 | 1 (`03d9672a`) | 0 | não |
| 65+ | 8 | 1 (`1f82d1e4`) | 1 (`03d9672a`) | não |
| sem idade | 8 | 2 (`8abfe7af`, `03d9672a`) | 0 | não |

As células abaixo da popularidade, copiadas do relatório, com a v0.3 ao lado:

| Faixa | Clínica | Modelo | v0.3 | Popularidade |
|---|---|---|---|---|
| 25-34 | `07a13391` | 0,8125 (156/192) | 0,8125 (156/192) | 0,8177 (157/192) |
| 25-34 | `8abfe7af` | 0,6465 (214/331) | 0,6465 (214/331) | 0,6556 (217/331) |
| 25-34 | `03d9672a` | 0,5931 (137/231) | 0,5801 (134/231) | 0,6407 (148/231) |
| 35-44 | `b72fe6f5` | 0,4438 (158/356) | 0,4691 (167/356) | 0,4831 (172/356) |
| 45-54 | `82285827` | 0,4701 (110/234) | 0,4957 (116/234) | 0,4744 (111/234) |
| 45-54 | `03d9672a` | 0,5133 (135/263) | 0,5209 (137/263) | 0,5551 (146/263) |
| 55-64 | `03d9672a` | 0,5163 (79/153) | 0,5425 (83/153) | 0,5948 (91/153) |
| 65+ | `1f82d1e4` | 0,8837 (38/43) | 0,8837 (38/43) | 0,9070 (39/43) |
| sem idade | `8abfe7af` | 0,6226 (99/159) | 0,6730 (107/159) | 0,6415 (102/159) |
| sem idade | `03d9672a` | 0,5839 (94/161) | 0,5963 (96/161) | 0,5901 (95/161) |

**Nenhuma faixa é sistematicamente prejudicada** pela regra do item 11. A que mais se aproxima é
25-34, abaixo da popularidade em 3 das 8 clínicas, menos que a metade. A conclusão vale pela letra
do item 11, em que o empate não é "abaixo". Com o empate da `1f82d1e4` contado como abaixo, a 25-34
chegaria a 4 de 8, metade, e seria sistematicamente prejudicada. A sensibilidade fica registrada
aqui; pelo item 5 do 0023, ela não entra no desenho da v0.5. A v0.4 não é servida, e o recuo por
faixa que o item 11 prevê para a versão servida não se aplica.

#### A propensão

A propensão por faixa continua estatística descritiva, pelo item 10. Nesta tentativa ela não foi
treinada nem medida de outro jeito, e nada no resultado acima muda isso: ela segue como o baseline
do critério do 0023 e como a frase descritiva do painel.
