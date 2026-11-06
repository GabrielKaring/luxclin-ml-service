import json
from datetime import timedelta
from pathlib import Path

from app.services.next_procedure_evaluation import evaluate_rule_parity
from app.training.artifact import MANIFEST_FILENAME, MODEL_FILENAME
from tests.test_evaluation_cli import argumentos, executar
from tests.test_evaluation_model_selection import (
    ORDEM_DO_TREINADO,
    fonte_com_tres_faixas,
    gravar_artefato,
    unidades_comparadas,
)
from tests.test_next_procedure_evaluation import (
    CLINICA_A,
    CLINICA_B,
    NENHUM,
    POP,
    SEQ,
    T,
    avaliar,
    clinica_avaliavel,
    fonte_com,
    lote,
    unidade,
)

IDADE_ABAIXO_DE_TODA_FAIXA = 10.0
ACERTOS_IGUAIS_A_97_POR_CENTO_DA_REGRA = 97 / 100


def test_artefato_inconsistente_em_model_dir_sai_com_2_sem_consultar_a_fonte(
    tmp_path: Path,
) -> None:
    gravar_artefato(tmp_path, CLINICA_A, ORDEM_DO_TREINADO)
    modelo = tmp_path / CLINICA_A / MODEL_FILENAME
    modelo.write_bytes(modelo.read_bytes() + b"\x00")
    fonte = fonte_com({CLINICA_A: lote([unidade([NENHUM]) for _ in range(30)])})

    codigo, saida, erro = executar(
        fonte, *argumentos(CLINICA_A), "--model", "trained", "--model-dir", str(tmp_path)
    )

    assert codigo == 2
    assert fonte.chamadas_unidades == []
    assert saida == ""
    assert CLINICA_A in erro


def test_model_dir_sem_o_treinado_entre_os_modelos_sai_com_2_sem_consultar_a_fonte(
    tmp_path: Path,
) -> None:
    gravar_artefato(tmp_path, CLINICA_A, ORDEM_DO_TREINADO)
    fonte = fonte_com({CLINICA_A: lote([unidade([NENHUM]) for _ in range(30)])})

    codigo, saida, _ = executar(
        fonte, *argumentos(CLINICA_A), "--model", "rule-0.3", "--model-dir", str(tmp_path)
    )

    assert codigo == 2
    assert fonte.chamadas_unidades == []
    assert saida == ""


def test_artefato_de_outra_feature_version_que_a_do_snapshot_para_a_avaliacao_com_1_sem_relatorio(
    tmp_path: Path,
) -> None:
    gravar_artefato(tmp_path, CLINICA_A, ORDEM_DO_TREINADO)
    manifest_path = tmp_path / CLINICA_A / MANIFEST_FILENAME
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest_path.write_text(json.dumps({**manifest, "feature_version": "v2"}), encoding="utf-8")
    unidades = unidades_comparadas(
        so_treinado=2, so_regra=5, os_dois=10, so_popularidade=10, total=30
    )

    codigo, saida, erro = executar(
        fonte_com({CLINICA_A: lote(unidades)}),
        *argumentos(CLINICA_A),
        "--model",
        "trained",
        "--model-dir",
        str(tmp_path),
    )

    assert codigo == 1
    assert saida == ""
    assert CLINICA_A in erro
    assert "feature_version" in erro


def test_idade_fora_de_toda_faixa_configurada_tem_balde_proprio_e_as_faixas_somam_o_total() -> None:
    na_faixa = (
        [unidade([SEQ[0]]) for _ in range(4)]
        + [unidade([POP[0]]) for _ in range(3)]
        + [unidade([NENHUM]) for _ in range(6)]
    )
    fora = [unidade([SEQ[0]], idade=IDADE_ABAIXO_DE_TODA_FAIXA) for _ in range(5)]

    total = avaliar(fonte_com_tres_faixas(na_faixa + fora))

    baldes = {faixa.label: faixa.evaluated_units for faixa in total.bands}
    assert baldes["fora das faixas"] == len(fora)
    assert sum(faixa.evaluated_units for faixa in total.bands) == total.evaluated_units
    assert sum(faixa.model_hits for faixa in total.bands) == total.model_hits
    assert sum(faixa.baseline_hits for faixa in total.bands) == total.baseline_hits


def test_nao_perder_para_a_v0_3_aprova_com_o_p10_exatamente_no_corte_de_097() -> None:
    clinicas = [
        clinica_avaliavel(CLINICA_A, 2.0).model_copy(
            update={"rule_ratio": ACERTOS_IGUAIS_A_97_POR_CENTO_DA_REGRA}
        )
    ]

    resultado = evaluate_rule_parity(clinicas)

    assert resultado.p10 == ACERTOS_IGUAIS_A_97_POR_CENTO_DA_REGRA
    assert resultado.status == "aprovado"
    assert resultado.below_threshold == []


def test_artefato_treinado_depois_de_t_de_clinica_fora_da_avaliacao_nao_impede_medir_as_avaliadas(
    tmp_path: Path,
) -> None:
    gravar_artefato(tmp_path, CLINICA_A, ORDEM_DO_TREINADO)
    gravar_artefato(
        tmp_path, CLINICA_B, list(reversed(ORDEM_DO_TREINADO)), feature_date=T + timedelta(days=1)
    )
    fonte = fonte_com({CLINICA_A: lote([unidade([NENHUM]) for _ in range(30)])})

    codigo, saida, _ = executar(
        fonte, *argumentos(CLINICA_A), "--model", "trained", "--model-dir", str(tmp_path)
    )

    assert codigo == 0
    assert "Avaliação offline" in saida
    assert CLINICA_B not in saida
