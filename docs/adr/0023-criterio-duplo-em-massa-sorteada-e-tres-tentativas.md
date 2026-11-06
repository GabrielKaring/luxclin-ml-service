# ADR 0023 — Próximo procedimento: critério duplo, massa sorteada e até três tentativas

- **Status:** Aceito, emendado em 2026-11-04 (ver item 5, "Referência de desenvolvimento" e
  "Tentativas") e em 2026-11-05 (ver item 5, "Tentativas", com o resultado da v0.3 e, numa segunda
  emenda no mesmo dia, com o desenho da v0.4) e em 2026-11-06 (ver item 5, "Tentativas", com o
  desenho da v0.4 emendado antes da massa 202 e, numa segunda emenda no mesmo dia, com M e B da v0.4
  medidos antes do oráculo e, numa terceira, com o desfecho da v0.4)
- **Data:** 2026-11-04
- **Atualiza:** o aceite das versões do próximo procedimento medidas em massa sintética pelo
  protocolo deste ADR. Para elas, o corte deixa de ser o gate de razão do item 7 do ADR
  [0020](0020-modelo-de-proximo-procedimento-por-coorte.md) e passa a ser o critério de captura do
  item 1. O gate continua calculado e reportado. A medição sobre dado real, que não tem oráculo,
  continua com o corte do item 7 do 0020, sem mudança. Os resultados da v0.1 e da v0.2 registrados
  no 0020 e no ADR [0022](0022-lista-da-faixa-completada-pela-coorte-geral.md) não mudam e não são
  relidos por este critério. O 0022 também não muda: o gerador e a massa dos itens 6 e 7 dele
  continuam como estão.

## Contexto

A v0.2 (`age-band-sequence-0.2.0`) reprovou no holdout do 0022. O p10 da razão foi 1,0077, e o
hit@3 do modelo ficou entre 0,5492 e 0,6687 nas três clínicas. Em 2026-11-04, a meta pedida para o
próximo procedimento passou a ser hit@3 de pelo menos 0,70.

**O teto da massa v1.** No gerador v1 (`scripts/dev/holdout_mass.py`), a paciente que volta faz,
com probabilidade `FOLLOW_PATTERN` = 0,5, o sucessor preferido do último procedimento X dela, e, no
resto, um procedimento sorteado pela popularidade fixa 24/20/16/12/10/8/6/4, de soma 100. O sucessor
preferido é um só por X e por perfil, e o perfil muda aos 45 anos, que é também a fronteira da faixa
`45-54` do ML. Quem conhece essa regra monta o melhor top-3 para cada X:

- **Sucessor entre os três mais populares:** o top-3 são os três mais populares, e acerta
  0,5 + 0,5 × 0,60 = 0,80;
- **Sucessor fora deles:** o top-3 é o sucessor e os dois mais populares, e acerta
  0,5 + 0,5 × (0,44 + o peso do sucessor), de 0,74 a 0,78.

Por X, o teto fica entre 0,74 e 0,80. O procedimento extra do mesmo dia (`SAME_DAY_EXTRA` = 0,08,
também pela popularidade) sobe cada valor em cerca de um ponto, para 0,75 a 0,81. Sobre a massa do
holdout do 0022, com a semente 20261231 e as mesmas 335, 264 e 229 unidades da medição, o hit@3
esperado desse oráculo foi 0,7831, 0,7849 e 0,7846.

Na massa v1, então, 0,70 fica oito pontos abaixo do teto de um padrão que quem desenha o modelo
conhece: um sucessor por X, dois perfis cortados numa fronteira de faixa, a mesma intensidade e o
mesmo catálogo em todas as clínicas. Chegar a 0,70 ali seria reconstruir esse padrão, e o número
diria que quem desenha conhece o gerador, e não que o mecanismo recupera um padrão que não conhece.
Por isso a massa das tentativas passa a ser sorteada, pelo item 2.

**O teto da massa sorteada.** Antes de fixar o critério, uma simulação sorteou clínicas pelas
faixas do item 2, sem nenhuma semente do item 4, e calculou em valor esperado o oráculo do item 3
e o hit@3 da popularidade da faixa, sem gerar massa. Calibrada com os parâmetros fixos do v1, a
mesma conta deu oráculo de 0,7836 e popularidade de 0,5473, contra 0,783 a 0,785 e 0,5417 a 0,5677
medidos no 0022. Em duas rodadas de 1000 massas de três clínicas, com o p10 de cada massa sendo a
menor das três:

| Medida do oráculo (i), no p10 da massa | Massas em que passa | Mediana entre as massas |
|---|---|---|
| hit@3 absoluto `≥ 0.70` | 2,9% a 3,7% | 0,56 |
| hit@3 ÷ popularidade `≥ 1.3` | 0,1% a 0,2% | 1,04 |

Por clínica isolada, a razão do oráculo sobre a popularidade passa de 1,3 em 12% das clínicas, com
mediana de 1,12. Nas faixas do item 2, a popularidade da faixa já acerta perto do que o padrão
permite, e mesmo quem conhece os parâmetros chega a 0,70 em cerca de 3% das massas e a 1,3 em
cerca de 0,2%. Os dois cortes são praticamente inalcançáveis: reprovariam quase qualquer versão, e
o resultado não diria nada sobre o modelo.

Restavam duas saídas: estreitar as faixas até os cortes caberem, ou trocar o corte. Estreitar
seria escolher o dado para passar. O corte passa a medir a fração do ganho possível sobre a
popularidade que o modelo recupera, que é o que se pode pedir de um mecanismo numa massa cujo
teto ele não escolhe. A meta de 0,70 e o gate de 1,3 continuam calculados e reportados, sem
decidir nada.

