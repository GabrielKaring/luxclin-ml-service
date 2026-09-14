# 1. Camadas: rota, serviço, schema

## O problema que o padrão resolve

Sem camadas, a regra de negócio se espalha: validação misturada com decisão, chamada HTTP no meio
do cálculo, e um modelo de predição que só roda se houver um servidor web em pé. O resultado é
código que só se testa subindo a aplicação inteira, e que ninguém consegue alterar com segurança.

O serviço separa quatro responsabilidades:

```
Requisição HTTP
   │
   ▼
Rota (app/api/routes/)      ← valida entrada, declara response_model, delega
   │
   ▼
Serviço (app/services/)     ← TODA a regra de aplicação

Schema (app/models/)        ← contrato do dado, usado pela rota e pelo serviço
Transversal (app/core/)     ← configuração, tenancy, credencial, log, contexto e erro
```

As duas primeiras são um fluxo: a requisição entra pela rota e desce para o serviço. As duas de
baixo não são estágio, são apoio: o schema é o contrato que rota e serviço compartilham, e o
transversal serve a todas as rotas.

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

Nenhum serviço sinaliza erro hoje, então não existe exceção de domínio no repositório. O que existe
é a rede embaixo de tudo: o `ErrorHandlingMiddleware` (`app/core/errors.py`) transforma qualquer
exceção que escape numa resposta `500` genérica. Ele não sabe nada de domínio, e não é o lugar de
traduzir regra em status. O único `HTTPException` do código está em `app/core/tenancy.py`, que é
borda e não camada de serviço. Quando a primeira regra precisar
recusar algo, a decisão de como traduzir erro de domínio em status HTTP vira ADR antes de virar
código: `HTTPException` dentro do serviço amarraria a regra ao transporte e desfaria o que esta
seção garante.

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
dicionário de retorno não escape para o cliente. Num serviço que vai passar a lidar com dado de
paciente, essa é uma barreira de vazamento, não um detalhe de estilo.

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

## Onde entra o acesso a dado externo

Hoje o serviço não busca dado em lugar nenhum: as duas rotas, `/health` e `/metrics`, devolvem
metadados do próprio processo. Não existe cliente HTTP, nem chamada à feature store, nem camada de
acesso a dado.

O ADR [`0002`](../adr/0002-acesso-a-dado-externo-isolado-em-gateway.md) decide o que fazer quando ela
existir: uma quinta camada, `app/gateways/`, com contrato em `Protocol`, e serviço sem I/O. **A pasta
não existe hoje**, e por isso não aparece na lista acima: este documento descreve o que existe, e
passa a descrever o gateway no dia em que a primeira história de dado o criar.

## A sequência de uma feature nova

Schema (`app/models/`) → serviço (`app/services/`) → dependência transversal, se precisar
(`app/core/`) → rota (`app/api/routes/`) → registro do router em `app/main.py` → testes.

O registro em `app/main.py` é o passo que mais se esquece, e é o que separa "a função existe" de "a
funcionalidade está no ar": sem o `include_router`, todo teste unitário do serviço passa enquanto o
endpoint devolve 404 em produção.
