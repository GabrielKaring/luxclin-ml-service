# Imagem fixada por digest (o índice multiplataforma): a tag do Docker Hub pode ser republicada.
ARG PYTHON_IMAGE=docker.io/library/python:3.12.15-slim-trixie
ARG PYTHON_IMAGE_DIGEST=sha256:a6e34c598f2467ed0e9a8d349809fcd8b5c603269512df273a0bb1784edc11b1

FROM ${PYTHON_IMAGE}@${PYTHON_IMAGE_DIGEST} AS build

# A versão do Poetry é fixa porque é ele quem interpreta o lockfile.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    POETRY_VERSION=2.1.1 \
    POETRY_VIRTUALENVS_CREATE=false \
    POETRY_NO_INTERACTION=1

# O Poetry fica num ambiente próprio, e as dependências da aplicação num outro, que é o único que segue
# para o runtime.
RUN python -m venv /opt/poetry \
    && /opt/poetry/bin/pip install "poetry==${POETRY_VERSION}" \
    && python -m venv --without-pip /opt/venv

WORKDIR /src

COPY pyproject.toml poetry.lock ./

RUN VIRTUAL_ENV=/opt/venv /opt/poetry/bin/poetry install --only main --no-root --no-ansi

FROM ${PYTHON_IMAGE}@${PYTHON_IMAGE_DIGEST} AS runtime

ARG PYTHON_IMAGE
ARG PYTHON_IMAGE_DIGEST

LABEL org.opencontainers.image.base.name="${PYTHON_IMAGE}" \
      org.opencontainers.image.base.digest="${PYTHON_IMAGE_DIGEST}"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PATH=/opt/venv/bin:$PATH

# O pip da imagem oficial não serve ao runtime: nada se instala depois do build.
RUN python -m pip uninstall --yes --no-cache-dir --root-user-action=ignore pip \
    && rm -rf /root/.cache

# Segurança: o processo não roda como root.
RUN useradd --create-home --uid 1000 appuser

WORKDIR /app

COPY --from=build /opt/venv /opt/venv
COPY app ./app

USER appuser

EXPOSE 8001

HEALTHCHECK --interval=30s --timeout=3s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8001/health')"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8001"]
