# 8. Pipeline de deploy

O deploy de produção é o `.github/workflows/deploy.yml`: ele constrói a imagem descrita em
[06-containerizacao.md](06-containerizacao.md), publica no GHCR e manda a VPS trocar o container do
serviço. Este documento cobre o lado deste repositório. A VPS em si — o `docker-compose.prod.yml`, o
nginx, o bootstrap, os scripts de `deploy/` e o que fazer quando algo dá errado lá dentro — é do
pipeline do backend, e o runbook fica no `docs/deploy.md` do `luxclin-backend`. Aqui ele só é
citado, não repetido.

## Quando roda

O workflow não escuta push: escuta o **término do CI** (`workflow_run` do workflow `CI`, na `main`) e
só segue quando esse CI terminou com sucesso, foi disparado por push e rodou neste repositório. CI de
pull request, CI que falhou, CI cancelado e CI de fork não publicam nada: o fork fica de fora porque o
checkout levaria o commit dele para o job que tem os segredos de produção.

O cancelado importa porque o CI tem `cancel-in-progress: true` por ref: dois pushes seguidos na `main`
cancelam o CI do primeiro, que termina como `cancelled` e não dispara deploy. Quem publica é o CI do
segundo push, que é a ponta. Nada se perde: o código do primeiro push está contido no segundo.

Do lado do deploy, `concurrency: deploy-production` com `cancel-in-progress: false` garante um deploy
por vez neste repositório, sem interromper o que já está rodando. Entre os três repositórios (backend,
front e ML), quem serializa é o lock do `deploy.sh` na VPS, que espera até 900 segundos por outra
publicação.

## A guarda de ordem

Os CIs terminam fora de ordem, e um *Re-run* traz de volta um commit velho. Sem guarda, um SHA antigo
seria publicado por cima do novo. O primeiro passo depois do checkout confere se o commit ainda é a
ponta da `main`:

- **É a ponta:** publica.
- **É ancestral da ponta e, entre os dois, só mudou o que o push da `main` não leva ao CI:** publica
  também, com um `::notice`. O filtro é o `on.push.paths-ignore` do `ci.yml` **da ponta**, que é o que
  o GitHub aplica. Sem essa regra, um commit que não dispara CI na ponta faria o commit de código
  anterior ser pulado, e a produção ficaria para trás. Hoje o `ci.yml` deste repositório não tem
  `paths-ignore`, então todo push da `main` passa pelo CI, e o ancestral só é publicado se a árvore
  for idêntica à da ponta.
- **Veio código depois:** o job encerra **verde**, com `::warning`, sem tocar na VPS. A publicação fica
  com o commit mais novo.

O passo fica **vermelho**, sem publicar, quando o `git` não consegue comparar os dois commits, quando o
`ci.yml` da ponta usa `paths:` (que a guarda não sabe ler) ou quando o `paths-ignore` não é uma lista de
padrões. Ele lê o YAML com `python3` e PyYAML (`python3-yaml`), que precisam existir no runner.

A consequência prática: **voltar a uma versão velha é commit de revert na `main`**, não *Re-run* de um
deploy antigo. O *Re-run* de um commit que já não é a ponta só encerra verde sem publicar.

## Build e publicação da imagem

Com a guarda aprovando, o job constrói a imagem com `docker/build-push-action` para `linux/amd64` e
publica em:

```text
ghcr.io/gabrielkaring/luxclin-ml-service:<SHA completo do commit>
```

Não há tag `latest`: a VPS só conhece a tag que o `deploy.sh` grava, e cada tag é um commit. O dono vem
escrito em minúsculas porque o GHCR não aceita maiúscula no nome. O login no registry usa o
`github.actor` e o `GITHUB_TOKEN` do job, com `packages: write`. A imagem sai com atestação de
*provenance* (`mode=max`), os LABELs `org.opencontainers.image.source` e
`org.opencontainers.image.revision`, e cache do GitHub Actions no escopo `ml-prod`.

## O `ml.env`

A configuração do container em produção é o `ml.env`, ao lado do `docker-compose.prod.yml` na VPS. O
deploy o **reescreve inteiro** a cada publicação a partir do secret `ML_ENV`, mandado pela entrada
padrão do `ssh` ao `deploy/write-env.sh ml.env` da VPS, para o conteúdo não aparecer na linha de comando
do servidor. Chave que sai do secret sai do arquivo.

O que muda em relação ao `.env.example`:

| Variável | Em produção |
| --- | --- |
| `ML_ENVIRONMENT` | `production`. O padrão é `local`, e em `local` o erro `500` devolve a exceção na resposta. |
| `ML_FEATURE_STORE_URL` | `http://nginx:8080/api/internal/feature-store`: o listener interno do nginx da pilha. A feature store do backend não tem caminho pelo host público. |
| `ML_FEATURE_STORE_TOKEN` | o mesmo `ML_FEATURE_STORE_TOKEN` do `.env` do backend. |
| `ML_SERVICE_TOKEN` | inclui o `ML_SERVICE_TOKEN` do `.env` do backend, que é quem chama o serviço. |
| `ML_SENTRY_DSN` | o DSN do projeto do serviço no Sentry. Vazio, nenhum evento é enviado, pelo ADR [0027](../adr/0027-sentry-no-servico-de-ml.md). |

