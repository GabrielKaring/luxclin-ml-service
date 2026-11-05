import errno
import io
from datetime import date
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pytest
from threadpoolctl import threadpool_limits

from app.core.config import Settings
from app.gateways.feature_store import FeatureStoreRateLimitedError, FeatureStoreUnavailableError
from app.models.evaluation import EvaluationUnitsSnapshot
from app.training import EXIT_ABORTED, EXIT_NOT_CONVERGED, EXIT_OK, EXIT_USAGE, run
from app.training.dataset import TrainingSource
from app.training.train import HYPERPARAMETERS
from tests.test_evaluation_rate_limit import SonoFalso
from tests.test_training_cli import (
    PISO_DE_UNIDADES,
    PROCEDIMENTOS_B,
    UNIDADES_POR_CORTE,
    conjunto_esperado,
    fabrica_de,
    lotes_da_clinica,
    manifest_de,
    sha256_do_modelo,
    treinar,
    unidades_de_treino,
)
from tests.test_training_dataset import (
    CLINICA_A,
    CLINICA_B,
    CORTE_180,
    CORTES,
    FonteDeTreinoFalsa,
    lote,
)

CLINICA_C = "clinica-c"
PREFIXOS_PADRONIZADOS = ("count_lifetime=", "log1p_days_since_last=")
VOLUMES_PADRONIZADOS = ("appointments_count_lifetime", "distinct_procedures_lifetime")
MENSAGEM_DA_FONTE = "corpo-devolvido-pela-fonte-que-nao-pode-ir-para-o-log"


def arquivos_gravados(raiz: Path) -> list[Path]:
    return sorted(caminho.relative_to(raiz) for caminho in raiz.rglob("*") if caminho.is_file())


def run_cli(argv: list[str], fonte: TrainingSource, erro: io.StringIO) -> int:
    return run(
        argv,
        settings=Settings(_env_file=None),
        source_factory=fabrica_de(fonte),
        stdout=io.StringIO(),
        stderr=erro,
    )


def run_com_sono(argv: list[str], fonte: TrainingSource, erro: io.StringIO, sono: SonoFalso) -> int:
    return run(
        argv,
        settings=Settings(_env_file=None),
        source_factory=fabrica_de(fonte),
        stdout=io.StringIO(),
        stderr=erro,
        sleep=sono,
    )


def argumentos(*tenant_ids: str, extra: tuple[str, ...] = ()) -> list[str]:
    pares = [item for tenant_id in tenant_ids for item in ("--tenant-id", tenant_id)]
    return [
        *pares,
        *("--evaluation-cutoff", "2026-04-18", "--algorithm", "logreg", "--seed", "2026"),
        *extra,
    ]


class FonteQueLimitaUmCorteUmaVez:
    """Repassa à fonte falsa, mas a primeira busca do corte indicado responde 429."""

    def __init__(
        self, fonte: FonteDeTreinoFalsa, corte: tuple[str, date], retry_after_seconds: int
    ) -> None:
        self._fonte = fonte
        self._corte = corte
        self._retry_after_seconds = retry_after_seconds
        self.limitou = False

    async def fetch_evaluation_units(
        self, *, tenant_id: str, feature_date: date
    ) -> EvaluationUnitsSnapshot:
        if (tenant_id, feature_date) == self._corte and not self.limitou:
            self.limitou = True
            raise FeatureStoreRateLimitedError(retry_after_seconds=self._retry_after_seconds)
        return await self._fonte.fetch_evaluation_units(
            tenant_id=tenant_id, feature_date=feature_date
        )


def test_clinica_que_falha_nao_grava_nada_nao_interrompe_as_outras_e_o_cli_sai_com_o_primeiro_erro(
    tmp_path: Path,
) -> None:
    lotes_c = lotes_da_clinica(CLINICA_C, CORTES[1:])
    lotes_c[(CLINICA_C, CORTE_180)] = lote(
        unidades_de_treino(PISO_DE_UNIDADES - 3 * UNIDADES_POR_CORTE - 1, inicio=900),
        feature_date=CORTE_180,
        tenant_id=CLINICA_C,
    )
    fonte = FonteDeTreinoFalsa(
        {
            (CLINICA_A, CORTE_180): FeatureStoreUnavailableError(MENSAGEM_DA_FONTE),
            **lotes_da_clinica(CLINICA_B, CORTES, procedimentos=PROCEDIMENTOS_B),
            **lotes_c,
        }
    )
    argv = [
        *("--tenant-id", CLINICA_A, "--tenant-id", CLINICA_B, "--tenant-id", CLINICA_C),
        *("--evaluation-cutoff", "2026-04-18", "--algorithm", "logreg", "--seed", "2026"),
        *("--out", str(tmp_path)),
    ]
    erro = io.StringIO()

    codigo = run_cli(argv, fonte, erro)

    assert codigo == EXIT_ABORTED
    assert arquivos_gravados(tmp_path) == [
        Path(CLINICA_B, "manifest.json"),
        Path(CLINICA_B, "model.joblib"),
    ]
    assert CLINICA_A in erro.getvalue()
    assert CLINICA_C in erro.getvalue()
    assert MENSAGEM_DA_FONTE not in erro.getvalue()


