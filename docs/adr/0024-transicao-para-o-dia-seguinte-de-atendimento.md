# ADR 0024 — Próximo procedimento v0.3: a transição para o dia seguinte de atendimento

- **Status:** Aceito, emendado em 2026-11-05 (ver item 9, "Resultado medido da tentativa 1")
- **Data:** 2026-11-04
- **Atualiza:** a definição das contagens de `procedure-sequences` descrita no Contexto do ADR
  [0020](0020-modelo-de-proximo-procedimento-por-coorte.md) e usada nos itens 1 e 2 dele, que passa
  a ser a do item 2 abaixo; o item 1 do 0020, cuja base do `lift` muda; o item 4 do 0020, cuja
  frase da evidência muda; o item 6 do 0020, que ganha a recusa pela `feature_version` nas duas
  rotas; e o item 3 do ADR [0022](0022-lista-da-faixa-completada-pela-coorte-geral.md), cujo
  `model_version` passa a ser `age-band-sequence-0.3.0`. Os itens 1, 2 e 4 do 0022 não mudam. Este
  ADR é o registro do desenho da primeira tentativa do item 5 do ADR
  [0023](0023-criterio-duplo-em-massa-sorteada-e-tres-tentativas.md), a v0.3, feito antes do
  código e antes da medição na semente 201. O critério, as sementes e o protocolo do 0023 não
  mudam, com uma leitura do passo 3 do item 5 dele para esta tentativa, no item 7 abaixo.

## Contexto

Na referência de desenvolvimento do 0023, a v0.2 (`age-band-sequence-0.2.0`) reprovaria as duas
massas de desenvolvimento, 101 e 102, pela captura: 0,0000 e 0,2164 no p10, contra o corte de
0,50.

Um diagnóstico sobre as mesmas duas massas, feito fora do repositório como as simulações do 0023,
reconstruiu em memória os atendimentos pelo próprio gerador v2, replicou a contagem do backend e o
serviço do ML, e simulou variantes. A réplica da v0.2 acerta exatamente o que a medição do 0023
acertou, nas 16 clínicas: 894 de 1536 na `9d5ffbf8`, 489 de 815 na `6b2df2d8`, e assim por diante.
Como as massas são de desenvolvimento, o oráculo delas pôde ser lido, e o diagnóstico usa o
oráculo (ii) do item 3 do 0023 como referência do que a faixa do ML e o último procedimento
permitem. Os números abaixo são **de desenvolvimento** e não valem como aceite.

**O que a v0.2 serve.** Nas 17316 unidades das duas massas, o top-3 da v0.2 é o mesmo conjunto do
top-3 da popularidade da faixa em 8691, ou 50,2%. O oráculo (ii) coincide com a popularidade em
4778, ou 27,6%. Onde a v0.2 difere do oráculo (ii), 10915 itens dela estão no lugar de itens do
oráculo, e 7677 desses, ou 70,3%, são do top-3 da popularidade. A v0.2 copia a popularidade em
quase o dobro das unidades em que copiar seria o melhor possível.

**Por quê: a contagem.** No backend, no commit `76ccaa1`:

- a âncora é a **primeira** ocorrência de X de cada paciente:
  `app/Repositories/Eloquent/FeatureSourceRepository.php:111-114`, o `min(starts_at)` por
  paciente e procedimento;
- Y é **qualquer** atendimento concluído depois da âncora, até 180 dias, inclusive o procedimento
  extra do mesmo dia, que tem horário depois do de X: `FeatureSourceRepository.php:208-213`;
- só entra a âncora com a primeira X até T − 180, para que o horizonte inteiro seja observável:
  `app/Services/Ml/ProcedureSequenceMaterializationService.php:47-50`. O filtro descarta de 60% a
  64% das âncoras, conforme a clínica.

Cada âncora observável da v0.2 acumula, em média, de 2,14 a 2,69 Y distintos, conforme a clínica,
em catálogos de 6 a 12 procedimentos. Numa janela de 180 dias, os procedimentos mais comuns entram
no conjunto de Y de boa parte das âncoras, qualquer que seja o X, e isso é coerente com eles
subirem para o topo das regras. Essa última parte é leitura, e não foi medida à parte.

O desfecho que a avaliação mede é outro. Pelo item 1 do ADR
[0021](0021-contrato-das-unidades-de-avaliacao.md), é o que a paciente fez no **primeiro** dia de
retorno depois de T, e a pergunta é feita a partir do **último** procedimento dela. A v0.2 responde
"o que quem fez X pela primeira vez fez em algum momento nos 180 dias seguintes", e a unidade
pergunta "o que vem logo depois do último X".

**Decomposição.** A captura é a do item 1 do 0023, calculada sobre as nove clínicas elegíveis das
duas massas: seis na 101 e três na 102. Na **esperada**, o hit@3 de cada unidade é o valor esperado
pela fórmula do item 3 do 0023, e a base é P. Na **medida**, o acerto é contado contra o desfecho
que a massa gravou, e a base é o B medido no 0023. Os pisos, o recuo do 0022 e a guarda de
diferença estão em todas as variantes, salvo nas linhas "sem os pisos", que tiram os pisos e a
guarda juntos. O filtro clínico do 0017 não entra em nenhuma, como não entrou na medição do 0023.
Nas linhas "por transições", só o **ranking** usa a contagem de transições: a coorte, o par e os
pisos continuam contados em pacientes distintas. A contagem servida em transições, com os pisos
sobre ela, não foi medida.

