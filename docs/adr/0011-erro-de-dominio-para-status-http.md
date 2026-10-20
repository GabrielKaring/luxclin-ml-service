# ADR 0011 — Tradução de erro de domínio em status HTTP

- **Status:** Aceito
- **Data:** 2026-09-14

## Contexto

Até aqui o serviço tinha duas rotas de processo, e nenhuma delas podia recusar nada: `/health`
responde estado e `/metrics` responde metadados. A primeira rota de negócio,
`GET /api/ml/features/{client_id}`, muda isso, porque ela depende de uma fonte externa que pode não
conhecer o cliente, pode demorar, pode estar fora do ar e pode responder algo que não é um snapshot.

[`../arquitetura/01-camadas.md`](../arquitetura/01-camadas.md) já tinha marcado esse momento: a
decisão de como traduzir erro de domínio em status HTTP vira ADR **antes** de virar código. O motivo
é que o mapa não é evidente e vai ser copiado. O segundo endpoint que consumir a feature store vai
olhar o primeiro e repetir o que encontrar, certo ou errado, e a partir daí o critério vira herança
em vez de decisão.

Há um agravante próprio deste serviço. Quem chama é outro serviço, não uma pessoa, e o que ele faz
com a resposta é automático: repetir a chamada, desistir, cair para um caminho alternativo, ou
alarmar. Status errado não confunde um humano que lê a tela, ele faz o Laravel tomar a decisão
errada sem ninguém olhando.

## Decisão

O gateway e a camada de serviço levantam erro de domínio, nenhum dos dois traduz nada, e a tradução
acontece na borda HTTP, fora das duas. O mapa é este:

| Erro de domínio | Origem | Status | Por quê |
|---|---|---|---|
| `InvalidIdentifierError` | gateway | `400` | O pedido está malformado. Repetir igual não adianta. |
| `FutureFeatureDateError` | serviço | `400` | Pediram uma data que ainda não aconteceu. A pergunta é que está errada. |
| `ClientNotFoundError` | gateway | `404` | A fonte respondeu, e a resposta é que esse cliente não existe ali. |
| `FeatureStoreTimeoutError` | gateway | `504` | A fonte não respondeu a tempo. Repetir pode funcionar. |
| `FeatureStoreUnavailableError` | gateway | `502` | A fonte respondeu errado, ou não respondeu. O defeito é dela. |
| `FeatureDateNotHonoredError` | serviço | `502` | A resposta chegou bem formada e ignorou o corte pedido. O defeito é dela. |
| `SnapshotIdentityMismatchError` | serviço | `502` | A resposta é de outra clínica ou de outra pessoa. O defeito é dela, e é o mais grave. |
| `AggregateIdentityMismatchError` | serviço | `502` | O agregado é de outra clínica, de outra faixa, de outra versão, ou posterior ao snapshot. Mesma família da linha acima. |
| `UnknownAgeBandError` | serviço | `400` | Pediram uma faixa que o serviço não configurou. A pergunta é que está errada. |
| `AgeBandAggregateNotFoundError` | serviço | `404` | A fonte respondeu, e a resposta é que essa clínica não tem agregado dessa faixa. |

Decorre daí:

1. **Nunca `503`.** `503` significa "eu, este serviço, estou fora", e mandaria o chamador tirar o ML
   do ar quando o problema é a feature store. A única exceção já existente é o `503` de
   `require_service_token`, que é literalmente sobre este serviço estar sem credencial configurada,
   e não sobre a fonte.
2. **`502` e `504` são separados de propósito.** Colapsar os dois esconde do chamador a diferença
   entre lento e quebrado, que é justamente a diferença entre repetir e desistir.
3. **O que não está no mapa vira `500`, com uma ressalva.** Erro de domínio sem entrada no mapa cai
   no `ErrorHandlingMiddleware` e vira `500` genérico, e é assim que deve ser: `500` é o sinal de que
   alguém criou um caso e esqueceu de decidir o status. A ressalva não é nova, só estava por escrever:
   a redação anterior deste item prometia que **qualquer** subclasse futura sem mapeamento cairia no
   `500`, e isso nunca foi verdade — `except` de Python já casa subclasse, então a rota original, com
   um `except` por classe, já devolvia o status do ancestral. A extração da tradução tornou a regra
   uniforme e explícita: a busca percorre o MRO e para no ancestral mais próximo que estiver no mapa,
   então uma subclasse **de uma classe já mapeada** herda o status dela em vez de cair no `500`. Quem
   criar subclasse de erro mapeado e quiser status próprio precisa registrá-lo aqui e no mapa; quem
   criar um ramo novo continua protegido pelo `500`. A alternativa — casar só o tipo
   exato — foi descartada porque quebraria `FeatureStoreTimeoutError`, que é subclasse de
   `FeatureStoreUnavailableError` e precisa de `504`.
