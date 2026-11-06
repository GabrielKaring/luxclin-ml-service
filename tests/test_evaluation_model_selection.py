import re
from datetime import date, timedelta
from pathlib import Path

import pytest
from sklearn.dummy import DummyClassifier

from app.core.config import Settings
from app.models.evaluation import EvaluationUnit
from app.services import next_procedure_vector
from app.services.next_procedure_service import MODEL_VERSION
from app.training.artifact import write_artifact
from app.training.dataset import TrainingSet
from app.training.train import FittedModel
from tests.test_evaluation_cli import (
    argumentos,
    bloco_da_clinica,
    executar,
    linha_que_comeca_com,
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
    T,
    avaliar,
    fonte_com,
    lote,
    propensao,
    sequencia,
    unidade,
)

ORDEM_DO_TREINADO = [SEQ[3], SEQ[2], SEQ[1], SEQ[0]]
FAIXA_VIZINHA = "35-44"
SEM_IDADE = "sem idade"
B_PRIMEIRA = "b-1"


def gravar_artefato(
    diretorio: Path, tenant_id: str, ordem: list[str], *, feature_date: date = T
) -> str:
    """Grava, no formato do treino, um modelo que ordena as classes como `ordem` manda.

    O estimador é um `DummyClassifier` pela frequência dos rótulos: ele ignora o vetor da paciente
    e dá a mesma ordem a toda unidade. A montagem do vetor fica com os testes do serving.
    """
    colunas = next_procedure_vector.feature_column_names([PROC_X], age_bands=Settings().age_bands)
    rotulos = [classe for posicao, classe in enumerate(ordem) for _ in range(len(ordem) - posicao)]
    estimador = DummyClassifier(strategy="prior").fit(
        [[0.0] * len(colunas) for _ in rotulos], rotulos
    )
    manifest = write_artifact(
        diretorio / tenant_id,
        FittedModel(
            estimator=estimador,
            classes=[str(classe) for classe in estimador.classes_],
            feature_columns=colunas,
            training_units=400,
            in_sample_metrics={},
        ),
        TrainingSet(
            catalog=[PROC_X],
            feature_version="v3",
            feature_date=feature_date,
            rows=[],
            labels=[],
            weights=[],
            sha256="0" * 64,
        ),
        seed=2026,
    )
    model_version: str = manifest["model_version"]
    return model_version


def unidades_comparadas(
    *, so_treinado: int, so_regra: int, os_dois: int, so_popularidade: int, total: int
) -> list[EvaluationUnit]:
    acertos = so_treinado + so_regra + os_dois + so_popularidade
    return (
        [unidade([SEQ[3]]) for _ in range(so_treinado)]
        + [unidade([SEQ[0]]) for _ in range(so_regra)]
        + [unidade([SEQ[1]]) for _ in range(os_dois)]
        + [unidade([POP[0]]) for _ in range(so_popularidade)]
        + [unidade([NENHUM]) for _ in range(total - acertos)]
    )


def acertos_da_linha(linha: str, lado: str) -> tuple[int, int]:
    encontrado = re.search(rf"{lado} [^,]*\((\d+)/(\d+)\)", linha)
    assert encontrado is not None, linha
    return int(encontrado.group(1)), int(encontrado.group(2))


@pytest.mark.parametrize(
    "extra",
    [
        ["--model", "trained"],
        ["--model", "rule-0.3", "--model", "trained"],
        ["--model", "rule-0.2"],
        ["--model", "popularidade"],
        ["--model", "trained", "--model-dir", "{inexistente}"],
        ["--model", "trained", "--model-dir", "{arquivo}"],
    ],
    ids=[
        "treinado_sem_diretorio",
        "treinado_como_comparacao_sem_diretorio",
        "v0_2_fora_do_build_v3",
        "modelo_desconhecido",
        "diretorio_inexistente",
        "arquivo_no_lugar_do_diretorio",
    ],
)
def test_modelo_invalido_ou_treinado_sem_diretorio_valido_sai_com_2_sem_consultar_a_fonte(
    extra: list[str], tmp_path: Path
) -> None:
    arquivo = tmp_path / "nao-e-diretorio"
    arquivo.write_text("x")
    caminhos = {"{inexistente}": str(tmp_path / "nao-existe"), "{arquivo}": str(arquivo)}
    fonte = fonte_com({CLINICA_A: lote([unidade([NENHUM]) for _ in range(30)])})

    codigo, saida, erro = executar(
        fonte, *argumentos(CLINICA_A), *[caminhos.get(item, item) for item in extra]
    )

    assert codigo == 2
    assert fonte.chamadas_unidades == []
    assert "Avaliação offline" not in saida
    assert "unrecognized arguments" not in erro


