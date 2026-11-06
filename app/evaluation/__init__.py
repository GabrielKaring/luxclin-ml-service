import asyncio
import contextlib
import logging
import math
import sys
from collections.abc import Callable, Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import TextIO

from app.core.cli_args import (
    ArgumentParserExitError,
    NonExitingArgumentParser,
    existing_directory,
    iso_date,
    non_negative_int,
)
from app.core.config import Settings, get_settings
from app.core.logging import logging_to
from app.evaluation.rate_limit import (
    DEFAULT_MAX_RATE_LIMIT_RETRIES,
    DEFAULT_RETRY_AFTER_SECONDS,
    MAX_RETRY_AFTER_SECONDS,
    RateLimitRetriesExhaustedError,
    RateLimitRetryingSource,
    RetryAfterAboveCeilingError,
    Sleep,
    rate_limit_failure_reason,
)
from app.gateways.feature_store import (
    EvaluationRequestRejectedError,
    FeatureDateNotMaterializedError,
    FeatureStoreError,
    http_feature_store,
    log_feature_store_token_status,
)
from app.models.evaluation import (
    BandHits,
    ClinicEvaluation,
    GateResult,
    ModelName,
    RuleParityResult,
    UnfilteredHits,
)
from app.services import propensity_service
from app.services.cohort import AggregateIdentityMismatchError, UnknownAgeBandError
from app.services.feature_service import (
    FeatureDateNotHonoredError,
    FutureFeatureDateError,
    SnapshotIdentityMismatchError,
)
from app.services.next_procedure_evaluation import (
    GATE_PERCENTILE,
    MODEL_NAMES,
    RULE_MODEL_NAME,
    RULE_PARITY_NOT_APPLICABLE,
    TRAINED_MODEL_NAME,
    EvaluationIdentityMismatchError,
    EvaluationSource,
    ModelSelection,
    evaluate_clinic,
    evaluate_gate,
    evaluate_rule_parity,
)
from app.services.next_procedure_models import (
    RULE_ONLY,
    InconsistentArtifactError,
    NextProcedureModels,
    load_next_procedure_models,
)

logger = logging.getLogger(__name__)

EXIT_OK = 0
EXIT_ABORTED = 1
EXIT_USAGE = 2

SourceFactory = Callable[[Settings], AbstractAsyncContextManager[EvaluationSource]]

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


class TrainedAfterFeatureDateError(RuntimeError):
    """O artefato de uma clínica avaliada foi treinado em data posterior a T."""


@dataclass(frozen=True)
class EvaluationArgs:
    feature_date: date
    tenant_ids: list[str]
    verbose: bool
    rate_limit_retries: int
    models: tuple[ModelName, ...]
    model_dir: Path | None


