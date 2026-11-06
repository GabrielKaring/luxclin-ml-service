import json
import logging
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.main import create_app
from app.services.next_procedure_models import (
    RULE_MODEL,
    InconsistentArtifactError,
    load_next_procedure_models,
)
from tests.test_next_procedure_trained_route import manifest_de, treinar_clinicas
from tests.test_training_dataset import CLINICA_A, CLINICA_B

Alteracao = Callable[[Path, Path], dict[str, str]]
SubirComTrained = Callable[[Path, dict[str, str]], FastAPI]


def manifest_ilegivel(diretorio: Path, fora: Path) -> dict[str, str]:
    (diretorio / CLINICA_A / "manifest.json").write_text("{")
    return {}


def feature_date_ilegivel_no_manifest(diretorio: Path, fora: Path) -> dict[str, str]:
    manifest = manifest_de(diretorio, CLINICA_A)
    manifest["feature_date"] = "18/04/2026"
    (diretorio / CLINICA_A / "manifest.json").write_text(json.dumps(manifest))
    return {}


def joblib_ausente(diretorio: Path, fora: Path) -> dict[str, str]:
    (diretorio / CLINICA_A / "model.joblib").unlink()
    return {}


def classes_em_outra_ordem_no_manifest(diretorio: Path, fora: Path) -> dict[str, str]:
    manifest = manifest_de(diretorio, CLINICA_A)
    manifest["classes"] = list(reversed(manifest["classes"]))
    (diretorio / CLINICA_A / "manifest.json").write_text(json.dumps(manifest))
    return {}


def faixas_etarias_diferentes_das_do_treino(diretorio: Path, fora: Path) -> dict[str, str]:
    return {"ML_AGE_BANDS": "18-34,35+"}


def faixas_etarias_com_a_mesma_contagem_e_outros_cortes(
    diretorio: Path, fora: Path
) -> dict[str, str]:
    return {"ML_AGE_BANDS": "18-29,30-39,40-49,50-59,60-69,70+"}


def diretorio_de_modelos_inexistente(diretorio: Path, fora: Path) -> dict[str, str]:
    shutil.rmtree(diretorio)
    return {}


def diretorio_da_clinica_b_por_symlink_para_o_da_clinica_a(
    diretorio: Path, fora: Path
) -> dict[str, str]:
    shutil.rmtree(diretorio / CLINICA_B)
    (diretorio / CLINICA_B).symlink_to(CLINICA_A, target_is_directory=True)
    return {}


def arquivos_da_clinica_b_por_symlink_para_os_da_clinica_a(
    diretorio: Path, fora: Path
) -> dict[str, str]:
    for nome in ("manifest.json", "model.joblib"):
        (diretorio / CLINICA_B / nome).unlink()
        (diretorio / CLINICA_B / nome).symlink_to(Path("..") / CLINICA_A / nome)
    return {}


def diretorio_da_clinica_b_por_symlink_para_fora_do_diretorio_de_modelos(
    diretorio: Path, fora: Path
) -> dict[str, str]:
    fora.mkdir()
    shutil.move(diretorio / CLINICA_B, fora / CLINICA_B)
    (diretorio / CLINICA_B).symlink_to(fora / CLINICA_B, target_is_directory=True)
    return {}


def arquivos_da_clinica_b_por_symlink_para_copia_guardada_no_diretorio_da_clinica_a(
    diretorio: Path, fora: Path
) -> dict[str, str]:
    guardada = diretorio / CLINICA_A / "antigo"
    guardada.mkdir()
    for nome in ("manifest.json", "model.joblib"):
        shutil.move(diretorio / CLINICA_B / nome, guardada / nome)
        (diretorio / CLINICA_B / nome).symlink_to(Path("..") / CLINICA_A / "antigo" / nome)
    return {}


def copia_do_artefato_da_clinica_a_na_clinica_b_com_o_tenant_id_de_b_no_manifest(
    diretorio: Path, fora: Path
) -> dict[str, str]:
    shutil.copyfile(diretorio / CLINICA_A / "model.joblib", diretorio / CLINICA_B / "model.joblib")
    manifest = manifest_de(diretorio, CLINICA_A) | {"tenant_id": CLINICA_B}
    (diretorio / CLINICA_B / "manifest.json").write_text(json.dumps(manifest))
    return {}


def artefato_da_clinica_a_movido_para_o_diretorio_da_clinica_b(
    diretorio: Path, fora: Path
) -> dict[str, str]:
    shutil.rmtree(diretorio / CLINICA_B)
    shutil.move(diretorio / CLINICA_A, diretorio / CLINICA_B)
    return {}


def manifest_sem_tenant_id(diretorio: Path, fora: Path) -> dict[str, str]:
    manifest = manifest_de(diretorio, CLINICA_A)
    manifest.pop("tenant_id", None)
    (diretorio / CLINICA_A / "manifest.json").write_text(json.dumps(manifest))
    return {}