@pytest.mark.parametrize(
    "modelos",
    [["trained"], ["rule-0.3", "trained"]],
    ids=["treinado_medido", "treinado_como_comparacao"],
)
def test_artefato_treinado_depois_de_t_sai_com_2_sem_consultar_a_fonte(
    modelos: list[str], tmp_path: Path
) -> None:
    gravar_artefato(tmp_path, CLINICA_A, ORDEM_DO_TREINADO, feature_date=T + timedelta(days=1))
    fonte = fonte_com({CLINICA_A: lote([unidade([NENHUM]) for _ in range(30)])})
    selecao = [item for modelo in modelos for item in ("--model", modelo)]

    codigo, saida, _ = executar(
        fonte, *argumentos(CLINICA_A), *selecao, "--model-dir", str(tmp_path)
    )

    assert codigo == 2
    assert fonte.chamadas_unidades == []
    assert fonte.chamadas_sequencias == []
    assert "Avaliação offline" not in saida


def test_sem_model_o_relatorio_e_o_mesmo_de_pedir_so_a_regra_v0_3() -> None:
    def nova_fonte() -> FonteDeAvaliacaoFalsa:
        unidades = unidades_comparadas(
            so_treinado=2, so_regra=5, os_dois=10, so_popularidade=10, total=30
        )
        return fonte_com({CLINICA_A: lote(unidades)})

    codigo_padrao, padrao, _ = executar(nova_fonte(), *argumentos(CLINICA_A))
    codigo, so_a_regra, _ = executar(nova_fonte(), *argumentos(CLINICA_A), "--model", "rule-0.3")

    assert codigo_padrao == codigo == 0
    assert so_a_regra == padrao
    assert f"model_version={MODEL_VERSION}" in linha_que_comeca_com(padrao, "identidade")


@pytest.mark.parametrize(
    ("modelos", "medido", "comparado", "acertos_do_comparado", "razao_sobre_a_v0_3", "gate"),
    [
        (["trained", "rule-0.3"], "treinado", "rule-0.3", "15/30", "0.8000", "reprovado"),
        (
            ["rule-0.3", "trained"],
            "regra",
            "trained",
            "12/30",
            "não se aplica (o modelo medido é a v0.3)",
            "aprovado",
        ),
    ],
    ids=["treinado_medido", "regra_medida"],
)
def test_primeiro_model_e_o_medido_e_os_demais_saem_como_comparacao_com_a_popularidade(
    modelos: list[str],
    medido: str,
    comparado: str,
    acertos_do_comparado: str,
    razao_sobre_a_v0_3: str,
    gate: str,
    tmp_path: Path,
) -> None:
    versao_treinada = gravar_artefato(tmp_path, CLINICA_A, ORDEM_DO_TREINADO)
    unidades = unidades_comparadas(
        so_treinado=2, so_regra=5, os_dois=10, so_popularidade=10, total=30
    )
    fonte = fonte_com({CLINICA_A: lote(unidades)})
    selecao = [item for modelo in modelos for item in ("--model", modelo)]
    acertos_do_medido = {"treinado": "12/30", "regra": "15/30"}[medido]
    versao_medida = {"treinado": versao_treinada, "regra": MODEL_VERSION}[medido]

    codigo, relatorio, _ = executar(
        fonte, *argumentos(CLINICA_A), *selecao, "--model-dir", str(tmp_path)
    )

    assert codigo == 0
    bloco = bloco_da_clinica(relatorio, CLINICA_A)
    assert linha_que_comeca_com(bloco, "unidades no denominador").endswith(": 30")
    assert acertos_do_medido in linha_que_comeca_com(bloco, "hit@3 do modelo")
    assert acertos_do_comparado in linha_que_comeca_com(bloco, f"hit@3 de {comparado}")
    assert "10/30" in linha_que_comeca_com(bloco, "hit@3 do baseline")
    assert linha_que_comeca_com(bloco, "razão modelo/v0.3").endswith(f": {razao_sobre_a_v0_3}")
    assert f"model_version={versao_medida}" in linha_que_comeca_com(bloco, "identidade")
    assert linha_que_comeca_com(relatorio, "Gate").endswith(gate)


