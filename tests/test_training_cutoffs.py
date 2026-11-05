import pytest

from app.services.next_procedure_evaluation import EvaluationIdentityMismatchError
from tests.test_training_dataset import (
    CLINICA_A,
    CORTE_180,
    CORTE_210,
    FEATURE_VERSION,
    HORIZONTE,
    PROC_B,
    PROC_C,
    FonteDeTreinoFalsa,
    lote,
    montar,
    unidade,
)


def test_recusa_unidades_com_horizonte_maior_que_o_conferido_pela_trava_de_vazamento() -> None:
    com_horizonte_maior = lote([unidade([PROC_B])], feature_date=CORTE_180).model_copy(
        update={"horizon_days": HORIZONTE + 185}
    )
    fonte = FonteDeTreinoFalsa({(CLINICA_A, CORTE_180): com_horizonte_maior})

    with pytest.raises(EvaluationIdentityMismatchError):
        montar(fonte, [CORTE_180])


def test_corte_repetido_entra_no_conjunto_uma_vez_so() -> None:
    fonte = FonteDeTreinoFalsa(
        {(CLINICA_A, CORTE_180): lote([unidade([PROC_B])], feature_date=CORTE_180)}
    )

    uma_vez = montar(fonte, [CORTE_180])
    repetido = montar(fonte, [CORTE_180, CORTE_180])

    assert sum(repetido.weights) == pytest.approx(1.0)
    assert repetido.used_cutoffs == [CORTE_180]
    assert repetido.sha256 == uma_vez.sha256


def test_recusa_cortes_usados_com_feature_version_divergentes_sem_escrever_as_versoes() -> None:
    fonte = FonteDeTreinoFalsa(
        {
            (CLINICA_A, CORTE_180): lote([unidade([PROC_B])], feature_date=CORTE_180).model_copy(
                update={"feature_version": "v2-legado"}
            ),
            (CLINICA_A, CORTE_210): lote([unidade([PROC_B])], feature_date=CORTE_210).model_copy(
                update={"feature_version": "v3-atual"}
            ),
        }
    )

    with pytest.raises(EvaluationIdentityMismatchError) as recusa:
        montar(fonte, [CORTE_180, CORTE_210])

    assert "v2-legado" not in str(recusa.value)
    assert "v3-atual" not in str(recusa.value)


def test_conjunto_expoe_a_feature_version_comum_dos_cortes_usados() -> None:
    fonte = FonteDeTreinoFalsa(
        {
            (CLINICA_A, corte): lote([unidade([PROC_B])], feature_date=corte).model_copy(
                update={"feature_version": "v7"}
            )
            for corte in (CORTE_180, CORTE_210)
        }
    )

    conjunto = montar(fonte, [CORTE_180, CORTE_210])

    assert conjunto.feature_version == "v7"


@pytest.mark.parametrize("horizonte", [0, -30], ids=["zero", "negativo"])
def test_recusa_horizonte_que_nao_e_positivo_antes_de_pedir_dado(horizonte: int) -> None:
    fonte = FonteDeTreinoFalsa(
        {(CLINICA_A, CORTE_180): lote([unidade([PROC_B])], feature_date=CORTE_180)}
    )

    with pytest.raises(ValueError, match="horizonte"):
        montar(fonte, [CORTE_180], horizonte=horizonte)

    assert fonte.chamadas == []


def test_corte_suprimido_com_outra_feature_version_nao_recusa_o_conjunto() -> None:
    fonte = FonteDeTreinoFalsa(
        {
            (CLINICA_A, CORTE_180): lote([], feature_date=CORTE_180, suprimido=True).model_copy(
                update={"feature_version": "v2-legado"}
            ),
            (CLINICA_A, CORTE_210): lote([unidade([PROC_C])], feature_date=CORTE_210),
        }
    )

    conjunto = montar(fonte, [CORTE_180, CORTE_210])

    assert conjunto.suppressed_cutoffs == [CORTE_180]
    assert conjunto.feature_version == FEATURE_VERSION
    assert conjunto.labels == [PROC_C]