| Variante | Captura esperada (mínima / mediana) | Captura medida (mínima / mediana) |
|---|---|---|
| v0.2, como servida | 0,13 / 0,50 | 0,00 / 0,34 |
| v0.2 sem o filtro de T − 180 | 0,11 / 0,57 | 0,22 / 0,42 |
| v0.2 com âncora em toda X, Y até 180 dias | 0,00 / 0,47 | −0,14 / 0,42 |
| v0.2 sem os pisos | −0,11 / 0,43 | −0,07 / 0,38 |
| A: dia seguinte, âncora só na primeira X | 0,34 / 0,73 | 0,24 / 0,64 |
| **B: dia seguinte, âncora em toda X, pacientes distintos** | **0,40 / 0,74** | **0,13 / 0,70** |
| B, com o ranking pela contagem de transições | 0,41 / 0,74 | 0,27 / 0,73 |
| B por transições, X só o último do dia, pelo horário | 0,42 / 0,78 | 0,27 / 0,69 |
| B por transições, sem os pisos | 0,54 / 0,70 | 0,31 / 0,70 |
| B por transições, só a coorte geral | 0,22 / 0,68 | −0,04 / 0,69 |
| B por transições, com o último procedimento pelo horário | 0,44 / 0,84 | 0,32 / 0,76 |
| Oráculo (ii) | 0,80 / 0,94 | 0,50 / 0,92 |

Lida em pares, na captura esperada, mínima e mediana:

- **A janela** pesa mais: trocar "Y até 180 dias" por "Y no dia seguinte", com a mesma âncora e
  sem o filtro, sobe a captura em +0,23 e +0,16;
- **a âncora** em toda X, em vez da primeira, soma +0,06 e +0,01;
- **o filtro** de T − 180, sozinho, muda −0,02 e +0,07;
- **o empate no mesmo dia**, contar como X só o último procedimento do dia, soma +0,01 e +0,04;
- **os pisos**, tirados, somam +0,13 no mínimo e tiram 0,04 da mediana;
- **a faixa** não é causa da perda: tirá-la custa 0,19 e 0,06, e ela fica;
- **o último procedimento pelo horário**, e não pelo snapshot, soma +0,03 e +0,10. O snapshot só
  tem o dia de cada procedimento, e no dia com mais de um o item 5 do 0020 escolhe pelo desempate.
  Nas duas massas, o último do snapshot difere do último pelo horário em 559 das 17316 unidades,
  ou 3,2%.

**Ruído.** O O − P dessas clínicas vai de 0,0525 a 0,1631, e o denominador da captura é pequeno.
Pela variância binomial do hit@3 sobre as unidades de cada clínica, o desvio-padrão aproximado da
captura medida vai de 0,11 a 0,45 nas nove elegíveis. Na B, a menor captura medida é a da
`b6660f04`, 0,13, numa clínica em que a esperada é 0,65 e o desvio-padrão aproximado é 0,40: a
distância entre as duas cabe nesse ruído.

## Decisão

### 1. A regra

O `model_version` servido passa a ser `age-band-sequence-0.3.0`, nas duas rotas. A regra é a B do
Contexto.

O que o ML faz com as contagens **não muda**: cada Y vira uma regra X→Y com
`confidence = patients_count ÷ cohort_size`, `support_count = patients_count` e
`lift = confidence ÷ (band_count ÷ band_size)`, ordenadas por `confidence` decrescente com
desempate pelo `procedure_id`, como no item 1 do 0020. Valem, sem mudança e com os mesmos valores:

- os pisos de robustez e de privacidade dos itens 2 e 3 do 0020;
- o recuo da faixa para o geral do item 2 do 0020;
- a lista da faixa completada pelo geral, a guarda da diferença entre as coortes, o `age_band` por
  sugestão e o `low_confidence` dos itens 1 e 2 do 0022;
- o filtro clínico do ADR [0017](0017-contrato-da-restricao-clinica-por-procedimento.md) e a guarda
  de idade mínima;
- o último procedimento da paciente, escolhido pelo snapshot como no item 5 do 0020.

O que muda é o que as contagens querem dizer, pelo item 2.

### 2. As contagens

**Dia de atendimento** de uma paciente é uma data, em UTC, em que ela tem pelo menos um atendimento
concluído até T, cortado em `T 23:59:59 UTC` como hoje. Atendimento não concluído não conta, como
hoje. Os dias de atendimento de uma paciente, em ordem, formam a sequência dela.

**Transição** é um par de dias de atendimento consecutivos dessa sequência, d e o dia seguinte d′,
os dois até T, com d′ − d de no máximo `horizon_days` dias. Cada procedimento concluído em d é um
X da transição, e cada procedimento concluído em d′ é um Y dela. Todos os procedimentos de d são
X, e não só um: o snapshot só tem o dia, e a unidade da avaliação também não sabe qual veio por
último no dia. X→X conta, quando X se repete no dia seguinte.

Para uma coorte, que é uma faixa ou o geral da clínica, e um procedimento X:

- **`cohort_size`:** pacientes distintas da coorte com pelo menos uma transição que tem X em d;
- **`patients_count`** de Y: pacientes distintas da coorte com pelo menos uma transição que tem X
  em d e Y em d′;
- **`days_p25`, `days_median` e `days_p75`** de Y: os percentis de d′ − d, em dias, sobre as
  pacientes do `patients_count`, com **um valor por paciente**, o da transição X→Y mais recente
  dela até T. A interpolação é a mesma de hoje;
- **`band_size`:** pacientes distintas da coorte com pelo menos uma transição, qualquer que seja o
  procedimento de d;
- **`band_count`** de Y: pacientes distintas da coorte com pelo menos uma transição que tem Y em
  d′, qualquer que seja o procedimento de d.

