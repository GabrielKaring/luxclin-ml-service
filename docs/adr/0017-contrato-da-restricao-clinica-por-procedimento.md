# ADR 0017 — Contrato do metadado de restrição clínica antes de a fonte expô-lo

- **Status:** Aceito, emendado em 2026-09-22 (ver "Emenda: o filtro, a variável e a idade por faixa")
- **Data:** 2026-09-18

## Contexto

A RN 02 da US-ML-006 manda filtrar procedimento com contraindicação por idade, e diz que o serviço
**nunca** recomenda procedimento contraindicado para a faixa. A RN 03 manda o mesmo para menor de
idade, restrito a procedimento de adulto. As duas dependem do mesmo fato, que este serviço não tem:
quais procedimentos são restritos, e a que idades.

O que foi entregue é a metade que não depende disso. `_is_below_minimum_age`
(`app/services/propensity_service.py`) barra quem está abaixo de `ML_PROPENSITY_MIN_AGE` — ninguém,
nenhum procedimento, sem sequer consultar agregado. É guarda grossa de propósito: sem saber quais
procedimentos são restritos, a única recusa segura é a total.

A regra clínica está cadastrada no Laravel, e o ADR
[0001](0001-servico-de-ml-em-repositorio-separado.md) proíbe este serviço de ir buscá-la lá. Como
qualquer dado, ela tem de atravessar pela feature store ou pela API interna de
`ML_FEATURE_STORE_URL`. Quem for expor precisa saber o formato antes de escolhê-lo, que é o mesmo
argumento do ADR [0013](0013-contrato-do-vetor-antes-do-conjunto-de-features.md).

## Decisão

1. **Restrição é atributo do procedimento, e viaja junto dele.** Ela chega em `ProcedureShare`, na
   lista `procedures` do agregado que a fonte já devolve (`app/models/propensity.py`), e **não** em
   `FeatureSnapshot.values`. Três consequências, e as três são o motivo da escolha: o vetor é o
   canal de dado pessoal, e "este procedimento exige 18 anos" é o mesmo fato para a clínica inteira;
   não nasce um terceiro caminho de busca, que precisaria de guarda de identidade própria pelo ADR
   [0014](0014-identidade-conferida-na-resposta-da-fonte.md), como `_require_matching_aggregate` faz
   hoje; e o agregado continua sendo o mesmo para todas as pacientes da coorte, porque a restrição
   não depende de quem pergunta — só a aplicação dela depende.

2. **O metadado é uma faixa etária permitida, nunca um número.** Cada procedimento declara em que
   idades pode ser recomendado, na mesma forma que `AgeBand` já usa para as faixas
   (`min_age`, e `max_age` nulo quando não há teto), sem o rótulo. Um escalar de idade mínima
   cobriria a RN 03 e deixaria metade da RN 02 de fora: contraindicação por idade **superior** —
   procedimento desaconselhado a partir dos 60, por exemplo — não é expressável como piso, e é
   contraindicação por idade do mesmo jeito.

3. **Ausência de metadado é restrição, e ela vale para todos.** Procedimento sem faixa declarada não
   é recomendado a **ninguém** — não a "quem a regra alcançaria", porque sem o metadado não se sabe
   a quem ela alcança, e qualquer palpite de quem está fora do alcance é falha aberta com outro
   nome. A consequência é dura e explícita: com o catálogo inteiro sem anotação, toda lista sai
   vazia. Por isso o filtro **não é ligado gradualmente**. Enquanto o catálogo não estiver anotado,
   a guarda grossa de hoje continua sendo a única, e ela só cai quando o metadado existir de fato.

4. **O filtro é subtrativo e não renormaliza nada.** Remover um procedimento restrito não recalcula
   o `share` dos outros. Não é questão de ordenação — renormalizar preservaria a ordem e não mudaria
   métrica de ranking nenhuma. É que `_evidence_for` deriva `share_percent` do mesmo
   `procedure.share` que vira `propensity_score`, e o ADR
   [0015](0015-supressao-de-celula-pequena.md) trata os dois como o mesmo número em duas roupas:
   renormalizado, o score deixaria de casar com a frase "X% das N pacientes ... realizaram", que
   continua sendo a fração da coorte inteira.

5. **A supressão do ADR 0015 continua sendo da célula, não da lista.** O piso olha `sample_size`, o
   tamanho da coorte, e o filtro não muda coorte nenhuma. Uma lista que encurtou por filtro não é
   uma célula pequena, e uma célula pequena não passa a ser divulgável por ter sobrado pouco depois
   do filtro. São duas contas independentes, e a do 0015 vem primeiro.

