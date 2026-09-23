# 1. Camadas: rota, serviço, gateway, schema

## O problema que o padrão resolve

Sem camadas, a regra de negócio se espalha: validação misturada com decisão, chamada HTTP no meio
do cálculo, e um modelo de predição que só roda se houver um servidor web em pé. O resultado é
código que só se testa subindo a aplicação inteira, e que ninguém consegue alterar com segurança.

O serviço separa cinco responsabilidades:

```
Requisição HTTP
   │
   ▼
Rota (app/api/routes/)      ← valida entrada, declara response_model, delega
   │
   ▼
Serviço (app/services/)     ← TODA a regra de aplicação
   │
   ▼
Gateway (app/gateways/)     ← o I/O com a fonte externa, e só ele

Schema (app/models/)        ← contrato do dado, usado por todas as três
Transversal (app/core/)     ← configuração, tenancy, credencial, log, contexto e erro
```

As três primeiras são um fluxo: a requisição entra pela rota, desce para o serviço e, quando precisa
de dado, sai pelo gateway. As duas de baixo não são estágio, são apoio: o schema é o contrato que
elas compartilham, e o transversal serve a todas as rotas.

## Cada camada em detalhe

### Rota, fina sempre

Uma rota faz três coisas: declara o que recebe, declara o `response_model` e chama o serviço.
Nada de `if` de negócio, nada de cálculo.

```python
# app/api/routes/health.py
@router.get("/health", response_model=HealthStatus)
async def health(settings: Settings = Depends(get_settings)) -> HealthStatus:
    return build_health_status(settings)
```

As dependências transversais entram aqui, por `Depends`. É a rota que declara de que contexto ela
precisa, e é por isso que esquecer uma dependência é visível na leitura de um arquivo só.

### Serviço, o dono da regra

Os serviços vivem em `app/services/`. A regra dura: **o serviço não importa FastAPI**. Nada de
`Request`, nada de `HTTPException`, nada de `Depends` dentro dele.

```python
# app/services/health_service.py
def build_health_status(settings: Settings) -> HealthStatus:
```

O motivo é testabilidade, e é verificável: `build_health_status` recebe um `Settings` e devolve um
`HealthStatus`, então dá para exercitá-la sem cliente HTTP, sem servidor e sem event loop.

As exceções de domínio nascem em duas camadas. No gateway vivem as da fonte: `ClientNotFoundError`,
`InvalidIdentifierError`, `FeatureStoreUnavailableError` e `FeatureStoreTimeoutError`; a camada de
serviço as deixa passar sem capturar. Em `app/services/feature_service.py` vivem as da regra que
qualquer consumidor do vetor compartilha, hoje três: `FutureFeatureDateError` e
`FeatureDateNotHonoredError`, quando o corte temporal pedido é impossível ou não foi honrado, e
`SnapshotIdentityMismatchError`, quando o snapshot recebido é de outra clínica ou de outra pessoa.
As da coorte etária, que a propensão e o próximo procedimento compartilham, vivem em
`app/services/cohort.py`: `AggregateIdentityMismatchError` e `UnknownAgeBandError`. Em
`app/services/propensity_service.py` fica só a que é dela, `AgeBandAggregateNotFoundError`, e em
`app/services/next_procedure_service.py` a do próximo procedimento,
`ProcedureSequenceNotFoundError`. A tabela do ADR
[`0011`](../adr/0011-erro-de-dominio-para-status-http.md) tem as seis de serviço listadas antes
dela; esta, que responde `404`, foi decidida no item 2 do ADR
[`0020`](../adr/0020-modelo-de-proximo-procedimento-por-coorte.md). As duas origens saem pela mesma
porta: quem as traduz em status HTTP é `app/api/error_translation.py`, que guarda o mapa do ADR
[`0011`](../adr/0011-erro-de-dominio-para-status-http.md) e o entrega às rotas como o gerenciador de
contexto `translate_domain_errors`. Ele mora fora de `app/api/routes/` porque é compartilhado: uma
lista de tradução por rota são duas listas para manter em sincronia. `HTTPException` dentro do
serviço amarraria a regra ao transporte e desfaria o que esta seção garante, e por isso ele só
aparece na borda: `app/core/tenancy.py`, `app/core/security.py` e `app/api/error_translation.py`.

Embaixo de tudo continua a rede: o `ErrorHandlingMiddleware` (`app/core/errors.py`) transforma
qualquer exceção que escape numa resposta `500` genérica. Ele não sabe nada de domínio, e não é o
lugar de traduzir regra em status — é o lugar onde cai o que ninguém previu, inclusive a
`FeatureStoreError` base, que de propósito ficou fora do `DOMAIN_ERROR_STATUS`.

Isso vale em dobro para código de modelo: uma função que decide uma predição e também sabe montar
uma resposta 422 é uma função que nenhum notebook, nenhum job e nenhum teste unitário conseguem
reaproveitar.

### Schema, o contrato do dado

