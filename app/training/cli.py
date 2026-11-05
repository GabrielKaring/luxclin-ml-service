"""O corpo do comando de treino: argumentos, laço por clínica e o código de saída."""

import argparse
import asyncio
import contextlib
import logging
import sys
from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import TextIO

from app.core.cli_args import iso_date, non_negative_int
from app.core.config import Settings, get_settings
from app.core.logging import logging_to
from app.evaluation.rate_limit import (
    DEFAULT_MAX_RATE_LIMIT_RETRIES,
    RateLimitRetriesExhaustedError,
    RateLimitRetryingUnitsSource,
    RetryAfterAboveCeilingError,
    Sleep,
    rate_limit_failure_reason,
)
from app.gateways.feature_store import (
    FeatureStoreError,
    http_feature_store,
    is_safe_identifier,
    log_feature_store_token_status,
)
from app.services.next_procedure_evaluation import EvaluationIdentityMismatchError
from app.training import (
    EXIT_ABORTED,
    EXIT_BELOW_MINIMUM_UNITS,
    EXIT_IDENTITY_MISMATCH,
    EXIT_LEAKAGE,
    EXIT_NO_TRAINING_UNITS,
    EXIT_NOT_CONVERGED,
    EXIT_OK,
    EXIT_SINGLE_CLASS,
    EXIT_USAGE,
)
from app.training.artifact import write_artifact
from app.training.dataset import (
    NoTrainingUnitsError,
    TrainingLeakageError,
    TrainingSource,
    build_training_set,
)
from app.training.train import (
    ALGORITHMS,
    Algorithm,
    BelowMinimumUnitsError,
    SingleClassError,
    TrainingDidNotConvergeError,
    fit_model,
)

OUTCOME_HORIZON_DAYS = 180
TRAINING_CUTOFF_OFFSETS_DAYS = (180, 210, 240, 270)
MAX_SEED = 2**32 - 1

SourceFactory = Callable[[Settings], AbstractAsyncContextManager[TrainingSource]]

logger = logging.getLogger(__name__)


class OutputDirectoryTakenError(RuntimeError):
    """O diretório de saída da clínica já existe, e o comando não sobrescreve artefato."""


_CLINIC_FAILURES: tuple[tuple[type[Exception], int, str], ...] = (
    (
        OutputDirectoryTakenError,
        EXIT_USAGE,
        "o diretório de saída da clínica já existe, e o treino não sobrescreve artefato; "
        "use um --out limpo",
    ),
    (TrainingLeakageError, EXIT_LEAKAGE, "corte de treino com desfecho depois da avaliação"),
    (
        EvaluationIdentityMismatchError,
        EXIT_IDENTITY_MISMATCH,
        "a fonte devolveu unidades que não correspondem ao pedido",
    ),
    (NoTrainingUnitsError, EXIT_NO_TRAINING_UNITS, "nenhum corte de treino trouxe unidade"),
    (BelowMinimumUnitsError, EXIT_BELOW_MINIMUM_UNITS, "unidades de treino abaixo do piso"),
    (SingleClassError, EXIT_SINGLE_CLASS, "todas as linhas de treino têm o mesmo rótulo"),
    (TrainingDidNotConvergeError, EXIT_NOT_CONVERGED, "o ajuste do modelo não convergiu"),
    (RateLimitRetriesExhaustedError, EXIT_ABORTED, "limite de taxa da feature store"),
    (RetryAfterAboveCeilingError, EXIT_ABORTED, "limite de taxa da feature store"),
    (FeatureStoreError, EXIT_ABORTED, "a feature store falhou ao entregar as unidades"),
    (OSError, EXIT_ABORTED, "a gravação do artefato falhou"),
)


@dataclass(frozen=True)
class TrainingArgs:
    tenant_ids: list[str]
    evaluation_cutoff: date
    algorithm: Algorithm
    seed: int
    out: Path
    rate_limit_retries: int


@dataclass(frozen=True)
class ClinicFailure:
    tenant_id: str
    exit_code: int
    reason: str


def training_cutoffs(evaluation_cutoff: date) -> list[date]:
    """Os cortes de treino fixos, relativos à data de avaliação T (ADR 0025, item 1)."""
    return [evaluation_cutoff - timedelta(days=days) for days in TRAINING_CUTOFF_OFFSETS_DAYS]


def parse_args(argv: Sequence[str]) -> TrainingArgs:
    """Lê as clínicas, T, o algoritmo, a semente, o diretório de saída e as novas tentativas."""
    parser = argparse.ArgumentParser(
        prog="python -m app.training",
        description=(
            "Treina o modelo do próximo procedimento de cada clínica nos cortes T-180, T-210, "
            "T-240 e T-270 e grava o model.joblib e o manifest.json em DIR/<tenant_id>/, que não "
            "pode existir antes."
        ),
    )
    parser.add_argument(
        "--tenant-id",
        required=True,
        action="append",
        dest="tenant_ids",
        type=_tenant_id,
        metavar="TENANT_ID",
        help="clínica treinada; repita a opção para cada clínica",
    )
    parser.add_argument(
        "--evaluation-cutoff",
        required=True,
        type=iso_date,
        metavar="AAAA-MM-DD",
        help="data de avaliação T, da qual saem os cortes de treino",
    )
    parser.add_argument("--algorithm", required=True, choices=ALGORITHMS)
    parser.add_argument(
        "--seed",
        required=True,
        type=_seed,
        metavar="N",
        help=f"semente passada como random_state, de 0 a {MAX_SEED}",
    )
    parser.add_argument(
        "--out",
        required=True,
        type=Path,
        metavar="DIR",
        help="diretório onde cada clínica ganha o seu subdiretório, novo, com o artefato",
    )
    parser.add_argument(
        "--rate-limit-retries",
        type=non_negative_int,
        default=DEFAULT_MAX_RATE_LIMIT_RETRIES,
        metavar="N",
        help=(
            "quantas novas tentativas cada busca faz quando a feature store responde 429, "
            f"esperando o Retry-After antes de cada uma; padrão {DEFAULT_MAX_RATE_LIMIT_RETRIES}, "
            "0 desliga"
        ),
    )
    namespace = parser.parse_args(list(argv))
    return TrainingArgs(
        tenant_ids=list(dict.fromkeys(namespace.tenant_ids)),
        evaluation_cutoff=namespace.evaluation_cutoff,
        algorithm=namespace.algorithm,
        seed=namespace.seed,
        out=namespace.out,
        rate_limit_retries=namespace.rate_limit_retries,
    )


