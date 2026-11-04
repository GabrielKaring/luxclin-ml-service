"""Simulação de viabilidade do critério de aceite do ADR 0023 nas faixas do gerador v2.

Sorteia clínicas pelas mesmas regras do gerador v2, sem gerar massa, e mede em quantas massas o
modelo ideal, que serve o top-3 do oráculo (ii), passa nos dois critérios do ADR 0023 §1, com as
unidades sorteadas como a avaliação mede. Reproduz a tabela de tamanho por número de clínicas do §2.

A simulação é aproximada, como o ADR 0023 registra nas Limitações: a distribuição do último
procedimento sai da cadeia de visitas em poucos passos a partir da popularidade, e a popularidade do
baseline sai da frequência esperada da faixa, e não da contagem de pacientes de uma massa gerada.

Só de desenvolvimento. Nada do serviço importa este módulo.
"""

import argparse
import contextlib
import math
import random
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import TextIO

from scripts.dev.holdout_common import AGE_BANDS, MISSING_BIRTH_DATE, SAME_DAY_EXTRA
from scripts.dev.holdout_mass_v2 import (
    ClinicParameters,
    EvaluationUnit,
    ml_band,
    sample_clinic_parameters,
    solve_oracle,
)

EXIT_OK = 0
EXIT_USAGE = 2

PROTOCOL_SEEDS = frozenset({101, 102, 201, 202, 203})
ELIGIBLE_GAIN = 0.05
CAPTURE_CUT = 0.50
NOT_LOSING_CUT = 0.97
MIN_ELIGIBLE = 3
REPORTED_GOAL = 0.70
REPORTED_GATE = 1.3
P10 = 10
UNITS_PER_PATIENT = 0.54
CHAIN_STEPS = 4

DEFAULT_MASSES = 1000
DEFAULT_CLINICS: tuple[int, ...] = (6, 7, 8)
DEFAULT_SIZES: tuple[tuple[int, int], ...] = (
    (300, 700),
    (600, 1400),
    (900, 2100),
    (1200, 2800),
    (1500, 3000),
    (2000, 3000),
    (3000, 3000),
)
_RNG_NAMESPACE = "criteria-viability"


@dataclass(frozen=True)
class SimulatedClinic:
    """Valores esperados do oráculo e da popularidade, e o hit@3 medido do modelo e do baseline."""

    oracle_i: float
    oracle_ii: float
    popularity: float
    model_hit_rate: float
    baseline_hit_rate: float

    @property
    def eligible(self) -> bool:
        return self.oracle_i - self.popularity >= ELIGIBLE_GAIN

    @property
    def capture(self) -> float:
        gain = self.model_hit_rate - self.baseline_hit_rate
        return gain / (self.oracle_i - self.popularity)

    @property
    def not_losing(self) -> float:
        if self.baseline_hit_rate == 0:
            return math.inf if self.model_hit_rate > 0 else 0.0
        return self.model_hit_rate / self.baseline_hit_rate


@dataclass(frozen=True)
class MassOutcome:
    eligible: int
    capture_passes: bool
    not_losing_passes: bool
    oracle_reaches_goal: bool
    oracle_reaches_gate: bool

    @property
    def evaluated(self) -> bool:
        return self.eligible >= MIN_ELIGIBLE

    @property
    def passes(self) -> bool:
        return self.evaluated and self.capture_passes and self.not_losing_passes


@dataclass(frozen=True)
class CellResult:
    patients: tuple[int, int]
    clinics: int
    masses: int
    evaluated: int
    passed: int
    oracle_reached_goal: int
    oracle_reached_gate: int

    @property
    def evaluated_share(self) -> float:
        return self.evaluated / self.masses

    @property
    def pass_share(self) -> float:
        return self.passed / self.masses