**As tentativas.** Iterar até passar tem outro problema. Cada versão medida e descartada é uma
comparação a mais, e a chance de alguma passar por acaso cresce com o número delas. O 0006 manda
escrever o corte antes do resultado, e o 0022 mostrou a distância entre a massa que guia o desenho
e a que mede: a v0.2 aprovou no seed do backend, com p10 1,3857, e reprovou no holdout. Por isso
este ADR fixa, antes de existir qualquer massa nova e antes de qualquer tentativa, o critério, o
gerador, o oráculo, as sementes e o número de tentativas.

## Decisão

### 1. Critério de aceite

Em cada clínica avaliável, pelo item 5 do ADR [0021](0021-contrato-das-unidades-de-avaliacao.md):

- **M** é o hit@3 medido do modelo e **B** o do baseline `age-band-popularity`, os dois da tabela
  por clínica do comando de `app/evaluation/`;
- **O** é o oráculo (i) da clínica e **P** a popularidade esperada, os dois do arquivo do oráculo
  do item 3.

Uma clínica avaliável é **elegível** quando O − P `≥ 0.05`: a massa dá a ela pelo menos cinco
pontos de hit@3 acima da popularidade para recuperar. A elegibilidade sai só do arquivo do oráculo,
e não da medição.

Uma versão nova do próximo procedimento é aceita quando, na massa da tentativa dela, passa nas duas
medidas **ao mesmo tempo**, as duas no **percentil 10 pelo nearest-rank**, o ⌈0,1·n⌉-ésimo menor
valor entre n clínicas, sem interpolação:

- **(a) Captura**, sobre as clínicas **elegíveis**: (M − B) ÷ (O − P) `≥ 0.50`. É a fração do ganho
  possível sobre a popularidade que o modelo recupera. O numerador é medido, nas mesmas unidades; o
  denominador é o da massa, em valor esperado;
- **(b) Não perder**, sobre **todas** as clínicas avaliáveis: M ÷ B `≥ 0.97`, com o tratamento do
  baseline zerado do item 6 do 0021.

Com oito clínicas, ⌈0,8⌉ = 1, e o p10 de cada medida é o menor valor dela.

**Por que 0,97, e não 1,0.** Numa clínica quase sem sinal, o melhor modelo possível empata com a
popularidade em valor esperado, e M ÷ B `≥ 1.0` vira cara ou coroa. Na simulação do Contexto, com
seis clínicas de 3.000 pacientes, o modelo ideal do item 3 reprovou o corte de 1,0 em 37 de 300
massas. Nelas, a clínica que reprovou tinha ganho esperado sobre a popularidade de 0,0047 em
mediana e de 0,0332 no máximo, e abaixo de 0,01 em 76% dos casos, contra 9% das clínicas em geral.
O corte de 1,0 reprovava por empate, e não por perda. A tolerância de três por cento absorve esse
empate e continua barrando o modelo que perde de verdade para a popularidade.

**Massa com menos de três clínicas elegíveis:** a tentativa é declarada **não avaliada naquela
massa**. Ela conta como tentativa feita, não passa, e a massa não é trocada.

**Só reportados, sem corte:** a razão M ÷ B no p10 contra o 1,3 do item 7 do 0020, o hit@3 do
modelo no p10 contra a meta de 0,70, e a razão M ÷ O de cada clínica. Os dois primeiros são
praticamente inalcançáveis nas faixas do item 2: pelo Contexto, o oráculo (i) passa deles em cerca
de 3% das massas, no 0,70, e em cerca de 0,2%, no 1,3. O terceiro fica como leitura: a
popularidade sozinha já fica perto do oráculo, e M ÷ O mal separa o modelo dela.

O resto não muda: a unidade, a métrica, a lista curta contando como servida, o baseline, a amostra
mínima de 30 unidades, a clínica sem avaliação fora das duas distribuições, o desfecho não avaliado
quando não há clínica avaliável, a lista das avaliáveis abaixo do baseline, e os pisos
`ML_NEXT_PROCEDURE_MIN_SUPPORT` e `ML_PROPENSITY_MIN_DISCLOSURE_SAMPLE` com os mesmos valores.

As duas medidas barram coisas diferentes. A captura, sozinha, deixaria passar um modelo que ganha
onde há sinal e perde para a popularidade onde não há. O "não perder", sozinho, aceitaria um modelo
que só copia a popularidade. Esse modelo serve o mesmo top-3 do baseline, tem M = B e captura zero
em toda clínica, e por isso não passa nos dois em massa nenhuma; a simulação confirmou 0 em todas
as células da tabela do item 2.

### 2. Gerador v2

A massa das tentativas sai de um gerador novo, em `scripts/dev/`, ao lado do v1. O v1 **não muda**:
ele é a base reproduzível da medição do 0022.

No v2, o padrão de cada clínica é **sorteado pela semente**, dentro das faixas abaixo, e quem
desenha o modelo não o escolhe. O gerador é determinístico pela semente, como o v1. Por clínica:

| Parâmetro | Como é sorteado |
|---|---|
| Catálogo | Tamanho inteiro uniforme de 6 a 12. Os procedimentos saem sem reposição de um repertório fixo de 16: os 8 do v1 e mais 8, com nome, duração e preço fixos no código |
| Popularidade | Pesos de uma Dirichlet simétrica sobre o catálogo, com concentração 1,0 |
| Perfis etários | Número k inteiro uniforme de 1 a 3, com k − 1 cortes. Os cortes são idades inteiras distintas, sorteadas sem reposição de 25 a 60, inclusive. O primeiro perfil vai dos 18 anos até a idade anterior ao primeiro corte, e cada perfil seguinte começa no seu corte, como o dos 45 anos no v1. Um corte pode cair numa fronteira de faixa do ML (25, 35, 45 ou 55) ou não |
| Sucessor de X por perfil | Para cada perfil e cada X do catálogo, uma distribuição categórica sobre o catálogo inteiro, X incluído, sorteada de uma Dirichlet simétrica. A concentração é uma por clínica, uniforme em [0,1; 1,0] |
| Intensidade do sinal | Probabilidade de seguir o padrão, uniforme em [0,2; 0,7], uma por clínica |
| Tamanho | Pacientes por clínica, inteiro uniforme de 1.200 a 2.800 |

