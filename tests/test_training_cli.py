import asyncio
import contextlib
import hashlib
import io
import json
import math
import re
from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import AbstractAsyncContextManager
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import joblib
import pytest
from sklearn.linear_model import LogisticRegression

from app.core.config import Settings
from app.services import next_procedure_vector
from app.training import (
    EXIT_BELOW_MINIMUM_UNITS,
    EXIT_IDENTITY_MISMATCH,
    EXIT_OK,
    EXIT_USAGE,
    run,
)
from app.training.dataset import TrainingSet, build_training_set
from tests.test_next_procedure_evaluation import FonteDeAvaliacaoFalsa
from tests.test_training_dataset import (
    CLINICA_A,
    CLINICA_B,
    FEATURE_VERSION,
    PROC_A,
    PROC_B,
    PROC_C,
    PROC_D,
    Propensoes,
    Sequencias,
    T,
    agregado_de,
    propensao_geral,
)

PROC_E = "5eeeeeee-0000-4000-8000-000000000005"
PROC_F = "6fffffff-0000-4000-8000-000000000006"
PROCEDIMENTOS_A = (PROC_A, PROC_B, PROC_C, PROC_D, PROC_E)
PROCEDIMENTOS_B = (PROC_C, PROC_D, PROC_E, PROC_F)
FAIXAS = tuple(faixa.label for faixa in Settings(_env_file=None).age_bands)
SALTOS = (1, 2, 1, 4, 1, 3, 2, 1, 4, 1, 3)
PISO = 300
PREFIXO_DO_MODEL_VERSION = "trained-next-procedure-0.4.0+"
CAMPOS_DOS_CORTES = (
    "evaluation_cutoff",
    "requested_cutoffs",
    "used_cutoffs",
    "suppressed_cutoffs",
    "missing_cutoffs",
)
HIPERPARAMETROS: dict[str, Any] = {
    "penalty": "l2",
    "C": 0.5,
    "solver": "lbfgs",
    "max_iter": 2000,
    "class_weight": None,
}

Dados = tuple[Propensoes, Sequencias]
Fabrica = Callable[[Settings], AbstractAsyncContextManager[Any]]


def fabrica_de(fonte: Any) -> Fabrica:
    @contextlib.asynccontextmanager
    async def _fabrica(_settings: Settings) -> AsyncIterator[Any]:
        yield fonte

    return _fabrica


def pacientes_da_transicao(x: int, faixa: int, y: int) -> int:
    if (x + faixa + y) % 4 == 0:
        return 0
    return SALTOS[(3 * x + 5 * faixa + y) % len(SALTOS)] * 3


def dados_da_clinica(tenant_id: str, procedimentos: Sequence[str] = PROCEDIMENTOS_A) -> Dados:
    sequencias: Sequencias = {}
    for x, ultimo in enumerate(procedimentos):
        for faixa, rotulo in enumerate(FAIXAS):
            sequencias[(tenant_id, ultimo, rotulo)] = agregado_de(
                tenant_id,
                ultimo,
                rotulo,
                {
                    seguinte: pacientes_da_transicao(x, faixa, y)
                    for y, seguinte in enumerate(procedimentos)
                },
            )
        sequencias[(tenant_id, ultimo, None)] = agregado_de(
            tenant_id, ultimo, None, {seguinte: 97 for seguinte in procedimentos}
        )
    propensoes: Propensoes = {(tenant_id, None): propensao_geral(tenant_id, list(procedimentos))}
    return propensoes, sequencias


def dados_com_soma(tenant_id: str, soma: int) -> Dados:
    return (
        {(tenant_id, None): propensao_geral(tenant_id, [PROC_A])},
        {
            (tenant_id, PROC_A, "25-34"): agregado_de(
                tenant_id, PROC_A, "25-34", {PROC_B: 150, PROC_C: soma - 150}
            )
        },
    )


def soma_das_faixas(dados: Dados) -> int:
    return sum(
        transicao.patients_count
        for (_, _, faixa), agregado in dados[1].items()
        if faixa is not None
        for transicao in agregado.next_procedures
    )


def transicoes_com_pacientes(dados: Dados) -> int:
    return sum(
        transicao.patients_count > 0
        for (_, _, faixa), agregado in dados[1].items()
        if faixa is not None
        for transicao in agregado.next_procedures
    )


def fonte_de(*dados: Dados) -> FonteDeAvaliacaoFalsa:
    propensoes: Propensoes = {}
    sequencias: Sequencias = {}
    for da_clinica, sequencias_da_clinica in dados:
        propensoes |= da_clinica
        sequencias |= sequencias_da_clinica
    return FonteDeAvaliacaoFalsa(propensoes=propensoes, sequencias=sequencias)


