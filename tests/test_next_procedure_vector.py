from collections.abc import Sequence
from datetime import date

import pytest

from app.core.config import Settings
from app.services import next_procedure_vector
from app.services.next_procedure_models import TrainedModel
from app.services.next_procedure_service import last_procedure_of

PROC_A = "1aaaaaaa-0000-4000-8000-000000000001"
PROC_B = "2bbbbbbb-0000-4000-8000-000000000002"
PROC_C = "3ccccccc-0000-4000-8000-000000000003"
PROC_FORA_DO_CATALOGO = "4ddddddd-0000-4000-8000-000000000004"
CATALOGO = [PROC_A, PROC_B, PROC_C]
FAIXAS = Settings(_env_file=None).age_bands
COLUNAS_COM_AS_SEIS_FAIXAS_PADRAO = 8 * len(CATALOGO) + 7

Valores = dict[str, float | None]


def valores(
    *,
    idade: float | None = 25.0,
    historico: dict[str, tuple[float, float]] | None = None,
    atendimentos: float = 5.0,
    distintos: float = 2.0,
) -> Valores:
    procedimentos = historico if historico is not None else {PROC_A: (30.0, 2.0)}
    resultado: Valores = {
        "age_band_years": idade,
        "appointments_count_lifetime": atendimentos,
        "distinct_procedures_lifetime": distintos,
    }
    for procedimento, (dias_desde, contagem) in procedimentos.items():
        resultado[f"procedure_{procedimento}_days_since_last"] = dias_desde
        resultado[f"procedure_{procedimento}_count_lifetime"] = contagem
    return resultado


class EstimadorQueGuardaOsVetores:
    """Dublê do estimador treinado: guarda cada vetor que recebe e devolve probabilidades iguais.

    Não reproduz o modelo real: a probabilidade não depende do vetor, e só o vetor é observado.
    """

    def __init__(self, classes: Sequence[str]) -> None:
        self.classes_ = list(classes)
        self.vetores: list[list[float]] = []

    def predict_proba(self, linhas: list[list[float]]) -> list[list[float]]:
        self.vetores.extend(linhas)
        return [[1.0 / len(self.classes_)] * len(self.classes_) for _ in linhas]


def modelo_com(estimador: EstimadorQueGuardaOsVetores) -> TrainedModel:
    return TrainedModel(
        model_version="trained-next-procedure-0.4.0+00000000",
        model_sha256="0" * 64,
        feature_version="v3",
        feature_date=date(2026, 4, 18),
        catalog=tuple(CATALOGO),
        classes=tuple(estimador.classes_),
        training_units=300,
        estimator=estimador,
    )


def colunas_ligadas(vetor: list[float]) -> set[str]:
    nomes = next_procedure_vector.feature_column_names(CATALOGO, age_bands=FAIXAS)
    assert len(vetor) == len(nomes)
    assert set(vetor) <= {0.0, 1.0}
    return {nome for nome, valor in zip(nomes, vetor, strict=True) if valor == 1.0}


@pytest.mark.parametrize(
    ("faixa", "ultimo", "ligadas"),
    [
        (
            "25-34",
            PROC_B,
            {
                "age_band=25-34",
                f"last_procedure={PROC_B}",
                f"age_band=25-34&last_procedure={PROC_B}",
            },
        ),
        (
            None,
            PROC_C,
            {"age_band=none", f"last_procedure={PROC_C}", f"age_band=none&last_procedure={PROC_C}"},
        ),
        ("65+", PROC_FORA_DO_CATALOGO, {"age_band=65+"}),
    ],
    ids=["faixa_e_ultimo_do_catalogo", "sem_idade", "ultimo_fora_do_catalogo"],
)
def test_vetor_liga_so_a_faixa_o_ultimo_e_a_interacao_nas_colunas_de_mesmo_nome(
    faixa: str | None, ultimo: str, ligadas: set[str]
) -> None:
    vetor = next_procedure_vector.feature_vector(
        age_band=faixa, last_procedure_id=ultimo, catalog=CATALOGO, age_bands=FAIXAS
    )

    assert len(vetor) == COLUNAS_COM_AS_SEIS_FAIXAS_PADRAO
    assert colunas_ligadas(vetor) == ligadas


@pytest.mark.parametrize(
    ("snapshot", "faixa"),
    [
        (valores(historico={PROC_B: (10.0, 1.0), PROC_C: (90.0, 4.0)}), "25-34"),
        (
            valores(
                historico={PROC_B: (10.0, 7.0), PROC_C: (300.0, 1.0)},
                atendimentos=40.0,
                distintos=9.0,
            ),
            "25-34",
        ),
        (
            {
                **valores(historico={PROC_B: (10.0, 1.0)}),
                "revenue_365d": 4321.5,
                "appointments_count_365d": 3.0,
            },
            "25-34",
        ),
        (valores(idade=None, historico={PROC_B: (10.0, 1.0), PROC_A: (200.0, 2.0)}), None),
    ],
    ids=[
        "historico_base",
        "outras_contagens_dias_e_volumes",
        "chaves_fora_da_lista_fechada",
        "sem_idade",
    ],
)
def test_vetor_do_snapshot_e_o_da_transicao_e_so_le_a_faixa_e_o_ultimo_procedimento(
    snapshot: Valores, faixa: str | None
) -> None:
    da_transicao = next_procedure_vector.feature_vector(
        age_band=faixa, last_procedure_id=PROC_B, catalog=CATALOGO, age_bands=FAIXAS
    )
    estimador = EstimadorQueGuardaOsVetores(CATALOGO)
    ultimo = last_procedure_of(snapshot)
    assert ultimo is not None

    modelo_com(estimador).ranking_after(snapshot, FAIXAS, ultimo)

    assert estimador.vetores == [da_transicao]
