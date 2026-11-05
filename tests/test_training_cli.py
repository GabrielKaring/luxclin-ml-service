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

from app.core.config import Settings
from app.models.evaluation import EvaluationUnit
from app.training import (
    EXIT_BELOW_MINIMUM_UNITS,
    EXIT_IDENTITY_MISMATCH,
    EXIT_LEAKAGE,
    EXIT_NO_TRAINING_UNITS,
    EXIT_OK,
    EXIT_USAGE,
    run,
)
from app.training.dataset import TrainingSet, TrainingSource, build_training_set
from tests.test_training_dataset import (
    CLINICA_A,
    CLINICA_B,
    CORTE_180,
    CORTES,
    HORIZONTE,
    PROC_A,
    PROC_B,
    PROC_C,
    PROC_D,
    FonteDeTreinoFalsa,
    Lote,
    T,
    lote,
    unidade,
    valores,
)

PROC_E = "5eeeeeee-0000-4000-8000-000000000005"
PROC_F = "6fffffff-0000-4000-8000-000000000006"
PROCEDIMENTOS_A = (PROC_A, PROC_B, PROC_C, PROC_D, PROC_E)
PROCEDIMENTOS_B = (PROC_C, PROC_D, PROC_E, PROC_F)
IDADES = (25.0, 35.0, 45.0, None)
PISO_DE_UNIDADES = 300
UNIDADES_POR_CORTE = PISO_DE_UNIDADES // len(CORTES)
SALTOS = (1, 2, 1, 4, 1, 3, 2, 1, 4, 1, 3)
PREFIXO_DO_MODEL_VERSION = "trained-next-procedure-0.4.0+"

HIPERPARAMETROS: dict[str, dict[str, Any]] = {
    "logreg": {
        "penalty": "l2",
        "C": 0.5,
        "solver": "lbfgs",
        "max_iter": 2000,
        "class_weight": None,
    },
    "hgb": {
        "learning_rate": 0.05,
        "max_iter": 200,
        "max_leaf_nodes": 15,
        "min_samples_leaf": 40,
        "l2_regularization": 1.0,
        "early_stopping": False,
        "class_weight": None,
    },
}
ALGORITMOS = sorted(HIPERPARAMETROS)

Fabrica = Callable[[Settings], AbstractAsyncContextManager[TrainingSource]]


def fabrica_de(fonte: TrainingSource) -> Fabrica:
    @contextlib.asynccontextmanager
    async def _fabrica(_settings: Settings) -> AsyncIterator[TrainingSource]:
        yield fonte

    return _fabrica


def treinar(
    fonte: FonteDeTreinoFalsa,
    saida: Path,
    *tenant_ids: str,
    algoritmo: str = "logreg",
    semente: int = 2026,
    avaliacao: date = T,
) -> int:
    pares = [item for tenant_id in tenant_ids for item in ("--tenant-id", tenant_id)]
    argv = [
        *pares,
        "--evaluation-cutoff",
        avaliacao.isoformat(),
        "--algorithm",
        algoritmo,
        "--seed",
        str(semente),
        "--out",
        str(saida),
    ]
    return run(
        argv,
        settings=Settings(_env_file=None),
        source_factory=fabrica_de(fonte),
        stdout=io.StringIO(),
        stderr=io.StringIO(),
    )


