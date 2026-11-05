# Licenças de terceiros

Este repositório não contém código de terceiros copiado: nada é vendorizado, e não há fonte, imagem,
JavaScript ou CSS de terceiros versionado. O que é de terceiros entra como dependência, instalada pelo
Poetry a partir do [`poetry.lock`](poetry.lock), ou como ferramenta referenciada pelo `Dockerfile` e
pelos workflows do GitHub Actions.

As licenças das dependências diretas do Poetry, do próprio Poetry e das actions são todas permissivas
(MIT, BSD-3-Clause e Apache-2.0), sem nenhuma copyleft. Entre as transitivas há duas sob MPL-2.0, uma
copyleft fraca, descritas em [Dependências transitivas](#dependências-transitivas). A imagem base do
container traz pacotes do Debian, alguns sob licença copyleft como a GPL, que servem só de sistema
operacional do container: o projeto não os modifica nem incorpora o código deles. Com essas ressalvas,
nenhuma licença copyleft afeta o uso do projeto.

## Dependências diretas do Poetry

As dependências declaradas no [`pyproject.toml`](pyproject.toml), com a versão travada no `poetry.lock`.

| Pacote | Grupo | Restrição no `pyproject.toml` | Versão no `poetry.lock` | Licença |
| --- | --- | --- | --- | --- |
| fastapi | runtime | `>=0.115.0,<0.116.0` | 0.115.14 | MIT |
| uvicorn\[standard\] | runtime | `>=0.32.0,<0.33.0` | 0.32.1 | BSD-3-Clause |
| pydantic | runtime | `>=2.9.0,<3.0.0` | 2.13.5 | MIT |
| pydantic-settings | runtime | `>=2.7.0,<3.0.0` | 2.15.0 | MIT |
| httpx | runtime | `>=0.27.0,<0.28.0` | 0.27.2 | BSD-3-Clause |
| pytest | dev | `^8.3.0` | 8.4.2 | MIT |
| ruff | dev | `^0.8.0` | 0.8.6 | MIT |
| mypy | dev | `^1.13.0` | 1.20.2 | MIT |
| pytest-cov | dev | `^6.0.0` | 6.3.0 | MIT |

### Como regenerar a lista

O comando abaixo roda na raiz do repositório, num container descartável `python:3.12-slim` com o
repositório montado só para leitura, e não acrescenta nada ao `poetry.lock`. Os nomes das dependências
diretas vêm do próprio Poetry (`poetry show --top-level`, um grupo de cada vez), e a licença de cada uma
é lida do pacote instalado por `importlib.metadata`: o campo `License-Expression`, depois a primeira linha
de `License`, depois os classifiers de licença.

```bash
docker run --rm -i -v "$PWD":/src:ro -e HOME=/tmp -e PIP_DISABLE_PIP_VERSION_CHECK=1 python:3.12-slim sh -s <<'EOF'
set -e
cp -r /src /tmp/w && cd /tmp/w && rm -rf .venv
pip install -q --root-user-action=ignore poetry==2.1.1
poetry install -q --no-root
for grupo in main dev; do
  poetry run python - "$grupo" $(poetry show --top-level --only "$grupo" --no-ansi | cut -d" " -f1) <<'PY'
import sys
from importlib.metadata import metadata

grupo, *pacotes = sys.argv[1:]
for pacote in pacotes:
    m = metadata(pacote)
    licenca = m.get("License-Expression") or (m.get("License") or "").partition("\n")[0]
    if not licenca:
        classifiers = m.get_all("Classifier") or []
        licenca = ", ".join(c.split(" :: ")[-1] for c in classifiers if c.startswith("License ::"))
    print(f"{grupo}\t{pacote}\t{m['Version']}\t{licenca}")
PY
done
EOF
```

A saída traz uma linha por dependência direta: grupo (`main` é o runtime), pacote, versão instalada e
licença. A fastapi não declara `License-Expression` nem `License`, e a licença dela sai do classifier,
como `MIT License`.

## Dependências transitivas

As dependências transitivas estão no `poetry.lock` e chegam junto com as diretas acima. Quase todas
estão sob MIT, BSD ou Apache-2.0; também aparecem a PSF-2.0 (typing-extensions), que é permissiva, e a
MPL-2.0, nas duas abaixo.

| Pacote | Grupo | Chega por | Versão no `poetry.lock` | Licença |
| --- | --- | --- | --- | --- |
| certifi | runtime | httpx e httpcore | 2026.7.22 | MPL-2.0 |
| pathspec | dev | mypy | 1.1.1 | MPL-2.0 |

A MPL-2.0 é copyleft por arquivo: só obriga a liberar, sob a mesma licença, alterações feitas nos
próprios arquivos do pacote. O projeto usa os dois pacotes como foram publicados, sem alterar nenhum
arquivo deles, e por isso a MPL-2.0 não impõe nada ao código do projeto. O certifi vai para a imagem de
runtime, sem modificação; o pathspec fica só no ambiente de desenvolvimento.

## Fora do Poetry

Ferramentas que o repositório referencia sem versionar o código delas.

| Item | Onde é referenciado | Versão | Licença |
| --- | --- | --- | --- |
| Imagem base `python:3.12.15-slim-trixie` | `Dockerfile`, fixada por digest | 3.12.15 | CPython sob PSF-2.0; os pacotes do Debian sob a licença de cada pacote |
| Poetry | `Dockerfile` (estágio de build) e `.github/workflows/ci.yml` | 2.1.1 | MIT |
| actions/checkout | `.github/workflows/ci.yml` e `.github/workflows/deploy.yml` | v4 | MIT |
| actions/setup-python | `.github/workflows/ci.yml` | v5 | MIT |
| docker/setup-buildx-action | `.github/workflows/deploy.yml` | v3 | Apache-2.0 |
| docker/login-action | `.github/workflows/deploy.yml` | v3 | Apache-2.0 |
| docker/build-push-action | `.github/workflows/deploy.yml` | v6 | Apache-2.0 |

O Poetry não segue para a imagem de runtime: ele fica num ambiente próprio do estágio de build, e só as
dependências do grupo `main` (as diretas de runtime e as transitivas delas) são copiadas para a imagem
final. O grupo `dev` não entra na imagem.
