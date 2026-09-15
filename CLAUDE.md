# LuxClin ML Service

Microsserviço de **análise preditiva** da LuxClin. Serve os modelos de ML em FastAPI, isolado do
monólito Laravel, com deploy próprio e sem acesso ao banco transacional: os dados chegam pela
feature store / API interna.

Stack: Python 3.11+ (imagem `python:3.12-slim`), FastAPI, Uvicorn, Pydantic v2 e pydantic-settings,
Poetry, Docker, pytest.

## Comandos

```bash
poetry install                                      # dependências (resolve do poetry.lock)
cp .env.example .env                                # variáveis locais
poetry run uvicorn app.main:app --reload --port 8001 # servidor de desenvolvimento
poetry run pytest                                   # suíte
poetry run pytest --cov                             # suíte + cobertura (gate de 85%)
poetry run ruff check . && poetry run ruff format --check .
poetry run mypy                                     # type-check estrito de app/ e tests/
docker compose up --build                           # serviço no container, porta 8001
docker compose down -v                              # derruba
```

`pytest` puro roda rápido e sem cobertura, para iterar. O veredito de cobertura sai do
`pytest --cov`, que é o comando com o gate de 85% e o que o CI deve chamar: colocar `--cov` no
`addopts` faria toda execução parcial (`pytest tests/test_health.py`) reprovar por cobertura baixa.

O Poetry pode não estar instalado no host. Nesse caso rode num container descartável, e diga qual
runner usou ao reportar resultado de suíte:

```bash
docker run --rm -v "$PWD":/w -w /w -e POETRY_CACHE_DIR=/tmp/pc -e HOME=/tmp \
  python:3.12-slim sh -c 'pip install -q poetry==2.1.1 && poetry install && poetry run pytest'
```

A imagem do `docker compose` **não** serve para isso: ela instala com `--only main`, sem o grupo de
desenvolvimento onde o `pytest` vive, e o `.dockerignore` deixa `tests/` fora do contexto de build.

O `poetry.lock` é versionado: ao mexer em dependência, atualize o lock no **mesmo commit** e confira
com `poetry check --lock`, senão o build do container e a máquina do dev divergem.

## Documentação

O **porquê** de cada decisão, com os detalhes, está em
[`docs/arquitetura/`](docs/arquitetura/README.md). Em divergência entre a documentação e o código,
**o código na `develop` vence** e a documentação é corrigida.

| Assunto | Documento |
|---|---|
| Camadas: rota, serviço, gateway, schema | [01-camadas.md](docs/arquitetura/01-camadas.md) |
| Isolamento multi-tenant e o que ele ainda não protege | [02-multi-tenancy.md](docs/arquitetura/02-multi-tenancy.md) |
| Configuração, `Settings` e variáveis `ML_` | [03-configuracao.md](docs/arquitetura/03-configuracao.md) |
| Estratégia de testes e cobertura | [04-testes-pytest.md](docs/arquitetura/04-testes-pytest.md) |
| LGPD: o que nunca entra em log | [05-lgpd-e-logs.md](docs/arquitetura/05-lgpd-e-logs.md) |
| Containerização e build reprodutível | [06-containerizacao.md](docs/arquitetura/06-containerizacao.md) |
| O que o vetor de features carrega, campo por campo | [07-dicionario-de-features.md](docs/arquitetura/07-dicionario-de-features.md) |
| Decisões de arquitetura, todas | [docs/adr/](docs/adr/README.md) |
| Fronteira do serviço: sem banco do Laravel, deploy próprio | [ADR 0001](docs/adr/0001-servico-de-ml-em-repositorio-separado.md) |
| Onde a chamada à feature store pode viver | [ADR 0002](docs/adr/0002-acesso-a-dado-externo-isolado-em-gateway.md) |
| Identidade de um resultado: `model_version`, `feature_version`, `feature_date` | [ADR 0003](docs/adr/0003-reprodutibilidade-de-treino-e-inferencia.md) |
| Validação temporal e proibição de vazamento | [ADR 0004](docs/adr/0004-validacao-temporal-sem-vazamento.md) |
| Os três eixos de identidade na resposta e no log | [ADR 0005](docs/adr/0005-rastreabilidade-de-modelo.md) |
| Métrica de aceite declarada antes do treino | [ADR 0006](docs/adr/0006-metrica-de-aceite-antes-do-treino.md) |
| Por que não há SonarCloud neste serviço | [ADR 0007](docs/adr/0007-sem-analise-estatica-externa.md) |
| Métricas em JSON e o path `/metrics` | [ADR 0008](docs/adr/0008-metricas-em-json-proprio.md) |
| Por que o log não mascara texto | [ADR 0009](docs/adr/0009-pii-em-log-por-revisao.md) |
| Credencial de serviço e o `/health` aberto | [ADR 0010](docs/adr/0010-credencial-de-servico-no-metrics.md) |
| Erro de domínio traduzido em status HTTP | [ADR 0011](docs/adr/0011-erro-de-dominio-para-status-http.md) |
| Data de corte pedida à feature store | [ADR 0012](docs/adr/0012-data-de-corte-como-parametro-de-saida.md) |
| O que qualquer feature tem de respeitar para entrar no vetor | [ADR 0013](docs/adr/0013-contrato-do-vetor-antes-do-conjunto-de-features.md) |
| Identidade do snapshot conferida contra o pedido | [ADR 0014](docs/adr/0014-identidade-conferida-na-resposta-da-fonte.md) |
| Ritual assistido, por dentro | `.claude/docs/dev-workflow.md` (local, fora do versionamento) |

