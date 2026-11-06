import json
from pathlib import Path

import pytest

from app.models.evaluation import EvaluationUnit
from app.services.next_procedure_service import MODEL_VERSION
from tests.test_evaluation_cli import (
    argumentos,
    bloco_da_clinica,
    executar,
    linha_que_comeca_com,
)
from tests.test_evaluation_model_selection import (
    FAIXA_VIZINHA,
    ORDEM_DO_TREINADO,
    acertos_da_linha,
    fonte_com_tres_faixas,
    gravar_artefato,
)
from tests.test_next_procedure_evaluation import (
    CLINICA_A,
    CLINICA_B,
    FAIXA,
    NENHUM,
    POP,
    PROC_X,
    SEQ,
    FonteDeAvaliacaoFalsa,
    fonte_com,
    lote,
    propensao,
    sequencia,
    unidade,
)

SO_NO_GERAL = "so-no-agregado-geral"
FORA_DOS_AGREGADOS = "fora-de-todo-agregado"
ORDEM_QUE_PUXA_O_GERAL = [SO_NO_GERAL, SEQ[3], SEQ[2], SEQ[1]]
ORDEM_COM_PAR_NAO_DIVULGAVEL = [FORA_DOS_AGREGADOS, SEQ[3], SEQ[2], SEQ[1]]
COORTE_DO_GERAL_ACIMA_DA_FAIXA_PELO_PISO = 100
SEM_FILTRO = "hit@3 de trained sem o filtro do par divulgável (só leitura)"
IDADE_ABAIXO_DA_MINIMA = 10.0


def fonte_com_agregado_geral(unidades: list[EvaluationUnit]) -> FonteDeAvaliacaoFalsa:
    geral = sequencia(CLINICA_A, PROC_X, None, [SO_NO_GERAL, *SEQ[:3]]).model_copy(
        update={"cohort_size": COORTE_DO_GERAL_ACIMA_DA_FAIXA_PELO_PISO}
    )
    return FonteDeAvaliacaoFalsa(
        unidades={CLINICA_A: lote(unidades)},
        sequencias={
            (CLINICA_A, PROC_X, FAIXA): sequencia(CLINICA_A, PROC_X, FAIXA, SEQ),
            (CLINICA_A, PROC_X, None): geral,
        },
        propensoes={(CLINICA_A, FAIXA): propensao(CLINICA_A, FAIXA, POP)},
    )


def compostas(
    *, so_treinado: int, so_regra: int, so_popularidade: int, total: int
) -> list[EvaluationUnit]:
    return (
        [unidade([SEQ[3]]) for _ in range(so_treinado)]
        + [unidade([SEQ[0]]) for _ in range(so_regra)]
        + [unidade([POP[0]]) for _ in range(so_popularidade)]
        + [unidade([NENHUM]) for _ in range(total - so_treinado - so_regra - so_popularidade)]
    )


def linhas_com(texto: str, prefixo: str) -> list[str]:
    return [linha.strip() for linha in texto.splitlines() if linha.strip().startswith(prefixo)]


def secao_nao_perder(relatorio: str) -> list[str]:
    linhas = relatorio.splitlines()
    inicio = next(i for i, linha in enumerate(linhas) if linha.startswith("Não perder"))
    secao: list[str] = []
    for linha in linhas[inicio + 1 :]:
        if not linha.strip():
            break
        secao.append(linha.strip())
    return secao


@pytest.mark.parametrize(
    ("modelos", "so_popularidade", "comparado", "esperado", "low_confidence_do_medido"),
    [
        (
            ["trained", "rule-0.3"],
            4,
            "rule-0.3",
            "0.1000 (3/30), razão sobre a popularidade 0.7500, low_confidence 0, "
            f"model_version={MODEL_VERSION}",
            30,
        ),
        (
            ["rule-0.3", "trained"],
            4,
            "trained",
            "0.2000 (6/30), razão sobre a popularidade 1.5000, low_confidence 30, "
            "model_version={treinado}",
            0,
        ),
        (
            ["trained", "rule-0.3"],
            0,
            "rule-0.3",
            "0.1000 (3/30), razão sobre a popularidade ∞ (baseline zerou), low_confidence 0, "
            f"model_version={MODEL_VERSION}",
            30,
        ),
    ],
    ids=["regra_comparada", "treinado_comparado", "popularidade_zerada"],
)
def test_linha_da_comparacao_traz_razao_sobre_a_popularidade_e_low_confidence_do_proprio_modelo(
    modelos: list[str],
    so_popularidade: int,
    comparado: str,
    esperado: str,
    low_confidence_do_medido: int,
    tmp_path: Path,
) -> None:
    versao_treinada = gravar_artefato(tmp_path, CLINICA_A, ORDEM_QUE_PUXA_O_GERAL)
    unidades = compostas(so_treinado=6, so_regra=3, so_popularidade=so_popularidade, total=30)
    selecao = [item for modelo in modelos for item in ("--model", modelo)]

    codigo, relatorio, _ = executar(
        fonte_com_agregado_geral(unidades),
        *argumentos(CLINICA_A),
        *selecao,
        "--model-dir",
        str(tmp_path),
    )

    assert codigo == 0
    bloco = bloco_da_clinica(relatorio, CLINICA_A)
    assert linha_que_comeca_com(bloco, f"hit@3 de {comparado}:") == (
        f"hit@3 de {comparado}: {esperado.format(treinado=versao_treinada)}"
    )
    assert linha_que_comeca_com(bloco, "low_confidence:").startswith(
        f"low_confidence: modelo {low_confidence_do_medido},"
    )