**Tamanho das clínicas e oito clínicas por massa.** A faixa de tamanho e o número de clínicas não
são sorteados; o tamanho de cada clínica é sorteado dentro da faixa, pela tabela acima. A faixa e o
número foram escolhidos pela simulação do Contexto, e mudam a precisão da medição, e não o padrão:
as outras faixas acima são as mesmas em qualquer tamanho. A regra foi a menor massa, primeiro em
pacientes por clínica e depois em número de clínicas, até 3.000 pacientes e 8 clínicas, em que o
modelo ideal do item 3, medido com unidades sorteadas, passa nos dois critérios do item 1 em pelo
menos 80% das massas, **com margem acima do erro de simulação observado entre repetições**. O erro
é medido pela amplitude entre repetições: a mesma célula rodada três vezes, com sementes de
simulação diferentes, de 1000 massas cada. A margem existe com as três repetições acima de 0,80.
A massa não avaliada por falta de elegíveis conta como reprovação.

Cerca de 60% das clínicas sorteadas são elegíveis, em qualquer tamanho, e a chance de uma massa
ter três ou mais delas depende só do número de clínicas:

| Clínicas por massa | 3 | 4 | 5 | 6 | 7 | 8 |
|---|---|---|---|---|---|---|
| P(3 ou mais elegíveis) | 0,21 a 0,22 | 0,48 a 0,49 | 0,70 | 0,82 a 0,85 | 0,90 a 0,92 | 0,94 a 0,97 |

A chance de o modelo ideal passar nos dois, em 1000 massas por célula:

| Pacientes por clínica | 6 clínicas | 7 clínicas | 8 clínicas |
|---|---|---|---|
| 300 a 700 | 0,467 | 0,468 | 0,431 |
| 600 a 1.400 | 0,653 | 0,646 | 0,656 |
| 900 a 2.100 | 0,677 | 0,753 | 0,782 |
| 1.200 a 2.800 | 0,756 | 0,810 | 0,828 |
| 1.500 a 3.000 | 0,745 | 0,819 | 0,855 |
| 2.000 a 3.000 | 0,787 | 0,834 | 0,881 |
| 3.000 | 0,792 | 0,856 | 0,911 |

Com seis clínicas, nenhum tamanho chega a 0,80: a chance de ter três elegíveis fica em cerca de
0,84, e quase toda massa avaliada teria de passar. A primeira célula que chega a 0,80 é a de 1.200
a 2.800 pacientes com sete clínicas, e ela foi **descartada** por estar dentro do erro: em três
rodadas, a chance foi de 0,793 a 0,810, e a amplitude de 0,017 cruza o 0,80. A escolhida é a
seguinte na ordem, 1.200 a 2.800 pacientes com oito clínicas, que deu de 0,817 a 0,840 em três
rodadas, uma amplitude de 0,023, com as três acima de 0,80 e a menor 0,017 acima dele. Uma massa
de oito clínicas tem, em média, 4,8 a 4,9 elegíveis.

**Custo.** Pela razão do v1, de cerca de seis atendimentos por paciente, uma massa de oito clínicas
de 2.000 pacientes em média tem perto de 16.000 pacientes e 100.000 atendimentos, cerca de dez
vezes a massa do holdout do 0022. As cinco massas do item 4 somam perto de 80.000 pacientes e
500.000 atendimentos no banco local do backend, e o build em T materializa todas elas a cada
rodada. O tempo desse build não foi medido.

A cada visita depois da primeira, com a probabilidade de seguir o padrão, o procedimento sai da
distribuição de sucessor do perfil da paciente e do último procedimento concluído; no resto, da
popularidade da clínica. A primeira visita sai da popularidade, como no v1.

O resto é igual ao v1: a distribuição de idades de 18 a 70 anos, com os mesmos pesos; 12% das
pacientes sem data de nascimento; o procedimento extra do mesmo dia, com 0,08, pela popularidade; os
não concluídos, com 0,08; a chance de retorno, 0,55; o ruído de quem não volta, 0,25; o histórico de
30 a 380 dias antes de T; os intervalos entre visitas; o horizonte de 180 dias; o horário da
agenda, das 11h às 20h UTC; e a regra de T + 195 dias antes de hoje.

A agenda tem número de profissionais proporcional ao tamanho, para manter a carga do v1: um
profissional para cada 155 pacientes, que é a carga da clínica mais cheia do v1, de 620 pacientes
para 4, e nunca menos que 4. Com 4 profissionais em toda clínica, como no v1, a agenda das clínicas
grandes saturava, e visitas eram adiadas ou descartadas. Com a proporção, nas massas medidas (pior
carga 155 por profissional, a do v1), nenhuma visita foi adiada nem descartada por falta de
horário, como no v1. O último procedimento de cada paciente é contado
pelo horário do atendimento, como no item 1 do 0021, e não pela ordem em que o gerador monta as
visitas.

Uma diferença é de forma, e não de faixa. No v1, a paciente sem data de nascimento recebe um perfil
por cara ou coroa, o que só cabe com dois perfis. No v2, toda paciente tem uma idade, que decide o
perfil dela, e os 12% sem data de nascimento são pacientes cuja idade a massa não registra.

O que sai do gerador:

- **SQL**, em stdout, como no v1;
- **resumo**, em stderr, só com a semente, T, a janela do desfecho, o `tenant_id` e os volumes de
  cada clínica: pacientes, pacientes sem nascimento, unidades em T e atendimentos. Nenhuma contagem
  por procedimento ou por faixa;
