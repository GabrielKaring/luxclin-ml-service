import hashlib
import json
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import create_app
from tests.test_next_procedure_trained_route import (
    PREFIXO_DO_TREINADO,
    manifest_de,
    treinar_clinicas,
)
from tests.test_training_dataset import CLINICA_A, CLINICA_B

Alteracao = Callable[[Path], None]
SubirComTrained = Callable[[Path], FastAPI]


def sha256_de(conteudo: bytes) -> str:
    return hashlib.sha256(conteudo).hexdigest()


def grava_manifest(diretorio: Path, tenant_id: str, manifest: dict[str, Any]) -> None:
    (diretorio / tenant_id / "manifest.json").write_text(json.dumps(manifest))


def corrompe_o_joblib(diretorio: Path) -> None:
    with (diretorio / CLINICA_A / "model.joblib").open("ab") as arquivo:
        arquivo.write(b"corrompido")


def model_version_de_outro_sha256(diretorio: Path) -> None:
    manifest = manifest_de(diretorio, CLINICA_A)
    sha8 = manifest["model_sha256"][:8]
    outro = "00000000" if sha8 != "00000000" else "ffffffff"
    grava_manifest(diretorio, CLINICA_A, manifest | {"model_version": PREFIXO_DO_TREINADO + outro})


def model_version_de_outro_desenho(diretorio: Path) -> None:
    manifest = manifest_de(diretorio, CLINICA_A)
    grava_manifest(
        diretorio,
        CLINICA_A,
        manifest
        | {"model_version": "trained-next-procedure-0.5.0+" + manifest["model_sha256"][:8]},
    )


def dois_artefatos_com_o_mesmo_model_version(diretorio: Path) -> None:
    modelo = (diretorio / CLINICA_A / "model.joblib").read_bytes()
    manifest = manifest_de(diretorio, CLINICA_A)
    inicio = hashlib.sha256(modelo)
    vistos: dict[str, bytes] = {}
    sufixo = 0
    while True:
        cauda = sufixo.to_bytes(8, "big")
        continuacao = inicio.copy()
        continuacao.update(cauda)
        anterior = vistos.setdefault(continuacao.hexdigest()[:8], cauda)
        if anterior != cauda:
            break
        sufixo += 1
    for tenant_id, final in ((CLINICA_A, anterior), (CLINICA_B, cauda)):
        conteudo = modelo + final
        (diretorio / tenant_id / "model.joblib").write_bytes(conteudo)
        grava_manifest(
            diretorio,
            tenant_id,
            manifest
            | {
                "tenant_id": tenant_id,
                "model_sha256": sha256_de(conteudo),
                "model_version": PREFIXO_DO_TREINADO + sha256_de(conteudo)[:8],
            },
        )


@pytest.fixture(scope="module")
def artefatos_treinados(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return treinar_clinicas(tmp_path_factory.mktemp("artefatos"))


@pytest.fixture
def subir_com_trained(
    monkeypatch: pytest.MonkeyPatch, loggers_uvicorn_restaurados: None
) -> Iterator[SubirComTrained]:
    def _subir(diretorio: Path) -> FastAPI:
        monkeypatch.setenv("ML_NEXT_PROCEDURE_SERVED_MODEL", "trained")
        monkeypatch.setenv("ML_NEXT_PROCEDURE_MODEL_DIR", str(diretorio))
        get_settings.cache_clear()
        return create_app()

    yield _subir

    get_settings.cache_clear()


@pytest.mark.parametrize(
    "alteracao",
    [
        corrompe_o_joblib,
        model_version_de_outro_sha256,
        model_version_de_outro_desenho,
        dois_artefatos_com_o_mesmo_model_version,
    ],
    ids=[
        "sha256_do_joblib_diverge_do_manifest",
        "model_version_nao_bate_com_o_sha256",
        "model_version_de_outro_desenho",
        "colisao_de_model_version_entre_clinicas",
    ],
)
def test_com_trained_artefato_inconsistente_recusa_a_subida(
    subir_com_trained: SubirComTrained,
    artefatos_treinados: Path,
    tmp_path: Path,
    alteracao: Alteracao,
) -> None:
    from app.services.next_procedure_models import InconsistentArtifactError

    diretorio = tmp_path / "modelos"
    shutil.copytree(artefatos_treinados, diretorio)
    alteracao(diretorio)
    app = subir_com_trained(diretorio)

    with pytest.raises(InconsistentArtifactError), TestClient(app):
        pass