def test_ajuste_que_nao_converge_sai_com_codigo_proprio_e_nao_grava_artefato(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setitem(HYPERPARAMETERS["logreg"], "max_iter", 1)
    fonte = FonteDeTreinoFalsa(lotes_da_clinica(CLINICA_A, CORTES))

    codigo = treinar(fonte, tmp_path, CLINICA_A, algoritmo="logreg")

    assert codigo == EXIT_NOT_CONVERGED
    assert arquivos_gravados(tmp_path) == []


def test_model_joblib_do_hgb_nao_depende_do_numero_de_threads_da_maquina(tmp_path: Path) -> None:
    shas: set[str] = set()
    for threads in (1, 4):
        saida = tmp_path / str(threads)
        fonte = FonteDeTreinoFalsa(lotes_da_clinica(CLINICA_A, CORTES))
        with threadpool_limits(limits=threads):
            assert treinar(fonte, saida, CLINICA_A, algoritmo="hgb") == EXIT_OK
        shas.add(sha256_do_modelo(saida, CLINICA_A))

    assert len(shas) == 1


def conteudo_de(diretorio: Path) -> dict[Path, bytes]:
    return {
        caminho.relative_to(diretorio): caminho.read_bytes()
        for caminho in diretorio.rglob("*")
        if caminho.is_file()
    }


@pytest.mark.parametrize(
    "arquivos_antigos",
    [{}, {"model.joblib": b"modelo-antigo", "manifest.json": b'{"model_version": "antigo"}'}],
    ids=["diretorio_vazio", "artefato_anterior"],
)
def test_clinica_com_diretorio_ja_existente_sai_com_uso_sem_pedir_dado_e_sem_tocar_no_que_ha_la(
    arquivos_antigos: dict[str, bytes], tmp_path: Path
) -> None:
    ocupado = tmp_path / CLINICA_A
    ocupado.mkdir()
    for nome, conteudo in arquivos_antigos.items():
        (ocupado / nome).write_bytes(conteudo)
    antes = conteudo_de(ocupado)
    fonte = FonteDeTreinoFalsa(
        {
            **lotes_da_clinica(CLINICA_A, CORTES),
            **lotes_da_clinica(CLINICA_B, CORTES, procedimentos=PROCEDIMENTOS_B),
        }
    )
    erro = io.StringIO()

    codigo = run_cli(argumentos(CLINICA_A, CLINICA_B, extra=("--out", str(tmp_path))), fonte, erro)

    assert codigo == EXIT_USAGE
    assert [chamada for chamada in fonte.chamadas if chamada[0] == CLINICA_A] == []
    assert conteudo_de(ocupado) == antes
    assert sorted(conteudo_de(tmp_path / CLINICA_B)) == [
        Path("manifest.json"),
        Path("model.joblib"),
    ]
    assert CLINICA_A in erro.getvalue()


def test_429_transitorio_e_repetido_depois_do_retry_after_e_grava_o_mesmo_artefato(
    tmp_path: Path,
) -> None:
    limpa, limitada = tmp_path / "limpa", tmp_path / "limitada"
    assert (
        run_cli(
            argumentos(CLINICA_A, extra=("--out", str(limpa))),
            FonteDeTreinoFalsa(lotes_da_clinica(CLINICA_A, CORTES)),
            io.StringIO(),
        )
        == EXIT_OK
    )
    fonte = FonteQueLimitaUmCorteUmaVez(
        FonteDeTreinoFalsa(lotes_da_clinica(CLINICA_A, CORTES)),
        (CLINICA_A, CORTES[2]),
        retry_after_seconds=11,
    )
    sono = SonoFalso()

    codigo = run_com_sono(
        argumentos(CLINICA_A, extra=("--out", str(limitada))), fonte, io.StringIO(), sono
    )

    assert codigo == EXIT_OK
    assert fonte.limitou
    assert sono.esperas == [11]
    assert sha256_do_modelo(limitada, CLINICA_A) == sha256_do_modelo(limpa, CLINICA_A)


@pytest.mark.parametrize(
    ("retry_after", "novas_tentativas", "esperas", "redacao"),
    [
        (None, 2, [60, 60], "429"),
        (301, 2, [], "teto de 300 s"),
    ],
    ids=["tentativas_esgotadas", "retry_after_acima_do_teto"],
)
def test_429_persistente_deixa_a_clinica_sem_artefato_com_mensagem_de_limite_de_taxa(
    retry_after: int | None,
    novas_tentativas: int,
    esperas: list[int],
    redacao: str,
    tmp_path: Path,
) -> None:
    fonte = FonteDeTreinoFalsa(
        {(CLINICA_A, CORTE_180): FeatureStoreRateLimitedError(retry_after_seconds=retry_after)}
    )
    sono = SonoFalso()
    erro = io.StringIO()
    extra = ("--rate-limit-retries", str(novas_tentativas), "--out", str(tmp_path))

    codigo = run_com_sono(argumentos(CLINICA_A, extra=extra), fonte, erro, sono)

    assert codigo == EXIT_ABORTED
    assert arquivos_gravados(tmp_path) == []
    assert sono.esperas == esperas
    assert fonte.chamadas.count((CLINICA_A, CORTE_180)) == 1 + len(esperas)
    assert "Traceback" not in erro.getvalue()
    ultima = erro.getvalue().rstrip("\n").splitlines()[-1]
    assert CLINICA_A in ultima
    assert "limite de taxa" in ultima
    assert redacao in ultima
    assert "a feature store falhou" not in ultima


def test_padronizador_da_logreg_usa_media_e_variancia_ponderadas_pelos_pesos_das_unidades(
    tmp_path: Path,
) -> None:
    lotes = lotes_da_clinica(CLINICA_A, CORTES)
    conjunto = conjunto_esperado(lotes, CLINICA_A)
    assert treinar(FonteDeTreinoFalsa(lotes), tmp_path, CLINICA_A, algoritmo="logreg") == EXIT_OK
    colunas = manifest_de(tmp_path, CLINICA_A)["feature_columns"]
    padronizadas = [
        indice
        for indice, nome in enumerate(colunas)
        if nome.startswith(PREFIXOS_PADRONIZADOS) or nome in VOLUMES_PADRONIZADOS
    ]
    linhas = np.asarray(conjunto.rows, dtype=np.float64)[:, padronizadas]
    pesos = np.asarray(conjunto.weights, dtype=np.float64)
    media_ponderada = np.average(linhas, axis=0, weights=pesos)
    variancia_ponderada = np.average((linhas - media_ponderada) ** 2, axis=0, weights=pesos)
    assert not np.allclose(media_ponderada, linhas.mean(axis=0))
    modelo: Any = joblib.load(tmp_path / CLINICA_A / "model.joblib")
    padronizador = modelo.named_steps["scale"].named_transformers_["standardized"]

    np.testing.assert_allclose(padronizador.mean_, media_ponderada)
    np.testing.assert_allclose(padronizador.var_, variancia_ponderada)


def test_gravacao_que_falha_no_meio_nao_deixa_resto_da_clinica_e_as_outras_seguem(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    dump_real = joblib.dump
    falhou: list[Path] = []

    def dump_que_enche_o_disco_na_primeira_vez(valor: Any, destino: Path) -> Any:
        if falhou:
            return dump_real(valor, destino)
        falhou.append(destino)
        Path(destino).write_bytes(b"metade-do-modelo")
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr("app.training.artifact.joblib.dump", dump_que_enche_o_disco_na_primeira_vez)
    fonte = FonteDeTreinoFalsa(
        {
            **lotes_da_clinica(CLINICA_A, CORTES),
            **lotes_da_clinica(CLINICA_B, CORTES, procedimentos=PROCEDIMENTOS_B),
        }
    )
    erro = io.StringIO()

    codigo = run_cli(argumentos(CLINICA_A, CLINICA_B, extra=("--out", str(tmp_path))), fonte, erro)

    assert codigo == EXIT_ABORTED
    assert falhou
    assert sorted(caminho.relative_to(tmp_path) for caminho in tmp_path.rglob("*")) == [
        Path(CLINICA_B),
        Path(CLINICA_B, "manifest.json"),
        Path(CLINICA_B, "model.joblib"),
    ]
    assert CLINICA_A in erro.getvalue()
    assert "Traceback" not in erro.getvalue()
