# ADR 0021 — Contrato das unidades de avaliação e procedimento do hit@3

- **Status:** Aceito
- **Data:** 2026-11-04
- **Atualiza:** o item 7 do ADR [0020](0020-modelo-de-proximo-procedimento-por-coorte.md), que fixou
  a unidade, a métrica, o baseline e o gate, e deixou em aberto de onde a unidade vem e como o gate
  é calculado.

## Contexto

O ADR 0020 escreveu o corte do `age-band-sequence-0.1.0` antes do resultado: hit@3 contra a
popularidade da faixa, por clínica, com gate de razão `≥ 1.3` no percentil 10 das clínicas
avaliáveis. A avaliação não foi rodada porque nada neste serviço sabe montar uma unidade. A unidade
é uma paciente vista numa data de corte T: o snapshot dela em T, que é a entrada, e o que ela fez
depois de T, que é o desfecho. As três rotas internas da feature store servem o primeiro e nunca o
segundo, e não há rota que liste as pacientes de uma clínica.

Pedir o snapshot de cada paciente por identificador também não serve. Exigiria que este serviço
conhecesse os `client_id` de uma clínica inteira e o histórico de atendimentos de cada uma depois de
T, e a avaliação não precisa saber **quem** é a paciente: precisa de um vetor, de um desfecho e de
nada que ligue os dois a uma pessoa.

O backend passou a servir a rota `GET /api/internal/feature-store/evaluation-units`, que devolve as
unidades de uma clínica em T já pseudonimizadas e com o desfecho junto. O contrato foi proposto
deste lado e fechado do lado de lá, e este ADR o registra como o lado consumidor o lê. Ele fixa
também o procedimento da avaliação, inclusive o método do percentil, que o item 6 do ADR
[0006](0006-metrica-de-aceite-antes-do-treino.md) deixa em aberto e o 0020 não escolheu.

## Decisão

### 1. O contrato da rota

O texto desta seção é o do produtor, sem mudança, com uma única remoção: a abertura "Combinado com
a aba do ML:" da regra do piso de privacidade, que registrava a negociação e não o contrato.

Mesmo prefixo, middlewares (`throttle:internal-feature-store`, `feature-store.token`) e grupo
`internal` das rotas irmãs, fora do Scribe.

**Requisição:** header `Authorization: Bearer <ML_FEATURE_STORE_TOKEN>`, header
`X-Tenant-Id: <uuid da clínica>` e query `feature_date=AAAA-MM-DD` (obrigatório).

**200:**

```json
{
  "tenant_id": "<uuid da clínica, ecoado do header>",
  "feature_date": "2026-04-01",
  "feature_version": "v2",
  "horizon_days": 180,
  "suppressed": false,
  "units": [
    {
      "unit_id": "<uuid v4 aleatório, gerado a cada resposta>",
      "history_days": 412,
      "values": { "age_band_years": 35.0, "procedure_<uuid>_days_since_last": 20.0, "procedure_<uuid>_count_lifetime": 3.0 },
      "outcome_procedure_ids": ["<uuid>", "<uuid>"]
    }
  ]
}
```

**Regras:**

- **`values`, `history_days` e `feature_version`:** são os do snapshot persistido com
  `feature_date == T` exato (não o vigente `<= T`). A materialização em T vem de
  `ml:build-features --date=T`, que monta snapshot, sequências e coorte em T cortando em
  `starts_at <= T 23:59:59 UTC`.
- **Quem é unidade:** paciente com snapshot em T, com ao menos um atendimento concluído até T
  (`completedUpTo`) e com ao menos um atendimento concluído em `(T, T + horizon_days]`, contando a
  diferença de datas por `::date`, como o produtor faz.
- **`outcome_procedure_ids`:** todos os `procedure_id` distintos concluídos no **primeiro dia**
  (data UTC) com atendimento concluído depois de T, sem duplicata, em ordem estável por
  `procedure_id`.
