# ADR 0013 — Contrato do vetor de features antes de o conjunto existir

- **Status:** Aceito
- **Data:** 2026-09-15

## Contexto

A US-ML-001 pede o dicionário de features no repositório, e o dicionário não é escrevível aqui: este
serviço não calcula feature nenhuma. `FeatureValues` é `dict[str, float | None]` sem um único nome
enumerado, porque quem materializa é o Laravel e este lado só consome o snapshot pronto, pela
fronteira do ADR [0001](0001-servico-de-ml-em-repositorio-separado.md).

Restam duas saídas ruins e uma terceira. Listar features especuladas produz documento que a primeira
materialização desmente. Não escrever nada deixa a fronteira sem contrato: quem escrever a
materialização decide sozinho o que atravessa, e as decisões que este lado já tomou — ausência é
`None`, o vetor é numérico, cold start é declarado — ficam sabidas só por quem leu o código.

A terceira é registrar o **contrato** antes do conjunto: o que qualquer feature futura tem de
respeitar para entrar no vetor, sem afirmar quais são.

## Decisão

Estas cinco regras valem para qualquer nome que a materialização venha a acrescentar:

1. **O vetor transporta número ou ausência, nada mais.** O tipo é `float | None`. Categoria crua,
   texto e data não atravessam esta fronteira. Uma categoria só entra se já vier como número.
2. **Ausência é `None`, nunca zero.** Zero é valor medido; `None` é "a clínica não tem esse dado
   para este cliente". Imputar na fronteira transformaria ausência em medida, e o modelo aprenderia
   sobre o que falta como se fosse dado. É o item 5 do ADR
   [0004](0004-validacao-temporal-sem-vazamento.md) aplicado ao vetor.
3. **Nenhum PII, nem codificado.** Nome, CPF, telefone, e-mail, foto de evolução e texto de
   prontuário não são feature. Só identificador interno e atributo agregado ou derivado, pelo ADR
   [0009](0009-pii-em-log-por-revisao.md).
4. **Nada posterior à data de corte.** Nenhuma feature pode usar informação que não existia na
   `feature_date`. É a regra do ADR [0004](0004-validacao-temporal-sem-vazamento.md), e é o modo de
   falha mais caro que existe aqui porque o número sai plausível. Este lado protege a borda que
   consegue: o corte pedido é conferido contra o corte que voltou, pelo ADR
   [0012](0012-data-de-corte-como-parametro-de-saida.md). Que cada feature respeite o corte por
   dentro só a materialização garante.
5. **Histórico insuficiente é propriedade do cliente, não da feature.** Nenhuma feature é proibida
   por exigir janela: o que acontece é que o vetor **inteiro** é declarado `insufficient_data`
   quando o histórico daquele cliente não alcança `ML_FEATURE_MIN_HISTORY_DAYS`, e `values` vem
   vazio. Não há vetor meio servido, com as features de janela curta preenchidas e as outras nulas.

## O que esta decisão não decide

**Onde a codificação de categoria é ajustada.** A regra 1 diz que categoria crua não atravessa o
vetor, e isso é imposição desta fronteira. Não diz quem converte, e não é possível dizer: o item 3
do ADR [0004](0004-validacao-temporal-sem-vazamento.md) determina que normalização, imputação e
codificação aprendem os parâmetros na partição de treino, o que coloca a codificação **deste** lado,
e o vetor numérico a empurra para o outro.

As duas coisas só colidem quando a codificação é **aprendida** — target encoding, frequency
encoding, qualquer uma cujo parâmetro saia dos dados. Contagem, média e razão já são números na
origem. Categórica de domínio fixo também não colide: one-hot ou ordinal sobre um domínio conhecido
chega como número sem que nada tenha sido ajustado sobre o conjunto, satisfazendo a regra 1 sem
tocar o item 3 do 0004.

A colisão fica reservada à codificação aprendida, e aí uma das duas coisas cede: ou a categoria crua
chega ao pipeline por outro caminho que não este vetor, ou o ADR 0004 passa a admitir codificação
ajustada a montante — e aí o vazamento que ele existe para impedir volta a ser possível, porque o
ajuste veria o conjunto inteiro. A decisão fica para quem tiver o caso concreto na mão, e este
parágrafo existe para que ela não seja tomada por acidente, nem pelo caminho de enfraquecer o 0004
quando a codificação de domínio fixo resolveria.

## Alternativas consideradas

- **Esperar o contrato da materialização e não escrever nada.** Honesto, e deixa a fronteira sem
  regra por tempo indeterminado. Descartada porque as cinco regras já estão implementadas ou já
  foram decididas em outros ADRs: não escrevê-las é perder documentação de decisão existente, não
  evitar decisão nova.
- **Listar as features prováveis, com a ressalva de que podem mudar.** Produz tabela que descreve
  intenção, não código, e a ressalva não sobrevive à leitura de quem chega depois. Descartada.
- **Deixar o contrato só nas docstrings de `app/models/features.py`.** É onde ele já está em parte,
  e não alcança quem escreve a materialização, que é o público desta decisão. Descartada.

## Consequências

**Positivas:** a história de materialização recebe um alvo escrito em vez de inferir o contrato do
código deste lado; e a tensão sobre codificação fica registrada antes de custar retrabalho.

**Negativas:** enquanto o conjunto não existir, este ADR é a única fonte do contrato, e um ADR não é
o lugar onde se procura o significado de um campo — por isso a parte descritiva vive em
[`../arquitetura/07-dicionario-de-features.md`](../arquitetura/07-dicionario-de-features.md), que
aponta para cá.

**O que obrigaria a revisitar:** a primeira feature que exija codificação aprendida, pela seção "o
que esta decisão não decide"; ou o conjunto de features passar a existir, momento em que a tabela
nome por nome nasce no documento de arquitetura e este ADR deixa de ser a única fonte do contrato.