def parse_args(argv: Sequence[str]) -> EvaluationArgs:
    """Lê T, as clínicas e os modelos, sem repetir nenhum e na ordem em que foram passados."""
    parser = NonExitingArgumentParser(
        prog="python -m app.evaluation",
        description=(
            "Mede o hit@3 do próximo procedimento e do baseline por clínica em T, aplica o gate "
            "do p10 da razão e o critério de não perder para a v0.3."
        ),
    )
    parser.add_argument(
        "--feature-date",
        required=True,
        type=iso_date,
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
            "escreve em stderr também os logs INFO: por unidade avaliada, um por modelo servido "
            "e um do baseline, um por unidade excluída sem último procedimento, um por clínica "
            "e um por requisição HTTP"
        ),
    )
    parser.add_argument(
        "--model",
        action="append",
        dest="models",
        choices=MODEL_NAMES,
        help=(
            "modelo do próximo procedimento; o primeiro é o medido, contra o gate e a v0.3, e os "
            "demais saem como comparação; repita a opção para cada modelo; "
            f"padrão {RULE_MODEL_NAME}"
        ),
    )
    parser.add_argument(
        "--model-dir",
        type=existing_directory,
        metavar="DIR",
        help=(
            f"diretório dos artefatos do treino, um subdiretório por clínica; obrigatório com "
            f"--model {TRAINED_MODEL_NAME}, e a clínica sem artefato é medida pela "
            f"{RULE_MODEL_NAME}"
        ),
    )
    parser.add_argument(
        "--rate-limit-retries",
        type=non_negative_int,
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
    models = tuple(dict.fromkeys(namespace.models or [RULE_MODEL_NAME]))
    uses_trained = TRAINED_MODEL_NAME in models
    if uses_trained and namespace.model_dir is None:
        parser.error(f"--model {TRAINED_MODEL_NAME} exige --model-dir")
    if not uses_trained and namespace.model_dir is not None:
        parser.error(f"--model-dir só vale com --model {TRAINED_MODEL_NAME}")
    return EvaluationArgs(
        feature_date=namespace.feature_date,
        tenant_ids=list(dict.fromkeys(namespace.tenant_ids)),
        verbose=namespace.verbose,
        rate_limit_retries=namespace.rate_limit_retries,
        models=models,
        model_dir=namespace.model_dir,
    )


async def evaluate_clinics(
    source: EvaluationSource,
    settings: Settings,
    tenant_ids: list[str],
    feature_date: date,
    selection: ModelSelection,
) -> list[ClinicEvaluation]:
    """Avalia uma clínica por vez, porque o balde da feature store é o mesmo das rotas servidas."""
    clinics: list[ClinicEvaluation] = []
    for tenant_id in tenant_ids:
        try:
            clinics.append(
                await evaluate_clinic(source, settings, tenant_id, feature_date, selection)
            )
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
                f"A avaliação parou na clínica {tenant_id}: {rate_limit_failure_reason(exc)} "
                "Não é indisponibilidade: rode de novo mais tarde ou aumente --rate-limit-retries."
            ) from None
        except RetryAfterAboveCeilingError as exc:
            raise EvaluationAbortedError(
                f"A avaliação parou na clínica {tenant_id}: {rate_limit_failure_reason(exc)} "
                "Não é indisponibilidade: rode de novo mais tarde."
            ) from None
        except _ABORTING_ERRORS as exc:
            raise EvaluationAbortedError(
                f"A avaliação parou na clínica {tenant_id}: {exc}"
            ) from None
    return clinics


