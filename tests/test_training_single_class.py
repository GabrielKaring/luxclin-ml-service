import io
from datetime import date
from pathlib import Path

import pytest

from app.core.config import Settings
from app.training import EXIT_SINGLE_CLASS, run
from tests.test_training_cli import (
    ALGORITMOS,
    PROCEDIMENTOS_B,
    fabrica_de,
    lotes_da_clinica,
)
from tests.test_training_dataset import (
    CLINICA_A,
    CLINICA_B,
    CORTES,
    PROC_A,
    FonteDeTreinoFalsa,
    Lote,
    lote,
)


def lotes_com_um_desfecho_so(tenant_id: str) -> dict[tuple[str, date], Lote]:
    return {
        chave: lote(
            [
                unidade.model_copy(update={"outcome_procedure_ids": [PROC_A]})
                for unidade in original.units
            ],
            feature_date=chave[1],
            tenant_id=tenant_id,
        )
        for chave, original in lotes_da_clinica(tenant_id, CORTES).items()
        if not isinstance(original, Exception)
    }


@pytest.mark.parametrize("algoritmo", ALGORITMOS)
def test_clinica_com_um_rotulo_so_fica_sem_artefato_com_codigo_proprio_e_as_outras_seguem(
    algoritmo: str, tmp_path: Path
) -> None:
    fonte = FonteDeTreinoFalsa(
        {
            **lotes_com_um_desfecho_so(CLINICA_A),
            **lotes_da_clinica(CLINICA_B, CORTES, procedimentos=PROCEDIMENTOS_B),
        }
    )
    erro = io.StringIO()
    argv = [
        *("--tenant-id", CLINICA_A, "--tenant-id", CLINICA_B),
        *("--evaluation-cutoff", "2026-04-18", "--algorithm", algoritmo, "--seed", "2026"),
        *("--out", str(tmp_path)),
    ]

    codigo = run(
        argv,
        settings=Settings(_env_file=None),
        source_factory=fabrica_de(fonte),
        stdout=io.StringIO(),
        stderr=erro,
    )

    assert codigo == EXIT_SINGLE_CLASS
    assert sorted(
        caminho.relative_to(tmp_path) for caminho in tmp_path.rglob("*") if caminho.is_file()
    ) == [Path(CLINICA_B, "manifest.json"), Path(CLINICA_B, "model.joblib")]
    assert CLINICA_A in erro.getvalue()
    assert "Traceback" not in erro.getvalue()