A **âncora** é toda ocorrência de X, e não a primeira. Uma paciente que fez X três vezes e voltou
depois de cada uma entra uma vez na coorte, e cada Y que ela fez num desses retornos entra uma vez
no par.

**A base do `lift`.** `band_count ÷ band_size` é a chance de uma paciente da coorte, depois de um
dia de atendimento qualquer, ter Y no dia de atendimento seguinte. É a mesma pergunta da
`confidence` sem a condição de ter feito X: a mesma janela, o mesmo teto, a mesma unidade de
contagem e o mesmo corte em T. Duas desigualdades continuam valendo por construção: toda paciente
da coorte de X tem uma transição, e por isso `band_size ≥ cohort_size`; e toda paciente com X→Y
tem uma transição com Y em d′, e por isso `band_count ≥ patients_count`. O argumento do item 1 do
0020 para o `band_size` dispensar guarda própria continua de pé.

**Sem o filtro de T − 180.** A transição só existe quando d′ já aconteceu até T, e por isso ela é
observada inteira ou não é contada. Não há horizonte a esperar depois de X, e o filtro, que
descartava de 60% a 64% das âncoras, sai.

**O horizonte vira o teto do intervalo.** `horizon_days` continua 180 e continua na resposta, e
passa a ser o maior intervalo entre d e d′ que ainda conta como transição. A paciente que volta
mais de 180 dias depois não tem transição a partir de d, e aquele d não entra em nenhuma contagem.
Três motivos:

- o desfecho do 0021 é o primeiro dia de retorno em `(T, T + 180]`, e o retorno mais distante que
  a avaliação vê fica a 180 dias de T. Sem teto, um retorno de dois anos depois contaria como
  "próximo", com um intervalo que a avaliação nunca mede;
- os dias servidos viram a janela `expected_from`–`expected_to` do item 5 do 0020. Intervalos de
  anos alargariam o p75 com retornos que não são o que a clínica chama de próximo atendimento;
- o diagnóstico mediu a variante B **com** esse teto. Sem ele, a variante seria outra, e não
  medida.

O teto não é a mesma condição do desfecho: o desfecho conta a partir de T, e o intervalo conta a
partir de d, que pode estar bem antes de T. A diferença não foi medida.

### 3. O contrato de `procedure-sequences`

A rota, os parâmetros, os campos, os erros e a identidade (`tenant_id`, `age_band`,
`procedure_id`, `feature_date` e `feature_version`) **não mudam**. Mudam o significado de
`cohort_size`, `band_size`, `patients_count`, `band_count` e dos três dias, pelo item 2, e o de
`horizon_days`, que deixa de ser a janela depois da primeira X e passa a ser o teto do intervalo.

**`feature_version` `v3`.** A materialização com a semântica do item 2 grava `feature_version`
`v3`. O valor é um só para toda a materialização do backend, `ml.feature_version` em
`config/ml.php:30`, e a mudança alcança também o snapshot e a coorte da propensão, que passam a
dizer `v3` sem mudar de semântica. Separar a versão das sequências da do snapshot não serviria: a
rota do paciente recusa o agregado com `feature_version` diferente da do snapshot, pelo item 6 do
0020, e as duas precisam andar juntas.

**O ML recusa a semântica antiga.** A v0.3 lê só agregado de `procedure-sequences` com
`feature_version` `v3`. Qualquer outro valor é recusado com `502`, nas duas rotas, pelo mesmo
caminho da conferência de identidade do item 6 do 0020. A versão aceita é uma constante do código,
ao lado do `MODEL_VERSION`, e não variável de ambiente: a semântica que a regra lê é propriedade do
código que a lê, e uma configuração errada serviria contagem de um contrato com a regra de outro.
Uma versão futura da contagem exige uma versão nova do ML que a declare.

Hoje a rota da faixa não confere a `feature_version`, e a do paciente só a compara com a do
snapshot. Sem a recusa, um ML na v0.2 leria a contagem `v3` em silêncio, nas duas rotas, e
reportaria `age-band-sequence-0.2.0` sobre ela, o que o ADR
[0005](0005-rastreabilidade-de-modelo.md) não admite.

**O que o backend precisa mudar.** A forma da consulta é decisão do backend; o contrato é o do item
2. A `LEAD` abaixo é sugestão de forma, e não parte do contrato. Do lado de lá:

- `procedureTransitions` e `nextProceduresAfter`, em `FeatureSourceRepository`: a âncora deixa de
  ser o `min(starts_at)` por paciente e procedimento e passa a ser cada dia de atendimento
  concluído da paciente, ligado ao dia seguinte dela, com o teto de `horizon_days` entre os dois.
  Uma forma possível é uma `LEAD` sobre os dias distintos com atendimento concluído;
- `firstAppointmentTransitions`, que hoje ancora no primeiro atendimento: passa a contar, para a
  base, as transições de qualquer dia, pela mesma ligação;
- `ProcedureSequenceMaterializationService`: o filtro de observabilidade das linhas 47 a 50 sai, e
  os dias passam a ser um por paciente e par, o da transição mais recente;
- `ml.feature_version` passa a `v3`;
- os exemplos de `'feature_version' => 'v2'` da documentação da API, em
  `app/Http/Controllers/Api/V1/Analytics/NextProcedureController.php:31` e `:69` e em
  `ProcedurePropensityController.php:29` e `:60`, passam a `v3`, e o exemplo de `model_version` do
  próximo procedimento passa a `age-band-sequence-0.3.0`. A spec gerada, em `docs/api/openapi.yaml`
  e `docs/api/collection.json`, é refeita com eles;
