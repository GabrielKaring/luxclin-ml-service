from pathlib import Path

from app.training import EXIT_OK
from tests.test_training_cli import (
    HIPERPARAMETROS,
    dados_da_clinica,
    fonte_de,
    manifest_de,
    treinar,
)
from tests.test_training_dataset import CLINICA_A


def test_manifest_gravado_pelo_comando_declara_o_algoritmo_ao_lado_dos_hiperparametros(
    tmp_path: Path,
) -> None:
    codigo = treinar(fonte_de(dados_da_clinica(CLINICA_A)), tmp_path, CLINICA_A)

    manifest = manifest_de(tmp_path, CLINICA_A)
    assert codigo == EXIT_OK
    assert manifest.get("algorithm") == "logreg"
    assert manifest["hyperparameters"] == HIPERPARAMETROS
