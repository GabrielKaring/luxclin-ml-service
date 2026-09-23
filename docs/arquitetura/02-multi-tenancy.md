# 2. Isolamento multi-tenant

## O risco que se está evitando

Uma clínica não pode ver dado de outra. Num serviço de predição isso é mais delicado do que numa
API transacional: além da resposta poder devolver dado alheio, um modelo treinado sem separação
aprende o padrão de uma clínica e o entrega, em forma de recomendação, para a concorrente. O
vazamento fica invisível, porque a resposta parece legítima.

## Como funciona hoje

O contrato é um header obrigatório, `X-Tenant-Id`, exigido por uma dependência do FastAPI:

```python
# app/core/tenancy.py
TENANT_HEADER = "X-Tenant-Id"

async def require_tenant_id(
    x_tenant_id: str | None = Header(default=None, alias=TENANT_HEADER),
) -> str:
```

Sem o header, a requisição morre com `400` antes de qualquer regra rodar. Com ele, o `tenant_id`
chega à rota como um valor comum de parâmetro, e a partir daí é dado explícito: quem escreve a
regra não tem como esquecer que ela é por clínica, porque o identificador está na assinatura.

A dependência é declarada por rota, com `Depends(require_tenant_id)`. **Toda rota de negócio
precisa dela.**

## Onde ela guarda a porta hoje

As rotas de negócio do serviço são cinco — `GET /api/ml/features/{client_id}`
(`app/api/routes/features.py`), `GET /api/ml/procedure-propensity/{client_id}` e
`GET /api/ml/procedure-propensity?age_band=` (`app/api/routes/propensity.py`),
`GET /api/ml/next-procedure/{client_id}` e `GET /api/ml/next-procedure?procedure_id=&age_band=`
(`app/api/routes/next_procedure.py`) —, e todas dependem de `require_tenant_id`. O `tenant_id`
validado não para na rota: ele desce para `get_feature_vector` (`app/services/feature_service.py`),
para o serviço de propensão (`app/services/propensity_service.py`) ou para o de próximo
procedimento (`app/services/next_procedure_service.py`) e chega como parâmetro obrigatório ao
`fetch_snapshot`, ao `fetch_age_band_propensity` e ao `fetch_procedure_sequences` do gateway
(`app/gateways/feature_store.py`), que o envia à feature store no header `X-Tenant-Id`. Nem o
identificador do cliente, nem o do procedimento, nem o rótulo da faixa endereçam a consulta
sozinhos, e é isso que impede uma clínica de ler o dado de outra.

A ida tem uma contrapartida na volta, hoje em três guardas irmãs. A camada de serviço confere o
`tenant_id` e o `client_id` que a **fonte** declara no snapshot contra os que foram pedidos
(`require_matching_identity`), o `tenant_id` e a faixa que ela declara no agregado de propensão
(`_require_matching_aggregate`), e o `tenant_id`, o procedimento e a faixa que ela declara nas
sequências de próximo procedimento (`_require_matching_sequences`). As três recusam a resposta com
`502` se divergirem, pelo ADR [`0014`](../adr/0014-identidade-conferida-na-resposta-da-fonte.md).
São as guardas que **detectam** dado de uma clínica chegando a outra, em vez de apenas exigir que o
tenant seja declarado: sem elas, uma fonte que ignore o header, resolva o tenant pelo token ou erre
um `join` entregaria o dado de outra clínica rotulado com a pedida, e nada quebraria.

As rotas de processo, `/health` (`app/api/routes/health.py`) e `/metrics`
(`app/api/routes/metrics.py`), legitimamente **não** exigem tenant: ambas falam do processo,
devolvendo status, nome, versão, ambiente e tempo de vida, e nada mais. Um health check que
exigisse credencial de clínica não serviria para o orquestrador verificar se o container subiu.

## O que isso ainda não protege

A garantia continua **estrutural**, não aplicada: nada no serviço obriga uma rota nova a declarar a
dependência. Rota de negócio que nascer sem `require_tenant_id` vaza dado entre clínicas sem que
nenhum teste existente falhe, e é por isso que a regra é cobrada no review.

`require_tenant_id` não é mais o único código que lê o `X-Tenant-Id`: o `RequestContextMiddleware`
(`app/core/middleware.py`) também lê o header, para que o `tenant_id` apareça no log da requisição.
São papéis diferentes, e a diferença é a que separa observabilidade de autorização. O middleware lê
o valor cru, sem validar, e o publica mesmo numa requisição que a dependência vai rejeitar com
`400`; ele nunca decide nada. **Nenhuma decisão de acesso pode se apoiar nesse valor** — só em
`require_tenant_id`, que é quem valida. É por isso que o acessor do tenant em
`app/core/request_context.py` é privado: sem API pública, não há o que usar errado.

O `/health` e o `/metrics` são as únicas exceções previstas. Qualquer rota nova que não dependa
de `require_tenant_id` deve justificar por escrito por que não depende, no próprio PR.

**Tenant e credencial são controles diferentes, e o `/metrics` mostra a diferença.** Ele não exige
tenant, porque não devolve nada de clínica nenhuma, e exige credencial de serviço
(`require_service_token`, em `app/core/security.py`), porque o que devolve é estado do processo e
não interessa a quem está fora. Uma pergunta é "de qual clínica é este dado"; a outra é "quem está
perguntando". A rota de features responde às duas: `require_service_token` no router, e por isso
antes, e `require_tenant_id` na assinatura.

## O que já está coberto por teste

`tests/test_tenancy.py` monta um app mínimo com uma rota protegida e cobre os dois caminhos:
requisição sem o header devolve `400`, e requisição com o header devolve `200` ecoando o
`tenant_id` recebido. O teste não usa a aplicação real de propósito: ele exercita a dependência
isoladamente, então continua válido independentemente de quais rotas existam.

## O que ainda precisa ser resolvido

Duas coisas que a dependência sozinha não resolve. A primeira delas, a propagação do `tenant_id`
até a consulta, saiu desta lista com a rota de features, e está descrita em "Onde ela guarda a
porta hoje". Restam:

1. **Autenticidade do header.** Quem chama já se autentica: `require_service_token` exige o
   `ML_SERVICE_TOKEN` antes de qualquer rota de negócio. O que não é verificado é a **clínica que
   ele afirma**: o `X-Tenant-Id` é aceito como veio, então um chamador legítimo com a credencial
   certa pode pedir dado de qualquer tenant. Autenticar quem pergunta não é o mesmo que provar de
   quem é o dado, e amarrar os dois é decisão de contrato com o Laravel, ainda não tomada. A
   conferência da clínica declarada pela **fonte**, descrita em "Onde ela guarda a porta hoje", não
   fecha esta lacuna: ela prova de quem a fonte diz que é o dado, não que o chamador tinha direito a
   pedi-lo.
2. **Separação no treino.** Modelo treinado com dado de várias clínicas exige decisão explícita
   sobre o que é agregado legítimo e o que é vazamento entre tenants.