- a documentação da contagem do lado de lá, em `docs/arquitetura/16-feature-store-ml.md`, passa a
  dizer a semântica nova.

A rota de unidades do 0021 não muda: a unidade e o desfecho continuam os mesmos, e a resposta dela
passa a dizer `v3` pelo snapshot.

### 4. Privacidade

Todas as contagens continuam em **pacientes distintas**, e a `confidence` continua na forma `k/n`
do ADR [0015](0015-supressao-de-celula-pequena.md), com `k ≤ n`. Os pisos se aplicam como hoje: a
coorte abaixo do piso de divulgação não sai, o par abaixo de qualquer um dos dois pisos não sai, e
o `lift` fica nulo com `band_count` abaixo do piso de divulgação. A guarda da diferença entre as
coortes do 0022 continua.

A contagem servida em transições, e não em pacientes, foi descartada por isso. O que o
diagnóstico mediu foi outra coisa: o **ranking** pela contagem de transições, com a coorte, o par e
os pisos ainda em pacientes, deu 0,41 e 0,74, contra 0,40 e 0,74 da B. Que a contagem servida em
transições capturaria o mesmo é hipótese, e não foi medido. O que não é hipótese é a aritmética: em
transições, `k` passaria do número de pessoas por trás dele, uma paciente com dez retornos depois
de X contaria dez, um par com duas pacientes passaria no piso de dez, e `k ÷ n` poderia passar de
1. O piso do 0015 conta pessoas, e é contra isso que ele protege. Ordenar por transições mantendo
os pisos em pacientes exigiria servir as duas contagens, e o ganho medido, de +0,01 no mínimo e
nada na mediana, fica dentro do ruído.

Os dias continuam com um valor por paciente, para que o percentil seja sobre pessoas e não sobre
quantas vezes uma delas voltou, e mínimo e máximo continuam sem sair.

### 5. Evidência

A frase do item 4 do 0020 passa a dizer quem está na coorte: "de N pacientes de 35-44 anos que
fizeram X nesta clínica e voltaram, P% fizeram Y no atendimento seguinte, em cerca de D dias". Com
a contagem do item 2, N não inclui quem fez X e não voltou em até 180 dias, e a frase antiga diria
que P% de todas fizeram Y. O resto do item 4 do 0020 e do item 2 do 0022 não muda: "atendidas" no
lugar da faixa quando a sugestão vem do geral, a mediana arredondada pelo item 5 do 0020 e o
intervalo p25–p75.

### 6. O que muda no ML

- `MODEL_VERSION` passa a `age-band-sequence-0.3.0`, em `app/services/next_procedure_service.py`;
- a recusa do agregado com `feature_version` diferente de `v3`, pelo item 3;
- a frase da evidência, pelo item 5, em `_evidence_for`;
- as limitações que o relatório da avaliação imprime, em `app/evaluation/__init__.py:92`: o trecho
  "regra da primeira X da coorte aplicada à última X da unidade" fica falso, porque a coorte passa
  a contar toda ocorrência de X. No lugar dele entram as duas limitações da contagem nova: a coorte
  só tem quem voltou até T, e o teto de 180 dias conta a partir de X, e não de T. A referência ao
  0021 no fim do texto passa a citar também este ADR;
- a docstring de `ProcedureTransition`, em `app/models/next_procedure.py:13-17`, que descreve o
  `patients_count` "dentro do horizonte", o `band_count` "depois do primeiro atendimento" e os
  dias "entre a primeira X e a primeira Y seguinte". Ela passa a descrever as contagens do item 2;
- a docstring de `_lift`, em `app/services/next_procedure_service.py:526`, que compara com "a
  chance de qualquer paciente da faixa fazer Y": passa a ser a de ter Y no atendimento seguinte a
  um dia qualquer;
- o README, nas linhas 168 a 176: a versão `age-band-sequence-0.2.0`, a `confidence` como "a
  fração que fez Y dentro do horizonte", o `lift` "comparado com qualquer paciente da faixa" e os
  "dias até Y";
- o [dicionário de features](../arquitetura/07-dicionario-de-features.md), na linha 47, com o
  `MODEL_VERSION`.

A busca pelo texto do ML que descreve a contagem `v2` achou só esses. Dois trechos parecidos
continuam verdadeiros e não mudam: o comentário de `MAX_HORIZON_DAYS`, em
`app/models/next_procedure.py:8`, e a docstring de `_reject_inconsistent_counts`, em
`app/models/next_procedure.py:52-57`, porque as duas desigualdades e o teto dos dias valem também
para a contagem nova, pelo item 2.

A montagem das regras, os pisos, o recuo, a guarda e a escolha do último procedimento não mudam.

**O último procedimento pelo horário** fica de fora. Pelo Contexto, ele somaria de +0,03 a +0,10 à
captura esperada, mas exige que o snapshot traga a ordem dentro do dia, que ele não traz, e muda o
contrato do vetor. Fica registrado como possível tentativa futura, com o desenho próprio que o item
5 do 0023 exige.

### 7. Medição da tentativa

A v0.3 é medida pelo item 5 do 0023, na massa da semente 201, uma vez, pelo comando de
`app/evaluation/`, junto com a v0.2.

O passo 3 do item 5 do 0023 pede as duas versões "sobre a mesma massa e o mesmo build". Aqui o
mesmo build não existe: a v0.2 lê a contagem `v2` e a v0.3 lê a `v3`, e a tabela das sequências tem
uma linha só por (clínica, `feature_date`, faixa, procedimento), sem a `feature_version` na chave
única (`database/migrations/2026_09_22_000001_create_ml_procedure_sequences_table.php:29`, no
backend). Para esta tentativa, o passo é cumprido nesta ordem, e só se lê o que cada passo diz:

1. **Massa.** A massa da semente 201 é gerada e aplicada uma vez. Lê-se o sha256 do SQL e os
   volumes do resumo do gerador. O arquivo do oráculo não é aberto.
2. **Build `v2`.** Com o backend na contagem `v2`, o build em T é feito, e a avaliação da v0.2
   roda sobre ele. O relatório é gravado em arquivo e **não é aberto**. Dele se extrai só o número
   de unidades por clínica, por um filtro que imprime esse campo e nenhum outro.
3. **Build `v3`.** Com o backend na contagem `v3`, o build em T é refeito, e a avaliação da v0.3
   roda sobre ele. O relatório é gravado e não é aberto, e dele se extrai só o número de unidades
   por clínica, do mesmo jeito.
4. **Unidades.** As unidades por clínica dos dois builds são comparadas. A contagem da rota
   `evaluation-units` em T serve para a mesma conferência, porque ela não traz taxa nenhuma.
   - **Se divergirem em alguma clínica,** a medição para. Os dois relatórios são descartados sem
     ser abertos, a causa é investigada, e os builds são refeitos a partir do passo 2 até as
     unidades baterem. Nenhum resultado é lido nem registrado antes disso. A parada não conta como
     tentativa feita: nenhuma taxa foi vista, e por isso nada contamina a tentativa.
   - **Se baterem,** os dois relatórios são abertos.
5. **Registro.** Pelo formato do item 5 do 0023. A v0.3 é decidida pelo M **e pelo B do build
   `v3`**, os dois da mesma execução: M e B vêm da mesma materialização e da mesma regra de
   baseline servida. O B do build `v2` entra no registro só como comparação com a v0.2, e não entra
   no critério.
6. **Oráculo.** Só depois de o registro estar gravado, o arquivo do oráculo é aberto, e o desfecho
   do item 1 do 0023 é calculado com ele, pelo passo 4 do item 5 do 0023.

O snapshot, as unidades e a popularidade da faixa não mudam de semântica entre os dois builds, e o
B dos dois deve sair igual. Se não sair, a diferença é registrada como limitação, e o critério
continua usando o B do build `v3`.

### 8. Expectativa declarada antes

Escrita antes do código e antes de a massa 201 existir:

- **Captura esperada**, nas massas de desenvolvimento: cerca de 0,40 na mínima e 0,74 na mediana.
  O mínimo fica **abaixo** do corte de 0,50, e o p10 da captura, com oito clínicas, é o mínimo das
  elegíveis. Medida contra o desfecho gravado, a mesma variante deu 0,13 e 0,70;
- **ruído alto**: o desvio-padrão aproximado da captura medida por clínica vai de 0,11 a 0,45, e o
  modelo tão bom quanto a informação permite não passa em cerca de uma massa de cada seis, pelo
  0023;
- **a massa favorece a janela imediata por construção.** No gerador v2, quem segue o padrão faz o
  sucessor do último procedimento concluído, que é o da visita anterior (item 2 do 0023). A
  transição para o dia seguinte é o próprio mecanismo da massa, e o ganho dela aqui não diz que
  uma clínica real se comporta assim;
- **a tentativa pode reprovar**, e o resultado entra como sair, pelo item 5 do 0023. Nada deste
  desenho é ajustado depois de olhar a massa 201.

### 9. Resultado medido da tentativa 1

**Registro de M e B, antes do desfecho.** A v0.3 foi medida uma vez na massa da semente 201, pelo
item 7. Esta seção traz a medição e o "não perder". O resto do registro do item 5 do 0023, por
clínica O, P, a elegibilidade, a captura, M ÷ O e o oráculo (ii), e o p10 da captura e o desfecho
do item 1 do 0023, é calculado depois, com o oráculo, pelo passo 6 do item 7, e registrado nesta
seção por emenda. Esse resto foi calculado e registrado depois do commit de M e B, com o arquivo do
oráculo, e está na subseção "Desfecho", no fim desta seção.

- **Medição:** em 2026-11-05, entre 09:39 e 09:44, pelo comando de `app/evaluation/`. A v0.2 no
  commit `c7bb317` deste serviço, sobre o build `v2` do backend no commit `76ccaa1`; a v0.3 no
  commit `22e83c3`, sobre o build `v3` do backend no commit `95fd759`. Os dois builds são em T,
  sobre a mesma massa, um depois do outro, pela ordem do item 7.
- **Massa:** gerada por `scripts/dev/holdout_mass_v2.py` com a semente 201 e T = 2026-04-18. O SQL
  gerado tem sha256 `57474ecbac9beee77a6ca49c2188a92c2cf036ca5bd0d1593ac2c4ee068ff896`. Foi
  aplicada uma vez no Postgres local do backend.
- **Recorte:** T = 2026-04-18, `horizon_days` 180 e desfecho em `(2026-04-18, 2026-10-15]`.
- **Identidade:** `model_version` `age-band-sequence-0.2.0` com `feature_version` `v2`, e
  `age-band-sequence-0.3.0` com `feature_version` `v3`; nas duas, `baseline_model_version`
  `age-band-popularity-0.1.0` e `feature_date` 2026-04-18.
- **Volume:** 8 clínicas, as 8 avaliáveis, com 14928 pacientes, 1789 sem data de nascimento, 93241
  atendimentos e 8239 unidades no denominador, pelo resumo do gerador.
