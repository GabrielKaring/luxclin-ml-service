# ADR 0022 — Próximo procedimento v0.2: a lista da faixa completada pela coorte geral

- **Status:** Aceito
- **Data:** 2026-11-04
- **Atualiza:** os itens 1 e 5 do ADR [0020](0020-modelo-de-proximo-procedimento-por-coorte.md) na
  rota do paciente, que passa a montar a lista com duas coortes; o item 4, cuja frase do geral passa
  a valer por sugestão; o item 6, cuja conferência de identidade passa a valer também para o
  agregado do geral que completa a lista; e o `model_version` das duas rotas. O item 7 do 0020 e o
  ADR [0021](0021-contrato-das-unidades-de-avaliacao.md) não mudam: a v0.2 é medida pelo mesmo
  corte e pelo mesmo procedimento.

## Contexto

O `age-band-sequence-0.1.0` foi medido sobre o seed sintético do backend e reprovou o gate do item 7
do 0020: o p10 das razões foi 1,1143, abaixo de 1,3, com a Beta abaixo do corte. O resultado está
registrado lá, em "Resultado medido sobre seed sintético".

Um diagnóstico sobre a mesma massa e o mesmo corte (T = 2026-04-18, `horizon_days` 180), só de
leitura, contou o comprimento das listas que o modelo serviu. A maior parte das listas servidas pela
faixa saiu com menos de três itens: 185 de 292 na Alfa e 159 de 190 na Beta, com 45 e 49 listas
vazias. A coorte da faixa passa no piso de robustez, mas os pares X→Y dentro dela não alcançam o
suporte mínimo, e o par abaixo do piso não gera regra (item 2 do 0020). Pelo item 7 do 0020, lista
curta conta como servida, e a posição que falta é erro. A perda está aí, e não na ordem das regras.

O diagnóstico testou três maneiras de completar a lista, e só essas três:

| Variante | Alfa (acertos, razão) | Beta (acertos, razão) |
|---|---|---|
| v0.1, como servida | 242 (1,399) | 156 (1,114) |
| A: a lista do modelo completada com a popularidade da faixa | 273 (1,578) | 188 (1,343) |
| B: faixa, depois as regras da coorte geral do mesmo X, depois a popularidade | 276 (1,595) | 194 (1,386) |
| C: faixa, depois as regras da coorte geral do mesmo X | 276 (1,595) | 194 (1,386) |

O baseline acertou 173 na Alfa e 140 na Beta. Na medição de desenvolvimento, sem a guarda do item
1, nenhuma lista da variante C ficou com menos de três itens, e por isso, nessa medição, a B não
acrescenta nada: a popularidade só entraria numa posição que o geral já preencheu. A Gama, com 18
unidades, fica sem avaliação em todas.

**Esses números são de desenvolvimento e não valem como aceite.** Eles foram vistos antes do
desenho, sobre a mesma massa que reprovou a v0.1, e o desenho foi escolhido olhando para eles. Uma
regra escolhida pelo resultado num conjunto não pode ser aprovada pelo mesmo conjunto: é o mecanismo
que o ADR [0006](0006-metrica-de-aceite-antes-do-treino.md) existe para impedir. Por isso o aceite
da v0.2 é medido numa massa separada, pelo protocolo do item 6.

A variante C foi medida **sem** a guarda de privacidade do item 1, que impede o geral de completar a
lista quando a diferença entre as duas coortes fica abaixo do piso de divulgação. Com a guarda, uma
parte das listas que a C fechava pode continuar curta, e a v0.2 pode acertar um pouco menos que a C
no mesmo conjunto. Quanto, só o holdout mede.

## Decisão

### 1. A regra, na rota do paciente

A faixa continua sendo servida pela regra do item 2 do 0020: ela é servida quando a coorte dela
alcança `ML_NEXT_PROCEDURE_MIN_SUPPORT`, e recai no geral da clínica quando não alcança, quando não
tem linha na fonte ou quando a paciente não tem idade.

- **Faixa servida:** as regras da coorte da faixa vêm primeiro, por `confidence` decrescente, com o
  desempate pelo `procedure_id` do item 1 do 0020. Se, depois dos pisos e do filtro clínico, forem
  menos de três, entram depois delas as regras da **coorte geral da clínica para o mesmo último
  procedimento**, também por `confidence` decrescente e com o mesmo desempate. Procedimento que já
  veio da faixa não se repete: ele fica com a faixa, e a regra do geral para ele é descartada.