- **oráculo**, num arquivo separado, pelo item 3.

Os parâmetros sorteados não são impressos nem gravados em lugar nenhum, fora do que a própria
massa carrega: o tamanho da clínica aparece como o número de pacientes no resumo, e também no
número de profissionais, que sai dele; o catálogo aparece nos procedimentos que o SQL insere. As
clínicas do v2 levam a
marcação sintética do v1, e os identificadores e documentos delas não colidem com os do v1 para a
mesma semente.

### 3. Oráculo e popularidade esperada

O oráculo é o hit@3 **esperado** do melhor top-3 possível, calculado pelo próprio gerador a partir
dos parâmetros que ele sorteou, sem ler o banco. Ele é calculado sobre as unidades da clínica,
contadas pelo gerador com a definição do item 1 do 0021: a paciente com um último procedimento X
concluído até T e com algum procedimento concluído em `(T, T + 180]`.

Para uma unidade de perfil g e último procedimento X, e um conjunto S de três procedimentos do
catálogo, com s a intensidade do sinal, D(g, X) a distribuição de sucessor e w a popularidade:

- o procedimento principal da primeira visita de retorno cai em S com
  q = s · D(g, X)(S) + (1 − s) · w(S);
- o extra do mesmo dia cai em S com 0,08 · w(S);
- a probabilidade de acerto é 1 − (1 − q) · (1 − 0,08 · w(S)).

O oráculo tem duas versões:

- **(i) Conhecendo os parâmetros:** para cada unidade, o S que maximiza a probabilidade de acerto
  dado o perfil verdadeiro, X e as distribuições. O valor da clínica é a média, sobre as unidades,
  dessa probabilidade. É o O do item 1.
- **(ii) Conhecendo só a faixa do ML e X:** as unidades são agrupadas pela faixa do ML da paciente
  (`ML_AGE_BANDS`, ou "sem faixa" quando ela não tem data de nascimento) e por X. Cada grupo recebe
  um S só, o que maximiza a soma das probabilidades de acerto das unidades dele, cada uma com o seu
  perfil verdadeiro. O valor da clínica é a média, sobre as unidades, da probabilidade de acerto com
  o S do grupo.

Os dois ignoram os pisos, a supressão, o filtro clínico e o que a fonte serve. São tetos do que a
massa permite, e não modelos servíveis. O (i) diz quanto sinal existe; o (ii), quanto dele cabe na
informação que o modelo do 0020 recebe.

**Popularidade esperada (P do item 1).** Para cada unidade, o S é o top-3 que o baseline monta sem
olhar X: os três procedimentos com mais pacientes da faixa do ML da paciente que os concluíram até
T, contados na massa gerada; para a paciente sem data de nascimento, os da clínica inteira. O valor
da clínica é a média, sobre as unidades, da probabilidade de acerto desse S pela mesma fórmula.

**Arquivo.** O caminho do arquivo é um argumento obrigatório do gerador. O oráculo nunca vai para o
stdout nem para o stderr, e o gerador recusa o caminho `-`. O arquivo é um JSON com a semente, T e,
por `tenant_id`, quatro valores:

```json
{
  "seed": 201,
  "cutoff": "2026-04-18",
  "clinics": {
    "<tenant_id>": {"units": 0, "oracle_i": 0.0, "oracle_ii": 0.0, "popularity": 0.0}
  }
}
```

Nenhum parâmetro sorteado vai para o arquivo. Nas massas de tentativa, o arquivo é gerado junto
com a massa e só é aberto **depois** de a medição da tentativa estar registrada. Isso inclui a
elegibilidade, que sai dele. Nas massas de desenvolvimento, ele pode ser lido durante o
desenvolvimento.

### 4. Sementes e corte

Fixadas aqui, antes de qualquer massa v2 existir:

| Uso | Semente |
|---|---|
| Desenvolvimento | 101 e 102 |
| Tentativa da v0.3 | 201 |
| Tentativa da v0.4 | 202 |
| Tentativa da v0.5 | 203 |

Todas usam T = 2026-04-18, o corte das medições do 0020 e do 0022, com desfecho em
`(2026-04-18, 2026-10-15]`, e a regra do gerador de T + 195 dias antes de hoje.

As massas 101 e 102 são as únicas massas v2 que podem ser consultadas e medidas para desenhar as
versões. A massa de cada tentativa só é gerada quando a versão dela está pronta para a medição, e
não é consultada antes. As sementes não são trocadas entre si nem reaproveitadas, também quando a
massa da tentativa sai com menos de três elegíveis.

### 5. Protocolo das tentativas

- **Até três tentativas**, na ordem v0.3, v0.4 e v0.5.
- **Antes do desenvolvimento**, a v0.2 é medida nas massas 101 e 102, e o resultado entra neste ADR,
  por emenda, numa seção "Referência de desenvolvimento". Ele não vale como aceite.
- **Cada tentativa:**
  1. registra o desenho numa seção própria deste ADR, por emenda, ou num ADR próprio, **antes do
     código**;
  2. é implementada com testes;
  3. é medida **uma vez** na massa da sua semente, gerada, aplicada e materializada em T só para
     isso, pelo comando de `app/evaluation/`, com a v0.2 e a versão nova sobre a mesma massa e o
     mesmo build;
  4. só depois de a medição estar registrada, tem o arquivo do oráculo aberto, e o desfecho do
     item 1 é calculado com ele.
- **Se a tentativa passa,** a versão dela é a aceita, e as seguintes não são feitas.
- **Se reprova, ou se é não avaliada,** a próxima tentativa parte do desenvolvimento, e não da massa
  que reprovou. A massa e o resultado de uma tentativa não entram no desenho da seguinte.
