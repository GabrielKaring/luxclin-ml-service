# ADR 0018 — Tradução de erro extraída da rota para a borda

- **Status:** Aceito
- **Data:** 2026-09-18
- **Atualiza:** o ADR [0011](0011-erro-de-dominio-para-status-http.md), cuja decisão mudou de lugar
  e de mecanismo, e o ADR [0014](0014-identidade-conferida-na-resposta-da-fonte.md), que descreve o
  arranjo anterior em dois pontos.

## Contexto

O ADR 0011 decidiu o mapa de erro de domínio para status HTTP quando havia **uma** rota de negócio,
`GET /api/ml/features/{client_id}`, e a tradução vivia nela: um `except` por classe, com o `detail`
escrito ali mesmo. O ADR 0011 antecipou o risco no próprio Contexto — "o segundo endpoint que
consumir a feature store vai olhar o primeiro e repetir o que encontrar" — e foi exatamente o que a
US-ML-006 encostou, com duas rotas de propensão e três erros de domínio novos, que são as três
linhas que a tabela do 0011 ganhou.

A tradução saiu da rota para `app/api/error_translation.py`, como o gerenciador de contexto
`translate_domain_errors`. Isso aconteceu durante a US-ML-006, e o ADR 0011 foi **emendado no
lugar** para acompanhar. É o que o [`README.md`](README.md) desta pasta proíbe: "um ADR aceito não é
reescrito quando a realidade muda: ele é substituído por outro, que o cita e o marca como superado.
O histórico da decisão é parte do valor."

Este ADR é esse registro, escrito depois do fato. Ele não desfaz a emenda — o texto do 0011 hoje
descreve o código, e desfazê-lo colocaria a documentação em desacordo com a `develop` para salvar
uma formalidade. O que ele faz é devolver o rastro: o que mudou, por quê, e o que ficou velho nos
vizinhos.

## Decisão

1. **A tradução mora em `app/api/error_translation.py`, fora de `app/api/routes/`.** É borda HTTP,
   então continua obedecendo a separação do ADR 0011 — serviço e gateway seguem sem conhecer status.
   O que mudou é que ela deixou de ser *da rota* para ser *compartilhada*: uma lista de tradução por
   módulo de rota seriam duas listas para manter em sincronia, e a próxima nasceria copiando a
   primeira.

2. **A busca no mapa percorre o MRO e para no ancestral mais próximo que estiver mapeado.** O
   `except` por classe do arranjo antigo já fazia isso sem dizer, porque `except` casa subclasse: a
   promessa do item 3 original do 0011, de que qualquer subclasse não mapeada cairia no `500`, nunca
   foi verdadeira. A extração tornou a regra uniforme e explícita, e ela é a razão de
   `FeatureStoreTimeoutError` continuar dando `504` sendo subclasse de `FeatureStoreUnavailableError`.

3. **O `detail` é texto fixo que mora no mapa, junto do status.** Antes era escrito na rota. O
   motivo do ADR [0009](0009-pii-em-log-por-revisao.md) não mudou — mensagem de exceção nunca entra
   no corpo —, mudou o endereço.

## O que envelheceu nos vizinhos

Nenhum dos dois é reescrito por este ADR. O que segue é a errata:

**ADR 0011.** O texto em vigor já reflete a extração, e foi emendado no lugar. Ficam registradas as
três mudanças de decisão, que o `git log` guardava sozinho: o item 3 deixou de prometer `500` para
toda subclasse e passou a descrever a herança por MRO; o item 4 mudou o `detail` da rota para o
mapa; e a abertura da Decisão deixou de dizer que a rota é o único lugar que conhece status HTTP.

**ADR 0014.** Dois pontos descrevem o arranjo anterior e não foram tocados:

- O item 2 diz que `SnapshotIdentityMismatchError` é "traduzido em `502` **pela rota**". O status é
  o mesmo; quem traduz é `translate_domain_errors`.
- O item 5 diz que a recusa de identidade do snapshot "é a única que pode significar dado de uma
  clínica chegando a outra". **Deixou de ser**: `AggregateIdentityMismatchError` cobre o agregado de
  propensão, é a mesma família, e o ADR 0011 item 7 e o
  [`../arquitetura/02-multi-tenancy.md`](../arquitetura/02-multi-tenancy.md) já as tratam como duas
  guardas irmãs. A justificativa de logar a recusa continua valendo para as duas; o que caiu foi a
  exclusividade.
- Ainda no item 5, a menção a "o `detail` é texto fixo escrito **na rota**" tem o mesmo desvio do
  item 2. O argumento que ela sustenta — nomear campo no `detail` manda o chamador depurar o campo
  errado — não depende de onde o texto mora, e sobrevive intacto.

## Alternativas consideradas

- **Não escrever nada, já que o 0011 está correto hoje.** É o estado que a revisão final encontrou.
  Descartada porque apaga a mudança de decisão: quem ler o 0011 daqui a um ano vai supor que a
  tradução sempre morou na borda compartilhada, e a promessa quebrada do `500` para toda subclasse
  não terá deixado rastro nenhum.
- **Reverter a emenda do 0011 e pôr a decisão nova só aqui.** Cumpriria a convenção à risca e
  deixaria o documento mais consultado do assunto descrevendo código que não existe mais, obrigando
  quem lê a montar a versão vigente juntando dois arquivos. Descartada: a convenção existe para
  preservar histórico, não para degradar o documento em vigor.
- **Emendar também o 0014, com um cabeçalho `Atualizado por:`.** Descartada por simetria: seria
  repetir no 0014 o tratamento que este ADR existe para registrar no 0011. A errata acima cumpre a
  função, e o 0014 fica como testemunho do que se decidiu quando se decidiu.

## Consequências

**Positivas:** a mudança volta a ser rastreável fora do `git log`; e as duas afirmações velhas do
0014 ficam nomeadas, em vez de esperar que alguém as descubra batendo o texto contra o código.

**Negativas:** quem consultar o 0014 sem chegar até aqui continua lendo que a recusa do snapshot é a
única guarda de vazamento entre clínicas. A errata reduz o dano, não o elimina — o preço de não
emendar.

**O que obrigaria a revisitar:** um terceiro consumidor do mapa que precise de tradução própria, o
que transformaria `DOMAIN_ERROR_STATUS` em ponto de acoplamento e valeria a discussão de quebrá-lo
por contexto.