- **O geral só é buscado quando vai ser usado:** com a faixa servida, o agregado do geral só é
  pedido à fonte quando a lista da faixa sai com menos de três regras. Um geral **não buscado**,
  porque a faixa já fechou a lista, não pode recusar a resposta pela conferência de identidade
  abaixo. O geral buscado passa pela conferência mesmo que, no fim, não complete nada.
- **Faixa não servida:** entra só o geral, como na v0.1.
- **Os mesmos critérios para as duas coortes:** os pisos de robustez e de privacidade dos itens 2 e
  3 do 0020, o filtro clínico do ADR [0017](0017-contrato-da-restricao-clinica-por-procedimento.md),
  aplicado com a faixa da paciente, e a guarda de idade mínima. A conferência de identidade do item
  6 do 0020 também vale para o agregado do geral: com `tenant_id`, `age_band` ou `procedure_id`
  divergente do pedido, ou com `feature_version` diferente da do snapshot, ou `feature_date`
  posterior à dele, a resposta é recusada como hoje.
- **Guarda da diferença entre as coortes:** o geral só completa a lista quando o `cohort_size` dele
  menos o da faixa alcança `ML_PROPENSITY_MIN_DISCLOSURE_SAMPLE`. Abaixo disso, inclusive com
  diferença zero, a lista da faixa fica como está, curta, e a resposta não tem sugestão do geral:
  o `low_confidence` é o da faixa servida sem nada do geral, pela tabela do item 2.
  O motivo é o critério do ADR [0015](0015-supressao-de-celula-pequena.md) e do item 3 do 0020,
  aplicado a duas coortes de uma mesma resposta. Completada, a resposta traz o `cohort_size` das
  duas, no `evidence.sample_size` e no `summary`, e a diferença entre eles é quantas pacientes das
  outras faixas, ou sem idade, fizeram X. Essa diferença é uma célula, e abaixo do piso ela não pode
  sair, nem por subtração.
- **Sem teto novo:** a lista não é cortada em três. Ela tem as regras que a faixa e o geral
  produzem, sem repetição, como a v0.1 tem todas as regras da coorte servida.
- **Sem popularidade:** a lista não é completada com o ranking da propensão, com ou sem a guarda
  acima. A popularidade da faixa não é "o que acontece depois de X": é o próprio baseline do item 7
  do 0020, e completar a lista do modelo com ela misturaria o modelo com aquilo contra o que ele é
  medido. A razão hit@3 do modelo sobre o baseline deixaria de dizer quanto a sequência acrescenta.
  Os números das variantes B e C do Contexto ficam só como registro de desenvolvimento, medidos sem
  a guarda, e pelo item 6 esta decisão não é revista depois de olhar o holdout.

Se o geral não tem linha na fonte, ou não tem regra que passe nos pisos, a lista fica como a faixa a
deixou. O `last_procedure.procedure_name` continua vindo do agregado servido, que é o da faixa
quando ela é servida.

A rota da faixa não muda de regra. Ela descreve a coorte e não recomenda para ninguém, e misturar o
geral numa resposta que diz ser de uma faixa faria a descrição deixar de ser da faixa.

### 2. Contrato da rota do paciente

- **`age_band` em cada sugestão:** o rótulo da faixa da coorte que sustenta a sugestão, ou nulo
  quando ela vem do geral.
- **`age_band` da resposta:** a faixa servida, ou nulo quando nenhuma faixa foi servida. Não muda de
  sentido em relação à v0.1.
- **`low_confidence`:** verdadeiro quando há recuo para o geral na resposta, em dois casos: o geral
  foi servido inteiro no lugar da faixa, tenha saído regra ou não, ou a faixa foi servida e alguma
  sugestão veio do geral para completar a lista. Falso quando a faixa foi servida e nenhuma sugestão
  veio do geral, e quando nada foi servido.
- **Evidência:** continua dizendo a coorte no texto, pela regra do item 4 do 0020. A sugestão do
  geral diz "atendidas", e a da faixa, "de 35-44 anos". Numa mesma lista, as frases podem falar de
  coortes diferentes, e é isso que elas devem dizer.

O `low_confidence` ganha um caso em relação ao item 5 do 0020. Lá ele dizia que a resposta era do
geral, porque uma resposta só tinha uma coorte. Com duas coortes na mesma lista, ele passa a dizer
que **há recuo para o geral nesta resposta**, seja da lista inteira, seja de parte dela, e quem
precisa saber quais sugestões vieram do geral olha o `age_band` de cada uma. Os casos da v0.1
continuam com o mesmo valor, e só o caso novo se soma a eles:

- faixa servida, só com sugestões da faixa: falso, como antes;
- faixa servida e lista completada pelo geral: verdadeiro. É o caso novo, que não existia;
- geral servido no lugar da faixa, por recuo ou por falta de idade: verdadeiro, como antes, **também
  quando nenhuma regra sai**. O campo diz que houve recuo, e não que a lista tem conteúdo: a lista
  vazia já diz isso por si;
- nada servido (abaixo da idade mínima, sem último procedimento ou sem agregado): falso, como antes,
  pelo motivo do item 5 do 0020.

O campo por sugestão é aditivo. O backend repassa o `age_band` de cada sugestão e aceita a sugestão
sem o campo, repassando nulo. Até o backend passar a repassá-lo, a origem da sugestão chega à tela
só pelo texto da evidência.

### 3. Identidade

O `model_version` passa a ser `age-band-sequence-0.2.0` **nas duas rotas**. A `feature_version` e a
`feature_date` seguem o item 6 do 0020, sem mudança.

A rota da faixa não muda de regra, e reportar a versão nova nela não quer dizer que ela mudou. Ela
reporta a versão do modelo publicado: o painel mostra as duas rotas juntas, e uma só identidade
cobre o que foi servido junto, nos termos do ADR [0005](0005-rastreabilidade-de-modelo.md). Duas
versões na mesma tela sugeririam dois modelos.

### 4. Métrica, corte e pisos

Nada muda. A unidade, o hit@3, o baseline `age-band-popularity`, a amostra mínima de 30 unidades, o
gate de razão `≥ 1.3` no p10 pelo nearest-rank e o tratamento do baseline zerado são os do item 7 do
0020 e do item 6 do ADR 0021. Os pisos `ML_NEXT_PROCEDURE_MIN_SUPPORT` e
`ML_PROPENSITY_MIN_DISCLOSURE_SAMPLE` ficam com os mesmos valores. A v0.2 é medida pelo mesmo
comando de `app/evaluation/`, que avalia a unidade pela mesma função que serve a rota do paciente.

### 5. O desfecho da clínica avaliável abaixo do baseline

Também não muda: é o do item 7 do 0020. A avaliação lista essas clínicas e o painel deixa de mostrar
o card para elas.

### 6. Protocolo de holdout

O aceite da v0.2 é medido numa massa que não foi usada no desenho:

- **Massa nova:** gerada pelo script de desenvolvimento do item 7, com outra semente e com um padrão
  de sucessor diferente do seeder do backend: outros mapas X→Y e outro corte de idade. A massa do
  seeder fica como conjunto de desenvolvimento.
- **Sem olhar antes:** a massa não é consultada nem medida antes da medição oficial. Gerá-la e
  materializá-la em T são os únicos passos anteriores.
- **As duas versões na mesma massa:** mede-se a v0.2 e também a v0.1, para que o histórico mostre a
  diferença entre as duas no mesmo conjunto.
- **O resultado entra como está:** se a v0.2 reprovar no holdout, a reprovação fica registrada. O
  corte não é ajustado, e outra variante não é escolhida depois de olhar o resultado.
- **Registro:** a semente, T, o volume, os commits do código medido e a tabela por clínica das duas
  versões, com o p10, o gate e as limitações.

O resultado entra neste ADR, numa seção própria acrescentada ao fim do item por emenda, no formato
do "Resultado medido sobre seed sintético" do 0020.

### 7. Exceção de fronteira do script de massa

O serviço nunca acessa o banco transacional do Laravel (ADR
[0001](0001-servico-de-ml-em-repositorio-separado.md), item 1), e todo acesso a dado externo passa
pelo gateway (ADR [0002](0002-acesso-a-dado-externo-isolado-em-gateway.md)). O script que gera a
massa do holdout é uma exceção declarada, e só ele:

- escreve por SQL no Postgres **local** do backend, e só para gerar massa sintética;
- fica em `scripts/dev/`, fora do pacote `app/`. Nada do serviço o importa, e ele não entra na
  imagem, que copia só `app/`;
- só acrescenta clínicas novas, e recusa rodar se as clínicas da semente já existirem;
- nunca roda contra produção.

Quem barra o banco errado é uma guarda no próprio SQL, e não o script, que só imprime o SQL e não
sabe onde o operador vai aplicá-lo. No começo da transação, antes de gravar qualquer linha, o SQL
recusa e aborta em dois casos: o `current_user` não é `sail`, o usuário do Postgres local do Sail;
ou a conexão chegou por rede a um endereço que não é loopback (`inet_server_addr()` fora de
`127.0.0.0/8` e de `::1`), o que só a conexão por socket ou por loopback evita. As duas condições
valem juntas. A primeira barra o `psql` aberto por socket num servidor cujo usuário é outro, como o
`luxclin` do exemplo de produção; a segunda, o `sail` alcançado pela rede.

