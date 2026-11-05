import argparse
import asyncio
import contextlib
import logging
import math
import re
import sys
from collections.abc import AsyncIterator, Callable, Iterator, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TextIO

import httpx

from app.core.config import Settings, get_settings
from app.core.logging import JsonLogFormatter
from app.evaluation.rate_limit import (
    DEFAULT_MAX_RATE_LIMIT_RETRIES,
    DEFAULT_RETRY_AFTER_SECONDS,
    MAX_RETRY_AFTER_SECONDS,
    RateLimitRetriesExhaustedError,
    RateLimitRetryingSource,
    RetryAfterAboveCeilingError,
    Sleep,
)
from app.gateways.feature_store import (
    EvaluationRequestRejectedError,
    FeatureDateNotMaterializedError,
    FeatureStoreError,
    HttpFeatureStoreGateway,
    log_feature_store_token_status,
)
from app.models.evaluation import ClinicEvaluation, GateResult
from app.services import next_procedure_service, propensity_service
from app.services.cohort import AggregateIdentityMismatchError, UnknownAgeBandError
from app.services.feature_service import (
    FeatureDateNotHonoredError,
    FutureFeatureDateError,
    SnapshotIdentityMismatchError,
)
from app.services.next_procedure_evaluation import (
    GATE_PERCENTILE,
    EvaluationIdentityMismatchError,
    EvaluationSource,
    evaluate_clinic,
    evaluate_gate,
)

EXIT_OK = 0
EXIT_ABORTED = 1
EXIT_USAGE = 2

SourceFactory = Callable[[Settings], AbstractAsyncContextManager[EvaluationSource]]

_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")

_ABORTING_ERRORS: tuple[type[Exception], ...] = (
    EvaluationIdentityMismatchError,
    FeatureStoreError,
    SnapshotIdentityMismatchError,
    AggregateIdentityMismatchError,
    FeatureDateNotHonoredError,
    FutureFeatureDateError,
    UnknownAgeBandError,
)

LIMITATIONS = (
    "status e exclusão dos atendimentos lidos no estado de hoje, não no de T (viés de seleção); "
    "a coorte da regra só tem quem voltou até T; o teto de 180 dias da regra conta a partir de X, "
    "e não de T; só entra quem voltou no horizonte; um feature_version só por resposta, o da "
    "última linha escrita em T; corte único, sem janela deslizante. Detalhe em "
    "docs/adr/0021-contrato-das-unidades-de-avaliacao.md e "
    "docs/adr/0024-transicao-para-o-dia-seguinte-de-atendimento.md."
)


class EvaluationAbortedError(RuntimeError):
    """A avaliação parou numa clínica, e nenhum resultado parcial sai."""


@dataclass(frozen=True)
class EvaluationArgs:
    feature_date: date
    tenant_ids: list[str]
    verbose: bool
    rate_limit_retries: int


def parse_args(argv: Sequence[str]) -> EvaluationArgs:
    """Lê T e as clínicas, sem repetir clínica e na ordem em que foram passadas."""
    parser = argparse.ArgumentParser(
        prog="python -m app.evaluation",
        description=(
            "Mede o hit@3 do próximo procedimento e do baseline por clínica em T e aplica o gate "
            "do p10 da razão."
        ),
    )
    parser.add_argument(
        "--feature-date",
        required=True,
        type=_iso_date,
        metavar="AAAA-MM-DD",
        help="data de corte T, no formato AAAA-MM-DD",
    )
    parser.add_argument(
        "--tenant-id",
        required=True,
        action="append",
        dest="tenant_ids",
        metavar="TENANT_ID",
        help="clínica avaliada; repita a opção para cada clínica",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help=(
            "escreve em stderr também os logs INFO: dois por unidade avaliada, um por lado, "
            "um por unidade excluída sem último procedimento, um por clínica e um por "
            "requisição HTTP"
        ),
    )
    parser.add_argument(
        "--rate-limit-retries",
        type=_non_negative_int,
        default=DEFAULT_MAX_RATE_LIMIT_RETRIES,
        metavar="N",
        help=(
            "quantas novas tentativas cada chamada faz quando a feature store responde 429, "
            "esperando o Retry-After (ou "
            f"{DEFAULT_RETRY_AFTER_SECONDS} s, se ele faltar) antes de cada uma; um Retry-After "
            f"acima de {MAX_RETRY_AFTER_SECONDS} s aborta; "
            f"padrão {DEFAULT_MAX_RATE_LIMIT_RETRIES}, 0 desliga"
        ),
    )
    namespace = parser.parse_args(list(argv))
    return EvaluationArgs(
        feature_date=namespace.feature_date,
        tenant_ids=list(dict.fromkeys(namespace.tenant_ids)),
        verbose=namespace.verbose,
        rate_limit_retries=namespace.rate_limit_retries,
    )


