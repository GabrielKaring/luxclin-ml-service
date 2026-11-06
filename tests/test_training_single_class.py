import io
from pathlib import Path

from app.core.config import Settings
from app.training import EXIT_SINGLE_CLASS, run
from tests.test_training_cli import (
    PROCEDIMENTOS_B,
    Dados,
    argumentos,
    arquivos_gravados,
    dados_da_clinica,
    fabrica_de,
    fonte_de,
)
from tests.test_training_dataset import CLINICA_A, CLINICA_B, PROC_A, agregado_de


def com_um_destino_so(dados: Dados) -> Dados:
    propensoes, sequencias = dados
    return propensoes, {
        (tenant_id, ultimo, faixa): agregado_de(
            tenant_id,
            ultimo,
            faixa,
            {PROC_A: sum(transicao.patients_count for transicao in agregado.next_procedures)},
        )
        for (tenant_id, ultimo, faixa), agregado in sequencias.items()
    }


def test_clinica_com_um_rotulo_so_fica_sem_artefato_com_codigo_proprio_e_as_outras_seguem(
    tmp_path: Path,
) -> None:
    fonte = fonte_de(
        com_um_destino_so(dados_da_clinica(CLINICA_A)),
        dados_da_clinica(CLINICA_B, PROCEDIMENTOS_B),
    )
    erro = io.StringIO()

    codigo = run(
        argumentos(CLINICA_A, CLINICA_B, saida=tmp_path),
        settings=Settings(_env_file=None),
        source_factory=fabrica_de(fonte),
        stdout=io.StringIO(),
        stderr=erro,
    )

    assert codigo == EXIT_SINGLE_CLASS
    assert arquivos_gravados(tmp_path) == [
        Path(CLINICA_B, "manifest.json"),
        Path(CLINICA_B, "model.joblib"),
    ]
    assert CLINICA_A in erro.getvalue()
    assert "Traceback" not in erro.getvalue()
