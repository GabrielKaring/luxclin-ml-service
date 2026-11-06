import inspect
from datetime import date
from types import MappingProxyType

import pytest
from fastapi import FastAPI, Request

from app.api.dependencies import get_next_procedure_model
from app.services.next_procedure_models import (
    RULE_MODEL,
    NextProcedureModel,
    NextProcedureModels,
    TrainedModel,
)
from tests.test_training_dataset import CLINICA_A, CLINICA_B

MODELO_DA_CLINICA_A = TrainedModel(
    model_version="trained-next-procedure-0.4.0+00000000",
    model_sha256="0" * 64,
    feature_version="v3",
    feature_date=date(2026, 4, 18),
    catalog=("proc-a",),
    classes=("proc-a",),
    training_units=300,
    estimator=None,
)


def requisicao_com_registro() -> Request:
    app = FastAPI()
    app.state.next_procedure_models = NextProcedureModels(
        trained=MappingProxyType({CLINICA_A: MODELO_DA_CLINICA_A})
    )
    return Request({"type": "http", "app": app})


def test_dependencia_do_modelo_nao_e_corrotina() -> None:
    assert not inspect.iscoroutinefunction(get_next_procedure_model)


@pytest.mark.parametrize(
    ("tenant_id", "esperado"),
    [(CLINICA_A, MODELO_DA_CLINICA_A), (CLINICA_B, RULE_MODEL)],
    ids=["clinica_com_artefato_recebe_o_proprio_modelo", "clinica_sem_artefato_recebe_a_regra"],
)
def test_dependencia_chamada_direto_entrega_o_modelo_do_registro(
    tenant_id: str, esperado: NextProcedureModel
) -> None:
    entregue: object = get_next_procedure_model(requisicao_com_registro(), tenant_id)

    assert entregue is esperado