Documento descritivo (`docs/arquitetura/`) só fala de código que **existe**, apontando arquivo real.
Decisão que **precede** o código vira ADR: ADR pode falar do que ainda não foi escrito sem mentir,
documento descritivo não.

## Ritual assistido (trava de review/QA)

Toda tarefa de desenvolvimento não trivial passa por um ritual com trava, aplicada por um **Stop hook**
(`.claude/scripts/dev-gate.sh`). O `.claude/` **não é versionado** neste repositório: comandos, agentes,
scripts e o `dev-workflow.md` vivem na máquina de quem desenvolve. O que segue abaixo é o contrato do
ritual, e vale mesmo para quem não tiver o `.claude/` instalado.

- **Antes da primeira edição de código de produção**, incluindo ao sair do modo plano com plano
  aprovado, **pergunte ao desenvolvedor**, em pt-BR, se a tarefa passa pelo ritual (`/implement`) ou
  não. Plano aprovado **não** inicia o ritual sozinho.
- **Comandos**: `/implement` → `/review` → `/fix` → `/qa` → `/done`.
- **Quebre toda tarefa em checkpoints pequenos.** A lista numerada de checkpoints é apresentada ao
  desenvolvedor e **ele aprova antes de qualquer código ser escrito**. Um checkpoint entrega uma
  coisa coesa, revisável e commitável sozinha.
- **Cada checkpoint para para a revisão visual do diff.** Com `review_pass` e `qa_pass` verdes, o
  agente entrega a **mensagem de commit sugerida** acompanhada de um **resumo de 1 a 2 frases** do que
  aquele checkpoint fez, para o desenvolvedor entender o diff de relance. Então **para e devolve o
  turno**. O próximo checkpoint só começa com o aval explícito dele.
- **Formato da mensagem de commit**, o mesmo dos outros repos LuxClin:
  `tipo(escopo): frase em pt-BR descrevendo o efeito` — minúscula depois dos dois-pontos, sem ponto
  final, escopo em pt-BR (o domínio ou a área tocada). Tipos em uso no projeto: `feat`, `fix`, `test`,
  `refactor`, `docs`, `chore`, `ci`, `security`. A linha de assunto costuma bastar; corpo só quando
  carrega algo que o assunto não carrega (uma decisão não óbvia, um efeito colateral). Sem listar
  arquivo por arquivo, sem recitar CA.
- **Papéis**: o Main Agent implementa **só código de produção**; o `qa-tester` **escreve e roda os
  testes**; o `code-reviewer` revisa (read-only); o **humano revisa o diff e commita cada checkpoint
  na mão**. O agente **nunca roda git**, nem `git add`. Commit não leva `Co-Authored-By` nem rodapé
  de IA. Base: `develop`.
- **Tag de status obrigatória**: enquanto a tarefa estiver ativa (de `/implement` até `/done`), **toda**
  mensagem que devolve o turno ao humano termina com exatamente uma tag, em linha própria:
  - `STATUS: PRONTO` — declara a tarefa concluída. Emitida **só** pelo `/done`, com os dois gates verdes.
  - `STATUS: EM_ANDAMENTO` — qualquer outra parada (pergunta, pedido de commit, pausa no meio).