4. **O `detail` é texto fixo, escrito no mapa.** Ele mora no `DOMAIN_ERROR_STATUS` de
   `app/api/error_translation.py`, junto do status, e não na rota. Mensagem de exceção do gateway, do
   `httpx` ou do Pydantic nunca entra no corpo, pelo motivo do ADR
   [0009](0009-pii-em-log-por-revisao.md): ela cita o valor recebido, que descreve uma paciente.
5. **O `detail` não acusa campo.** `InvalidIdentifierError` vale tanto para o `tenant_id` quanto para
   o `client_id`, e nomear um dos dois manda o chamador depurar o campo errado na metade dos casos.
6. **Erro de regra da camada de serviço entra no mesmo mecanismo.** A decisão original falava só do
   gateway, porque na primeira versão da rota só ele podia recusar algo. Quando a data de corte
   entrou, a camada de serviço passou a ter recusas próprias, e elas seguem a mesma costura: erro de
   domínio levantado onde a regra mora, sem `HTTPException`, traduzido na borda. A origem muda o
   diagnóstico, não o mecanismo — por isso a tabela passou a dizer de onde cada erro vem.
7. **Identidade é conferida antes da data, e a recusa é logada.** `SnapshotIdentityMismatchError`
   é `502` pelo mesmo motivo do erro de corte — a resposta chegou inteira e o conteúdo dela viola o
   pedido —, e vem antes dele na ordem das guardas: conferir a data de um documento antes de
   conferir que o documento é da pessoa certa é a ordem invertida da pergunta. Não é `409`, porque
   não há conflito a resolver do lado do chamador, nem `500`, porque o defeito não é deste serviço.
   Ele e o `AggregateIdentityMismatchError` são as traduções que a camada de serviço acompanha de
   linha de log, porque são as que podem significar dado de uma clínica chegando a outra. O gateway
   já loga timeout, falha de transporte, status de erro e corpo fora do contrato, então o `502` de
   fonte indisponível é distinguível; o de corte não honrado é que era o silencioso.
8. **Fonte que ignora um parâmetro é defeito dela, não pedido inválido.** `FeatureDateNotHonoredError`
   é `502` e não `400`: quem pediu pediu certo, e repetir igual vai falhar igual até o outro lado ser
   corrigido. Devolver `400` mandaria o chamador procurar erro no próprio pedido.
9. **Dado insuficiente não é erro.** Histórico abaixo do mínimo responde `200` com
   `insufficient_data` verdadeiro, como manda o ADR
   [0004](0004-validacao-temporal-sem-vazamento.md). Transformar cold start em `404` faria o chamador
   tratar "não tenho base para responder" como "esse cliente não existe", que são coisas diferentes.

## Alternativas consideradas

- **`503` para qualquer falha da fonte.** Descartada pelo item 1: é a mentira mais cara do conjunto,
  porque aponta o alarme para o serviço errado.
- **Um `except FeatureStoreError` genérico devolvendo `502`.** Simples e tentadora, e foi descartada
  porque transformaria identificador malformado em indisponibilidade da fonte: o chamador repetiria
  para sempre uma chamada que nunca vai funcionar.
- **`422` em vez de `400`** para identificador fora de forma. Descartada porque `422` no FastAPI já
  é o status da validação do próprio framework, e usar o mesmo código para uma recusa nossa
  misturaria dois contratos diferentes na mesma resposta.
- **Traduzir na camada de serviço.** Descartada pela regra dura de camadas: serviço que levanta
  `HTTPException` não roda em treino nem em lote, que é o cenário que o ADR
  [0002](0002-acesso-a-dado-externo-isolado-em-gateway.md) protege.

## Consequências

**Positivas:** o chamador consegue decidir sozinho entre repetir, desistir e alarmar; o critério fica
escrito antes do segundo endpoint copiar o primeiro; e `500` passa a significar exatamente uma coisa,
caso não decidido — para ramo de erro novo, com a ressalva de herança do item 3.

**Negativas:** é uma classe de erro por caso decidido, em vez de uma genérica, e cada endpoint
novo paga o custo de mapear as suas; a separação entre `502` e `504` só tem valor se o chamador
realmente tratar os dois de forma diferente, e se o Laravel tratar os dois igual, a distinção vira
trabalho sem retorno até alguém usá-la.
