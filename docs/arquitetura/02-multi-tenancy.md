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

## O que isso ainda não protege

Sendo honesto sobre o estado atual: a garantia é **estrutural**, não aplicada. Não existe hoje
nenhuma rota de negócio no serviço. As duas rotas que existem, `/health`
(`app/api/routes/health.py`) e `/metrics` (`app/api/routes/metrics.py`), legitimamente **não**
exigem tenant: ambas falam do processo, devolvendo status, nome, versão, ambiente e tempo de
vida, e nada mais. Um health check que exigisse credencial de clínica não
serviria para o orquestrador verificar se o container subiu.

Ou seja, `require_tenant_id` está escrito e testado, mas ainda não guarda nenhuma porta. A primeira
história que criar rota de negócio precisa tratar isso como critério de aceite explícito, e não
supor que o isolamento já está garantido porque a função existe.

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
perguntando". Rota de negócio vai precisar responder às duas.

## O que já está coberto por teste

`tests/test_tenancy.py` monta um app mínimo com uma rota protegida e cobre os dois caminhos:
requisição sem o header devolve `400`, e requisição com o header devolve `200` ecoando o
`tenant_id` recebido. O teste não usa a aplicação real de propósito: ele exercita a dependência
isoladamente, então continua válido independentemente de quais rotas existam.

## O que ainda precisa ser resolvido quando houver dado

Três coisas que a dependência sozinha não resolve, e que pertencem à história que trouxer a
primeira consulta de dado:

1. **Propagação.** O `tenant_id` recebido precisa viajar até a consulta à feature store. Uma
   requisição que passa pela dependência e depois busca dado sem filtrar por clínica cumpre o
   contrato do header e vaza mesmo assim.
2. **Autenticidade.** Hoje o header é aceito como veio. Um header que qualquer cliente pode
   inventar não é autorização, é convenção. A autenticação entre Laravel e este serviço é assunto
   próprio e ainda não existe no código de nenhum dos dois lados.
3. **Separação no treino.** Modelo treinado com dado de várias clínicas exige decisão explícita
   sobre o que é agregado legítimo e o que é vazamento entre tenants.