- **Se as três não passam,** o resultado fica registrado e o trabalho para.
- **Nada é ajustado depois de olhar:** nem o critério, nem as faixas do gerador, nem o tamanho e o
  número de clínicas, nem as sementes, nem a versão medida.
- **O desenvolvimento usa só** as massas 101 e 102 e o seed do backend. A massa do holdout do 0022,
  já medida, não entra.
- **Registro de cada tentativa**, no formato do "Resultado medido sobre massa de holdout" do 0022:
  - a semente, T, o sha256 do SQL, os commits do código medido e o volume;
  - a tabela por clínica das duas versões, com M, B, a razão M ÷ B e `low_confidence`;
  - depois da medição, por clínica, O, P, se é elegível, a captura e M ÷ O;
  - o p10 da captura e do "não perder", e o desfecho: aprovada, reprovada ou não avaliada;
  - os reportados sem corte, as limitações e o oráculo (ii) de cada clínica.
- **O resultado final** declara quantas tentativas foram feitas. Passar na terceira de três não
  equivale a passar na primeira, e quem lê o resultado precisa do número para pesar isso.

#### Referência de desenvolvimento

**Medição de desenvolvimento, não vale como aceite.** A v0.2 foi medida nas massas 101 e 102, as
duas de desenvolvimento do item 4, antes de qualquer tentativa. O desfecho abaixo diz como o
critério do item 1 sairia nelas, e não aprova nem reprova versão nenhuma. É a base de que o desenho
da v0.3 parte.

- **Medição:** em 2026-11-04, pelo comando de `app/evaluation/`, com a v0.2 no commit `c7bb317`
  deste serviço e o backend no commit `76ccaa1`. Um comando só mediu as 16 clínicas das duas
  massas sobre o mesmo build. Durante a execução, a feature store respondeu uma vez com 429, o
  comando esperou 14 s e repetiu o pedido, e terminou com sucesso.
- **Massas:** geradas por `scripts/dev/holdout_mass_v2.py` com as sementes 101 e 102 e
  T = 2026-04-18. O SQL gerado tem sha256
  `7aea7b26c823329a368c1642facbea32a173f7da93b90ff6a850e5549bb87e10`, na 101, e
  `952ed7125f0f6a2849c691ad83c901ad8733e655ef940f928b983af432382b58`, na 102. Foram aplicadas como
  `sail`, por socket, no Postgres local do backend, e gravaram 106273 e 90824 atendimentos, 197097
  no total, os volumes que o gerador anuncia. O build das features em T levou 23 s.
- **Recorte:** T = 2026-04-18, `horizon_days` 180 e desfecho em `(2026-04-18, 2026-10-15]`.
- **Identidade:** `model_version` `age-band-sequence-0.2.0`, `baseline_model_version`
  `age-band-popularity-0.1.0`, `feature_version` `v2` e `feature_date` 2026-04-18.
- **Volume:** 8 clínicas por massa, as 16 avaliáveis. A massa 101 tem 17073 pacientes, 2067 sem
  data de nascimento, e 9332 unidades no denominador; a 102, 14545, 1749 e 7984. Nenhuma unidade
  foi excluída por não ter último procedimento. Em todas as clínicas, as unidades da medição batem
  com as que o gerador conta no resumo e no oráculo.
- **Oráculo:** o arquivo de cada massa foi lido depois de a medição estar gravada.

As clínicas aparecem nas tabelas pelos oito primeiros caracteres do `tenant_id`, na ordem do resumo
do gerador:

- **massa 101:** `9d5ffbf8-8119-5ae7-b024-c526ae2f6167`, `3231da22-128f-5e38-93b3-1c55060b9071`,
  `57803303-9a9c-54a1-bebd-26f6bff74f69`, `6b2df2d8-4ab9-5570-a60b-5c3a22411333`,
  `fd5ad040-ff63-561a-98cb-bb8225a57305`, `6e0e73b5-97bf-50fc-a1fc-faaaf6e14566`,
  `7a9a7457-f4db-5871-8e96-aeebffdbfc00` e `3f226d72-2042-5e01-9cca-f1ab0e6d9e53`;
- **massa 102:** `ac61fba4-520d-5fba-9f8d-ea87c86f0f7c`, `946415d8-b648-5f26-b963-c3c479d45d40`,
  `bfd2fbc2-a8a8-57c1-a22f-3b1ef7d29225`, `23a72d66-fead-511a-b5cf-803f57e09c4d`,
  `1473bddd-f4a4-5c12-bb62-dd4717b4f9ca`, `b6660f04-145e-58dd-891d-0ca72883e2d4`,
  `96cee06a-7849-53d6-a656-4c4d52a7eee0` e `b723d0c0-bae2-500e-b4b3-d5397f3489a7`.

A medição, por clínica. M e B levam os acertos sobre as unidades entre parênteses.

