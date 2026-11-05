"""O treino do próximo procedimento: um artefato por clínica, nos cortes do ADR 0025.

O pacote expõe o comando e os códigos de saída sem carregar o scikit-learn; o corpo do comando
fica em `app.training.cli` e só é importado quando o comando roda.
"""

import asyncio
from collections.abc import Sequence
from typing import TYPE_CHECKING, TextIO

if TYPE_CHECKING:
    from app.core.config import Settings
    from app.evaluation.rate_limit import Sleep
    from app.training.cli import SourceFactory

EXIT_OK = 0
EXIT_ABORTED = 1
EXIT_USAGE = 2
EXIT_LEAKAGE = 3
EXIT_IDENTITY_MISMATCH = 4
EXIT_NO_TRAINING_UNITS = 5
EXIT_BELOW_MINIMUM_UNITS = 6
EXIT_NOT_CONVERGED = 7
EXIT_SINGLE_CLASS = 8


def run(
    argv: Sequence[str],
    *,
    settings: "Settings | None" = None,
    source_factory: "SourceFactory | None" = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    sleep: "Sleep" = asyncio.sleep,
) -> int:
    """Treina cada clínica e devolve 0, ou o código da primeira clínica que ficou sem artefato.

    Sem `source_factory`, a fonte é a feature store por HTTP.
    """
    from app.gateways.feature_store import http_feature_store
    from app.training import cli

    return cli.run(
        argv,
        settings=settings,
        source_factory=source_factory if source_factory is not None else http_feature_store,
        stdout=stdout,
        stderr=stderr,
        sleep=sleep,
    )
