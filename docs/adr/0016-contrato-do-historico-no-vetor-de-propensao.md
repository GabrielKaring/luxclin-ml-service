# ADR 0016 — Contrato do histórico do paciente antes de a fonte materializá-lo

- **Status:** Aceito, emendado em 2026-09-22 (ver "Emenda: a chave que a fonte grava")
- **Data:** 2026-09-18

## Contexto

O CA 01 da US-ML-006 pede que a propensão considere "a idade do paciente **e seu histórico**". O que
foi entregue considera só a idade: `MODEL_VERSION` é `age-band-popularity-0.1.0` e o
`propensity_score` é o `share` cru do procedimento no agregado que serviu a resposta — na rota do
paciente, o da faixa etária quando ela alcança `ML_PROPENSITY_MIN_SAMPLE` e o geral da clínica
quando não; na rota de faixa, sempre o da faixa pedida, só marcada `low_confidence` abaixo do
mínimo. Em nenhuma das duas sai score quando a célula fica abaixo do piso de divulgação do ADR
[0015](0015-supressao-de-celula-pequena.md) (`app/services/propensity_service.py`). Histórico não
entra porque a feature store não o materializa, e este serviço não calcula feature nenhuma, pela
fronteira do ADR [0001](0001-servico-de-ml-em-repositorio-separado.md).

O ADR [0013](0013-contrato-do-vetor-antes-do-conjunto-de-features.md) já fixou o que **qualquer**
feature tem de respeitar para entrar no vetor. Falta o que é específico do histórico, e ele tem dois
problemas que as cinco regras do 0013 não resolvem sozinhas: histórico de procedimento é prontuário,
o material mais sensível que este domínio tem; e o ranking é **por procedimento**, então a feature
precisa ser endereçável por procedimento sem virar uma lista.

Escrever isso depois que a materialização existir é tarde: o formato já terá sido escolhido do outro
lado, e a conversa passa a ser sobre migrar, não sobre decidir.

## Decisão

Estas regras valem para o histórico que vier a entrar no vetor, e são adicionais às cinco do 0013:

1. **O histórico entra no snapshot do paciente, não num agregado novo.** O agregado por faixa
   (`AgeBandPropensitySnapshot`) responde "o que as pacientes desta faixa fizeram" e continua sendo
   dado de coorte. Histórico é atributo de quem está sendo avaliado, e o lugar dele é
   `FeatureSnapshot.values`, onde o corte temporal já é conferido pelo ADR
   [0012](0012-data-de-corte-como-parametro-de-saida.md) e a identidade pelo ADR
   [0014](0014-identidade-conferida-na-resposta-da-fonte.md).

2. **Atravessa número endereçado por procedimento, nunca uma lista.** A chave é
   `procedure_history__<procedure_id>`, e o `procedure_id` é o mesmo que o agregado usa, restrito a
   letras, números, hífen e sublinhado simples — `__` é separador da chave e não pode aparecer
   dentro do identificador. O valor é o número de dias desde a última realização daquele
   procedimento. Isto é **minimização, não anonimização**: o que se perde em relação à lista crua
   são as ocorrências anteriores à última e o texto que as acompanha, e o que fica ainda é
   histórico clínico da paciente. Ver "Limitação conhecida", abaixo.

3. **Nunca ter feito é `None`, não um número grande.** Ausência é `None` pela regra 2 do 0013, e
   aqui a tentação é específica: preencher "nunca fez" com um número alto de dias parece inofensivo e
   faz o modelo aprender uma recência falsa, indistinguível de quem fez há muito tempo.

4. **Os dias são contados contra a `feature_date`, nunca contra hoje.** Contar contra o relógio do
   processo faz a mesma entrada devolver número diferente amanhã, quebrando a reprodutibilidade do
   ADR [0003](0003-reprodutibilidade-de-treino-e-inferencia.md), e faz a feature carregar informação
   posterior ao corte, que é a proibição do ADR
   [0004](0004-validacao-temporal-sem-vazamento.md). Zero dias significa "realizado na própria data
   de corte", não "hoje".

5. **A chegada do histórico muda os três eixos de identidade.** Acrescentar chaves ao vetor é
   `feature_version` nova, e um score que deixou de ser só popularidade da faixa é `model_version`
   nova, pelo ADR [0005](0005-rastreabilidade-de-modelo.md). Um resultado guardado antes não pode ser
   confundido com um de depois, e o baseline atual — a popularidade da faixa — passa a ser o
   comparativo que o ADR [0006](0006-metrica-de-aceite-antes-do-treino.md) exige.