- **Pseudonimização:** `unit_id` aleatório por resposta, sem relação com o `client_id` (nem hash
  dele). As unidades saem embaralhadas, para que a ordem não ligue respostas de cortes diferentes.
  Não sai nome, CPF, nascimento, data absoluta nem `client_id`.
- **Piso de privacidade:** com menos unidades que `ML_EVALUATION_MIN_UNITS` (padrão 10, o mesmo
  valor de `ML_PROPENSITY_MIN_DISCLOSURE_SAMPLE` do ML), a resposta é `200` com `units: []` e
  `suppressed: true`, sem a contagem. O `suppressed` deixa o relatório separar "sem unidade" de
  "suprimida". O campo diz que houve entre 1 e 9 unidades, e isso é
  agregado, não pessoa.
- **Clínica com materialização em T e nenhuma unidade:** `200` com `units: []` e
  `suppressed: false`. Fora do piso, `suppressed` é sempre `false`.
- **Horizonte:** `horizon_days` é `ProcedureSequenceMaterializationService::HORIZON_DAYS`,
  reaproveitado e não duplicado.

**Erros:**

| HTTP | `code` | Quando |
|---|---|---|
| 401 | `UNAUTHENTICATED` | token ausente ou errado, com a mesma resposta das rotas irmãs |
| 422 | `VALIDATION_ERROR` | `X-Tenant-Id` ausente ou não-UUID; `feature_date` ausente, fora do formato, ou com `T + horizon_days > hoje` (a janela do desfecho ainda não fechou) |
| 404 | `NOT_FOUND` | nenhum snapshot da clínica com `feature_date == T` (não materializado nessa data, ou clínica de outro tenant) |
| 429 | `TOO_MANY_REQUESTS` | balde compartilhado `internal-feature-store` |

### 2. Entradas da avaliação

A avaliação recebe a data de corte T em `--feature-date AAAA-MM-DD`, obrigatória, e as clínicas em
`--tenant-id`, repetível, uma por ocorrência. A lista é entrada porque nenhuma rota da feature store
enumera clínicas. Tudo o que a avaliação pede à fonte
leva `feature_date=T`: as unidades, as sequências e a propensão.

### 3. Como cada unidade é avaliada

A unidade vira um `FeatureSnapshot` com `client_id = unit_id`, o `tenant_id`, a `feature_date` e a
`feature_version` da resposta, e o `history_days` e os `values` da unidade. Esse snapshot passa pelas
mesmas `get_patient_next_procedure` e `get_patient_propensity` que servem as rotas do paciente, com
`feature_date=T`. Assim o modelo e o baseline são avaliados exatamente como são servidos — pisos,
recuo para o geral, supressão, guarda de idade e conferência de identidade —, que é o que o item 7
do 0020 exige.

Os agregados são memoizados durante a execução, por (clínica, procedimento, faixa) nas sequências e
por (clínica, faixa) na propensão. Sem isso, cada unidade repetiria as mesmas chamadas e a avaliação
de uma clínica grande esgotaria o balde `internal-feature-store`, que é o mesmo das rotas servidas.

### 4. Quem entra no denominador e o que é acerto

- A unidade **sem último procedimento** no snapshot não é unidade pelo item 7 do 0020, que a define
  pelo último procedimento X concluído até T. Ela sai do denominador e é contada à parte, para que o
  relatório diga quantas ficaram de fora.
- A unidade abaixo da idade mínima, ou com lista curta ou vazia, **fica no denominador** como
  servida, pelo mesmo item 7: tirá-la premiaria o lado que se cala mais.
- **Acerto** é algum `outcome_procedure_ids` estar entre os três primeiros `procedure_id` da lista
  servida. O hit@3 de cada lado é acertos ÷ denominador.

### 5. Status de cada clínica

| Status | Quando |
|---|---|
| `sem_unidade` | `units` vazio com `suppressed` falso |
| `suprimida` | `suppressed` verdadeiro |
| `sem_avaliacao` | menos de 30 unidades no denominador |
| `avaliavel` | 30 unidades ou mais no denominador |