@contextlib.asynccontextmanager
async def http_source(settings: Settings) -> AsyncIterator[EvaluationSource]:
    """Abre um cliente HTTP para a execução inteira e entrega o gateway da feature store."""
    async with httpx.AsyncClient() as client:
        yield HttpFeatureStoreGateway(settings, client)


async def evaluate_clinics(
    source: EvaluationSource, settings: Settings, tenant_ids: list[str], feature_date: date
) -> list[ClinicEvaluation]:
    """Avalia uma clínica por vez, porque o balde da feature store é o mesmo das rotas servidas."""
    clinics: list[ClinicEvaluation] = []
    for tenant_id in tenant_ids:
        try:
            clinics.append(await evaluate_clinic(source, settings, tenant_id, feature_date))
        except FeatureDateNotMaterializedError:
            raise EvaluationAbortedError(
                f"A clínica {tenant_id} não tem snapshot materializado em {feature_date}: "
                f"rode ml:build-features --date={feature_date} no backend."
            ) from None
        except EvaluationRequestRejectedError:
            raise EvaluationAbortedError(
                f"A fonte recusou o corte {feature_date} na clínica {tenant_id}: confira se "
                "T + horizon_days ≤ hoje e se o tenant é um UUID."
            ) from None
        except RateLimitRetriesExhaustedError as exc:
            raise EvaluationAbortedError(
                f"A avaliação parou na clínica {tenant_id}: {_exhausted_reason(exc.max_retries)} "
                "Não é indisponibilidade: rode de novo mais tarde ou aumente --rate-limit-retries."
            ) from None
        except RetryAfterAboveCeilingError as exc:
            raise EvaluationAbortedError(
                f"A avaliação parou na clínica {tenant_id}: a feature store respondeu com o limite "
                f"de taxa (429) e pediu para esperar mais que o teto de {exc.ceiling_seconds} s. "
                "Não é indisponibilidade: rode de novo mais tarde."
            ) from None
        except _ABORTING_ERRORS as exc:
            raise EvaluationAbortedError(
                f"A avaliação parou na clínica {tenant_id}: {exc}"
            ) from None
    return clinics


def _exhausted_reason(max_retries: int) -> str:
    if max_retries == 0:
        return (
            "a feature store respondeu com o limite de taxa (429), e as novas tentativas estão "
            "desligadas por --rate-limit-retries 0."
        )
    retries = "1 nova tentativa" if max_retries == 1 else f"{max_retries} novas tentativas"
    return (
        "a feature store seguiu respondendo com o limite de taxa (429) depois de "
        f"{retries} da mesma chamada."
    )


def run(
    argv: Sequence[str],
    *,
    settings: Settings | None = None,
    source_factory: SourceFactory = http_source,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    sleep: Sleep = asyncio.sleep,
) -> int:
    """Executa a avaliação e devolve o código de saída: 0 com relatório, 1 abortada, 2 uso."""
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            args = parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else EXIT_USAGE
    with _logging_to(err, logging.INFO if args.verbose else logging.WARNING):
        resolved = settings if settings is not None else get_settings()
        log_feature_store_token_status(resolved)
        try:
            clinics = asyncio.run(_evaluate(source_factory, resolved, args, sleep))
        except EvaluationAbortedError as exc:
            err.write(f"{exc}\n")
            return EXIT_ABORTED
    out.write(render_report(args.feature_date, clinics, evaluate_gate(clinics)))
    return EXIT_OK


def render_report(feature_date: date, clinics: list[ClinicEvaluation], gate: GateResult) -> str:
    """Monta o relatório só com contagens, taxas, status, clínicas e eixos de identidade."""
    lines = [
        "Avaliação offline do hit@3: próximo procedimento contra o baseline",
        f"T (corte das features): {feature_date.isoformat()}",
        f"model_version: {next_procedure_service.MODEL_VERSION}",
        f"baseline_model_version: {propensity_service.MODEL_VERSION}",
        "",
    ]
    for clinic in clinics:
        lines.extend(_clinic_lines(clinic))
        lines.append("")
    lines.extend(_gate_lines(gate))
    lines.append("")
    lines.append(f"Limitações: {LIMITATIONS}")
    return "\n".join(lines) + "\n"