6. **A idade que decide o filtro é a mesma que decidiu a faixa.** Vem do snapshot, na `feature_date`
   da resposta, nunca do relógio do processo — é o ADR
   [0003](0003-reprodutibilidade-de-treino-e-inferencia.md). Isto vale para a **idade**, e só para
   ela: o metadado de restrição não tem eixo de identidade nenhum, então duas execuções do mesmo
   pedido, com a mesma `feature_date`, filtram diferente se o catálogo tiver sido anotado no
   intervalo. A parte determinística é a que este ADR entrega; o resto está em "o que esta decisão
   não decide".

   Daqui decorre **onde o filtro vive**: só na rota do paciente. A rota de faixa não tem paciente
   nem snapshot, e portanto não tem idade para filtrar — ela serve a coorte, não alguém. A RN 02
   fala em "contraindicado para a faixa" e convida a filtrar lá também, usando os limites da própria
   faixa; não é o que este ADR decide, e fazê-lo faria a seção de limitação descrever um vazamento
   que já não é o que existe.

7. **A resposta não diz que filtrou, nem por quê.** Nenhum campo do tipo "removido por
   contraindicação": o procedimento simplesmente não está na lista. A distinção com o que a resposta
   **já** anuncia é o ponto: `below_minimum_age` é política do serviço — um limiar configurável,
   igual para toda paciente, que não afirma nada sobre procedimento nenhum. "Removido por
   contraindicação" seria afirmação por procedimento **e** por paciente, que é inferência clínica
   individualizada, e a RN 02 é explícita em que a recomendação é comercial e **não** substitui
   avaliação clínica. É a mesma forma do cuidado que
   [`../arquitetura/05-lgpd-e-logs.md`](../arquitetura/05-lgpd-e-logs.md) já aplica ao log de
   completude: "esta veio nula para este cliente" é dado de saúde inferido sem escrever valor.

## Limitação conhecida

**A regra 7 impede o serviço de emitir o juízo, não impede o consumidor de deduzi-lo.** As duas
rotas de propensão vivem sob a mesma credencial de serviço (`app/api/routes/propensity.py`): quem
pede a lista de uma paciente e a lista da faixa dela recupera o conjunto filtrado por subtração.

Isso está registrado, e não corrigido, por duas razões. O consumidor é a clínica, que já tem o
prontuário daquela paciente — é a mesma premissa que a seção de limitação do ADR
[0016](0016-contrato-do-historico-no-vetor-de-propensao.md) nomeia, e ela cai no mesmo dia, pelo
mesmo motivo: um segundo consumidor, ou um chamador que só deveria ver agregado. E porque a regra 7
é sobre **o serviço não emitir laudo**, não sobre tornar o fato irrecuperável. Ler a regra 7 como
proteção de dado seria ler errado: ela é uma recusa de papel, e vale mesmo sabendo que a subtração
existe.

## O que esta decisão não decide

**Se a restrição é só por idade.** A RN 02 fala em "contraindicação por idade", e é isso que este
contrato cobre. Contraindicação por condição clínica, medicação ou gestação é outro fato: não é
atributo do procedimento, e sim do par procedimento-paciente, então não caberia em `ProcedureShare`
nem sobreviveria à regra 1 do 0013, que só deixa número ou ausência atravessarem o vetor. O
precedente para essa conversa é o 0016 e a seção de limitação dele, não uma extensão da regra 2 por
analogia.

**O que acontece com um resultado já servido quando a regra muda.** Uma restrição cadastrada hoje
torna contraindicada uma recomendação que saiu mês passado, e não há como reescrever o que já foi
respondido. Isto é maior do que auditoria retroativa: é o que impede a regra 6 de valer para o
filtro inteiro, porque sem eixo de identidade a mesma entrada pode produzir saídas diferentes. O ADR
[0005](0005-rastreabilidade-de-modelo.md) permite saber com que identidade o resultado saiu, mas os
três eixos descrevem modelo e features, não a versão da regra clínica. Se a restrição passar a ter
vigência própria, ela vira um quarto eixo ou entra na `feature_version` — e essa escolha precisa ser
feita **antes** do primeiro filtro entrar em produção.

## Alternativas consideradas

- **Uma lista de procedimentos proibidos por faixa etária, em `Settings`.** Configuração é o lugar
  errado: a regra é clínica, muda por decisão de quem cadastra no Laravel, e um redeploy do serviço
  de ML não pode ser o caminho para corrigir uma contraindicação. Descartada.
- **Manter só a guarda grossa e nunca filtrar por procedimento.** É o comportamento de hoje, seguro
  e honesto, e continua valendo enquanto o metadado não existir. Descartada como destino final
  porque nega a RN 02 inteira: nenhuma guarda baseada numa idade mínima do serviço alcança um
  procedimento desaconselhado a partir de certa idade, que é a metade da regra que a regra 2 existe
  para expressar.