O script **não altera** o seeder do backend. O que fica versionado neste repositório é o script,
determinístico pela semente, junto do modelo que a massa dele mede, para que o histórico da melhoria
fique num lugar só e a massa possa ser gerada de novo.

A exceção não abre caminho para o serviço: o que ela permite é escrever massa de teste num banco de
desenvolvimento, e não ler dado transacional para servir ou avaliar. A avaliação continua lendo a
massa pelas rotas da feature store, como lê qualquer clínica.

## Alternativas consideradas

- **Completar com a popularidade da faixa (variante A).** Descartada: completa a lista com o que a
  faixa mais faz, sem olhar o último procedimento, que é exatamente o baseline. No desenvolvimento,
  sem a guarda, ficou abaixo da C nas duas clínicas.
- **Faixa, geral e popularidade (variante B).** Descartada pelo motivo do item 1: a popularidade é o
  baseline, e completar a lista com ela mistura o modelo com aquilo contra o que ele é medido. No
  desenvolvimento, sem a guarda, deu o mesmo resultado que a C; o número fica como registro, e não
  como motivo.
- **Baixar o piso de suporte.** Descartada: aumentaria as regras da faixa afrouxando a robustez para
  passar no gate, que é o oposto do que o piso protege. O item 3 do 0020 já diz que afrouxar um piso
  não pode passar em silêncio.
- **Treinar um modelo.** Fora de escopo: a v0.2 continua sendo regra de contagem.
- **Rodar o seeder do backend com outra semente.** Descartada: o seeder não tem semente como
  parâmetro, e a decisão foi não alterar o backend. A massa nova sai de um script deste repositório.

## Consequências

**Positivas:** a falta de suporte dentro da faixa, que é a causa da perda que o diagnóstico
encontrou, deixa de encurtar a lista na medida em que o geral tem regras para procedimentos que a
faixa não trouxe e a diferença entre as coortes passa no piso de divulgação. A lista continua
curta quando a diferença fica abaixo do piso, pela guarda do item 1, e quando as regras do geral
repetem as da faixa ou não bastam para chegar a três, porque o que veio da faixa não se repete;
cada sugestão diz de que coorte veio; e o aceite é medido numa massa que não guiou o desenho, com o
corte escrito antes, como o 0006 exige.

**Negativas:** a sugestão do geral para uma paciente com faixa é uma aproximação. Ela descreve as
pacientes atendidas da clínica, e não as da idade dela. A coorte geral continua sendo a média que o
item 5 do ADR [0004](0004-validacao-temporal-sem-vazamento.md) manda não vender como personalizada,
e por isso a marcação por sugestão e o `low_confidence` são obrigatórios, e não opcionais. A
contagem de `low_confidence` do relatório da avaliação ganha o caso novo do item 2. Na mesma massa,
o recuo total é idêntico nas duas versões, porque a escolha entre a faixa e o geral não muda, e a
diferença entre as contagens da v0.2 e da v0.1 é exatamente o número de listas da faixa completadas
pelo geral.

**Limitações conhecidas.**

- O holdout continua sendo massa sintética com padrão plantado. Ele diz se a regra recupera um sinal
  posto ali por outra mão, e não diz nada sobre clínica real. A medição sobre dado real continua
  pendente nos termos do item 7 do 0020.
- O desenho foi guiado pelo conjunto de desenvolvimento. O holdout separa a medição da escolha, mas
  as três variantes foram pensadas para a forma de perda que aquela massa mostrou.
- Na mesma resposta, a diferença entre as duas coortes só sai acima do piso de divulgação, pela
  guarda do item 1, e um procedimento nunca aparece pelas duas coortes, porque o que veio da faixa
  não se repete. O que sobra dentro da resposta é que um procedimento do geral ausente da faixa
  mostra que, na faixa, ele não passou nos pisos, e isso é um intervalo, não uma contagem. O filtro
  clínico não entra na explicação: ele usa a faixa da paciente nas duas coortes, e o procedimento
  barrado na faixa também fica barrado no geral.
- Entre respostas distintas a diferenciação continua aberta, como já estava na v0.1: a coorte geral
  e a da faixa do mesmo X podem ser obtidas em consultas separadas, por exemplo pela rota da faixa
  em recuo ou por uma paciente sem idade, e subtraídas. É do mesmo tipo da limitação do 0015 que o
  0020 herda, a da célula diferenciada entre consultas, e a guarda do item 1 não a fecha.
- Valem as limitações da avaliação registradas no 0020 e no 0021.
