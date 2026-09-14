# 6. Containerização e build reprodutível

## A imagem

`Dockerfile` na raiz, baseado em `python:3.12-slim`. Quatro decisões que valem explicação:

**Poetry com versão fixa** (`POETRY_VERSION=2.1.1`) e `POETRY_VIRTUALENVS_CREATE=false`. A imagem é
descartável e tem um único processo Python, então um virtualenv dentro dela só acrescentaria
indireção. A versão do Poetry é fixada porque ela é quem interpreta o lockfile: Poetry diferente
pode resolver diferente.

**Instalação a partir do lockfile.** O `COPY` leva `pyproject.toml`, `poetry.lock` e `README.md`
antes do `poetry install --only main`. Com o lock presente, o Poetry instala a versão exata
registrada e aborta se o lock estiver defasado em relação ao `pyproject.toml`. Sem o lock copiado,
cada build resolveria dependência de novo e duas imagens construídas no mesmo commit poderiam ter
bibliotecas diferentes. O `README.md` entra no `COPY` porque o `pyproject.toml` o declara no campo
`readme`, e a instalação do pacote raiz falha sem ele.

**`--only main`**: o ferramental de qualidade (`ruff`, `mypy`, `pytest`) fica no grupo de
desenvolvimento e não entra na imagem de produção.

**Usuário não-root.** A imagem cria `appuser` (uid 1000) e troca para ele antes do `CMD`. Processo
que não precisa de root não roda como root: se alguém escapar do processo, escapa sem privilégio.

O `HEALTHCHECK` bate no próprio `/health`, na porta 8001, que é a mesma exposta pelo `EXPOSE` e pelo
`docker-compose.yml`.

## O `docker-compose.yml`

É ambiente de **desenvolvimento**, não de produção. Ele monta `./app` dentro do container como
somente leitura e sobrescreve o `CMD` com `--reload`, para o código editado no host recarregar sem
rebuild. A montagem é `:ro` de propósito: o container não tem por que escrever no código-fonte.

```bash
docker compose up --build   # sobe na 8001
docker compose down -v      # derruba
```

## O lockfile é regra, não conveniência

`poetry.lock` é versionado. Dependência nova entra no `pyproject.toml` **e** no lock **no mesmo
commit**, e `poetry check --lock` confirma que os dois estão em dia.

Esse é o tipo de regra que parece burocracia até o dia em que uma biblioteca publica uma versão
menor com mudança de comportamento e o build de terça-feira deixa de reproduzir o de segunda, sem
que uma linha do repositório tenha mudado. O mesmo padrão já vale nos outros repositórios do
projeto: o backend versiona `composer.lock` e o frontend, `package-lock.json`.

O `.dockerignore` não exclui o `poetry.lock`, e não deve passar a excluir: isso tornaria o `COPY`
inútil e devolveria o build à resolução a cada execução, em silêncio.

## Como verificar que o lock está sendo usado

Sem cache, o build imprime a linha que fecha o caso:

```bash
docker compose build --no-cache --progress=plain
# ...
# RUN poetry install --only main --no-interaction --no-ansi
# Installing dependencies from lock file
```

`Installing dependencies from lock file` é a prova. Se essa linha sumir, algo quebrou o caminho do
lock, e o build voltou a ser não reprodutível.

## Quando as bibliotecas de ML chegarem

Duas consequências previsíveis, para não virarem surpresa:

- **A imagem vai crescer muito.** `scikit-learn`, `pandas` e `numpy` levam a imagem de dezenas para
  centenas de megabytes. Build em múltiplos estágios, separando a instalação do runtime, vira
  discussão real nesse momento, não agora.
- **A ordem do `COPY` passa a importar.** Hoje `COPY app ./app` vem antes do `poetry install`, então
  qualquer mudança em `app/` invalida a camada de dependências. Com dependências leves isso custa
  segundos; com o ecossistema de ML instalado, custa minutos em cada build.