- **Um catálogo de procedimentos buscado à parte do agregado.** Descartada pela regra 1: nasceria um
  terceiro caminho com guarda de identidade própria, para carregar um fato que já tem carona no
  agregado.
- **Filtrar do lado da fonte, devolvendo o agregado já sem os procedimentos restritos.** Atraente, e
  tira o fato clínico do trânsito. Descartada porque o agregado é de coorte e o filtro é por
  paciente: a fonte teria de receber a idade para filtrar, o que move dado pessoal na direção
  errada, e o mesmo agregado deixaria de servir a coorte inteira.
- **Devolver o procedimento com uma flag `restricted` e deixar o chamador decidir.** Descartada pela
  regra 7, e porque "nunca recomenda" da RN 02 não admite delegar a recusa a quem consome.

## Consequências

**Positivas:** quem expuser a regra clínica recebe o formato pronto, incluindo a faixa em vez do
piso, que é o erro que este ADR quase cometeu; e a interação com o 0015 e com a frase de evidência
fica resolvida antes de o filtro existir, que é onde um filtro ingênuo estragaria número alheio.

**Negativas:** a regra 3 torna o rollout binário — o filtro não pode ser ligado antes de o catálogo
estar anotado, porque ligar antes esvazia toda lista. É o preço de não recomendar por omissão, e ele
é pago uma vez.

**O que obrigaria a revisitar:** a primeira contraindicação que não seja por idade, pela seção "o
que esta decisão não decide"; a regra clínica passar a ter vigência, que é quando a pergunta do
quarto eixo deixa de ser hipotética; ou um segundo consumidor das rotas de propensão, que derruba a
premissa da seção de limitação.

## Emenda: o filtro, a variável e a idade por faixa

**Data:** 2026-09-22

A fonte passou a expor a restrição, e o filtro existe em `_is_allowed_for`
(`app/services/propensity_service.py`), atrás de `ML_PROPENSITY_CLINICAL_FILTER_ENABLED`.

**A regra 3 fica como estava, e o cadastro já a sustenta.** No `luxclin-backend`, `min_age` e
`max_age` são colunas anuláveis do procedimento (migration
`2026_09_21_000001_add_age_restriction_to_procedures_table`), e o contrato do cadastro
(`InteractsWithProcedureRules`) dá ao nulo o sentido que a regra 3 precisa: `min_age` nulo é
**restrição não declarada**, e `max_age` nulo com `min_age` preenchido é mínima sem teto. Um
`CHECK` impede teto sem mínimo. Procedimento livre para qualquer idade se declara com `min_age`
zero, e é o único que chega a paciente sem faixa. Não declarado não é recomendado a ninguém.

**O rollout binário é a variável.** Ela nasce desligada, e desligada nenhuma rota filtra. Ligá-la
tem dois pré-requisitos, e os dois vêm deste ADR: o catálogo inteiro com `min_age` declarado, senão
a regra 3 esvazia as listas; e a escolha sobre a vigência da regra clínica — quarto eixo de
identidade ou entrada na `feature_version` —, que "o que esta decisão não decide" exige **antes** do
primeiro filtro em produção. Código existir não é o filtro estar em produção; a variável ligada é.

**A regra 6 ganha a forma da idade.** A idade que chega do snapshot é o limite inferior da faixa
(`age_band_years`, ver [07](../arquitetura/07-dicionario-de-features.md)), não os anos. Comparar esse
limite com os dois lados da restrição erraria para o lado perigoso no teto: um procedimento vetado a
partir dos 60 alcançaria uma paciente de 64, lida como 55. O filtro exige que a faixa configurada da
paciente caiba **inteira** em `[min_age, max_age]`, o que erra para o lado seguro nas duas pontas: a
paciente de 58 também perde aquele procedimento. Faixa aberta (`65+`) nunca cabe sob um teto.

Isso supõe que a faixa configurada contém a faixa inteira da fonte em que a paciente está, o que vale
com as faixas padrão de `ML_AGE_BANDS`. A condição tem duas partes: todo limite inferior configurado
precisa ser também limite da fonte (0, 18, 25, 35, 45, 55, 65), que é a ressalva que `_age_of` já
faz; e a última faixa precisa ser aberta. Quebrar qualquer uma quebra o teto: com `55-59,60-64,65+`,
ou com `55-59` sem `65+`, uma paciente lida como 55 cai em `55-59` e pode ter 64, e um teto de 59
passaria. Nada valida isso na subida.

As regras 1, 2, 4, 5 e 7 ficam como estavam, e a rota de faixa etária continua sem filtro.