| Massa | Clínica | M | B | M ÷ B | `low_confidence` (modelo / baseline) |
|---|---|---|---|---|---|
| 101 | `9d5ffbf8` | 0,5820 (894/1536) | 0,5456 (838/1536) | 1,0668 | 785 / 197 |
| 101 | `3231da22` | 0,7508 (720/959) | 0,7414 (711/959) | 1,0127 | 430 / 112 |
| 101 | `57803303` | 0,8023 (909/1133) | 0,7767 (880/1133) | 1,0330 | 529 / 131 |
| 101 | `6b2df2d8` | 0,6000 (489/815) | 0,6000 (489/815) | 1,0000 | 496 / 79 |
| 101 | `fd5ad040` | 0,4143 (520/1255) | 0,3801 (477/1255) | 1,0901 | 885 / 150 |
| 101 | `6e0e73b5` | 0,5793 (398/687) | 0,6084 (418/687) | 0,9522 | 403 / 59 |
| 101 | `7a9a7457` | 0,5358 (770/1437) | 0,4565 (656/1437) | 1,1738 | 699 / 176 |
| 101 | `3f226d72` | 0,6861 (1036/1510) | 0,6344 (958/1510) | 1,0814 | 377 / 197 |
| 102 | `ac61fba4` | 0,6997 (1044/1492) | 0,6823 (1018/1492) | 1,0255 | 559 / 166 |
| 102 | `946415d8` | 0,6740 (581/862) | 0,6705 (578/862) | 1,0052 | 608 / 108 |
| 102 | `bfd2fbc2` | 0,6002 (566/943) | 0,6045 (570/943) | 0,9930 | 548 / 128 |
| 102 | `23a72d66` | 0,6340 (854/1347) | 0,6244 (841/1347) | 1,0155 | 495 / 173 |
| 102 | `1473bddd` | 0,7405 (665/898) | 0,7461 (670/898) | 0,9925 | 351 / 114 |
| 102 | `b6660f04` | 0,6582 (518/787) | 0,6455 (508/787) | 1,0197 | 373 / 79 |
| 102 | `96cee06a` | 0,5773 (478/828) | 0,5374 (445/828) | 1,0742 | 465 / 84 |
| 102 | `b723d0c0` | 0,5405 (447/827) | 0,4800 (397/827) | 1,1259 | 701 / 103 |

Com o oráculo, por clínica. A captura só é calculada nas elegíveis, como no item 1.

| Massa | Clínica | O | (ii) | P | O − P | Elegível | Captura | M ÷ O |
|---|---|---|---|---|---|---|---|---|
| 101 | `9d5ffbf8` | 0,6050 | 0,6050 | 0,5376 | 0,0674 | sim | 0,5411 | 0,9621 |
| 101 | `3231da22` | 0,7547 | 0,7547 | 0,7296 | 0,0250 | não | — | 0,9949 |
| 101 | `57803303` | 0,8523 | 0,8373 | 0,7674 | 0,0848 | sim | 0,3017 | 0,9414 |
| 101 | `6b2df2d8` | 0,6373 | 0,6373 | 0,5848 | 0,0525 | sim | 0,0000 | 0,9415 |
| 101 | `fd5ad040` | 0,5409 | 0,5148 | 0,4080 | 0,1329 | sim | 0,2577 | 0,7660 |
| 101 | `6e0e73b5` | 0,6280 | 0,6262 | 0,5960 | 0,0319 | não | — | 0,9226 |
| 101 | `7a9a7457` | 0,6157 | 0,6051 | 0,4526 | 0,1631 | sim | 0,4865 | 0,8703 |
| 101 | `3f226d72` | 0,7417 | 0,7346 | 0,6441 | 0,0976 | sim | 0,5294 | 0,9250 |
| 102 | `ac61fba4` | 0,7143 | 0,7094 | 0,6903 | 0,0240 | não | — | 0,9796 |
| 102 | `946415d8` | 0,6505 | 0,6505 | 0,6456 | 0,0049 | não | — | 1,0362 |
| 102 | `bfd2fbc2` | 0,6414 | 0,6355 | 0,6207 | 0,0207 | não | — | 0,9358 |
| 102 | `23a72d66` | 0,6437 | 0,6437 | 0,6328 | 0,0110 | não | — | 0,9849 |
| 102 | `1473bddd` | 0,7407 | 0,7396 | 0,7248 | 0,0158 | não | — | 0,9998 |
| 102 | `b6660f04` | 0,6740 | 0,6740 | 0,6153 | 0,0587 | sim | 0,2164 | 0,9765 |
| 102 | `96cee06a` | 0,6552 | 0,6444 | 0,5380 | 0,1172 | sim | 0,3401 | 0,8812 |
| 102 | `b723d0c0` | 0,5901 | 0,5901 | 0,4586 | 0,1315 | sim | 0,4597 | 0,9160 |

O critério é por massa. Com oito clínicas avaliáveis por massa, o p10 do "não perder" é a menor
razão M ÷ B das oito; o da captura é a menor entre as elegíveis, porque ⌈0,1·n⌉ = 1 para n de 3
a 10.

| Medida | Massa 101 | Massa 102 |
|---|---|---|
| Clínicas elegíveis | 6 | 3 |
| (a) Captura no p10, corte `≥ 0.50` | 0,0000 (`6b2df2d8`), reprova | 0,2164 (`b6660f04`), reprova |
| (b) M ÷ B no p10, corte `≥ 0.97` | 0,9522 (`6e0e73b5`), reprova | 0,9925 (`1473bddd`), passa |
| **Desfecho pelo item 1** | **reprovaria** | **reprovaria** |
| Reportado: M ÷ B no p10 contra 1,3 | 0,9522, abaixo | 0,9925, abaixo |
| Reportado: hit@3 no p10 contra 0,70 | 0,4143 (`fd5ad040`), abaixo | 0,5405 (`b723d0c0`), abaixo |

As duas massas têm três ou mais elegíveis, e as duas são avaliadas. A M ÷ O de cada clínica está na
tabela do oráculo.

O comando de avaliação imprime um gate só, sobre as 16 clínicas juntas, com o p10 em 0,9925 e
reprovado. Esse número mistura as duas massas e não é o reportado pelo item 1, que é o da tabela
acima, por massa. As clínicas abaixo do baseline são as mesmas nas duas leituras: `6e0e73b5`, na
101, e `bfd2fbc2` e `1473bddd`, na 102.

O que o número diz, e só sobre estas duas massas:

- **Na 101, as duas medidas reprovam.** Das seis elegíveis, duas capturam mais que 0,50
  (`9d5ffbf8` e `3f226d72`) e quatro menos. Na `6b2df2d8`, o modelo e o baseline acertam o mesmo
  número de unidades, 489 de 815, e a captura é zero. O "não perder" reprova pela `6e0e73b5`, que
  não é elegível.