`app/models/` guarda os schemas Pydantic. Eles descrevem o formato e as restrições do dado, nunca a
regra de negócio.

```python
# app/models/health.py
class HealthStatus(BaseModel):
    status: str
    service: str
    version: str
    environment: str
```

Declarar `response_model` na rota não é decoração: é o que garante que um campo novo acidental no
dicionário de retorno não escape para o cliente. Num serviço que lida com dado de paciente, essa é
uma barreira de vazamento, não um detalhe de estilo: campo de topo que a feature store devolva a
mais não chega ao chamador, porque só o que está em `FeatureVector` atravessa. A barreira tem um
limite conhecido: `values` é um `dict` aberto, então chave nova vinda da fonte passa junto — o que
contém o risco ali é o tipo do valor, `float | None`, que não carrega texto.

O nome `models/` aqui significa **schema de dado**, não modelo de ML. Artefato de modelo treinado
nunca é versionado: o `.gitignore` bloqueia `*.pkl`, `*.joblib`, `*.h5`, `*.onnx`, `artifacts/` e
`mlruns/`.

### Transversal, o que corta todas as rotas

`app/core/` guarda o que não pertence a nenhum domínio e serve a todos: a configuração
(`config.py`, ver [03-configuracao.md](03-configuracao.md)), o isolamento por clínica
(`tenancy.py`, ver [02-multi-tenancy.md](02-multi-tenancy.md)), o log estruturado
(`logging.py`, ver [05-lgpd-e-logs.md](05-lgpd-e-logs.md)) e o contexto de requisição
(`request_context.py` e `middleware.py`, que dão o `request_id` a cada requisição e o publicam
para o log), o tratamento de erro não previsto (`errors.py`) e a credencial de serviço
(`security.py`, ver [02-multi-tenancy.md](02-multi-tenancy.md)). A fronteira de dados que motiva essa
separação está no ADR [`0001`](../adr/0001-servico-de-ml-em-repositorio-separado.md).

## Gateway, o acesso a dado externo

`app/gateways/` guarda o I/O com a fonte externa, e é o único lugar do repositório que fala com a
feature store. O `httpx` aparece em mais dois lugares, e nenhum deles faz chamada: `app/main.py`
cria o cliente no `lifespan`, e `app/api/dependencies.py` o entrega ao gateway. Hoje a pasta tem um
habitante, `HttpFeatureStoreGateway` (`feature_store.py`), que busca na feature store o snapshot de
um cliente e o agregado de propensão de uma faixa, ou o geral da clínica quando a faixa é omitida,
valida cada resposta contra o schema dela e
converte falha de rede em erro de domínio. A data de corte pedida, quando existe, sai como query
param da chamada; a decisão de recusar data futura não é dele, e sim da camada de serviço, que é
onde a regra mora.

O contrato é um `typing.Protocol`, e ele mora junto de quem consome: `FeatureSource` em
`app/services/feature_service.py`, e `PropensitySource` em `app/services/propensity_service.py`,
que o estende com o agregado de que só a propensão precisa. O gateway os satisfaz por forma, sem
herdar nada, e **o serviço não importa o gateway**: quem escolhe a implementação concreta é
`get_feature_store_gateway` (`app/api/dependencies.py`), o provider único das rotas de negócio. Ele
devolve o gateway concreto, e cada rota o anota com o protocolo que consome: `FeatureSource` na de
features, `PropensitySource` na de propensão. Essa anotação é declaração, não verificação — o
`Depends` é metadado, e o type checker toma o protocolo por verdade. Quem confronta o gateway com o
contrato é a atribuição `_SATISFIES_PROPENSITY_SOURCE` no topo do mesmo arquivo, e é ali que o `mypy`
confere a conformidade. Uma atribuição basta para os dois protocolos, porque `PropensitySource`
estende `FeatureSource`: provar o mais exigente prova o outro. É isso que deixa a regra
testável com um duplo em memória, sem rede.

O cliente HTTP é um só para o processo inteiro, criado no `lifespan` de `app/main.py` e guardado em
`app.state.http_client`: abrir um por requisição pagaria handshake a cada inferência. O teto de
espera, esse sim, é do gateway, aplicado por chamada a partir de `ML_FEATURE_STORE_TIMEOUT_SECONDS`.

O porquê da camada está no ADR
[`0002`](../adr/0002-acesso-a-dado-externo-isolado-em-gateway.md).

## A sequência de uma feature nova

Schema (`app/models/`) → gateway (`app/gateways/`), se precisar de dado externo → serviço
(`app/services/`) → dependência transversal, se precisar (`app/core/`) → rota (`app/api/routes/`) →
registro do router em `app/main.py` → testes.

O registro em `app/main.py` é o passo que mais se esquece, e é o que separa "a função existe" de "a
funcionalidade está no ar": sem o `include_router`, todo teste unitário do serviço passa enquanto o
endpoint devolve 404 em produção.