def argumentos(
    *tenant_ids: str, saida: Path, semente: int = 2026, feature_date: date = T
) -> list[str]:
    pares = [item for tenant_id in tenant_ids for item in ("--tenant-id", tenant_id)]
    return [
        *pares,
        *("--feature-date", feature_date.isoformat(), "--seed", str(semente)),
        *("--out", str(saida)),
    ]


def treinar(fonte: Any, saida: Path, *tenant_ids: str, semente: int = 2026) -> int:
    return run(
        argumentos(*tenant_ids, saida=saida, semente=semente),
        settings=Settings(_env_file=None),
        source_factory=fabrica_de(fonte),
        stdout=io.StringIO(),
        stderr=io.StringIO(),
    )


def conjunto_esperado(dados: Dados, tenant_id: str) -> TrainingSet:
    return asyncio.run(
        build_training_set(
            fonte_de(dados), Settings(_env_file=None), tenant_id=tenant_id, feature_date=T
        )
    )


def manifest_de(saida: Path, tenant_id: str) -> dict[str, Any]:
    conteudo: dict[str, Any] = json.loads((saida / tenant_id / "manifest.json").read_text())
    return conteudo


def sha256_do_modelo(saida: Path, tenant_id: str) -> str:
    return hashlib.sha256((saida / tenant_id / "model.joblib").read_bytes()).hexdigest()


def probabilidades(saida: Path, tenant_id: str, linhas: list[list[float]]) -> list[float]:
    modelo: Any = joblib.load(saida / tenant_id / "model.joblib")
    return [float(valor) for linha in modelo.predict_proba(linhas) for valor in linha]


def arquivos_gravados(raiz: Path) -> list[Path]:
    return sorted(caminho.relative_to(raiz) for caminho in raiz.rglob("*") if caminho.is_file())


def test_mesma_semente_e_mesmos_dados_gravam_o_mesmo_model_joblib_byte_a_byte(
    tmp_path: Path,
) -> None:
    primeira, segunda = tmp_path / "primeira", tmp_path / "segunda"

    for saida in (primeira, segunda):
        assert treinar(fonte_de(dados_da_clinica(CLINICA_A)), saida, CLINICA_A) == EXIT_OK

    assert sha256_do_modelo(primeira, CLINICA_A) == sha256_do_modelo(segunda, CLINICA_A)
    assert (
        manifest_de(primeira, CLINICA_A)["model_version"]
        == manifest_de(segunda, CLINICA_A)["model_version"]
    )


def test_sementes_diferentes_com_os_mesmos_dados_dao_as_mesmas_probabilidades(
    tmp_path: Path,
) -> None:
    linhas = conjunto_esperado(dados_da_clinica(CLINICA_A), CLINICA_A).rows

    for semente in (2026, 7):
        fonte = fonte_de(dados_da_clinica(CLINICA_A))
        assert treinar(fonte, tmp_path / str(semente), CLINICA_A, semente=semente) == EXIT_OK

    assert probabilidades(tmp_path / "7", CLINICA_A, linhas) == pytest.approx(
        probabilidades(tmp_path / "2026", CLINICA_A, linhas), abs=1e-9
    )


