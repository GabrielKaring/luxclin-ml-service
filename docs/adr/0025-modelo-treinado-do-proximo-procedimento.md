# ADR 0025 — Próximo procedimento v0.4: um modelo supervisionado treinado por clínica

- **Status:** Aceito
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
inválido, sha256 que não bate ou `model_version` que não corresponde ao sha256, **impede a
subida**: é o caso que o item 4 do 0005 manda falhar cedo. A clínica **sem** artefato não é falha,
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