As demais podem ficar fora: o padrão do `Settings` é o valor de produção. Os valores não moram neste
repositório; a geração e a rotação do `ML_SERVICE_TOKEN` estão no `README.md`.

**Trocar o secret não muda nada sozinho.** O `ml.env` só é reescrito numa publicação, então a troca
vale a partir do próximo deploy: um push na `main` ou um *Re-run* do deploy do commit que é a ponta.
O *Re-run* do deploy de um commit mais antigo cai na guarda de ordem e encerra verde sem publicar,
com o secret novo ainda fora da VPS.

## A troca na VPS

O passo `Publicar` chama, pelo mesmo `ssh`:

```bash
deploy/deploy.sh ml <SHA> --registry-user <github.actor>
```

com o `GITHUB_TOKEN` pela entrada padrão, para o pull do GHCR. O script faz o pull da imagem, grava
`ML_TAG` no `.env` da pilha, recria só o container `ml` e espera o health: de dentro do nginx,
`http://ml:8001/health`, por até 60 segundos. Se o health não vier, ele volta à tag anterior **e** à
config anterior do `ml.env`, recria o container e sai com erro, e o job fica vermelho. Um secret que
quebra o serviço é revertido mesmo quando a imagem é a mesma.

Os códigos de saída e o que fazer com cada um estão no cabeçalho do `deploy/deploy.sh` e no runbook do
backend. As pré-condições da VPS também: o bootstrap ter rodado, porque é dele que vêm a pilha, as
três tags e o `ml.env`, e, de preferência, o backend publicado primeiro, para que a pilha seja a do
commit publicado e não a da cópia do bootstrap.

## A limpeza do GHCR

Depois do deploy verde, o passo `Apagar do GHCR as versões antigas da imagem` apaga as versões
antigas da imagem e mantém as `KEEP: 10` mais novas. É o último passo condicional do job; depois dele
só vem o `Remover a chave`, que roda sempre.

**Conta índice, não versão solta.** Com *provenance* `mode=max`, cada publicação deixa três versões
no pacote: o índice com a tag do SHA e, sem tag, a imagem e a atestação que ele referencia. Contar
versões soltas apagaria a imagem de um índice que ficou, e a tag passaria a apontar para manifesto
inexistente. O passo conta só os índices com tag, guarda os filhos de cada um (lidos do próprio
registry com `docker buildx imagetools inspect --raw`) e apaga o resto, inclusive órfão sem tag de um
*Re-run*.

**O rollback não depende do `KEEP`.** O `deploy.sh` volta à tag que estava no ar, e na publicação
seguinte essa tag é a que acabou de ser publicada, que o passo sempre mantém. O que passa de 1 serve
para voltar à mão a uma versão mais velha.

**Falha fechada.** Listagem recusada, `inspect` recusado, ou a tag recém-publicada fora das 10 mais
novas deixam o passo vermelho **sem apagar nada**. Como o passo só roda depois do deploy verde, um
vermelho aqui não derruba a publicação: ele só avisa que a limpeza não aconteceu. Há uma causa a mais
para o vermelho: a listagem roda minutos depois do push, e o GHCR pode ainda não listar a versão
recém-publicada. O SHA não aparece, o passo cai na mesma guarda e sai vermelho antes de apagar. Não é
deploy ruim, e a próxima publicação faz a limpeza.

**Se der 403.** O passo usa o `GITHUB_TOKEN` do job, e o GHCR só deixa esse token apagar versões se o
repositório tiver papel **Admin** no pacote, em *Package settings → Manage Actions access*. O ajuste é
esse, e não um token pessoal no secret. Não verificado: o pacote criado pelo workflow do próprio
repositório costuma já vir assim, e o 403 ainda não foi visto acontecer aqui.

**Ferramentas do runner.** O passo usa `gh`, `python3` e `docker buildx`, e a guarda da ponta usa o
PyYAML (`python3-yaml`), que lê o `ci.yml` com `import yaml`. Os quatro vêm no `ubuntu-latest`; num runner
self-hosted os quatro precisam estar instalados.

## Secrets e variáveis do repositório

O job roda no ambiente `production` e lê:

| Nome | Tipo | Conteúdo |
| --- | --- | --- |
| `ML_ENV` | secret | o conteúdo inteiro do `ml.env` |
| `DEPLOY_SSH_KEY` | secret | a chave privada do usuário de deploy na VPS |
| `DEPLOY_HOST` | variável | IP ou nome da VPS |
| `DEPLOY_USER` | variável | o usuário de deploy |
| `DEPLOY_PORT` | variável, opcional | porta do SSH; o padrão é 22 |
| `DEPLOY_PATH` | variável | o diretório do `docker-compose.prod.yml` na VPS; vazia, o job para antes de escrever o `ml.env` |
| `DEPLOY_KNOWN_HOSTS` | variável | as linhas de host conhecido da VPS; o SSH roda com `StrictHostKeyChecking yes` |
| `DEPLOY_RUNS_ON` | variável, opcional | o rótulo do runner; vazia, `ubuntu-latest` |

A chave e o `known_hosts` são gravados no diretório temporário do runner, nunca no `~/.ssh` dele, e
apagados no fim do job, mesmo quando ele falha.