def test_manifest_descreve_o_treino_nas_transicoes_e_o_model_version_sai_do_sha256_do_joblib(
    tmp_path: Path,
) -> None:
    dados = dados_da_clinica(CLINICA_A)
    esperado = conjunto_esperado(dados, CLINICA_A)

    codigo = treinar(fonte_de(dados), tmp_path, CLINICA_A, semente=11)

    assert codigo == EXIT_OK
    manifest = manifest_de(tmp_path, CLINICA_A)
    sha256 = sha256_do_modelo(tmp_path, CLINICA_A)
    assert manifest["model_sha256"] == sha256
    assert manifest["model_version"] == PREFIXO_DO_MODEL_VERSION + sha256[:8]
    assert re.fullmatch(r"trained-next-procedure-0\.4\.0\+[0-9a-f]{8}", manifest["model_version"])
    assert manifest["feature_date"] == T.isoformat()
    assert [campo for campo in CAMPOS_DOS_CORTES if campo in manifest] == []
    assert manifest["training_units"] == soma_das_faixas(dados)
    assert manifest["training_transitions"] == transicoes_com_pacientes(dados)
    assert manifest["training_set_sha256"] == esperado.sha256
    assert manifest["catalog"] == esperado.catalog == sorted(PROCEDIMENTOS_A)
    assert manifest["feature_columns"] == next_procedure_vector.feature_column_names(
        esperado.catalog, age_bands=Settings(_env_file=None).age_bands
    )
    assert manifest["classes"] == sorted(set(esperado.labels))
    assert manifest["feature_version"] == FEATURE_VERSION
    assert manifest["seed"] == 11
    assert manifest["hyperparameters"] == HIPERPARAMETROS
    modelo: Any = joblib.load(tmp_path / CLINICA_A / "model.joblib")
    assert isinstance(modelo, LogisticRegression)
    assert {chave: modelo.get_params()[chave] for chave in HIPERPARAMETROS} == HIPERPARAMETROS
    assert modelo.random_state == 11
    metricas = manifest["in_sample_metrics"]
    classes = manifest["classes"]
    por_linha = probabilidades(tmp_path, CLINICA_A, esperado.rows)
    log_loss, acertos = 0.0, 0.0
    for indice, (rotulo, peso) in enumerate(zip(esperado.labels, esperado.weights, strict=True)):
        linha = por_linha[indice * len(classes) : (indice + 1) * len(classes)]
        log_loss -= peso * math.log(linha[classes.index(rotulo)])
        tres_primeiras = sorted(classes, key=lambda classe: -linha[classes.index(classe)])[:3]
        acertos += peso * (rotulo in tres_primeiras)
    assert metricas["log_loss"] == pytest.approx(log_loss / sum(esperado.weights), rel=1e-6)
    assert metricas["hit_at_3"] == pytest.approx(acertos / sum(esperado.weights), rel=1e-6)


@pytest.mark.parametrize(
    ("soma", "codigo_esperado"),
    [(PISO - 1, EXIT_BELOW_MINIMUM_UNITS), (PISO, EXIT_OK)],
    ids=["299_pacientes_nas_transicoes_recusa", "300_pacientes_nas_transicoes_treina"],
)
def test_piso_de_300_conta_a_soma_dos_pesos_das_transicoes(
    soma: int, codigo_esperado: int, tmp_path: Path
) -> None:
    codigo = treinar(fonte_de(dados_com_soma(CLINICA_A, soma)), tmp_path, CLINICA_A)

    assert codigo == codigo_esperado
    if codigo_esperado == EXIT_OK:
        assert manifest_de(tmp_path, CLINICA_A)["training_units"] == PISO
    else:
        assert arquivos_gravados(tmp_path) == []


def com_propensao(dados: Dados, **alteracao: Any) -> Dados:
    propensoes, sequencias = dados
    return (
        {chave: valor.model_copy(update=alteracao) for chave, valor in propensoes.items()},
        sequencias,
    )


def com_uma_sequencia(dados: Dados, **alteracao: Any) -> Dados:
    propensoes, sequencias = dados
    chave = (CLINICA_A, PROC_B, "25-34")
    return propensoes, {**sequencias, chave: sequencias[chave].model_copy(update=alteracao)}


@pytest.mark.parametrize(
    "dados",
    [
        com_propensao(dados_da_clinica(CLINICA_A), feature_date=T - timedelta(days=1)),
        com_uma_sequencia(dados_da_clinica(CLINICA_A), feature_date=T - timedelta(days=1)),
        com_uma_sequencia(dados_da_clinica(CLINICA_A), feature_version="v2-legado"),
        com_propensao(dados_da_clinica(CLINICA_A), tenant_id=CLINICA_B),
        com_uma_sequencia(dados_da_clinica(CLINICA_A), tenant_id=CLINICA_B),
    ],
    ids=[
        "propensao_de_outra_data",
        "sequencia_de_outra_data",
        "sequencia_de_outra_feature_version",
        "propensao_de_outra_clinica",
        "sequencia_de_outra_clinica",
    ],
)
def test_agregado_que_nao_corresponde_ao_pedido_deixa_a_clinica_sem_artefato(
    dados: Dados, tmp_path: Path
) -> None:
    erro = io.StringIO()

    codigo = run(
        argumentos(CLINICA_A, saida=tmp_path),
        settings=Settings(_env_file=None),
        source_factory=fabrica_de(fonte_de(dados)),
        stdout=io.StringIO(),
        stderr=erro,
    )

    assert codigo == EXIT_IDENTITY_MISMATCH
    assert arquivos_gravados(tmp_path) == []
    assert CLINICA_A in erro.getvalue()
    assert "v2-legado" not in erro.getvalue()


def sem_feature_date(argv: list[str]) -> list[str]:
    posicao = argv.index("--feature-date")
    return argv[:posicao] + argv[posicao + 2 :]