@pytest.mark.parametrize(
    "modelos",
    [["trained", "rule-0.3"], ["rule-0.3", "trained"]],
    ids=["treinado_medido", "treinado_comparado"],
)
def test_hit3_do_treinado_sem_o_filtro_do_par_conta_o_top3_bruto_e_supera_o_servido(
    modelos: list[str], tmp_path: Path
) -> None:
    gravar_artefato(tmp_path, CLINICA_A, ORDEM_COM_PAR_NAO_DIVULGAVEL)
    unidades = (
        [unidade([FORA_DOS_AGREGADOS]) for _ in range(6)]
        + [unidade([SEQ[3]]) for _ in range(4)]
        + [unidade([SEQ[1]]) for _ in range(2)]
        + [unidade([NENHUM]) for _ in range(18)]
    )
    selecao = [item for modelo in modelos for item in ("--model", modelo)]
    servido = "hit@3 do modelo" if modelos[0] == "trained" else "hit@3 de trained:"

    codigo, relatorio, _ = executar(
        fonte_com({CLINICA_A: lote(unidades)}),
        *argumentos(CLINICA_A),
        *selecao,
        "--model-dir",
        str(tmp_path),
    )

    assert codigo == 0
    bloco = bloco_da_clinica(relatorio, CLINICA_A)
    assert "(6/30)" in linha_que_comeca_com(bloco, servido)
    assert linhas_com(bloco, SEM_FILTRO) == [f"{SEM_FILTRO}: 0.3333 (10/30)"]


def test_hit3_sem_o_filtro_do_par_conta_lista_vazia_para_a_unidade_abaixo_da_idade_minima(
    tmp_path: Path,
) -> None:
    gravar_artefato(tmp_path, CLINICA_A, ORDEM_DO_TREINADO)
    unidades = (
        [unidade([SEQ[3]], idade=IDADE_ABAIXO_DA_MINIMA) for _ in range(10)]
        + [unidade([SEQ[3]]) for _ in range(5)]
        + [unidade([NENHUM]) for _ in range(15)]
    )

    codigo, relatorio, _ = executar(
        fonte_com({CLINICA_A: lote(unidades)}),
        *argumentos(CLINICA_A),
        "--model",
        "trained",
        "--model-dir",
        str(tmp_path),
    )

    assert codigo == 0
    bloco = bloco_da_clinica(relatorio, CLINICA_A)
    assert "(5/30)" in linha_que_comeca_com(bloco, "hit@3 do modelo")
    assert linhas_com(bloco, SEM_FILTRO) == [f"{SEM_FILTRO}: 0.1667 (5/30)"]


def test_hit3_por_faixa_traz_a_coluna_da_v0_3_quando_o_treinado_e_o_medido(tmp_path: Path) -> None:
    gravar_artefato(tmp_path, CLINICA_A, ORDEM_DO_TREINADO)
    na_faixa = (
        [unidade([SEQ[3]]) for _ in range(4)]
        + [unidade([SEQ[0]]) for _ in range(3)]
        + [unidade([POP[0]]) for _ in range(2)]
        + [unidade([NENHUM]) for _ in range(6)]
    )
    na_vizinha = (
        [unidade([SEQ[3]], idade=35.0) for _ in range(5)]
        + [unidade([POP[3]], idade=35.0) for _ in range(2)]
        + [unidade([NENHUM], idade=35.0) for _ in range(3)]
    )

    codigo, relatorio, _ = executar(
        fonte_com_tres_faixas(na_faixa + na_vizinha),
        *argumentos(CLINICA_A),
        "--model",
        "trained",
        "--model",
        "rule-0.3",
        "--model-dir",
        str(tmp_path),
    )

    assert codigo == 0
    bloco = bloco_da_clinica(relatorio, CLINICA_A)
    esperado = {
        FAIXA: {"modelo": (4, 15), "rule-0.3": (3, 15), "baseline": (2, 15)},
        FAIXA_VIZINHA: {"modelo": (5, 10), "rule-0.3": (5, 10), "baseline": (2, 10)},
    }
    for rotulo, lados in esperado.items():
        linha = linha_que_comeca_com(bloco, f"hit@3 na faixa {rotulo}:")
        assert {lado: acertos_da_linha(linha, lado) for lado in lados} == lados