## Limitação conhecida

A regra 2 reduz o prontuário, não o elimina, e o resíduo é nomeável:

- **O conjunto de chaves não-nulas é o conjunto de procedimentos que a paciente já realizou.** Uma
  chave com valor é a afirmação de que aquele procedimento aconteceu.
- **Cada valor devolve a data, não só a distância.** A regra 4 conta os dias contra a `feature_date`,
  que vai na resposta: uma subtração reconstrói a data da última realização.
- **O canal não é só o ranking.** `FeatureSnapshot.values` desemboca em `FeatureVector.values`, que é
  servido por `GET /api/ml/features/{client_id}` (`app/api/routes/features.py`). A supressão do ADR
  [0015](0015-supressao-de-celula-pequena.md) vive em `rank_procedures` e **não alcança essa rota** —
  quem materializar o histórico publica o dado nas duas.

Isso é aceitável apenas sob a premissa de que as duas rotas são consumidas pela própria clínica, que
já tem o prontuário daquela paciente, e nunca por um chamador que só deveria ver agregado. A premissa
não está imposta por mecanismo hoje: a credencial de serviço do ADR
[0010](0010-credencial-de-servico-no-metrics.md) diz que **alguém** é um serviço interno, não qual
recorte ele pode ver. O dia em que houver um segundo consumidor, ou um chamador de fora da clínica,
esta premissa cai e o histórico precisa de uma regra de exposição própria — não a herdada do ranking.

É o mesmo tipo de dívida que o 0015 registrou para a comparação entre duas `feature_date`, e está
aqui pelo mesmo motivo: escrita, ela é revisitável; sabida só por quem leu o código, não é.

## O que esta decisão não decide

**Como o histórico entra no score.** Peso, forma funcional e se a recência penaliza ou reforça a
recomendação são decisão de modelagem, e ela precisa do dado na mão. Aqui está só o contrato do que
atravessa.

**Se o `propensity_score` continua reconstruível.** Isto é o que mais importa nesta seção, porque
não é ganho nem perda óbvia: o ADR [0015](0015-supressao-de-celula-pequena.md) suprime a célula
inteira abaixo do piso porque o `propensity_score` **é** o `share` cru, e de `k/n` em ponto flutuante
se recupera o `n`. Um score que mistura histórico do paciente deixa de ser `k/n`, e o raciocínio do
0015 passa a não se aplicar da mesma forma — o que **não** significa que a supressão possa ser
afrouxada. Significa que a conta precisa ser refeita: quais campos, juntos, ainda permitem
reconstruir a coorte. O risco pode inclusive aumentar, porque um score personalizado comparado entre
duas pacientes da mesma faixa carrega a diferença entre os históricos delas. Quem implementar o CA 01
tem de reabrir o 0015 antes de publicar o campo, e não depois.

## Alternativas consideradas

- **Trazer o histórico como lista de procedimentos realizados, com datas.** É o formato natural do
  lado do Laravel e o mais informativo. Descartada por dois motivos: carrega o texto que acompanha
  cada realização, que é PII pela regra 3 do 0013 e que a medida por procedimento descarta; e
  `FeatureValues` é `dict[str, float | None]` — a lista não caberia sem alargar o tipo do vetor para
  todo mundo.
- **Um agregado novo de histórico por paciente, ao lado do agregado por faixa.** Duplicaria a guarda
  de identidade do ADR 0014 num terceiro caminho e daria ao histórico um corte temporal próprio, que
  poderia divergir do snapshot. Descartada: o ponto de entrada de dado do paciente já existe.
- **Contar os dias no momento da inferência, a partir de uma data de realização.** Exigiria data
  atravessando o vetor, contra a regra 1 do 0013, e colocaria neste serviço um cálculo que depende do
  relógio. Descartada pelo mesmo motivo da regra 4.
- **Não escrever nada até a feature store materializar.** Descartada pelo argumento do próprio 0013:
  sem contrato escrito, quem materializa decide sozinho, e as decisões deste lado ficam sabidas só
  por quem leu o código.

## Consequências