- As tags são literais, nunca traduzidas. A comunicação com o desenvolvedor é sempre em pt-BR.

## Regras obrigatórias

Estas valem para todo arquivo novo.

**Fronteira de dados.** O serviço **não** acessa o banco transacional do Laravel. Todo dado entra
pela feature store / API interna, endereçada por `ML_FEATURE_STORE_URL`. Driver de banco transacional
no `pyproject.toml` é quebra de fronteira, não detalhe de implementação.

**Multi-tenant.** Toda rota de negócio depende de `require_tenant_id` (`app/core/tenancy.py`, header
`X-Tenant-Id`), e toda consulta à feature store carrega o `tenant_id`. Rota de negócio sem essa
dependência vaza dado entre clínicas. As rotas de processo são a única exceção legítima, hoje
`/health` e `/metrics`: elas devolvem metadados do próprio serviço e nada indexado por clínica.

**Credencial de serviço.** Não confunda com tenant: uma diz de qual clínica é o dado, a outra diz
quem está perguntando. Rota consumida por outro serviço depende de `require_service_token`
(`app/core/security.py`, header `Authorization: Bearer`), que é o caso do `/metrics`. O `/health`
fica aberto porque o `HEALTHCHECK` do container depende dele.

**LGPD.** Nenhum PII (nome, CPF, telefone, e-mail, foto, prontuário) é persistido no repositório,
devolvido em resposta que não precisa dele, ou escrito em log. Corpo de requisição nunca é logado
por inteiro. Identificador interno e `tenant_id` podem ir para o log; dado de paciente não. O
`.gitignore` bloqueia `data/`, `artifacts/`, `mlruns/` e artefatos de modelo.

**Camadas.** Rota (`app/api/routes/`) valida entrada, declara `response_model` e delega. Regra de
aplicação vive em `app/services/`. Schema Pydantic em `app/models/`. Dependência transversal em
`app/core/`, injetada por `Depends`. A camada de serviço **não importa FastAPI**: nada de `Request`
nem `HTTPException` nela, para que seja testável sem HTTP.

**Configuração.** Só por `Settings` (`app/core/config.py`), prefixo `ML_`. Nunca `os.environ`
espalhado pelo código, nunca segredo hardcoded. Variável nova são três passos no mesmo commit:
campo tipado em `Settings`, entrada no `.env.example` e linha na tabela de variáveis do `README.md`.

**Tipagem.** Type hint explícito em toda função. `mypy` estrito; `Any` só com motivo escrito.

**`async` só com I/O assíncrono de verdade.** Função síncrona pesada dentro de rota `async` bloqueia
o event loop.

**Chamada externa sempre com timeout** e tratamento de falha. Sem timeout, uma feature store lenta
derruba o serviço inteiro.

**Testes.** `pytest`. Nome do teste em pt-BR descrevendo o comportamento
(`test_rejeita_requisicao_sem_tenant`), porque é o nome que aparece quando ele falha. Sem comentário
dentro do teste, sem chave de Jira (`LUX-xxx`) e sem rótulo de CA/RN no código: o código sobrevive ao
card. Toda dependência externa é double; a suíte não toca a rede. Quem escreve teste é o `qa-tester`.

**Modelos de ML.** Semente fixa e resultado reproduzível para a mesma entrada, a mesma
`feature_date` e o mesmo `feature_version`. Split sempre temporal, nunca aleatório em dado com
tempo, e nenhuma feature posterior ao alvo. Toda inferência devolve e loga os três eixos de
identidade (`model_version`, `feature_version`, `feature_date`). Nenhum modelo entra sem métrica de
aceite declarada antes do treino e um baseline burro para comparar. Artefato de modelo nunca é
versionado no git. O detalhe de cada uma está nos ADRs 0003 a 0006.

**Idioma.** Código e identificadores em inglês; prosa em pt-BR: docstring, nome de teste, mensagem
de commit, documentação e comunicação com o desenvolvedor.

**Comentário só explica o que o código não consegue dizer.** Nada de comentário narrando a linha
seguinte, e nenhum rastro de delegação (chave de task, CA, review, checkpoint) no fonte. A
rastreabilidade fica no nome da branch e na mensagem de commit.
