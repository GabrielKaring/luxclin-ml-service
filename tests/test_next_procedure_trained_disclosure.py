import json
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sklearn.linear_model import LogisticRegression

from app.api.dependencies import get_feature_store_gateway
from app.core.config import Settings, get_settings
from app.main import create_app
from app.models.next_procedure import PatientNextProcedure, ProcedureTransition
from app.services.next_procedure_models import TrainedModel
from app.services.next_procedure_service import ProcedureHistory
from app.services.next_procedure_vector import feature_column_names
from tests.conftest import CapturaDeLogger
from tests.test_next_procedure_trained_route import (
    FAIXA,
    SERVICE_TOKEN,
    VALORES_DA_PACIENTE_A,
    FonteDoPacienteFalsa,
    agregado,
    do_paciente,
    ordem_do_modelo,
    snapshot_de,
    transicao,
    treinar_clinicas,
)
from tests.test_training_dataset import CLINICA_A, PROC_A, PROC_B, PROC_C, T

PROC_NUNCA_ROTULO_1 = "7aaaaaaa-0000-4000-8000-000000000007"
PROC_NUNCA_ROTULO_2 = "8aaaaaaa-0000-4000-8000-000000000008"


def restrita(item: ProcedureTransition, min_age: int | None) -> ProcedureTransition:
    return item.model_copy(update={"min_age": min_age})