def run(
    argv: Sequence[str],
    *,
    settings: Settings | None = None,
    source_factory: SourceFactory = http_feature_store,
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
    except ArgumentParserExitError as exc:
        return exc.status
    with logging_to(err, logging.INFO if args.verbose else logging.WARNING):
        resolved = settings if settings is not None else get_settings()
        try:
            trained = _load_trained(resolved, args.model_dir)
            _reject_trained_after(trained, args.tenant_ids, args.feature_date)
        except (InconsistentArtifactError, TrainedAfterFeatureDateError) as exc:
            err.write(f"Artefatos recusados em --model-dir: {exc}\n")
            return EXIT_USAGE
        selection = ModelSelection(names=args.models, trained=trained)
        log_feature_store_token_status(resolved)
        try:
            clinics = asyncio.run(_evaluate(source_factory, resolved, args, selection, sleep))
        except EvaluationAbortedError as exc:
            err.write(f"{exc}\n")
            return EXIT_ABORTED
    out.write(
        render_report(
            args.feature_date,
            clinics,
            evaluate_gate(clinics),
            RULE_PARITY_NOT_APPLICABLE
            if args.models[0] == RULE_MODEL_NAME
            else evaluate_rule_parity(clinics),
            models=args.models,
        )
    )
    return EXIT_OK


def _load_trained(settings: Settings, model_dir: Path | None) -> NextProcedureModels:
    """Carrega os artefatos do diretório pedido, pela mesma carga e conferência do serving."""
    if model_dir is None:
        return RULE_ONLY
    trained = load_next_procedure_models(
        settings.model_copy(
            update={
                "next_procedure_served_model": TRAINED_MODEL_NAME,
                "next_procedure_model_dir": model_dir,
            }
        )
    )
    if not trained.trained:
        logger.warning(
            "Nenhum artefato carregado de --model-dir %s: toda clínica é medida pela %s.",
            model_dir,
            RULE_MODEL_NAME,
        )
    return trained


def _reject_trained_after(
    trained: NextProcedureModels, tenant_ids: list[str], feature_date: date
) -> None:
    """Medir em T um modelo que aprendeu de transições depois de T seria medir com vazamento."""
    late = [
        tenant_id
        for tenant_id in tenant_ids
        if (model := trained.trained.get(tenant_id)) is not None
        and model.feature_date > feature_date
    ]
    if late:
        raise TrainedAfterFeatureDateError(
            f"artefato treinado em data posterior a {feature_date.isoformat()} nas clínicas "
            f"{', '.join(late)}."
        )


def render_report(
    feature_date: date,
    clinics: list[ClinicEvaluation],
    gate: GateResult,
    parity: RuleParityResult,
    *,
    models: tuple[ModelName, ...],
) -> str:
    """Monta o relatório só com contagens, taxas, status, clínicas e eixos de identidade."""
    compared = models[1:]
    lines = [
        "Avaliação offline do hit@3: próximo procedimento contra o baseline",
        f"T (corte das features): {feature_date.isoformat()}",
        f"modelo medido: {models[0]} (model_version de cada clínica na identidade)",
        f"comparações: {', '.join(compared) if compared else 'nenhuma'}",
        f"baseline_model_version: {propensity_service.MODEL_VERSION}",
        "",
    ]
    for clinic in clinics:
        lines.extend(_clinic_lines(clinic, measured=models[0]))
        lines.append("")
    lines.extend(_gate_lines(gate))
    lines.extend(_parity_lines(parity))
    lines.append("")
    lines.append(f"Limitações: {LIMITATIONS}")
    return "\n".join(lines) + "\n"


def _clinic_lines(clinic: ClinicEvaluation, *, measured: ModelName) -> list[str]:
    window_end = clinic.feature_date + timedelta(days=clinic.horizon_days)
    return [
        f"Clínica {clinic.tenant_id}",
        f"  status: {clinic.status}",
        f"  unidades no denominador: {clinic.evaluated_units}",
        f"  excluídas sem último procedimento: {clinic.excluded_without_last_procedure}",
        f"  hit@3 do modelo: {_hit_rate(clinic.model_hit_rate, clinic.model_hits, clinic)}",
        f"  hit@3 do baseline: "
        f"{_hit_rate(clinic.baseline_hit_rate, clinic.baseline_hits, clinic)}",
        f"  razão modelo/baseline: "
        f"{_ratio(clinic.ratio, 'sem razão (clínica não avaliável)', 'baseline')}",
        *(
            f"  hit@3 de {compared.name}: "
            f"{_hit_rate(compared.hit_rate, compared.hits, clinic)}, "
            f"razão sobre a popularidade "
            f"{_ratio(compared.ratio, 'sem razão (clínica não avaliável)', 'baseline')}, "
            f"low_confidence {compared.low_confidence}, "
            f"model_version={compared.model_version}"
            for compared in clinic.compared
        ),
        *_unfiltered_lines(clinic.unfiltered_trained, clinic),
        f"  razão modelo/v0.3: {_rule_ratio(clinic, measured)}",
        f"  low_confidence: modelo {clinic.model_low_confidence}, "
        f"baseline {clinic.baseline_low_confidence}",
        f"  recorte: features em {clinic.feature_date.isoformat()}, "
        f"horizon_days {clinic.horizon_days}, desfecho em "
        f"({clinic.feature_date.isoformat()}, {window_end.isoformat()}]",
        f"  identidade: model_version={clinic.model_version} "
        f"baseline_model_version={clinic.baseline_model_version} "
        f"feature_version={clinic.feature_version} "
        f"feature_date={clinic.feature_date.isoformat()}",
        *(
            _band_line(band, [compared.name for compared in clinic.compared])
            for band in clinic.bands
        ),
    ]


def _unfiltered_lines(unfiltered: UnfilteredHits | None, clinic: ClinicEvaluation) -> list[str]:
    if unfiltered is None:
        return []
    value = (
        "não se aplica (clínica sem artefato)"
        if unfiltered.hits is None
        else _hit_rate(unfiltered.hit_rate, unfiltered.hits, clinic)
    )
    return [f"  hit@3 de {TRAINED_MODEL_NAME} sem o filtro do par divulgável (só leitura): {value}"]


def _rule_ratio(clinic: ClinicEvaluation, measured: ModelName) -> str:
    if measured == RULE_MODEL_NAME:
        return "não se aplica (o modelo medido é a v0.3)"
    return _ratio(clinic.rule_ratio, "sem razão (clínica não avaliável)", "v0.3")


def _band_line(band: BandHits, compared_names: list[str]) -> str:
    sides = [
        ("modelo", band.model_hits),
        *zip(compared_names, band.compared_hits, strict=True),
        ("baseline", band.baseline_hits),
    ]
    rates = ", ".join(
        f"{name} {hits / band.evaluated_units:.4f} ({hits}/{band.evaluated_units})"
        for name, hits in sides
    )
    return f"  hit@3 na faixa {band.label}: {rates}"


def _gate_lines(gate: GateResult) -> list[str]:
    return [
        f"Gate (p{GATE_PERCENTILE} da razão pelo nearest-rank, aprovado com >= {gate.threshold}): "
        f"{gate.status}",
        f"  clínicas avaliáveis: {gate.evaluable_clinics}",
        f"  p{GATE_PERCENTILE}: "
        f"{_ratio(gate.p10, 'sem valor (nenhuma clínica avaliável)', 'baseline')}",
        f"  abaixo do corte: {_tenants(gate.below_threshold)}",
        f"  abaixo do baseline: {_tenants(gate.below_baseline)}",
    ]


def _parity_lines(parity: RuleParityResult) -> list[str]:
    header = (
        f"Não perder para a v0.3 (p{GATE_PERCENTILE} da razão modelo/v0.3 pelo nearest-rank, "
        f"aprovado com >= {parity.threshold}): {parity.status}"
    )
    if not parity.applicable:
        return [header, "  não se aplica: o modelo medido é a v0.3"]
    return [
        header,
        f"  clínicas avaliáveis: {parity.evaluable_clinics}",
        f"  p{GATE_PERCENTILE}: "
        f"{_ratio(parity.p10, 'sem valor (nenhuma clínica avaliável)', 'v0.3')}",
        f"  abaixo do corte: {_tenants(parity.below_threshold)}",
    ]


def _hit_rate(rate: float | None, hits: int, clinic: ClinicEvaluation) -> str:
    if rate is None:
        return "sem taxa (nenhuma unidade no denominador)"
    return f"{rate:.4f} ({hits}/{clinic.evaluated_units})"


def _ratio(value: float | None, missing: str, denominator: str) -> str:
    if value is None:
        return missing
    if math.isinf(value):
        return f"∞ ({denominator} zerou)"
    return f"{value:.4f}"


def _tenants(tenant_ids: list[str]) -> str:
    return ", ".join(tenant_ids) if tenant_ids else "nenhuma"


async def _evaluate(
    source_factory: SourceFactory,
    settings: Settings,
    args: EvaluationArgs,
    selection: ModelSelection,
    sleep: Sleep,
) -> list[ClinicEvaluation]:
    async with source_factory(settings) as source:
        retrying = RateLimitRetryingSource(source, max_retries=args.rate_limit_retries, sleep=sleep)
        return await evaluate_clinics(
            retrying, settings, args.tenant_ids, args.feature_date, selection
        )