**Positivas:** a história que materializar o histórico recebe o formato pronto, incluindo a
armadilha do "nunca fez" e a do relógio; e a reabertura obrigatória do 0015 fica registrada antes de
alguém publicar um score personalizado sem refazer a conta de reconstrução.

**Negativas:** a chave `procedure_history__<procedure_id>` faz o vetor crescer com o catálogo de
procedimentos da clínica, e um vetor largo e esparso é desconfortável — a alternativa era pior, mas
isso não some. E o serviço passa a servir histórico clínico derivado por duas rotas, com o resíduo
que a seção de limitação nomeia.

**O que obrigaria a revisitar:** um segundo consumidor das rotas de features ou de propensão, que
derruba a premissa da seção de limitação e obriga o histórico a ter regra de exposição própria; a
feature store materializar histórico em formato incompatível com a regra 2, caso em que a discussão
é sobre qual lado cede; ou o catálogo de procedimentos crescer a ponto de o vetor por procedimento
deixar de ser praticável, caso em que a chave passaria a ser por categoria de procedimento e este
ADR seria substituído.

## Emenda: a chave que a fonte grava

**Data:** 2026-09-22

A materialização saiu do outro lado da fronteira com formato diferente do que a regra 2 fixava, que é
o caso que "o que obrigaria a revisitar" previa. A LUX-251, no `luxclin-backend`, grava duas chaves
por procedimento realizado (`app/Support/ProcedureFeatureKey.php` e
`app/Services/Ml/FeatureMaterializationService.php`). Este serviço cede ao formato gravado, e a regra
2 passa a valer com estas chaves no lugar de `procedure_history__<procedure_id>`:

| Chave | Valor |
|---|---|
| `procedure_<procedure_id>_days_since_last` | Dias entre a última realização concluída do procedimento e a `feature_date` |
| `procedure_<procedure_id>_count_lifetime` | Quantas vezes a paciente concluiu o procedimento até o fim do dia da `feature_date` |

O que muda e o que não muda em relação ao texto original:

- **O separador deixa de ser `__`.** O prefixo `procedure_` e os dois sufixos são fixos, e nenhum
  sufixo termina com o outro: a terminação da chave diz qual das duas medidas ela é, e o que sobra
  entre prefixo e sufixo é o identificador, com ou sem sublinhado dentro dele. É o que
  `ProcedureFeatureKey::procedureIdFromCount` faz do lado do produtor. O risco que o formato
  sozinho não afasta é outro: uma feature de nome fixo que comece com `procedure_` e termine num dos
  sufixos — `procedure_mix_count_lifetime`, por exemplo — se passaria por chave de procedimento. O
  que separa uma coisa da outra é o `procedure_id` ser UUID, e quem implementar a leitura deve
  exigir esse formato no trecho do meio, não só o prefixo e o sufixo.
- **Entra uma segunda medida, a contagem.** A regra 2 dizia que o valor é o número de dias desde a
  última realização; isso continua sendo o `_days_since_last`. O `_count_lifetime` acrescenta ao
  resíduo da seção "Limitação conhecida" a frequência, além do conjunto e da data: quantas vezes a
  paciente fez cada procedimento. A premissa que torna o resíduo aceitável é a mesma, e cai no mesmo
  dia.
- **"Nunca fez" passa a ser chave ausente.** A regra 3 dizia que nunca ter feito é `None`; o
  produtor só escreve as duas chaves para procedimento realizado, e não escreve `None` nenhum. Esta
  emenda fixa que chave ausente e `None` significam o mesmo, que já é como
  [`feature_completeness.py`](../../app/services/feature_completeness.py) as conta. O que a regra 3
  proibia continua proibido: nenhuma das duas formas pode virar número grande.
- **A regra 4 não muda.** O produtor conta os dias contra a `feature_date` (`daysUntil`, na mesma
  classe), e zero continua significando "realizado na própria data de corte".
- **A regra 5 fica com uma metade só.** A metade da `feature_version` perdeu o objeto: as chaves por
  procedimento existem no produtor desde que o catálogo de features foi criado, ainda na `v1`, e
  não há versão "antes do histórico" de que distinguir. A metade da `model_version` continua
  pendente, porque nenhum score deste serviço lê essas chaves ainda; a primeira leitura é a sugestão
  de próximo passo da US-ML-007, e a `model_version` nova vem com ela.

A regra 1 ficou como decidida: as chaves chegam em `FeatureSnapshot.values`, no snapshot do paciente.