@pytest.mark.parametrize(
    "alterar",
    [
        lambda argv: [*argv, "--algorithm", "logreg"],
        lambda argv: [*argv, "--evaluation-cutoff", T.isoformat()],
        sem_feature_date,
        lambda argv: [*argv, "--tenant-id", ""],
        lambda argv: [*argv, "--tenant-id", f"../{CLINICA_B}"],
    ],
    ids=[
        "algoritmo",
        "corte_de_avaliacao",
        "sem_feature_date",
        "tenant_vazio",
        "tenant_com_caminho_relativo",
    ],
)
def test_comando_treina_com_feature_date_e_sai_com_uso_sem_pedir_dado_fora_desse_desenho(
    alterar: Callable[[list[str]], list[str]], tmp_path: Path
) -> None:
    aceito = fonte_de(dados_da_clinica(CLINICA_A))
    recusado = fonte_de(dados_da_clinica(CLINICA_A))

    codigo_aceito = treinar(aceito, tmp_path / "aceito", CLINICA_A)
    codigo_recusado = run(
        alterar(argumentos(CLINICA_A, saida=tmp_path / "recusado")),
        settings=Settings(_env_file=None),
        source_factory=fabrica_de(recusado),
        stdout=io.StringIO(),
        stderr=io.StringIO(),
    )

    assert codigo_aceito == EXIT_OK
    assert codigo_recusado == EXIT_USAGE
    assert recusado.chamadas_propensao == []
    assert recusado.chamadas_sequencias == []
    assert not (tmp_path / "recusado").exists()


def test_cada_clinica_tem_o_seu_diretorio_e_um_artefato_so_com_o_dado_dela(
    tmp_path: Path,
) -> None:
    dados_a = dados_da_clinica(CLINICA_A)
    dados_b = dados_da_clinica(CLINICA_B, PROCEDIMENTOS_B)
    fonte = fonte_de(dados_a, dados_b)

    codigo = treinar(fonte, tmp_path, CLINICA_A, CLINICA_B)

    assert codigo == EXIT_OK
    assert sorted(fonte.chamadas_propensao) == [(CLINICA_A, None, T), (CLINICA_B, None, T)]
    assert sorted(caminho.name for caminho in tmp_path.iterdir()) == [CLINICA_A, CLINICA_B]
    for tenant_id, dados in ((CLINICA_A, dados_a), (CLINICA_B, dados_b)):
        manifest = manifest_de(tmp_path, tenant_id)
        esperado = conjunto_esperado(dados, tenant_id)
        assert sorted(arquivo.name for arquivo in (tmp_path / tenant_id).iterdir()) == [
            "manifest.json",
            "model.joblib",
        ]
        assert manifest["tenant_id"] == tenant_id
        assert manifest["training_set_sha256"] == esperado.sha256
        assert manifest["catalog"] == esperado.catalog
        assert manifest["training_units"] == soma_das_faixas(dados)
    assert (
        manifest_de(tmp_path, CLINICA_A)["model_version"]
        != manifest_de(tmp_path, CLINICA_B)["model_version"]
    )


def test_ajuda_sai_com_0_e_imprime_o_uso_so_na_saida_padrao() -> None:
    fonte = fonte_de(dados_da_clinica(CLINICA_A))
    saida, erro = io.StringIO(), io.StringIO()

    codigo = run(
        ["--help"],
        settings=Settings(_env_file=None),
        source_factory=fabrica_de(fonte),
        stdout=saida,
        stderr=erro,
    )

    assert codigo == EXIT_OK
    assert saida.getvalue().startswith("usage: python -m app.training")
    assert "--feature-date AAAA-MM-DD" in saida.getvalue()
    assert erro.getvalue() == ""
    assert fonte.chamadas_propensao == []
    assert fonte.chamadas_sequencias == []


def test_argumento_invalido_sai_com_uso_e_a_mensagem_do_argparse_so_no_erro(
    tmp_path: Path,
) -> None:
    fonte = fonte_de(dados_da_clinica(CLINICA_A))
    saida, erro = io.StringIO(), io.StringIO()
    argv = argumentos(CLINICA_A, saida=tmp_path / "out")
    argv[argv.index("--feature-date") + 1] = "20260418"

    codigo = run(
        argv,
        settings=Settings(_env_file=None),
        source_factory=fabrica_de(fonte),
        stdout=saida,
        stderr=erro,
    )

    assert codigo == EXIT_USAGE
    assert saida.getvalue() == ""
    assert erro.getvalue().startswith("usage: python -m app.training")
    assert (
        "python -m app.training: error: argument --feature-date: "
        "data fora do formato AAAA-MM-DD: '20260418'"
    ) in erro.getvalue()
    assert fonte.chamadas_propensao == []