@pytest.mark.parametrize(
    ("so_treinado", "so_regra", "os_dois", "total", "status"),
    [
        (0, 1, 33, 34, "aprovado"),
        (0, 1, 29, 30, "reprovado"),
        (3, 0, 0, 30, "aprovado"),
        (0, 0, 0, 30, "reprovado"),
        (2, 5, 10, 29, "nao_avaliado"),
    ],
    ids=[
        "33_de_34_no_corte",
        "29_de_30_abaixo_do_corte",
        "regra_zerada_com_o_treinado_acertando",
        "os_dois_zerados",
        "clinica_nao_avaliavel",
    ],
)
def test_criterio_de_nao_perder_para_a_v0_3_aplica_097_no_p10_com_denominador_zerado_do_0021(
    so_treinado: int, so_regra: int, os_dois: int, total: int, status: str, tmp_path: Path
) -> None:
    gravar_artefato(tmp_path, CLINICA_A, ORDEM_DO_TREINADO)
    unidades = unidades_comparadas(
        so_treinado=so_treinado, so_regra=so_regra, os_dois=os_dois, so_popularidade=0, total=total
    )
    fonte = fonte_com({CLINICA_A: lote(unidades)})

    codigo, relatorio, _ = executar(
        fonte,
        *argumentos(CLINICA_A),
        "--model",
        "trained",
        "--model",
        "rule-0.3",
        "--model-dir",
        str(tmp_path),
    )

    assert codigo == 0
    assert linha_que_comeca_com(relatorio, "Não perder para a v0.3").endswith(status)


def fonte_com_tres_faixas(unidades: list[EvaluationUnit]) -> FonteDeAvaliacaoFalsa:
    return FonteDeAvaliacaoFalsa(
        unidades={CLINICA_A: lote(unidades)},
        sequencias={
            (CLINICA_A, PROC_X, FAIXA): sequencia(CLINICA_A, PROC_X, FAIXA, SEQ),
            (CLINICA_A, PROC_X, FAIXA_VIZINHA): sequencia(
                CLINICA_A, PROC_X, FAIXA_VIZINHA, ORDEM_DO_TREINADO
            ),
            (CLINICA_A, PROC_X, None): sequencia(CLINICA_A, PROC_X, None, SEQ),
        },
        propensoes={
            (CLINICA_A, FAIXA): propensao(CLINICA_A, FAIXA, POP),
            (CLINICA_A, FAIXA_VIZINHA): propensao(CLINICA_A, FAIXA_VIZINHA, POP[::-1]),
            (CLINICA_A, None): propensao(CLINICA_A, None, POP),
        },
    )


def sem_idade(desfecho: list[str]) -> EvaluationUnit:
    base = unidade(desfecho)
    return base.model_copy(update={"values": {**base.values, "age_band_years": None}})