def test_hit3_sem_o_filtro_do_par_nao_se_aplica_a_clinica_sem_artefato(tmp_path: Path) -> None:
    gravar_artefato(tmp_path, CLINICA_A, ORDEM_DO_TREINADO)
    fonte = fonte_com(
        {
            CLINICA_A: lote([unidade([SEQ[3]]) for _ in range(30)]),
            CLINICA_B: lote([unidade([NENHUM]) for _ in range(30)], tenant_id=CLINICA_B),
        }
    )

    codigo, relatorio, _ = executar(
        fonte,
        *argumentos(CLINICA_A, CLINICA_B),
        "--model",
        "trained",
        "--model-dir",
        str(tmp_path),
    )

    assert codigo == 0
    assert linhas_com(bloco_da_clinica(relatorio, CLINICA_B), SEM_FILTRO) == [
        f"{SEM_FILTRO}: não se aplica (clínica sem artefato)"
    ]


def test_sem_o_treinado_entre_os_modelos_o_hit3_sem_o_filtro_do_par_nao_aparece() -> None:
    fonte = fonte_com({CLINICA_A: lote([unidade([SEQ[0]]) for _ in range(30)])})

    codigo, relatorio, _ = executar(fonte, *argumentos(CLINICA_A), "--model", "rule-0.3")

    assert codigo == 0
    assert "sem o filtro do par divulgável" not in relatorio


@pytest.mark.parametrize(
    "extra",
    [[], ["--model", "rule-0.3"], ["--model", "rule-0.3", "--model", "trained"]],
    ids=["sem_model", "so_a_regra", "regra_medida_com_treinado_comparado"],
)
def test_com_a_v0_3_medida_razao_sobre_ela_e_nao_perder_nao_se_aplicam(
    extra: list[str], tmp_path: Path
) -> None:
    gravar_artefato(tmp_path, CLINICA_A, ORDEM_DO_TREINADO)
    diretorio = ["--model-dir", str(tmp_path)] if "trained" in extra else []
    unidades = compostas(so_treinado=0, so_regra=0, so_popularidade=10, total=30)

    codigo, relatorio, _ = executar(
        fonte_com({CLINICA_A: lote(unidades)}), *argumentos(CLINICA_A), *extra, *diretorio
    )

    assert codigo == 0
    assert linha_que_comeca_com(bloco_da_clinica(relatorio, CLINICA_A), "razão modelo/v0.3") == (
        "razão modelo/v0.3: não se aplica (o modelo medido é a v0.3)"
    )
    assert linha_que_comeca_com(relatorio, "Não perder para a v0.3").endswith("nao_avaliado")
    secao = secao_nao_perder(relatorio)
    assert "não se aplica: o modelo medido é a v0.3" in secao
    assert not [linha for linha in secao if linha.startswith(("p10", "abaixo do corte"))]


def test_model_dir_sem_nenhum_artefato_mede_pela_v0_3_e_avisa_no_stderr(tmp_path: Path) -> None:
    fonte = fonte_com({CLINICA_A: lote([unidade([SEQ[0]]) for _ in range(30)])})

    codigo, relatorio, erro = executar(
        fonte, *argumentos(CLINICA_A), "--model", "trained", "--model-dir", str(tmp_path)
    )

    assert codigo == 0
    assert f"model_version={MODEL_VERSION}" in linha_que_comeca_com(
        bloco_da_clinica(relatorio, CLINICA_A), "identidade"
    )
    avisos = [
        registro
        for registro in (json.loads(linha) for linha in erro.splitlines())
        if registro["level"] == "WARNING"
    ]
    assert any(
        "nenhum artefato" in json.dumps(registro, ensure_ascii=False).lower()
        and str(tmp_path) in json.dumps(registro, ensure_ascii=False)
        for registro in avisos
    ), avisos