def _clinic_lines(clinic: ClinicEvaluation) -> list[str]:
    window_end = clinic.feature_date + timedelta(days=clinic.horizon_days)
    return [
        f"Clínica {clinic.tenant_id}",
        f"  status: {clinic.status}",
        f"  unidades no denominador: {clinic.evaluated_units}",
        f"  excluídas sem último procedimento: {clinic.excluded_without_last_procedure}",
        f"  hit@3 do modelo: {_hit_rate(clinic.model_hit_rate, clinic.model_hits, clinic)}",
        f"  hit@3 do baseline: "
        f"{_hit_rate(clinic.baseline_hit_rate, clinic.baseline_hits, clinic)}",
        f"  razão modelo/baseline: {_ratio(clinic.ratio, 'sem razão (clínica não avaliável)')}",
        f"  low_confidence: modelo {clinic.model_low_confidence}, "
        f"baseline {clinic.baseline_low_confidence}",
        f"  recorte: features em {clinic.feature_date.isoformat()}, "
        f"horizon_days {clinic.horizon_days}, desfecho em "
        f"({clinic.feature_date.isoformat()}, {window_end.isoformat()}]",
        f"  identidade: model_version={clinic.model_version} "
        f"baseline_model_version={clinic.baseline_model_version} "
        f"feature_version={clinic.feature_version} "
        f"feature_date={clinic.feature_date.isoformat()}",
    ]


def _gate_lines(gate: GateResult) -> list[str]:
    return [
        f"Gate (p{GATE_PERCENTILE} da razão pelo nearest-rank, aprovado com >= {gate.threshold}): "
        f"{gate.status}",
        f"  clínicas avaliáveis: {gate.evaluable_clinics}",
        f"  p{GATE_PERCENTILE}: {_ratio(gate.p10, 'sem valor (nenhuma clínica avaliável)')}",
        f"  abaixo do corte: {_tenants(gate.below_threshold)}",
        f"  abaixo do baseline: {_tenants(gate.below_baseline)}",
    ]


def _hit_rate(rate: float | None, hits: int, clinic: ClinicEvaluation) -> str:
    if rate is None:
        return "sem taxa (nenhuma unidade no denominador)"
    return f"{rate:.4f} ({hits}/{clinic.evaluated_units})"


def _ratio(value: float | None, missing: str) -> str:
    if value is None:
        return missing
    if math.isinf(value):
        return "∞ (baseline zerou)"
    return f"{value:.4f}"


def _tenants(tenant_ids: list[str]) -> str:
    return ", ".join(tenant_ids) if tenant_ids else "nenhuma"


def _non_negative_int(raw: str) -> int:
    if not raw.isascii() or not raw.isdigit():
        raise argparse.ArgumentTypeError(f"inteiro não negativo esperado: {raw!r}")
    return int(raw)


def _iso_date(raw: str) -> date:
    if not _ISO_DATE.fullmatch(raw):
        raise argparse.ArgumentTypeError(f"data fora do formato AAAA-MM-DD: {raw!r}")
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise argparse.ArgumentTypeError(f"data inexistente: {raw!r}") from None


async def _evaluate(
    source_factory: SourceFactory, settings: Settings, args: EvaluationArgs, sleep: Sleep
) -> list[ClinicEvaluation]:
    async with source_factory(settings) as source:
        retrying = RateLimitRetryingSource(source, max_retries=args.rate_limit_retries, sleep=sleep)
        return await evaluate_clinics(retrying, settings, args.tenant_ids, args.feature_date)


@contextlib.contextmanager
def _logging_to(stream: TextIO, level: int) -> Iterator[None]:
    """Manda os logs para o stream de erro durante a execução e restaura o logger raiz depois."""
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonLogFormatter())
    root = logging.getLogger()
    previous_level = root.level
    root.addHandler(handler)
    root.setLevel(level)
    try:
        yield
    finally:
        root.removeHandler(handler)
        root.setLevel(previous_level)