def run(
    argv: Sequence[str],
    *,
    settings: Settings | None = None,
    source_factory: SourceFactory = http_feature_store,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    sleep: Sleep = asyncio.sleep,
) -> int:
    """Treina cada clínica e devolve 0, ou o código da primeira clínica que ficou sem artefato.

    A clínica que falha não grava nada e não interrompe as outras.
    """
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            args = parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else EXIT_USAGE
    with logging_to(err, logging.INFO):
        resolved = settings if settings is not None else get_settings()
        log_feature_store_token_status(resolved)
        failures = asyncio.run(_train_clinics(source_factory, resolved, args, out, sleep))
    for failure in failures:
        err.write(f"A clínica {failure.tenant_id} ficou sem artefato: {failure.reason}\n")
    return failures[0].exit_code if failures else EXIT_OK


async def _train_clinics(
    source_factory: SourceFactory,
    settings: Settings,
    args: TrainingArgs,
    out: TextIO,
    sleep: Sleep,
) -> list[ClinicFailure]:
    failures: list[ClinicFailure] = []
    async with source_factory(settings) as source:
        retrying = RateLimitRetryingUnitsSource(
            source, max_retries=args.rate_limit_retries, sleep=sleep
        )
        for tenant_id in args.tenant_ids:
            try:
                model_version = await _train_clinic(retrying, settings, args, tenant_id)
            except tuple(error for error, _, _ in _CLINIC_FAILURES) as exc:
                failures.append(_failure(tenant_id, exc))
                continue
            out.write(f"Clínica {tenant_id}: artefato gravado, model_version={model_version}\n")
    return failures


async def _train_clinic(
    source: TrainingSource, settings: Settings, args: TrainingArgs, tenant_id: str
) -> str:
    directory = args.out / tenant_id
    if directory.exists():
        raise OutputDirectoryTakenError
    cutoffs = training_cutoffs(args.evaluation_cutoff)
    training_set = await build_training_set(
        source,
        settings,
        tenant_id=tenant_id,
        evaluation_cutoff=args.evaluation_cutoff,
        cutoffs=cutoffs,
        horizon_days=OUTCOME_HORIZON_DAYS,
    )
    fitted = fit_model(
        training_set, algorithm=args.algorithm, seed=args.seed, age_bands=settings.age_bands
    )
    manifest = write_artifact(
        directory,
        fitted,
        training_set,
        algorithm=args.algorithm,
        seed=args.seed,
        evaluation_cutoff=args.evaluation_cutoff,
        requested_cutoffs=cutoffs,
    )
    logger.info(
        "Artefato de treino gravado: tenant_id=%s model_version=%s model_sha256=%s "
        "feature_version=%s unidades=%d linhas=%d cortes_usados=%s.",
        tenant_id,
        manifest["model_version"],
        manifest["model_sha256"],
        manifest["feature_version"],
        manifest["training_units"],
        manifest["training_rows"],
        ",".join(manifest["used_cutoffs"]),
    )
    return str(manifest["model_version"])


def _failure(tenant_id: str, exc: Exception) -> ClinicFailure:
    """O código e o motivo pelo tipo do erro, sem repetir o que a fonte devolveu."""
    exit_code, reason = next(
        (code, reason) for error, code, reason in _CLINIC_FAILURES if isinstance(exc, error)
    )
    logger.warning("Treino da clínica sem artefato: tenant_id=%s motivo=%s.", tenant_id, reason)
    return ClinicFailure(tenant_id=tenant_id, exit_code=exit_code, reason=_detailed(exc, reason))


def _detailed(exc: Exception, reason: str) -> str:
    """O motivo com o detalhe que é do próprio comando: o piso ou a espera do limite de taxa."""
    if isinstance(exc, RateLimitRetriesExhaustedError | RetryAfterAboveCeilingError):
        return f"{rate_limit_failure_reason(exc)} Rode de novo mais tarde."
    if isinstance(exc, BelowMinimumUnitsError):
        return f"{exc}."
    return f"{reason}."


def _tenant_id(raw: str) -> str:
    if not is_safe_identifier(raw):
        raise argparse.ArgumentTypeError(
            "tenant_id vazio ou com caractere fora de letras, dígitos, ponto, hífen e sublinhado"
        )
    return raw


def _seed(raw: str) -> int:
    if not raw.isascii() or not raw.isdigit() or int(raw) > MAX_SEED:
        raise argparse.ArgumentTypeError(f"semente fora de 0 a {MAX_SEED}: {raw!r}")
    return int(raw)
