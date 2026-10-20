# 6. Containerização e build reprodutível

## A imagem

`Dockerfile` na raiz, em dois estágios sobre a mesma base: `build`, que instala as dependências, e
`runtime`, que é a imagem publicada. O que vai para produção é só o segundo; o Poetry e o pip ficam
no primeiro e não chegam à imagem final.

**Base fixada por digest.** Os dois `FROM` usam
`docker.io/library/python:3.12.15-slim-trixie@sha256:a6e34c59…`, o digest do índice
multiplataforma. A tag do Docker Hub pode ser republicada com outro conteúdo; o digest não. Os dois
valores são `ARG` (`PYTHON_IMAGE` e `PYTHON_IMAGE_DIGEST`), e atualizar a base é trocar os dois juntos.
O estágio `runtime` grava a base nos LABELs `org.opencontainers.image.base.name` e
`org.opencontainers.image.base.digest`, para a imagem publicada dizer de onde saiu sem que ninguém
precise abrir o `Dockerfile` do commit.

**Estágio `build`.** O Poetry, com versão fixa (`POETRY_VERSION=2.1.1`), é instalado num ambiente
próprio em `/opt/poetry`. As dependências da aplicação vão para outro, `/opt/venv`, criado sem pip.
A versão do Poetry é fixada porque ela é quem interpreta o lockfile: Poetry diferente pode resolver
diferente. Os dois ambientes separados são o que permite levar ao runtime só o segundo.

**Instalação a partir do lockfile.** O `COPY` leva só `pyproject.toml` e `poetry.lock`, e o
`poetry install --only main --no-root` instala as versões exatas registradas no lock. Com o lock
presente, o Poetry aborta se ele estiver defasado em relação ao `pyproject.toml`; sem o lock copiado,
cada build resolveria dependência de novo, e duas imagens do mesmo commit poderiam ter bibliotecas
diferentes. `--only main` deixa de fora o ferramental de qualidade (`ruff`, `mypy`, `pytest`), que
fica no grupo de desenvolvimento. `--no-root` não instala o pacote do próprio serviço: o código entra
como fonte em `/app` e é importado de lá, então o `README.md` que o `pyproject.toml` declara em
`readme` não precisa estar no build.

**Estágio `runtime`.** Recebe `/opt/venv` do estágio anterior e o diretório `app/`, e põe
`/opt/venv/bin` à frente do `PATH`. O pip que vem na imagem oficial é desinstalado: nada se instala
depois do build, e ferramenta de instalação no runtime só serve a quem quiser mudar o container por
dentro. Também não há compilador, nem na base slim.

**Usuário não-root.** A imagem cria `appuser` (uid 1000) e troca para ele antes do `CMD`. Processo
que não precisa de root não roda como root: se alguém escapar do processo, escapa sem privilégio. O
`appuser` não escreve nem em `/app` nem em `/opt/venv`, que ficam com o dono do build.

O `CMD` sobe o Uvicorn na porta 8001, a mesma do `EXPOSE` e do `docker-compose.yml`, e o
`HEALTHCHECK` bate no próprio `/health` nessa porta, a cada 30 segundos.

## O que a troca rendeu

Comparação entre a imagem anterior, de um estágio com Poetry instalado no runtime, e a atual, ambas
do mesmo código. Os dois tamanhos são os do `docker image ls`; a contagem de distribuições e a
presença dos binários saíram de dentro de um container de cada imagem:

| | antes | agora |
| --- | --- | --- |
| tamanho em disco | 397 MB | 224 MB |
| tamanho do conteúdo | 104 MB | 53,2 MB |
| distribuições Python | 63 | 23 |
| `poetry`, `pip`, `pip3` | presentes | ausentes |

Das 40 distribuições que saíram, 39 eram o Poetry, as dependências dele (`dulwich`, `keyring`,
`virtualenv`, `cryptography` e companhia) e o pip, nenhuma importada pelo serviço. A que sobra é o
próprio pacote do serviço, que o `--no-root` deixa de instalar porque o código já está em `/app`.

## O `.dockerignore`

O build só precisa de `pyproject.toml`, `poetry.lock` e `app/`, e o `.dockerignore` deixa o resto fora
do contexto: `.git`, `.github`, `tests`, `docs`, os caches de ferramenta, `README.md` e, principalmente,
`.env` e `.env.*`. Um `.env` local com token de verdade nunca chega ao daemon do Docker, nem por
engano num `COPY . .` futuro.

O `.dockerignore` não exclui o `poetry.lock`, e não deve passar a excluir: isso quebraria o `COPY` e,
se alguém o "consertasse" tirando o lock do `COPY`, devolveria o build à resolução a cada execução, em
silêncio.

## O `docker-compose.yml`

É ambiente de **desenvolvimento**, não de produção. Ele constrói a mesma imagem do `Dockerfile`, monta
`./app` por cima de `/app/app` como somente leitura e sobrescreve o `CMD` com `--reload`, para o código
editado no host recarregar sem rebuild. O `--reload` funciona sem ferramental extra porque o
`watchfiles` vem com o `uvicorn[standard]` das dependências de produção. A montagem é `:ro` de
propósito: o container não tem por que escrever no código-fonte.

```bash
docker compose up --build   # sobe na 8001
docker compose down -v      # derruba
```

O compose de produção não mora neste repositório: a imagem é publicada no GHCR e sobe na VPS pelo
pipeline descrito em [08-pipeline-de-deploy.md](08-pipeline-de-deploy.md).

## O lockfile é regra, não conveniência

`poetry.lock` é versionado. Dependência nova entra no `pyproject.toml` **e** no lock **no mesmo
commit**, e `poetry check --lock` confirma que os dois estão em dia (o CI roda essa verificação).

Esse é o tipo de regra que parece burocracia até o dia em que uma biblioteca publica uma versão
menor com mudança de comportamento e o build de terça-feira deixa de reproduzir o de segunda, sem
que uma linha do repositório tenha mudado. O mesmo padrão já vale nos outros repositórios do
projeto: o backend versiona `composer.lock` e o frontend, `package-lock.json`.

## Como verificar que o lock está sendo usado

Sem cache, o build imprime a linha que fecha o caso:

```bash
docker build --no-cache --progress=plain .
# ...
# [build 5/5] RUN VIRTUAL_ENV=/opt/venv /opt/poetry/bin/poetry install --only main --no-root --no-ansi
# Installing dependencies from lock file
```

`Installing dependencies from lock file` é a prova. Se essa linha sumir, algo quebrou o caminho do
lock, e o build voltou a ser não reprodutível.

## Quando as bibliotecas de ML chegarem

- **O custo fica no estágio `build`.** A instalação depende só de `pyproject.toml` e `poetry.lock`, e
  o `app/` só é copiado no `runtime`: mudança de código não invalida a camada de dependências, e o
  `scikit-learn` não é reinstalado a cada commit.
- **A imagem final cresce na medida das bibliotecas, não do ferramental.** `scikit-learn`, `pandas` e
  `numpy` levam o `/opt/venv` de dezenas para centenas de megabytes, mas nada do que instala chega
  junto.
- **Dependência sem wheel para a plataforma não compila.** A base slim não traz compilador; se uma
  biblioteca precisar de um, ele entra no estágio `build`, e só nele.