- **Na 102, só a captura reprova.** A massa tem três elegíveis, o mínimo para ser avaliada, e as
  três capturam menos que 0,50. O "não perder" passa: a menor razão é 0,9925.
- **B e P.** B fica até 0,0302 acima de P, na `b6660f04`, e até 0,0279 abaixo, na
  `fd5ad040`. Na `946415d8`, M fica 0,0235 acima de O, numa clínica com O − P de 0,0049. Pelas
  limitações abaixo, isso é ruído ou diferença de serviço, e não é corrigido.
- **O recuo.** O `low_confidence` do modelo vai de 351 de 898 unidades, na `1473bddd`, a 885 de
  1255, na `fd5ad040`. O relatório não separa o recuo total do parcial nem diz a causa.

O resultado entra como está. O critério, as faixas e o protocolo não mudam por ele.

**Reprodução.** O gerador v2 e a medição estão no [README](../../README.md). Com a mesma semente e
a mesma T, a massa é refeita num banco recriado, porque o gerador recusa rodar se as clínicas da
semente já existem.

#### Tentativas

- **v0.3, semente 201:** o desenho está no ADR
  [0024](0024-transicao-para-o-dia-seguinte-de-atendimento.md), registrado antes do código e da
  medição. Como a v0.3 muda a contagem servida pelo backend, o item 7 do 0024 diz como o passo 3
  acima é cumprido para ela, com dois builds em T sobre a mesma massa.
  **Resultado:** medida em 2026-11-05, desfecho **reprovada**. A captura no p10 foi 0,4208, contra
  0,50, e o "não perder" foi 1,0108, que passa. O registro está no item 9 do 0024.
- **v0.4, semente 202:** o desenho está no ADR
  [0025](0025-modelo-treinado-do-proximo-procedimento.md), registrado antes do código e antes de a
  massa 202 existir: um modelo supervisionado treinado por clínica. O critério de aceite é o do
  item 1, sem mudança. O 0025 acrescenta, fora do aceite, uma condição para a versão aceita ser
  servida, e o item 9 dele diz como o passo 3 acima é cumprido, com dois builds em T, como na v0.3.
  Em 2026-11-06, depois da medição nas massas 101 e 102 e antes de a massa 202 existir, o desenho
  foi emendado no próprio 0025: o modelo passa a ser treinado nas transições do agregado
  `procedure-sequences` em T, e não em unidades de cortes anteriores. A medição de desenvolvimento
  que motivou a troca está na emenda. O critério de aceite e os dois builds em T não mudam.
  **Resultado:** medida em 2026-11-06. M e B estão registrados no 0025, em "Resultado medido da
  tentativa 2", commitados antes de o oráculo ser aberto. O "não perder" foi 0,9664, na `03d9672a`,
  que reprova, e com ele a v0.4 não é aprovada, qualquer que seja a captura. A condição de serving
  do item 8 do 0025 também reprova, com 0,9511, na `82285827`. Com o oráculo, aberto depois do
  commit de M e B, a captura no p10 foi 0,4413, na `b72fe6f5`, contra 0,50, com cinco clínicas
  elegíveis, e o desfecho é **reprovada**. O desfecho está no 0025, na subseção "Desfecho" da mesma
  seção.

Restam duas tentativas, a v0.4, com a semente 202, e a v0.5, com a 203. Pelo item 5, a próxima
parte do desenvolvimento, e não da massa 201: a massa e o resultado de uma tentativa não entram no
desenho da seguinte.

**Nota de 2026-11-06.** Com a v0.4 reprovada na massa 202, resta uma tentativa, a v0.5, com a
semente 203. Como as anteriores, ela registra o desenho num ADR próprio, ou por emenda, antes do
código, pelo passo 1 do item 5, e parte do desenvolvimento, e não das massas 201 e 202.

### 6. O que passar mostra

Passar mostra que o mecanismo recupera pelo menos metade do ganho possível sobre a popularidade
num padrão sorteado que quem desenha o modelo não conhece, sem perder para a popularidade, numa
massa sintética. **Não** mostra assertividade em clínica real, e não diz que o hit@3 chega a 0,70.

A medição sobre dado real continua pendente nos termos do item 7 do 0020, com o corte de lá, e é
ela que diz se o modelo se paga em alguma clínica. O painel só exibe o card de próximo procedimento
pelo item 7 do 0020: passar no critério deste ADR é condição para a versão ser a candidata, e não
para o card aparecer. A clínica avaliável abaixo do baseline continua sem o card, como lá.

### 7. Exceção de fronteira

O gerador v2 herda a exceção do item 7 do 0022, nas mesmas condições, e só ela:

- a guarda no começo do SQL recusa e aborta quando o `current_user` não é `sail` e quando a conexão
  chegou por rede a um endereço que não é loopback, o que deixa só o socket e o loopback;
- o SQL só acrescenta clínicas novas, por INSERT, e recusa rodar se as clínicas da semente já
  existem;
- o script fica em `scripts/dev/`, fora do pacote `app/`, nada do serviço o importa, e ele não entra
  na imagem;
- nunca roda contra produção.

O oráculo é calculado pelo próprio script, sem leitura de banco, e não abre caminho novo. A
avaliação continua lendo a massa pelas rotas da feature store, como lê qualquer clínica.

## Alternativas consideradas

- **Perseguir 0,70 na massa v1.** Descartada pelo Contexto: o teto ali fica entre 0,78 e 0,79 por
  clínica, para um padrão que quem desenha conhece, e passar diria que o gerador é conhecido.
- **Manter 0,70 absoluto como corte na massa sorteada.** Descartada pela simulação do Contexto: o
  próprio oráculo (i) passa em 2,9% a 3,7% das massas. O corte reprovaria qualquer versão por
  construção.