def joblib_por_symlink_para_fora_do_diretorio(diretorio: Path, fora: Path) -> dict[str, str]:
    modelo = diretorio / CLINICA_A / "model.joblib"
    fora.mkdir()
    copia = fora / "model.joblib"
    shutil.copyfile(modelo, copia)
    modelo.unlink()
    modelo.symlink_to(copia)
    return {}


@pytest.fixture(scope="module")
def artefatos_treinados(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return treinar_clinicas(tmp_path_factory.mktemp("artefatos"))


@pytest.fixture
def subir_com_trained(
    monkeypatch: pytest.MonkeyPatch, loggers_uvicorn_restaurados: None
) -> Iterator[SubirComTrained]:
    def _subir(diretorio: Path, ambiente: dict[str, str]) -> FastAPI:
        monkeypatch.setenv("ML_NEXT_PROCEDURE_SERVED_MODEL", "trained")
        monkeypatch.setenv("ML_NEXT_PROCEDURE_MODEL_DIR", str(diretorio))
        for nome, valor in ambiente.items():
            monkeypatch.setenv(nome, valor)
        get_settings.cache_clear()
        return create_app()

    yield _subir

    get_settings.cache_clear()


@pytest.mark.parametrize(
    "alteracao",
    [
        manifest_ilegivel,
        feature_date_ilegivel_no_manifest,
        joblib_ausente,
        classes_em_outra_ordem_no_manifest,
        faixas_etarias_diferentes_das_do_treino,
        faixas_etarias_com_a_mesma_contagem_e_outros_cortes,
        joblib_por_symlink_para_fora_do_diretorio,
        diretorio_de_modelos_inexistente,
        diretorio_da_clinica_b_por_symlink_para_o_da_clinica_a,
        arquivos_da_clinica_b_por_symlink_para_os_da_clinica_a,
        diretorio_da_clinica_b_por_symlink_para_fora_do_diretorio_de_modelos,
        arquivos_da_clinica_b_por_symlink_para_copia_guardada_no_diretorio_da_clinica_a,
        copia_do_artefato_da_clinica_a_na_clinica_b_com_o_tenant_id_de_b_no_manifest,
        artefato_da_clinica_a_movido_para_o_diretorio_da_clinica_b,
        manifest_sem_tenant_id,
    ],
    ids=[
        "manifest_ilegivel",
        "feature_date_do_treino_ilegivel_no_manifest",
        "joblib_ausente_com_manifest_presente",
        "classes_do_estimador_diferentes_das_do_manifest",
        "colunas_do_vetor_das_faixas_configuradas_diferentes_das_do_treino",
        "colunas_do_vetor_com_a_mesma_contagem_e_faixas_de_outros_cortes",
        "joblib_por_symlink_para_fora_do_diretorio_de_modelos",
        "diretorio_de_modelos_inexistente",
        "diretorio_de_uma_clinica_por_symlink_para_o_de_outra",
        "arquivos_de_uma_clinica_por_symlink_para_os_de_outra",
        "diretorio_de_uma_clinica_por_symlink_para_fora_do_diretorio_de_modelos",
        "arquivos_de_uma_clinica_por_symlink_para_artefato_guardado_dentro_de_outra",
        "mesmo_model_sha256_em_duas_clinicas_cada_uma_com_o_proprio_tenant_id",
        "artefato_de_uma_clinica_no_diretorio_de_outra",
        "manifest_sem_tenant_id",
    ],
)
def test_com_trained_artefato_inconsistente_ou_fora_do_diretorio_recusa_a_subida(
    subir_com_trained: SubirComTrained,
    artefatos_treinados: Path,
    tmp_path: Path,
    alteracao: Alteracao,
) -> None:
    diretorio = tmp_path / "modelos"
    shutil.copytree(artefatos_treinados, diretorio)
    ambiente = alteracao(diretorio, tmp_path / "fora")
    app = subir_com_trained(diretorio, ambiente)

    with pytest.raises(InconsistentArtifactError), TestClient(app):
        pass


@pytest.mark.parametrize(
    ("com_artefatos", "clinicas_carregadas"),
    [(False, 0), (True, 2)],
    ids=["diretorio_vazio_serve_a_regra_para_todas", "duas_clinicas_com_artefato"],
)
def test_com_trained_a_subida_registra_quantas_clinicas_carregou(
    artefatos_treinados: Path,
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
    com_artefatos: bool,
    clinicas_carregadas: int,
) -> None:
    diretorio = tmp_path / "modelos"
    if com_artefatos:
        shutil.copytree(artefatos_treinados, diretorio)
    else:
        diretorio.mkdir()
    caplog.set_level(logging.INFO, logger="app.services.next_procedure_models")

    modelos = load_next_procedure_models(
        Settings(
            _env_file=None,
            next_procedure_served_model="trained",
            next_procedure_model_dir=diretorio,
        )
    )

    assert len(modelos.trained) == clinicas_carregadas
    if not com_artefatos:
        assert modelos.model_for(CLINICA_A) is RULE_MODEL
    assert any(
        registro.levelno == logging.INFO
        and f"clinicas={clinicas_carregadas}." in registro.getMessage()
        for registro in caplog.records
        if registro.name == "app.services.next_procedure_models"
    )