- **Unidades:** as unidades do resumo do gerador e dos relatórios dos dois builds bateram em todas
  as 8 clínicas, e nenhuma unidade foi excluída por não ter último procedimento, nas duas
  versões. O passo 4 foi cumprido sem parada, e os relatórios foram abertos depois dele.

As clínicas aparecem nas tabelas pelos oito primeiros caracteres do `tenant_id`, na ordem do resumo
do gerador: `a1a1cfdb-51e6-5be7-aa84-c4dc48aa7889`, `0c46555e-9088-5ab6-a5ee-d4eb956ae702`,
`e034b41a-b76a-53d1-8fa5-8e9eb0247461`, `3171c3d7-de7a-5917-82eb-8547e53ea911`,
`49c8c0c2-af4e-544b-8f47-2eb23b4fe0df`, `b817b6ac-a387-505c-8241-384bb2e67308`,
`02705da8-79c5-5649-99e2-fc4558b1c0c2` e `8c888725-a347-555a-94e7-1f9c839670b0`.

O volume, por clínica:

| Clínica | Pacientes | Sem nascimento | Atendimentos | Unidades em T |
|---|---|---|---|---|
| `a1a1cfdb` | 1729 | 204 | 10853 | 955 |
| `0c46555e` | 1459 | 180 | 9289 | 808 |
| `e034b41a` | 2313 | 268 | 14488 | 1287 |
| `3171c3d7` | 2170 | 265 | 13541 | 1155 |
| `49c8c0c2` | 1790 | 199 | 11010 | 1012 |
| `b817b6ac` | 1599 | 193 | 10034 | 892 |
| `02705da8` | 1203 | 153 | 7562 | 668 |
| `8c888725` | 2665 | 327 | 16464 | 1462 |

A medição, por clínica. M e B levam os acertos sobre as unidades entre parênteses. Cada versão traz
o B do próprio build.

| Clínica | Versão | M | B | M ÷ B | `low_confidence` (modelo / baseline) |
|---|---|---|---|---|---|
| `a1a1cfdb` | v0.2 | 0,7361 (703/955) | 0,7152 (683/955) | 1,0293 | 351 / 110 |
| `a1a1cfdb` | v0.3 | 0,7414 (708/955) | 0,7152 (683/955) | 1,0366 | 313 / 110 |
| `0c46555e` | v0.2 | 0,5594 (452/808) | 0,5012 (405/808) | 1,1160 | 624 / 101 |
| `0c46555e` | v0.3 | 0,5495 (444/808) | 0,5012 (405/808) | 1,0963 | 618 / 101 |
| `e034b41a` | v0.2 | 0,4747 (611/1287) | 0,3745 (482/1287) | 1,2676 | 786 / 147 |
| `e034b41a` | v0.3 | 0,5066 (652/1287) | 0,3745 (482/1287) | 1,3527 | 740 / 147 |
| `3171c3d7` | v0.2 | 0,5307 (613/1155) | 0,5013 (579/1155) | 1,0587 | 736 / 139 |
| `3171c3d7` | v0.3 | 0,5264 (608/1155) | 0,5013 (579/1155) | 1,0501 | 693 / 139 |
| `49c8c0c2` | v0.2 | 0,6947 (703/1012) | 0,6966 (705/1012) | 0,9972 | 511 / 113 |
| `49c8c0c2` | v0.3 | 0,7204 (729/1012) | 0,6966 (705/1012) | 1,0340 | 511 / 113 |
| `b817b6ac` | v0.2 | 0,7478 (667/892) | 0,7265 (648/892) | 1,0293 | 455 / 119 |
| `b817b6ac` | v0.3 | 0,7646 (682/892) | 0,7265 (648/892) | 1,0525 | 356 / 119 |
| `02705da8` | v0.2 | 0,7889 (527/668) | 0,7874 (526/668) | 1,0019 | 354 / 82 |
| `02705da8` | v0.3 | 0,8159 (545/668) | 0,7874 (526/668) | 1,0361 | 277 / 82 |
| `8c888725` | v0.2 | 0,8263 (1208/1462) | 0,8228 (1203/1462) | 1,0042 | 453 / 180 |
| `8c888725` | v0.3 | 0,8317 (1216/1462) | 0,8228 (1203/1462) | 1,0108 | 486 / 180 |

**B dos dois builds.** O B do build `v2` e o do build `v3` são iguais em todas as 8 clínicas, nos
acertos e no `low_confidence` do baseline, como o item 7 prevê. Não há diferença a registrar como
limitação. O critério usa o B do build `v3`.

Pelo item 1 do 0023, com oito clínicas avaliáveis, o p10 de cada medida é o menor valor dela.

| Medida | v0.3, semente 201 |
|---|---|
| (b) M ÷ B no p10, corte `≥ 0.97`, M e B do build `v3` | 1,0108 (`8c888725`), passa |
| Clínicas avaliáveis abaixo do baseline | nenhuma |
| (a) Captura no p10, corte `≥ 0.50` | 0,4208 (`3171c3d7`), reprova |
| **Desfecho pelo item 1 do 0023** | **reprovada** |
| Reportado: M ÷ B no p10 contra 1,3 | 1,0108, abaixo |
| Reportado: hit@3 no p10 contra 0,70 | 0,5066 (`e034b41a`), abaixo |

Os dois reportados não decidem nada, pelo item 1 do 0023. O comando de avaliação imprime o gate do
item 7 do 0020 sobre as 8 clínicas: reprovado, com p10 em 1,0108 na v0.3, e em 0,9972 na v0.2, que
tem `49c8c0c2` abaixo do baseline. A v0.2 entra só como comparação, e não é julgada aqui.