- **Manter o gate de 1,3 como corte.** Descartada pelo mesmo motivo: o oráculo (i) passa em 0,1% a
  0,2% das massas, com a razão dele sobre a popularidade em mediana de 1,04.
- **Exigir M ÷ O `≥ 0.90`.** Descartada: nas faixas do item 2, a popularidade sozinha fica, em
  mediana, em 0,89 do oráculo por clínica e passa de 0,90 em 47% das clínicas. O corte separaria o
  modelo da popularidade por cerca de um ponto de hit@3, dentro do ruído da medição, e diria quanto
  a massa é fácil, e não quanto o modelo recupera. É o defeito do critério só absoluto, com outro
  denominador. No p10 de seis clínicas, a popularidade passaria em 1,8% das massas.
- **Estreitar as faixas do gerador para os cortes caberem.** Descartada: seria escolher o dado para
  passar, o mesmo problema de escolher o corte depois do resultado.
- **Iterar sem limite, ou na mesma massa.** Descartada: cada olhada no resultado escolhe um pouco o
  desenho por ele, e a massa deixa de ser holdout. É o mecanismo que o 0006 existe para impedir.

## Consequências

**Positivas:** o critério, as faixas, o número de clínicas, o oráculo, as sementes e o número de
tentativas estão escritos antes de qualquer massa v2 e de qualquer desenho; o padrão das massas não
é escolhido por quem desenha o modelo; o critério é alcançável em valor esperado: na simulação, o
oráculo (ii), que só usa a faixa do ML e X, captura em mediana 0,91 do ganho nas clínicas elegíveis,
e nunca menos que 0,53; e o limite de três tentativas, declarado no resultado, deixa o número de
comparações à vista.

**Negativas:** o critério deixou de ser o que foi pedido. Ele não promete hit@3 de 0,70, e uma
versão aceita pode acertar menos que isso, o que fica escrito no resultado ao lado dos reportados.
O ganho possível é pequeno nas faixas do item 2: O − P tem mediana de 0,067 por clínica, e o
denominador da captura fica perto do ruído da medição, o que obrigou a clínicas grandes (abaixo).
Cada massa acrescenta oito clínicas grandes ao banco local do backend, com o custo do item 2, e as
cinco massas somam 40 clínicas a mais. O "não perder" tolera três por cento de perda, e um modelo
um pouco pior que a popularidade numa clínica pode passar. As três tentativas podem não passar, e o
trabalho pode terminar sem versão aceita.

**Limitações conhecidas.**

- **Ruído da medição.** A simulação também mediu, com unidades sorteadas como a avaliação mede, um
  modelo que serve exatamente o top-3 do oráculo (ii), o melhor possível com a faixa do ML e X. Com
  oito clínicas de 1.200 a 2.800 pacientes e cerca de 0,54 unidade por paciente, que foi a razão do
  holdout do 0022, em três rodadas de 1000 massas:
  - a massa tem três ou mais elegíveis em 95% a 96% das vezes;
  - a captura no p10 tem mediana de 0,80 em valor esperado e de 0,69 medida;
  - a captura medida passa em 86% a 89% das massas avaliadas;
  - o "não perder" medido passa em 99% das massas ou mais;
  - os dois juntos passam em 82% a 84% das massas.

  Mesmo nesse tamanho, o modelo tão bom quanto a informação permite não passa em cerca de uma
  massa de cada seis, quase sempre pela captura ou por falta de elegíveis. Reprovar não prova que
  o mecanismo é ruim, e passar numa tentativa de três precisa ser lido junto com esse número. Com
  as clínicas de 300 a 700 pacientes, a mesma conta dava 34% a 36% com seis clínicas e o "não
  perder" em 1,0.
- **A simulação é aproximada.** Ela não gera a massa: a distribuição do último X foi tirada da
  cadeia de visitas em quatro passos a partir da popularidade, e a popularidade foi tirada da
  frequência esperada de procedimentos da faixa, e não da contagem de pacientes da massa. A
  calibração com o v1 bateu, mas os números dela são estimativa. Os números deste ADR saíram das
  simulações originais, feitas fora do repositório antes do gerador v2 existir.
  `scripts/dev/criteria_viability.py` é uma reimplementação delas, com as mesmas distribuições,
  que sorteia as clínicas pela função do gerador v2, `scripts/dev/holdout_mass_v2.py`. Ela refaz a
  tabela de tamanho por número de clínicas do item 2 e as chances do oráculo (i) da tabela do
  Contexto dentro do erro de simulação, e não byte a byte: a ordem dos sorteios mudou. O comando
  está no README.
- A massa continua sintética. Os valores do padrão são sorteados, mas a **forma** dele foi escolhida
  aqui: sucessor que depende do último procedimento e de um perfil etário, com a popularidade por
  baixo. Um modelo construído sobre "último procedimento e idade" tem a forma que o gerador produz,
  e passar diz que o mecanismo recupera essa família de padrões, não que ela é a de uma clínica.
- As massas 101 e 102 saem do mesmo gerador que as de tentativa. Desenhar sobre elas ensina a
  família do gerador, que é para isso que existem, e é também por isso que passar fala do gerador.
- O oráculo e a popularidade esperada são valores esperados, e B é medido pelo baseline como ele é
  servido, com pisos e supressão. B pode ficar longe de P numa clínica, e M pode ficar acima de O;
  isso é ruído ou diferença de serviço, e é registrado como tal.
- O oráculo é calculado sobre as unidades que o gerador conta. Se a rota de unidades do backend
  contar outras, a diferença é registrada. No v1, as duas contagens bateram: 335, 264 e 229.
- As três tentativas não têm correção formal de comparações múltiplas. O que há é o limite, as
  sementes fixas e o número de tentativas declarado no resultado.
- Valem as limitações da avaliação registradas no 0020, no 0021 e no 0022.