def test_hit3_por_faixa_com_balde_sem_idade_soma_com_o_total_em_unidades_e_acertos() -> None:
    por_faixa: dict[str, list[EvaluationUnit]] = {
        FAIXA: [unidade([SEQ[0]]) for _ in range(4)]
        + [unidade([POP[0]]) for _ in range(3)]
        + [unidade([NENHUM]) for _ in range(9)],
        FAIXA_VIZINHA: [unidade([SEQ[3]], idade=35.0) for _ in range(5)]
        + [unidade([SEQ[0]], idade=35.0) for _ in range(2)]
        + [unidade([POP[3]], idade=35.0) for _ in range(2)]
        + [unidade([NENHUM], idade=35.0) for _ in range(4)],
        SEM_IDADE: [sem_idade([SEQ[1]]) for _ in range(2)]
        + [sem_idade([POP[1]]) for _ in range(1)]
        + [sem_idade([NENHUM]) for _ in range(3)],
    }
    excluidas = [unidade([SEQ[0]], procedimento=None) for _ in range(2)]
    todas = [item for grupo in por_faixa.values() for item in grupo] + excluidas

    codigo, relatorio, _ = executar(fonte_com_tres_faixas(todas), *argumentos(CLINICA_A))

    assert codigo == 0
    bloco = bloco_da_clinica(relatorio, CLINICA_A)
    soma_modelo, soma_baseline, soma_unidades = 0, 0, 0
    for rotulo, unidades in por_faixa.items():
        esperado = avaliar(fonte_com_tres_faixas(unidades))
        linha = linha_que_comeca_com(bloco, f"hit@3 na faixa {rotulo}:")
        assert acertos_da_linha(linha, "modelo") == (esperado.model_hits, len(unidades))
        assert acertos_da_linha(linha, "baseline") == (esperado.baseline_hits, len(unidades))
        soma_modelo += esperado.model_hits
        soma_baseline += esperado.baseline_hits
        soma_unidades += len(unidades)
    total = avaliar(fonte_com_tres_faixas(todas))
    assert soma_unidades == total.evaluated_units
    assert (soma_modelo, soma_baseline) == (total.model_hits, total.baseline_hits)
    assert f"({total.model_hits}/{total.evaluated_units})" in linha_que_comeca_com(
        bloco, "hit@3 do modelo"
    )


def test_clinica_sem_artefato_recai_na_v0_3_declarada_e_nunca_e_medida_pelo_artefato_de_outra(
    tmp_path: Path,
) -> None:
    versao_de_a = gravar_artefato(tmp_path, CLINICA_A, ORDEM_DO_TREINADO)
    unidades_de_b = (
        [unidade([B_PRIMEIRA]) for _ in range(5)]
        + [unidade([SEQ[0]]) for _ in range(3)]
        + [unidade([NENHUM]) for _ in range(22)]
    )
    fonte = fonte_com(
        {
            CLINICA_A: lote(
                unidades_comparadas(
                    so_treinado=2, so_regra=5, os_dois=10, so_popularidade=0, total=30
                )
            ),
            CLINICA_B: lote(unidades_de_b, tenant_id=CLINICA_B),
        }
    )

    codigo, relatorio, _ = executar(
        fonte,
        *argumentos(CLINICA_A, CLINICA_B),
        "--model",
        "trained",
        "--model",
        "rule-0.3",
        "--model-dir",
        str(tmp_path),
    )

    assert codigo == 0
    bloco_a = bloco_da_clinica(relatorio, CLINICA_A)
    bloco_b = bloco_da_clinica(relatorio, CLINICA_B)
    assert f"model_version={versao_de_a}" in linha_que_comeca_com(bloco_a, "identidade")
    assert "12/30" in linha_que_comeca_com(bloco_a, "hit@3 do modelo")
    assert f"model_version={MODEL_VERSION}" in linha_que_comeca_com(bloco_b, "identidade")
    assert versao_de_a not in bloco_b
    assert "5/30" in linha_que_comeca_com(bloco_b, "hit@3 do modelo")
    assert "5/30" in linha_que_comeca_com(bloco_b, "hit@3 de rule-0.3")


def test_avaliacao_com_trained_o_treinado_nao_acrescenta_avisos_de_idade_implausivel(
    tmp_path: Path,
) -> None:
    gravar_artefato(tmp_path, CLINICA_A, ORDEM_DO_TREINADO)
    implausiveis = [unidade([NENHUM], idade=500.0), unidade([NENHUM], idade=121.0)]
    unidades = implausiveis + [unidade([NENHUM]) for _ in range(28)]
    aviso = "age_band_years fora da faixa possível"

    codigo_da_regra, _, erro_da_regra = executar(
        fonte_com({CLINICA_A: lote(unidades)}), *argumentos(CLINICA_A), "--model", "rule-0.3"
    )
    codigo_com_treinado, _, erro_com_treinado = executar(
        fonte_com({CLINICA_A: lote(unidades)}),
        *argumentos(CLINICA_A),
        *("--model", "trained", "--model", "rule-0.3"),
        *("--model-dir", str(tmp_path)),
    )

    assert codigo_da_regra == codigo_com_treinado == 0
    assert erro_da_regra.count(aviso) >= len(implausiveis)
    assert erro_com_treinado.count(aviso) == erro_da_regra.count(aviso)