#### Limitação: o oráculo aberto antes do commit deste registro

O passo 6 do item 7 manda abrir o arquivo do oráculo só depois de o registro estar gravado, e o
commit desta seção seria a prova, pelo git, dessa ordem. Em 2026-11-05, por volta das 09:55, o
arquivo do oráculo da massa 201 foi aberto antes desse commit, pelo relato de quem conduziu a
medição, numa leitura de status. Nesse momento, M e B já estavam gravados nos dois relatórios, às
09:41 e às 09:44, e, pelo mesmo relato, a captura e o desfecho ainda não tinham sido calculados.

A tentativa 1 é mantida. Trocar para a semente 202 depois de ver M e B é o que o item 5 do 0023
proíbe: nada é ajustado depois de olhar, nem as sementes. O código medido, nos commits `c7bb317`
e `22e83c3` deste serviço e `76ccaa1` e `95fd759` do backend, o gerador da massa, no commit
`de53d80` deste serviço, de que O e P saem de forma determinística pela semente, e o critério do
0023 já estavam no git antes da medição.

As duas conferências abaixo não provam a ordem. Elas mostram que M, B e o oráculo são saídas
determinísticas do código e da semente versionados, e que por isso ver o oráculo não pode ter
alterado M e B. As duas foram aprovadas:

- **Integridade do oráculo.** A massa 201 foi gerada de novo, sem ser aplicada no banco. O SQL saiu
  com o mesmo sha256, `57474ecbac9beee77a6ca49c2188a92c2cf036ca5bd0d1593ac2c4ee068ff896`, e o
  arquivo do oráculo e o resumo saíram idênticos aos da medição, por `cmp`.
- **Reprodutibilidade de M e B.** Build `v2`, v0.2, build `v3` e v0.3 foram refeitos em
  2026-11-05, entre 10:02 e 10:06, e os dois relatórios saíram idênticos byte a byte aos da
  medição.

Os arquivos da medição e dessas conferências ficam fora do git, como evidência local. O que o git
guarda são os sha256:

| Arquivo | sha256 |
|---|---|
| Oráculo da massa 201 | `237c2eb4f9891e2c39091cf128e3dfd9e19640f9a329f21518edb5f08aefd3d3` |
| Relatório da v0.2 | `0d0be61d4597a9fc2a3981efd6553840a4fc81ead481a996e60b278e76db0de2` |
| Relatório da v0.3 | `40b3ac39f1d3f6493ede3641752bb4aadc301fccf551ad722971cc39b9f976dc` |

Depois da medição, o banco de desenvolvimento do backend ficou com o build `v3` em T.

#### Desfecho

Calculado em 2026-11-05, depois do commit de M e B, com o arquivo do oráculo da massa 201, pelo
passo 6 do item 7 e pelo item 1 do 0023. M e B são os do build `v3`, pelas frações de acertos sobre
unidades da tabela da medição. O e P vêm do arquivo do oráculo, e O − P e a captura saem deles sem
arredondar. Por isso, duas células de O − P diferem em 0,0001 da subtração dos O e P mostrados na
tabela: 0,0767 na `b817b6ac`, onde a subtração dá 0,0766, e 0,0415 na `02705da8`, onde dá 0,0416.
Nenhuma elegibilidade muda por isso. As unidades do arquivo do oráculo batem com as dos relatórios
nas 8 clínicas.

Com o oráculo, por clínica. A captura só é calculada nas elegíveis, como no item 1 do 0023.

| Clínica | O | P | O − P | Elegível | Captura | M ÷ O | (ii) |
|---|---|---|---|---|---|---|---|
| `a1a1cfdb` | 0,7567 | 0,7496 | 0,0071 | não | — | 0,9798 | 0,7567 |
| `0c46555e` | 0,5884 | 0,5012 | 0,0872 | sim | 0,5534 | 0,9339 | 0,5734 |
| `e034b41a` | 0,5528 | 0,3843 | 0,1685 | sim | 0,7838 | 0,9164 | 0,5409 |
| `3171c3d7` | 0,5464 | 0,4867 | 0,0597 | sim | 0,4208 | 0,9634 | 0,5376 |
| `49c8c0c2` | 0,7389 | 0,6870 | 0,0519 | sim | 0,4572 | 0,9749 | 0,7296 |
| `b817b6ac` | 0,7933 | 0,7167 | 0,0767 | sim | 0,4972 | 0,9637 | 0,7854 |
| `02705da8` | 0,8293 | 0,7877 | 0,0415 | não | — | 0,9839 | 0,8240 |
| `8c888725` | 0,8418 | 0,8277 | 0,0141 | não | — | 0,9880 | 0,8374 |

Cinco das oito clínicas são elegíveis, três ou mais, e a massa é avaliada. Com cinco elegíveis,
⌈0,5⌉ = 1, e o p10 da captura é a menor delas: 0,4208, na `3171c3d7`, abaixo do corte de 0,50. O
"não perder" passa, com 1,0108. Pelo item 1 do 0023, a v0.3 é **reprovada** na massa 201.

Das cinco elegíveis, três ficam abaixo de 0,50, a `3171c3d7`, a `49c8c0c2` e a `b817b6ac`, e duas
acima, a `0c46555e` e a `e034b41a`.