@pytest.fixture(scope="module")
def artefatos_treinados(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return treinar_clinicas(tmp_path_factory.mktemp("artefatos"))


@pytest.fixture
def diretorio_de_modelos(artefatos_treinados: Path, tmp_path: Path) -> Path:
    destino = tmp_path / "modelos"
    shutil.copytree(artefatos_treinados, destino)
    return destino


@pytest.fixture
def subir_com_trained(
    monkeypatch: pytest.MonkeyPatch, loggers_uvicorn_restaurados: None, diretorio_de_modelos: Path
) -> Iterator[Callable[..., FastAPI]]:
    def _subir(fonte: FonteDoPacienteFalsa, *, filtro_clinico: bool = False) -> FastAPI:
        monkeypatch.setenv("ML_SERVICE_TOKEN", SERVICE_TOKEN)
        monkeypatch.setenv("ML_NEXT_PROCEDURE_SERVED_MODEL", "trained")
        monkeypatch.setenv("ML_NEXT_PROCEDURE_MODEL_DIR", str(diretorio_de_modelos))
        monkeypatch.setenv("ML_PROPENSITY_CLINICAL_FILTER_ENABLED", str(filtro_clinico).lower())
        get_settings.cache_clear()
        app = create_app()
        app.dependency_overrides[get_feature_store_gateway] = lambda: fonte
        return app

    yield _subir

    get_settings.cache_clear()


def servidas(app: FastAPI) -> list[tuple[str, str | None]]:
    with TestClient(app) as cliente:
        resposta = do_paciente(cliente, CLINICA_A)
    assert resposta.status_code == 200
    corpo = PatientNextProcedure.model_validate(resposta.json())
    return [(item.procedure_id, item.age_band) for item in corpo.suggestions]


def test_com_trained_e_filtro_clinico_o_par_do_geral_tambem_e_barrado_pela_idade(
    subir_com_trained: Callable[..., FastAPI], diretorio_de_modelos: Path
) -> None:
    ordem = ordem_do_modelo(diretorio_de_modelos, CLINICA_A, VALORES_DA_PACIENTE_A)
    so_a_partir_de_35, sem_restricao_declarada, livre, a_partir_de_18 = (
        item for item, _ in ordem[:4]
    )
    fonte = FonteDoPacienteFalsa(
        {CLINICA_A: snapshot_de(CLINICA_A, VALORES_DA_PACIENTE_A)},
        {
            (CLINICA_A, PROC_A, FAIXA): agregado(
                CLINICA_A,
                PROC_A,
                FAIXA,
                [
                    restrita(transicao(so_a_partir_de_35, 30), 35),
                    restrita(transicao(livre, 30), 0),
                ],
                cohort_size=50,
            ),
            (CLINICA_A, PROC_A, None): agregado(
                CLINICA_A,
                PROC_A,
                None,
                [
                    restrita(transicao(so_a_partir_de_35, 90), 35),
                    restrita(transicao(sem_restricao_declarada, 90), None),
                    restrita(transicao(a_partir_de_18, 90), 18),
                ],
                cohort_size=200,
            ),
        },
    )

    assert servidas(subir_com_trained(fonte, filtro_clinico=True)) == [
        (livre, FAIXA),
        (a_partir_de_18, None),
    ]


@pytest.mark.parametrize(
    ("coorte_do_geral", "geral_entra"),
    [(59, False), (60, True)],
    ids=["diferenca_abaixo_do_piso_nao_completa", "diferenca_no_piso_completa"],
)
def test_com_trained_o_geral_so_completa_a_faixa_quando_a_diferenca_das_coortes_alcanca_o_piso(
    subir_com_trained: Callable[..., FastAPI],
    diretorio_de_modelos: Path,
    coorte_do_geral: int,
    geral_entra: bool,
) -> None:
    ordem = ordem_do_modelo(diretorio_de_modelos, CLINICA_A, VALORES_DA_PACIENTE_A)
    so_no_geral, na_faixa = (item for item, _ in ordem[:2])
    fonte = FonteDoPacienteFalsa(
        {CLINICA_A: snapshot_de(CLINICA_A, VALORES_DA_PACIENTE_A)},
        {
            (CLINICA_A, PROC_A, FAIXA): agregado(
                CLINICA_A, PROC_A, FAIXA, [transicao(na_faixa, 20)], cohort_size=50
            ),
            (CLINICA_A, PROC_A, None): agregado(
                CLINICA_A,
                PROC_A,
                None,
                [transicao(so_no_geral, 40), transicao(na_faixa, 40)],
                cohort_size=coorte_do_geral,
            ),
        },
    )

    esperado = [(so_no_geral, None), (na_faixa, FAIXA)] if geral_entra else [(na_faixa, FAIXA)]
    assert servidas(subir_com_trained(fonte)) == esperado


def test_procedimento_do_catalogo_que_nunca_foi_rotulo_vai_para_o_fim_com_probabilidade_zero() -> (
    None
):
    catalogo = (PROC_A, PROC_B, PROC_NUNCA_ROTULO_2, PROC_C, PROC_NUNCA_ROTULO_1)
    faixas = Settings(_env_file=None).age_bands
    colunas = len(feature_column_names(catalogo, age_bands=faixas))
    estimador = LogisticRegression().fit(
        [[0.0] * colunas, [1.0] * colunas, [0.5] * colunas], [PROC_A, PROC_B, PROC_C]
    )
    modelo = TrainedModel(
        model_version="trained-next-procedure-0.4.0+00000000",
        model_sha256="0" * 64,
        feature_version="v3",
        feature_date=T,
        catalog=catalogo,
        classes=tuple(str(item) for item in estimador.classes_),
        training_units=300,
        estimator=estimador,
    )

    ultimo = ProcedureHistory(procedure_id=PROC_A, raw_days_since=10.0, count=1.0)

    ranking = modelo.ranking_after({}, faixas, ultimo)

    assert sorted(item for item, _ in ranking) == sorted(catalogo)
    assert ranking[-2:] == [(PROC_NUNCA_ROTULO_1, 0.0), (PROC_NUNCA_ROTULO_2, 0.0)]
    assert sum(probabilidade for _, probabilidade in ranking[:3]) == pytest.approx(1.0)


def test_com_trained_valor_descartado_do_historico_gera_um_so_aviso_por_requisicao(
    subir_com_trained: Callable[..., FastAPI],
    fabrica_logger_json_capturado: CapturaDeLogger,
) -> None:
    valores_com_descarte = {
        **VALORES_DA_PACIENTE_A,
        f"procedure_{PROC_B}_days_since_last": -1.0,
    }
    fonte = FonteDoPacienteFalsa({CLINICA_A: snapshot_de(CLINICA_A, valores_com_descarte)})
    app = subir_com_trained(fonte)
    _, stream = fabrica_logger_json_capturado("app.services.next_procedure_service")

    with TestClient(app) as cliente:
        resposta = do_paciente(cliente, CLINICA_A)

    assert resposta.status_code == 200
    assert resposta.json()["model_version"].startswith("trained-next-procedure-0.4.0+")
    linhas = [json.loads(linha) for linha in stream.getvalue().splitlines() if linha]
    assert [linha["level"] for linha in linhas if "fora da faixa" in linha["message"]] == [
        "WARNING"
    ]


def test_com_trained_idade_implausivel_gera_um_so_aviso_por_requisicao(
    subir_com_trained: Callable[..., FastAPI],
    fabrica_logger_json_capturado: CapturaDeLogger,
) -> None:
    valores_com_idade_implausivel = {**VALORES_DA_PACIENTE_A, "age_band_years": 500.0}
    fonte = FonteDoPacienteFalsa({CLINICA_A: snapshot_de(CLINICA_A, valores_com_idade_implausivel)})
    app = subir_com_trained(fonte)
    _, stream = fabrica_logger_json_capturado("app.services.cohort")

    with TestClient(app) as cliente:
        resposta = do_paciente(cliente, CLINICA_A)

    assert resposta.status_code == 200
    assert resposta.json()["model_version"].startswith("trained-next-procedure-0.4.0+")
    linhas = [json.loads(linha) for linha in stream.getvalue().splitlines() if linha]
    assert [
        linha["level"]
        for linha in linhas
        if "age_band_years fora da faixa possível" in linha["message"]
    ] == ["WARNING"]
