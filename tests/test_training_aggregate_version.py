import io
from pathlib import Path

from app.core.config import Settings
from app.training import EXIT_IDENTITY_MISMATCH, run
from tests.test_training_cli import (
    argumentos,
    arquivos_gravados,
    dados_da_clinica,
    fabrica_de,
    fonte_de,
)
from tests.test_training_dataset import CLINICA_A

VERSAO_DE_OUTRO_BUILD = "v4"


def test_build_inteiro_coerente_em_versao_diferente_da_que_a_rota_le_deixa_a_clinica_sem_artefato(
    tmp_path: Path,
) -> None:
    propensoes, sequencias = dados_da_clinica(CLINICA_A)
    outro_build = (
        {
            chave: agregado.model_copy(update={"feature_version": VERSAO_DE_OUTRO_BUILD})
            for chave, agregado in propensoes.items()
        },
        {
            chave: agregado.model_copy(update={"feature_version": VERSAO_DE_OUTRO_BUILD})
            for chave, agregado in sequencias.items()
        },
    )
    erro = io.StringIO()

    codigo = run(
        argumentos(CLINICA_A, saida=tmp_path),
        settings=Settings(_env_file=None),
        source_factory=fabrica_de(fonte_de(outro_build)),
        stdout=io.StringIO(),
        stderr=erro,
    )

    assert codigo == EXIT_IDENTITY_MISMATCH
    assert arquivos_gravados(tmp_path) == []
    assert CLINICA_A in erro.getvalue()