A expectativa do item 8 foi calculada sobre as nove elegíveis das massas 101 e 102 juntas, na
Decomposição do Contexto. Nelas, a captura esperada, com o hit@3 pela fórmula do item 3 do 0023 e
base P, foi de 0,40 na mínima e 0,74 na mediana, e a captura medida, contra o desfecho gravado e
com base B, foi de 0,13 e 0,70. Na massa 201, a captura medida, (M − B) ÷ (O − P), foi de 0,4208
na mínima e 0,4972 na mediana das cinco elegíveis. Os conjuntos diferem: nove clínicas de duas
massas, lá, e cinco de uma massa só, aqui.

O resultado entra como está, pelo item 5 do 0023, e é o da primeira das três tentativas.

## Alternativas consideradas

- **A: dia seguinte, âncora só na primeira X.** Captura esperada de 0,34 e 0,73, contra 0,40 e
  0,74 da B. Descartada: além de capturar menos no mínimo, ela descreve quem fez X pela primeira
  vez e é aplicada ao último X da paciente, a aproximação que o 0020 assume nas consequências e que
  a B desfaz.
- **B pela contagem de transições.** Medido só o ranking por transições, com a coorte, o par e os
  pisos em pacientes: captura de 0,41 e 0,74, igual à B dentro do ruído. A contagem servida em
  transições não foi medida. Descartada pelo item 4: `k` deixaria de contar pessoas.
- **B sem os pisos.** Medido com o ranking por transições, sem os pisos e sem a guarda: a mínima
  sobe para 0,54, acima do corte, e a mediana cai para 0,70. A B em pacientes sem os pisos não foi
  medida, e que ela daria o mesmo é hipótese. Descartada: o item 1 do 0023 fixa os pisos com os
  mesmos valores, e o 0022 já descartou baixar o piso para passar. Mudar o piso depois de ver o
  número é escolher o dado para passar.
- **B só com a coorte geral.** Captura de 0,22 e 0,68. Descartada: a faixa vale 0,19 no mínimo.
- **X só o último procedimento do dia, pelo horário.** Soma +0,01 e +0,04. Descartada: a unidade
  não sabe qual foi o último do dia, porque o snapshot só tem a data, e a coorte contaria um X que
  a consulta não consegue escolher do mesmo jeito.
- **A v0.3 só no ML, sem mudar o backend.** Inviável: o ML recebe só as contagens agregadas por
  (X, Y) na janela da primeira X, e o snapshot só tem a contagem e os dias desde a última
  ocorrência de cada procedimento, como diz o Contexto do 0020. A transição para o dia seguinte
  não se reconstrói de nenhum dos dois.
- **Manter `v2` e mudar a semântica em silêncio.** Descartada pelo item 3: o ML na v0.2 leria a
  contagem nova e reportaria a versão antiga, e a resposta mentiria sobre o que a produziu.

## Consequências

**Positivas:** a contagem passa a responder a pergunta que a avaliação faz, o próximo procedimento
depois de um X, em vez de qualquer procedimento nos 180 dias depois do primeiro X; a âncora em toda
X desfaz a aproximação da primeira X aplicada à última, das consequências do 0020 e das limitações
do 0021, para a v0.3; o filtro que descartava cerca de seis de cada dez âncoras sai, e as coortes
crescem sem que nenhum piso mude; e a mudança de semântica é visível na `feature_version`, e não
silenciosa.

**Negativas:**

- **Rematerialização.** A contagem `v3` só existe depois de o backend refazer o build. As datas já
  materializadas continuam `v2` até serem refeitas, e a v0.3 responde `502` para elas, nas duas
  rotas. Como a chave única não tem a `feature_version`, refazer uma data troca a `v2` pela `v3`, e
  a mesma data não guarda as duas.
- **Contrato entre dois repositórios.** A mudança só funciona com o backend e o ML juntos. O ML na
  v0.3 com o backend na `v2` recusa tudo com `502`; o ML na v0.2 com o backend na `v3` serve a
  contagem nova com a versão antiga. Das duas janelas, a primeira falha fechada e a segunda serve
  com a identidade errada, e por isso o ML na v0.3 entra antes ou junto da primeira
  materialização `v3`, nunca depois.
- **O painel** só vê `age-band-sequence-0.3.0` depois do deploy coordenado, e a documentação da API
  do backend passa a mostrar a versão nova no exemplo de `model_version`.
- **A propensão** passa a dizer `feature_version` `v3` sem ter mudado nada, porque a versão é uma
  só para toda a materialização.
- **Censura perto de T.** O X feito pouco antes de T só entra na coorte se a paciente já voltou até
  T, e quem voltaria mais tarde ainda não aparece. Os dias servidos pendem para intervalos curtos
  nas datas recentes. O filtro de T − 180 evitava isso, ao preço das âncoras que descartava.
- **A coorte é de quem voltou.** `cohort_size` não conta quem fez X e não voltou em até 180 dias. É
  a mesma condição da unidade do 0021, que só tem quem voltou, mas muda o que o número diz para
  quem lê a rota da faixa, e por isso a frase do item 5 muda.

**Limitações conhecidas.**

- Os números do Contexto são de desenvolvimento, nas mesmas duas massas que guiaram a escolha da
  variante. A distância entre o desenvolvimento e a tentativa é o que o 0022 mostrou e o que o
  0023 existe para medir.
- A massa sintética tem a forma que a variante B recupera melhor, pelo item 8.
- O teto de 180 dias no intervalo não é a condição do desfecho, e a diferença não foi medida.
- A escolha da transição mais recente para os dias de cada paciente não mexe no hit@3 e não foi
  medida contra outra escolha.
- A regra continua só olhando o par (X, Y) e ignora o resto do histórico da paciente.
- Valem as limitações da avaliação registradas no 0020, no 0021, no 0022 e no 0023.
