# 4. Estratégia de testes

## O que a suíte é hoje

Sessenta e um casos em `tests/`, rodando com `pytest`:

- `tests/test_health.py` cobre o `/health`: status `200` e o corpo com `status`, `service` e
  `version`.
- `tests/test_tenancy.py` cobre `require_tenant_id` nos dois caminhos: `400` sem o header e `200`
  com ele, ecoando o `tenant_id`.
- `tests/test_logging.py` cobre o log estruturado: o registro sem contexto, o campo fora da
  allowlist que não pode aparecer, o `exception` vindo do `exc_info`, o valor não serializável que
  não pode derrubar a linha, a normalização de caixa do `ML_LOG_LEVEL` e a recusa de nível
  inválido, mais a limpeza dos handlers do uvicorn.

- `tests/test_request_context.py` cobre o contexto da requisição: o eco do `X-Request-Id`, a geração
  quando ele falta, o descarte do valor fora do formato aceito, o mesmo para o `tenant_id`, a
  precedência de um `extra=` explícito sobre o filtro, o passthrough de scope que não é HTTP e o
  reset no caminho de exceção.

- `tests/test_metrics.py` cobre o `/metrics`: os metadados vindos do `Settings`, o corpo com os
  quatro campos e nada além deles, o `uptime_seconds` crescente e a resposta `200` sem header de
  tenant, sempre com a credencial de serviço presente.

- `tests/test_security.py` cobre a credencial de serviço: o `503` sem `ML_SERVICE_TOKEN`
  configurado, o `401` para credencial ausente, esquema errado, token errado e prefixo do token
  correto, o `200` com o token certo e com o esquema em caixa baixa, o `WWW-Authenticate` nas
  respostas `401`, o token que não pode aparecer no log e o aviso emitido na subida.

- `tests/test_errors.py` cobre o erro não tratado: o `500` ecoando o `request_id` do cliente, o campo
  `error` presente em `local` e ausente fora dele, a mensagem da exceção que não pode aparecer no
  corpo em produção e a linha de log com `request_id` e `exception` do mesmo id.

O `tests/conftest.py` guarda o que os arquivos compartilham: a leitura da última linha JSON emitida,
a fábrica de logger capturado e a restauração dos loggers do uvicorn.

Quatro casos carregam mais peso que os outros. O do campo fora da allowlist impede que uma mudança
distraída em `ALLOWED_CONTEXT_FIELDS` transforme o log em vazamento de PII. E o que prova que o
contexto não vaza entre requisições consecutivas é o que separa o log de uma clínica do log de
outra: se ele quebrar, o `tenant_id` de uma aparece na linha da seguinte. O terceiro é o que prova
que o handler montado por `configure_logging` carrega o filtro de contexto: sem ele, apagar uma
linha em `app/core/logging.py` deixaria a suíte inteira verde e o log de produção sairia sem
`request_id`. E o quarto é o que prova que `/health` continua respondendo `200` quando o
`/metrics` responde `503` por falta de token: a assimetria entre as duas rotas é decisão do ADR
[`0010`](../adr/0010-credencial-de-servico-no-metrics.md), e sem esse teste um refactor bem
intencionado uniformiza as duas e derruba o healthcheck do container.

```bash
poetry run pytest         # rápido, sem cobertura, para iterar
poetry run pytest --cov   # com cobertura e o piso de 85%
```

O `--cov` fica fora do `addopts` de propósito: se estivesse lá, rodar um arquivo só
(`pytest tests/test_health.py`) reprovaria por cobertura baixa, e a ferramenta passaria a atrapalhar
justamente o uso mais frequente dela.

## Como os testes são escritos

**Nome em pt-BR descrevendo o comportamento.** `test_rejeita_requisicao_sem_tenant` diz o que
quebrou quando falha; `test_tenancy_1` obriga a abrir o arquivo. O nome é a documentação que
aparece na saída do runner.

**Sem comentário dentro do teste.** Se o teste parece precisar de um comentário, a causa costuma ser
uma de três: o nome está vago (renomeie), o teste cobre mais de um comportamento (divida), ou uma
fixture está críptica (extraia uma variável com nome). A única exceção é a docstring que registra o
limite de um *double*, porque esse limite é invisível no código.

**Sem rastro de task.** Nada de `LUX-119`, `CA 01` ou `RN 03` em nome de teste, comentário ou
docstring. O critério é renumerado, absorvido ou descartado num refinamento, e o comentário vira uma
mentira que nenhum teste pega. O mapeamento entre teste e critério pertence ao PR, não ao repositório.

**Fixture em vez de montagem repetida.** `tests/test_tenancy.py` monta um app mínimo com uma rota
protegida via fixture, em vez de depender da aplicação real. Isso mantém o teste da dependência
válido independentemente de quais rotas o serviço venha a ter.

## O que a suíte se recusa a fazer

**Não toca a rede.** Toda dependência externa é um *double*. Uma suíte que passa porque a máquina do
dev tem um serviço no ar não está verde, está apenas não falsificada. Quando houver chamada externa,
a prova é rodar a suíte com o serviço inalcançável e mostrar o resultado.

**Não testa o framework.** FastAPI valida tipo, aplica `response_model` e resolve dependência. O
projeto testa a *sua* regra, não o motor embaixo dela.

**Não infla.** Cobertura não é placar. A suíte certa é a menor que ainda pega uma regressão real;
cada caso a mais é custo em toda mudança futura do repositório. "Nada a acrescentar" é um resultado
legítimo e esperado quando o checkpoint não introduziu comportamento.

## Cobertura

Medida sobre `app/`, com `branch = true` e piso de 85% (`pyproject.toml`). O modo de ramo existe
porque em código preditivo o *if* é o que decide: cold start, fallback, dado insuficiente. Cobertura
de linha dá 100% num trecho cujo ramo de exceção nunca foi exercitado, que é exatamente o ramo que
quebra em produção.

**Nenhum arquivo** fica fora da medição: não há `omit` configurado. `app/main.py` já é exercitado
pelos testes que sobem o app, e é onde os dois middlewares são registrados, na ordem que faz o
contexto envolver o tratamento de erro, ou seja, o último arquivo que deveria ficar fora da conta
num serviço cujo risco principal é vazamento. O que ele registra mora em `app/core/`: o contexto da
requisição em `middleware.py`, o tratamento de erro em `errors.py`, e o filtro que injeta o contexto
no log em `request_context.py`.

Exclusão existe só no nível de **linha**, pelo `exclude_also` do `pyproject.toml`: `if TYPE_CHECKING:`
e `raise NotImplementedError`, somados aos padrões do coverage (entre eles o `# pragma: no cover`).
O `exclude_also` é deliberado: o `exclude_lines` **substituiria** a lista padrão e desligaria o
`# pragma: no cover` sem avisar ninguém.

## Quem escreve

No ritual assistido deste repositório, quem escreve e roda os testes é o agente de QA; quem
implementa produção não escreve teste. O contrato completo está no `CLAUDE.md`. A consequência
prática para quem lê o histórico: um commit que muda `app/` e `tests/` junto deve ter passado pelos
dois papéis, não por um só.