def nearest_rank_p10(values: Sequence[float]) -> float:
    ordered = sorted(values)
    return ordered[-(-len(ordered) * P10 // 100) - 1]


def _age_weights() -> dict[int, float]:
    total = sum(weight for _, _, weight in AGE_BANDS)
    return {
        age: weight / total / (high - low + 1)
        for low, high, weight in AGE_BANDS
        for age in range(low, high + 1)
    }


_AGE_WEIGHTS = _age_weights()


def _last_procedure(parameters: ClinicParameters) -> list[list[float]]:
    """Distribuição do último procedimento por perfil: a média dos primeiros passos da cadeia."""
    size = len(parameters.catalog)
    signal = parameters.signal
    distributions = []
    for successors in parameters.successors:
        current = list(parameters.popularity)
        accumulated = [0.0] * size
        for _ in range(CHAIN_STEPS):
            accumulated = [a + c / CHAIN_STEPS for a, c in zip(accumulated, current, strict=True)]
            current = [
                sum(
                    current[last]
                    * (signal * successors[last][y] + (1 - signal) * parameters.popularity[y])
                    for last in range(size)
                )
                for y in range(size)
            ]
        distributions.append(accumulated)
    return distributions


def _expected_units(parameters: ClinicParameters) -> dict[EvaluationUnit, float]:
    last_procedure = _last_procedure(parameters)
    units: dict[EvaluationUnit, float] = {}
    for age, age_weight in _AGE_WEIGHTS.items():
        profile = parameters.profile_of(age)
        for band, band_weight in (
            (ml_band(age), 1 - MISSING_BIRTH_DATE),
            (None, MISSING_BIRTH_DATE),
        ):
            for last, share in enumerate(last_procedure[profile]):
                unit = EvaluationUnit(profile, band, last)
                units[unit] = units.get(unit, 0.0) + age_weight * band_weight * share
    return units


def simulate_clinic(rng: random.Random, patients: tuple[int, int]) -> SimulatedClinic:
    parameters = sample_clinic_parameters(rng, patients)
    size = len(parameters.catalog)
    units = _expected_units(parameters)
    band_counts: dict[int, list[float]] = {}
    clinic_counts = [0.0] * size
    for unit, weight in units.items():
        clinic_counts[unit.last] += weight
        if unit.band is not None:
            band_counts.setdefault(unit.band, [0.0] * size)[unit.last] += weight
    solution = solve_oracle(
        parameters, units, band_counts, clinic_counts, [f"{p:02d}" for p in range(size)]
    )

    positions = range(size)
    drawn = round(UNITS_PER_PATIENT * parameters.patients)
    model_hits = baseline_hits = 0
    for unit in rng.choices(list(units), weights=list(units.values()), k=drawn):
        main_weights = [
            parameters.signal * successor + (1 - parameters.signal) * popular
            for successor, popular in zip(
                parameters.successors[unit.profile][unit.last], parameters.popularity, strict=True
            )
        ]
        completed = {rng.choices(positions, weights=main_weights)[0]}
        if rng.random() < SAME_DAY_EXTRA:
            completed.add(rng.choices(positions, weights=parameters.popularity)[0])
        model_hits += bool(completed & set(solution.oracle_ii_choice[unit.band, unit.last]))
        baseline_hits += bool(completed & set(solution.popularity_choice[unit.band]))
    return SimulatedClinic(
        oracle_i=solution.oracle_i,
        oracle_ii=solution.oracle_ii,
        popularity=solution.popularity,
        model_hit_rate=model_hits / drawn,
        baseline_hit_rate=baseline_hits / drawn,
    )


def judge_mass(clinics: Sequence[SimulatedClinic]) -> MassOutcome:
    eligible = [clinic for clinic in clinics if clinic.eligible]
    capture = (
        nearest_rank_p10([clinic.capture for clinic in eligible])
        if len(eligible) >= MIN_ELIGIBLE
        else None
    )
    not_losing = nearest_rank_p10([clinic.not_losing for clinic in clinics])
    return MassOutcome(
        eligible=len(eligible),
        capture_passes=capture is not None and capture >= CAPTURE_CUT,
        not_losing_passes=not_losing >= NOT_LOSING_CUT,
        oracle_reaches_goal=nearest_rank_p10([c.oracle_i for c in clinics]) >= REPORTED_GOAL,
        oracle_reaches_gate=(
            nearest_rank_p10([c.oracle_i / c.popularity for c in clinics]) >= REPORTED_GATE
        ),
    )


def simulate_cell(seed: int, patients: tuple[int, int], clinics: int, masses: int) -> CellResult:
    low, high = patients
    # Simulação reproduzível pela semente, não segredo: o PRNG determinístico é o requisito.
    rng = random.Random(f"{_RNG_NAMESPACE}/{seed}/{low}-{high}/{clinics}")  # noqa: S311
    outcomes = [
        judge_mass([simulate_clinic(rng, patients) for _ in range(clinics)]) for _ in range(masses)
    ]
    return CellResult(
        patients=patients,
        clinics=clinics,
        masses=masses,
        evaluated=sum(outcome.evaluated for outcome in outcomes),
        passed=sum(outcome.passes for outcome in outcomes),
        oracle_reached_goal=sum(outcome.oracle_reaches_goal for outcome in outcomes),
        oracle_reached_gate=sum(outcome.oracle_reaches_gate for outcome in outcomes),
    )


def render_table(seed: int, masses: int, cells: Sequence[CellResult]) -> str:
    """As duas tabelas: a do critério, do ADR 0023 §2, e a dos reportados sem corte, do Contexto."""
    lines = [f"Semente da simulação: {seed}; {masses} massas por célula.", ""]
    lines.append(
        "Chance de o modelo ideal passar nos dois critérios; entre parênteses, a de a massa ter "
        f"{MIN_ELIGIBLE} ou mais elegíveis."
    )
    lines.extend(
        _table(
            cells,
            lambda cell: f"{cell.pass_share:.3f} ({cell.evaluated_share:.2f})",
        )
    )
    lines.append("")
    lines.append(
        f"Reportados sem corte: chance de o oráculo (i) passar de {REPORTED_GOAL} de hit@3 no p10 "
        f"da massa; entre parênteses, a de a razão dele sobre a popularidade passar de "
        f"{REPORTED_GATE}."
    )
    lines.extend(
        _table(
            cells,
            lambda cell: (
                f"{cell.oracle_reached_goal / cell.masses:.3f} "
                f"({cell.oracle_reached_gate / cell.masses:.3f})"
            ),
        )
    )
    return "\n".join(lines) + "\n"


def _table(cells: Sequence[CellResult], value: Callable[[CellResult], str]) -> list[str]:
    clinics = sorted({cell.clinics for cell in cells})
    sizes = list(dict.fromkeys(cell.patients for cell in cells))
    by_key = {(cell.patients, cell.clinics): cell for cell in cells}
    header = " | ".join(f"{count} clínicas" for count in clinics)
    lines = [f"| Pacientes por clínica | {header} |", "|---" * (len(clinics) + 1) + "|"]
    for low, high in sizes:
        label = f"{low}" if low == high else f"{low} a {high}"
        values = " | ".join(value(by_key[(low, high), count]) for count in clinics)
        lines.append(f"| {label} | {values} |")
    return lines


def _size(text: str) -> tuple[int, int]:
    low, _, high = text.partition("-")
    try:
        bounds = (int(low), int(high or low))
    except ValueError as exc:
        raise argparse.ArgumentTypeError("use MIN-MAX ou um número só, como 1200-2800") from exc
    if not 0 < bounds[0] <= bounds[1]:
        raise argparse.ArgumentTypeError("a faixa precisa ter 0 < MIN <= MAX")
    return bounds


def parse_args(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.dev.criteria_viability",
        description=(
            "Imprime em stdout a tabela de tamanho por número de clínicas do ADR 0023 §2, com a "
            "chance de o modelo ideal passar nos dois critérios, e a dos reportados sem corte. "
            "Não gera massa nem fala com o banco."
        ),
    )
    parser.add_argument(
        "--seed",
        required=True,
        type=int,
        help="semente da simulação; as do protocolo (101, 102, 201 a 203) são recusadas",
    )
    parser.add_argument(
        "--masses", type=int, default=DEFAULT_MASSES, help="massas sorteadas por célula"
    )
    parser.add_argument(
        "--clinics",
        type=int,
        nargs="+",
        default=list(DEFAULT_CLINICS),
        help="números de clínicas por massa, um por coluna",
    )
    parser.add_argument(
        "--sizes",
        type=_size,
        nargs="+",
        default=list(DEFAULT_SIZES),
        metavar="MIN-MAX",
        help="faixas de pacientes por clínica, uma por linha",
    )
    return parser.parse_args(list(argv))


def run(argv: Sequence[str], *, stdout: TextIO | None = None, stderr: TextIO | None = None) -> int:
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            args = parse_args(argv)
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else EXIT_USAGE
    if args.seed in PROTOCOL_SEEDS:
        err.write("As sementes 101, 102 e 201 a 203 são do protocolo e não entram na simulação.\n")
        return EXIT_USAGE
    if args.masses < 1 or min(args.clinics) < 1:
        err.write("O número de massas e o de clínicas precisam ser positivos.\n")
        return EXIT_USAGE
    cells = [
        simulate_cell(args.seed, size, clinics, args.masses)
        for size in args.sizes
        for clinics in args.clinics
    ]
    out.write(render_table(args.seed, args.masses, cells))
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