def unidades_de_treino(
    quantidade: int,
    *,
    procedimentos: Sequence[str] = PROCEDIMENTOS_A,
    inicio: int = 0,
) -> list[EvaluationUnit]:
    total = len(procedimentos)
    unidades: list[EvaluationUnit] = []
    for indice in range(inicio, inicio + quantidade):
        ultimo = procedimentos[indice % total]
        anterior = procedimentos[(indice + 2) % total]
        salto = SALTOS[indice % len(SALTOS)]
        desfecho = [procedimentos[(indice + salto) % total]]
        if indice % 13 == 0:
            desfecho.append(procedimentos[(indice + salto + 1) % total])
        historico = {
            ultimo: (float(10 + indice % 40), float(1 + indice % 4)),
            anterior: (float(90 + indice % 70), float(1 + indice % 3)),
        }
        idade = IDADES[(indice // total) % len(IDADES)]
        unidades.append(
            unidade(
                desfecho,
                valores(idade=idade, historico=historico, atendimentos=float(2 + indice % 9)),
            )
        )
    return unidades


def lotes_da_clinica(
    tenant_id: str,
    cortes: Sequence[date],
    *,
    por_corte: int = UNIDADES_POR_CORTE,
    procedimentos: Sequence[str] = PROCEDIMENTOS_A,
) -> dict[tuple[str, date], Lote]:
    return {
        (tenant_id, corte): lote(
            unidades_de_treino(por_corte, procedimentos=procedimentos, inicio=ordem * por_corte),
            feature_date=corte,
            tenant_id=tenant_id,
        )
        for ordem, corte in enumerate(cortes)
    }


def conjunto_esperado(
    lotes: dict[tuple[str, date], Lote], tenant_id: str, avaliacao: date = T
) -> TrainingSet:
    return asyncio.run(
        build_training_set(
            FonteDeTreinoFalsa(lotes),
            Settings(_env_file=None),
            tenant_id=tenant_id,
            evaluation_cutoff=avaliacao,
            cutoffs=[avaliacao - timedelta(days=dias) for dias in (180, 210, 240, 270)],
            horizon_days=HORIZONTE,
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


def iso(datas: Sequence[date]) -> list[str]:
    return sorted(data.isoformat() for data in datas)


@pytest.mark.parametrize("algoritmo", ALGORITMOS)
def test_mesma_semente_e_mesmos_dados_gravam_o_mesmo_model_joblib_byte_a_byte(
    algoritmo: str, tmp_path: Path
) -> None:
    primeira, segunda = tmp_path / "primeira", tmp_path / "segunda"

    for saida in (primeira, segunda):
        fonte = FonteDeTreinoFalsa(lotes_da_clinica(CLINICA_A, CORTES))
        assert treinar(fonte, saida, CLINICA_A, algoritmo=algoritmo, semente=2026) == EXIT_OK

    assert sha256_do_modelo(primeira, CLINICA_A) == sha256_do_modelo(segunda, CLINICA_A)
    assert (
        manifest_de(primeira, CLINICA_A)["model_version"]
        == manifest_de(segunda, CLINICA_A)["model_version"]
    )


@pytest.mark.parametrize("algoritmo", ALGORITMOS)
def test_sementes_diferentes_com_os_mesmos_dados_dao_as_mesmas_probabilidades(
    algoritmo: str, tmp_path: Path
) -> None:
    lotes = lotes_da_clinica(CLINICA_A, CORTES)
    linhas = conjunto_esperado(lotes, CLINICA_A).rows

    for semente in (2026, 7):
        fonte = FonteDeTreinoFalsa(lotes_da_clinica(CLINICA_A, CORTES))
        codigo = treinar(
            fonte, tmp_path / str(semente), CLINICA_A, algoritmo=algoritmo, semente=semente
        )
        assert codigo == EXIT_OK

    assert probabilidades(tmp_path / "7", CLINICA_A, linhas) == pytest.approx(
        probabilidades(tmp_path / "2026", CLINICA_A, linhas), abs=1e-9
    )


@pytest.mark.parametrize("algoritmo", ALGORITMOS)
def test_manifest_descreve_o_artefato_e_o_model_version_sai_do_sha256_do_joblib_gravado(
    algoritmo: str, tmp_path: Path
) -> None:
    avaliacao = date(2026, 3, 1)
    sem_snapshot, suprimido, *usados = [
        avaliacao - timedelta(days=dias) for dias in (180, 210, 240, 270)
    ]
    lotes = lotes_da_clinica(CLINICA_A, usados, por_corte=PISO_DE_UNIDADES // 2)
    lotes[(CLINICA_A, suprimido)] = lote([], feature_date=suprimido, suprimido=True)
    fonte = FonteDeTreinoFalsa(lotes)
    esperado = conjunto_esperado(lotes, CLINICA_A, avaliacao)

    codigo = treinar(
        fonte, tmp_path, CLINICA_A, algoritmo=algoritmo, semente=11, avaliacao=avaliacao
    )

    assert codigo == EXIT_OK
    assert sorted(fonte.chamadas) == sorted(
        (CLINICA_A, corte) for corte in (sem_snapshot, suprimido, *usados)
    )
    manifest = manifest_de(tmp_path, CLINICA_A)
    sha256 = sha256_do_modelo(tmp_path, CLINICA_A)
    assert manifest["model_sha256"] == sha256
    assert manifest["model_version"] == PREFIXO_DO_MODEL_VERSION + sha256[:8]
    assert re.fullmatch(r"trained-next-procedure-0\.4\.0\+[0-9a-f]{8}", manifest["model_version"])
    assert manifest["algorithm"] == algoritmo
    assert manifest["seed"] == 11
    hiperparametros = HIPERPARAMETROS[algoritmo]
    assert {chave: manifest["hyperparameters"][chave] for chave in hiperparametros} == (
        hiperparametros
    )
    assert manifest["evaluation_cutoff"] == avaliacao.isoformat()
    assert sorted(manifest["requested_cutoffs"]) == iso([sem_snapshot, suprimido, *usados])
    assert sorted(manifest["used_cutoffs"]) == iso(usados)
    assert manifest["suppressed_cutoffs"] == iso([suprimido])
    assert manifest["missing_cutoffs"] == iso([sem_snapshot])
    assert manifest["training_units"] == PISO_DE_UNIDADES
    assert manifest["training_rows"] == len(esperado.rows)
    assert manifest["training_set_sha256"] == esperado.sha256
    assert manifest["catalog"] == esperado.catalog == sorted(PROCEDIMENTOS_A)
    assert len(manifest["feature_columns"]) == len(esperado.rows[0])
    assert manifest["classes"] == sorted(set(esperado.labels))
    assert manifest["feature_version"] == esperado.feature_version
    metricas = manifest["in_sample_metrics"]
    probabilidades_por_linha = probabilidades(tmp_path, CLINICA_A, esperado.rows)
    classes = manifest["classes"]
    log_loss, acertos = 0.0, 0.0
    for indice, (rotulo, peso) in enumerate(zip(esperado.labels, esperado.weights, strict=True)):
        linha = probabilidades_por_linha[indice * len(classes) : (indice + 1) * len(classes)]
        log_loss -= peso * math.log(linha[classes.index(rotulo)])
        tres_primeiras = sorted(classes, key=lambda classe: -linha[classes.index(classe)])[:3]
        acertos += peso * (rotulo in tres_primeiras)
    assert metricas["log_loss"] == pytest.approx(log_loss / sum(esperado.weights), rel=1e-6)
    assert metricas["hit_at_3"] == pytest.approx(acertos / sum(esperado.weights), rel=1e-6)
    assert 0.0 < metricas["hit_at_3"] < 1.0


def abaixo_do_piso() -> dict[tuple[str, date], Lote]:
    lotes = lotes_da_clinica(CLINICA_A, CORTES[1:])
    lotes[(CLINICA_A, CORTE_180)] = lote(
        unidades_de_treino(PISO_DE_UNIDADES - 3 * UNIDADES_POR_CORTE - 1, inicio=900),
        feature_date=CORTE_180,
    )
    return lotes


@pytest.mark.parametrize(
    ("lotes", "tenant_id", "codigo_esperado"),
    [
        (abaixo_do_piso(), CLINICA_A, EXIT_BELOW_MINIMUM_UNITS),
        ({}, CLINICA_A, EXIT_NO_TRAINING_UNITS),
        (
            {
                **lotes_da_clinica(CLINICA_A, CORTES[1:]),
                (CLINICA_A, CORTE_180): lote(
                    unidades_de_treino(UNIDADES_POR_CORTE),
                    feature_date=CORTE_180,
                    tenant_id=CLINICA_B,
                ),
            },
            CLINICA_A,
            EXIT_IDENTITY_MISMATCH,
        ),
        (lotes_da_clinica("", CORTES), "", EXIT_USAGE),
        (lotes_da_clinica(f"../{CLINICA_B}", CORTES), f"../{CLINICA_B}", EXIT_USAGE),
    ],
    ids=[
        "menos_de_300_unidades_mesmo_com_mais_de_300_linhas",
        "nenhum_corte_com_unidade",
        "unidades_de_outra_clinica",
        "tenant_vazio",
        "tenant_com_caminho_relativo",
    ],
)
def test_treino_que_nao_pode_gerar_artefato_sai_com_codigo_proprio_e_nao_grava_nada(
    lotes: dict[tuple[str, date], Lote], tenant_id: str, codigo_esperado: int, tmp_path: Path
) -> None:
    codigos_de_erro = {
        EXIT_USAGE,
        EXIT_LEAKAGE,
        EXIT_BELOW_MINIMUM_UNITS,
        EXIT_NO_TRAINING_UNITS,
        EXIT_IDENTITY_MISMATCH,
    }

    codigo = treinar(FonteDeTreinoFalsa(lotes), tmp_path / "artefatos", tenant_id)

    assert codigo == codigo_esperado
    assert len(codigos_de_erro) == 5
    assert EXIT_OK not in codigos_de_erro
    assert [caminho for caminho in tmp_path.rglob("*") if caminho.is_file()] == []


def test_cada_clinica_tem_o_seu_diretorio_e_um_artefato_so_com_o_dado_dela(
    tmp_path: Path,
) -> None:
    lotes_a = lotes_da_clinica(CLINICA_A, CORTES)
    lotes_b = lotes_da_clinica(CLINICA_B, CORTES, procedimentos=PROCEDIMENTOS_B)
    fonte = FonteDeTreinoFalsa({**lotes_a, **lotes_b})

    codigo = treinar(fonte, tmp_path, CLINICA_A, CLINICA_B)

    assert codigo == EXIT_OK
    assert sorted(fonte.chamadas) == sorted(
        (tenant_id, corte) for tenant_id in (CLINICA_A, CLINICA_B) for corte in CORTES
    )
    assert sorted(caminho.name for caminho in tmp_path.iterdir()) == sorted([CLINICA_A, CLINICA_B])
    for tenant_id, lotes in ((CLINICA_A, lotes_a), (CLINICA_B, lotes_b)):
        manifest = manifest_de(tmp_path, tenant_id)
        esperado = conjunto_esperado(lotes, tenant_id)
        assert sorted(arquivo.name for arquivo in (tmp_path / tenant_id).iterdir()) == [
            "manifest.json",
            "model.joblib",
        ]
        assert manifest["training_set_sha256"] == esperado.sha256
        assert manifest["catalog"] == esperado.catalog
        assert manifest["model_sha256"] == sha256_do_modelo(tmp_path, tenant_id)
    assert (
        manifest_de(tmp_path, CLINICA_A)["model_version"]
        != manifest_de(tmp_path, CLINICA_B)["model_version"]
    )