O número 30 é a amostra mínima do item 7 do 0020, contada depois de tirar as unidades sem último
procedimento. O piso de privacidade do produtor, com o padrão, fica abaixo dele, então a supressão não muda o
conjunto de clínicas avaliáveis; o status `suprimida` existe para o relatório não confundir "a
clínica não tem unidade" com "a clínica tem poucas".

### 6. Razão e gate

- **Razão** de cada clínica avaliável: hit@3 do modelo ÷ hit@3 do baseline. Baseline zerado com o
  modelo acima de zero conta como acima de qualquer corte e entra na ordenação como `+∞`. Os dois
  zerados contam como abaixo e entram como `0`, e a clínica vai para a lista das avaliáveis abaixo
  do baseline. É a regra do item 7 do 0020 tornada calculável: nenhuma clínica avaliável sai da
  distribuição.
- **Percentil 10 pelo nearest-rank:** com n clínicas avaliáveis, é o ⌈0,1·n⌉-ésimo menor valor, sem
  interpolação. O gate é aprovado quando esse valor é `≥ 1.3`.
- **Sem clínica avaliável**, o gate fica **não avaliado**, e não aprovado. Ausência de evidência não
  passa por aprovação.
- A lista das clínicas avaliáveis com razão abaixo de `1` sai sempre, aprovado ou não, como o item 6
  do 0006 manda.

### 7. Quando a avaliação aborta

- **`404` em qualquer clínica** aborta a execução inteira, com a instrução de rodar
  `ml:build-features --date=T` no backend. Não é clínica sem unidade: é T não materializado, e
  seguir com as outras produziria um percentil sobre um conjunto que ninguém escolheu.
- **Identidade divergente:** a resposta com `tenant_id` diferente da clínica pedida, ou com
  `feature_date` diferente de T, aborta pela regra do ADR
  [0014](0014-identidade-conferida-na-resposta-da-fonte.md). Aqui a comparação é de igualdade, e não
  o `>` do ADR [0012](0012-data-de-corte-como-parametro-de-saida.md), porque o contrato promete o
  snapshot de T exato.
- **`429` não aborta de imediato.** O limite de taxa das rotas internas do backend vale por minuto, e
  uma execução com várias clínicas grandes passa dele. A avaliação espera o `Retry-After` da
  resposta, ou 60 s se ele faltar, e repete a mesma chamada, até o número de novas tentativas do
  parâmetro `--rate-limit-retries`. Esgotado esse número, aborta com mensagem própria, que diz que é
  limite de taxa e não indisponibilidade. A espera tem teto de 300 s: o balde do backend é por
  minuto, e um `Retry-After` acima do teto também aborta, sem esperar menos que o pedido, porque
  esperar menos só traria outro `429`. As rotas que servem o painel não esperam: uma requisição de
  usuário não fica presa no limite, e para elas o `429` segue como indisponibilidade da fonte.

### 8. Saída

O relatório sai em stdout e não leva `unit_id`, `values` nem nenhum outro dado de unidade. Saem só
contagens, taxas, status, o `tenant_id` de cada clínica e os eixos de identidade do ADR
[0005](0005-rastreabilidade-de-modelo.md): o `model_version` de cada lado, a `feature_version` e a
`feature_date`. O relatório declara também o recorte temporal, pelo item 4 do ADR
[0004](0004-validacao-temporal-sem-vazamento.md): T, que é o corte das features, o `horizon_days` da
resposta e a janela do desfecho, `(T, T + horizon_days]`. O `unit_id` não identifica ninguém, mas também não informa nada, e mantê-lo fora é a
mesma regra de allowlist do ADR [0009](0009-pii-em-log-por-revisao.md): o que não precisa sair não
sai.

O resultado medido não faz parte deste ADR. Ele vai para o item 7 do 0020, atualizado, junto do
recorte e do conjunto de dados sobre o qual foi medido.

## Alternativas consideradas

- **Snapshots em lote, com o desfecho calculado deste lado.** Descartada: exigiria trazer os
  `client_id` e o histórico de atendimentos depois de T para este serviço, só para jogá-los fora
  depois da conta. A rota de unidades entrega o vetor e o desfecho sem ninguém por trás.
- **Ler o snapshot vigente `<= T` em vez do de T exato.** Descartada pelo produtor, com acordo deste
  lado: as sequências e a propensão são pedidas com `feature_date=T`, e um vetor de data anterior
  misturaria dois cortes na mesma predição.
- **Recalcular os `values` no backend a partir dos atendimentos.** Descartada: lidos do snapshot
  persistido, eles saem idênticos ao que a rota do paciente veria em T, e a regra de último
  procedimento, faixa e recuo continua só neste serviço.
- **Pular a clínica com `404` e seguir com as outras.** Descartada pelo item 7: o gate passaria a
  depender de quais clínicas por acaso foram materializadas em T.
- **Percentil com interpolação linear**, o padrão do `numpy`. Descartada: entre duas clínicas ele
  inventa um valor que nenhuma clínica teve, e com poucas clínicas a interpolação puxa o percentil
  para cima da pior. O nearest-rank é conservador e determinístico, e o número que ele devolve é a
  razão de uma clínica real, que dá para nomear.

## Consequências

**Positivas:** o gate do 0020 passa a ser calculável sem que este serviço veja identificador de
paciente; o modelo e o baseline são medidos pelo mesmo código que os serve, então não há uma versão
de avaliação que diverge da versão de produção; e o método do percentil, escrito antes da medição,
não pode ser escolhido depois para fazer o número passar.

**Negativas:** com dez clínicas avaliáveis ou menos, o nearest-rank devolve a pior delas, e o gate
vira "toda clínica avaliável acima de 1,3". É mais duro que o que o item 6 do 0006 descarta, que é
exigir que toda clínica supere o baseline, e por isso reprova pelo mesmo motivo: qualquer modelo
real tem alguma clínica pior. É o preço de não interpolar, e é aceito: com poucas clínicas não há
distribuição para proteger. A avaliação também depende de T materializado em toda clínica pedida, e
o `404` a interrompe por inteiro em vez de devolver um resultado parcial.

**Limitações conhecidas.**

- `appointments.status` e a exclusão ou anonimização são lidos no estado de hoje, não no de T. Um
  atendimento concluído depois cancelado sai do desfecho, e a titular excluída depois de T some da
  avaliação. Isso não é vazamento de dado futuro para as features, mas é viés de seleção.
- A regra é calculada sobre a **primeira** X de cada paciente da coorte e aplicada à **última** X
  da unidade, a mesma aproximação que as consequências do 0020 assumem para a rota servida.
- A unidade exclui quem não voltou no horizonte: o hit@3 diz o que a paciente fez quando voltou, e
  nada sobre quantas voltam.
- A resposta traz um único `feature_version`, o da linha escrita por último em T
  (`FeatureSnapshotRepository::versionOn` no backend). A unicidade de `ml_feature_snapshots` é
  (`clinic_id`, `client_id`, `feature_date`), e a versão é coluna da linha: se um rebuild em T cair
  numa troca de versão, as unidades podem carregar vetores de versões diferentes sob um rótulo só.
  Não é vazamento, é risco de rótulo. Rodar `ml:build-features --date=T` inteiro com uma versão só
  reduz o risco e não o elimina: o rebuild grava o snapshot por upsert e não apaga o de quem deixou
  de ser elegível desde a rodada anterior (seção "Reprocesso e limpeza" de
  `docs/arquitetura/16-feature-store-ml.md` no backend), e a rota lê todas as linhas da clínica em T
  (`FeatureSnapshotRepository::onDate`). A linha antiga continua lá com a versão anterior, e a
  paciente dela, se voltou no horizonte, entra como unidade sob o rótulo da versão nova.
- A avaliação usa um corte único. Não há janela deslizante, então um resultado diz como o modelo se
  saiu em T, e não como ele se sai ao longo do tempo.
