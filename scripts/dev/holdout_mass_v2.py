"""Massa sintética v2 do próximo procedimento, com o padrão de cada clínica sorteado pela semente.

Imprime o SQL em stdout e grava o oráculo de cada clínica num arquivo JSON separado. Os parâmetros
sorteados não saem em lugar nenhum. As faixas e o oráculo são os do ADR 0023 §2 e §3.

Só de desenvolvimento: é a exceção de fronteira do ADR 0022 §7, herdada pelo ADR 0023 §7. Nada do
serviço importa este módulo.
"""

import argparse
import contextlib
import itertools
import json
import math
import os
import random
import stat
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import partial
from pathlib import Path
from typing import TextIO

from scripts.dev.holdout_common import (
    HISTORY_MAX_DAYS,
    HORIZON_DAYS,
    LAST_VISIT_AFTER_CUTOFF,
    MISSING_BIRTH_DATE,
    NAME_PREFIX,
    NAME_SUFFIX,
    PROFESSIONALS_PER_CLINIC,
    REPERTOIRE,
    RETURN_CHANCE,
    SAME_DAY_EXTRA,
    ClinicIdentity,
    ClinicMassGenerator,
    ClinicRows,
    Procedure,
    birth_date,
    clinic_statements,
    guard_statement,
    make_uuid,
    patient_statements,
    professional_ids,
    random_age,
    validate_common,
    wrap_transaction,
)

EXIT_OK = 0
EXIT_WRITE_FAILED = 1
EXIT_USAGE = 2

CLINICS_PER_MASS = 8
PATIENTS_RANGE = (1200, 2800)
CATALOG_SIZE_RANGE = (6, 12)
POPULARITY_CONCENTRATION = 1.0
PROFILES_RANGE = (1, 3)
PROFILE_CUT_RANGE = (25, 60)
SUCCESSOR_CONCENTRATION_RANGE = (0.1, 1.0)
SIGNAL_RANGE = (0.2, 0.7)
TOP_K = 3
ROUNDING_TOLERANCE = 1e-9

# A carga da clínica mais cheia do v1, 620 pacientes para 4 profissionais.
PATIENTS_PER_PROFESSIONAL = 155

# Limite inferior de cada faixa do padrão de `ML_AGE_BANDS` (18-24, ..., 55-64, 65+).
ML_AGE_BAND_FLOORS: tuple[int, ...] = (18, 25, 35, 45, 55, 65)

DOCUMENT_PREFIX = "SINT2"
SLUG_PREFIX = "v2-"
_RNG_NAMESPACE = "holdout-mass-v2"


@dataclass(frozen=True)
class ClinicParameters:
    """O padrão sorteado de uma clínica; as posições são as do catálogo, e não do repertório."""

    catalog: tuple[int, ...]
    popularity: tuple[float, ...]
    profile_cuts: tuple[int, ...]
    successor_concentration: float
    successors: tuple[tuple[tuple[float, ...], ...], ...]
    signal: float
    patients: int

    def profile_of(self, age: int) -> int:
        return sum(age >= cut for cut in self.profile_cuts)

    def hit_probability(self, profile: int, last: int, chosen: Sequence[int]) -> float:
        """Chance de a primeira volta concluir algo de `chosen`, pelo principal ou pelo extra."""
        popular = sum(self.popularity[position] for position in chosen)
        successor = sum(self.successors[profile][last][position] for position in chosen)
        main = self.signal * successor + (1 - self.signal) * popular
        return 1 - (1 - main) * (1 - SAME_DAY_EXTRA * popular)


def dirichlet(rng: random.Random, size: int, concentration: float) -> tuple[float, ...]:
    while True:
        draws = [rng.gammavariate(concentration, 1.0) for _ in range(size)]
        total = sum(draws)
        if total > 0:
            return tuple(draw / total for draw in draws)


def sample_clinic_parameters(
    rng: random.Random, patients: tuple[int, int] = PATIENTS_RANGE
) -> ClinicParameters:
    size = rng.randint(*CATALOG_SIZE_RANGE)
    catalog = tuple(sorted(rng.sample(range(len(REPERTOIRE)), size)))
    popularity = dirichlet(rng, size, POPULARITY_CONCENTRATION)
    profiles = rng.randint(*PROFILES_RANGE)
    low_cut, high_cut = PROFILE_CUT_RANGE
    cuts = tuple(sorted(rng.sample(range(low_cut, high_cut + 1), profiles - 1)))
    concentration = rng.uniform(*SUCCESSOR_CONCENTRATION_RANGE)
    signal = rng.uniform(*SIGNAL_RANGE)
    successors = tuple(
        tuple(dirichlet(rng, size, concentration) for _ in range(size)) for _ in range(profiles)
    )
    return ClinicParameters(
        catalog=catalog,
        popularity=popularity,
        profile_cuts=cuts,
        successor_concentration=concentration,
        successors=successors,
        signal=signal,
        patients=rng.randint(*patients),
    )


def clinic_parameters(seed: int, number: int) -> ClinicParameters:
    """Os parâmetros da clínica `number` (de 1 a 8) da massa da semente."""
    return sample_clinic_parameters(_rng(seed, number, "parametros"))


def _rng(seed: int, number: int, purpose: str) -> random.Random:
    # Massa sintética reproduzível pela semente, não segredo: o PRNG determinístico é o requisito.
    return random.Random(f"{_RNG_NAMESPACE}/{seed}/{number}/{purpose}")  # noqa: S311


def ml_band(age: int) -> int:
    return max(floor for floor in ML_AGE_BAND_FLOORS if floor <= age)


@dataclass(frozen=True)
class EvaluationUnit:
    profile: int
    band: int | None
    last: int


@dataclass(frozen=True)
class ClinicOracle:
    units: int
    oracle_i: float | None
    oracle_ii: float | None
    popularity: float | None


@dataclass(frozen=True)
class OracleSolution:
    """Os três valores, como médias ponderadas, e os top-3 que o (ii) e a popularidade servem."""

    oracle_i: float
    oracle_ii: float
    popularity: float
    oracle_ii_choice: dict[tuple[int | None, int], tuple[int, ...]]
    popularity_choice: dict[int | None, tuple[int, ...]]


def solve_oracle(
    parameters: ClinicParameters,
    units: Mapping[EvaluationUnit, float],
    band_counts: Mapping[int, Sequence[float]],
    clinic_counts: Sequence[float],
    tie_keys: Sequence[str],
) -> OracleSolution:
    """Oráculo (i), oráculo (ii) e popularidade esperada sobre unidades com peso.

    `band_counts` e `clinic_counts` dão, por posição do catálogo, o tamanho que ordena o top-3 da
    popularidade da faixa e o da clínica inteira, usado por quem não tem faixa; o empate vai para
    a menor `tie_keys`.
    """
    combos = list(itertools.combinations(range(len(parameters.catalog)), TOP_K))
    table: dict[tuple[int, int], list[float]] = {}

    def hits(profile: int, last: int) -> list[float]:
        if (profile, last) not in table:
            table[profile, last] = [
                parameters.hit_probability(profile, last, combo) for combo in combos
            ]
        return table[profile, last]

    total = sum(units.values())
    oracle_i = sum(weight * max(hits(u.profile, u.last)) for u, weight in units.items())

    groups: dict[tuple[int | None, int], dict[int, float]] = {}
    for unit, weight in units.items():
        profiles = groups.setdefault((unit.band, unit.last), {})
        profiles[unit.profile] = profiles.get(unit.profile, 0.0) + weight
    oracle_ii = 0.0
    oracle_ii_choice = {}
    for (band, last), profiles in groups.items():
        scores = [0.0] * len(combos)
        for profile, weight in profiles.items():
            scores = [
                score + weight * hit for score, hit in zip(scores, hits(profile, last), strict=True)
            ]
        best = max(range(len(combos)), key=scores.__getitem__)
        oracle_ii += scores[best]
        oracle_ii_choice[band, last] = combos[best]

    popularity_choice: dict[int | None, tuple[int, ...]] = {}
    popularity = 0.0
    for unit, weight in units.items():
        if unit.band not in popularity_choice:
            counts = clinic_counts if unit.band is None else band_counts.get(unit.band, ())
            popularity_choice[unit.band] = popular_top(counts, tie_keys)
        chosen = popularity_choice[unit.band]
        popularity += weight * parameters.hit_probability(unit.profile, unit.last, chosen)

    oracle_i /= total
    oracle_ii = _not_above(oracle_ii / total, oracle_i, "o oráculo (ii) passou do oráculo (i)")
    return OracleSolution(
        oracle_i=oracle_i,
        oracle_ii=oracle_ii,
        popularity=_not_above(
            popularity / total, oracle_ii, "a popularidade passou do oráculo (ii)"
        ),
        oracle_ii_choice=oracle_ii_choice,
        popularity_choice=popularity_choice,
    )


def _not_above(value: float, ceiling: float, broken: str) -> float:
    """Popularidade <= (ii) <= (i) vale na conta exata: cada um escolhe o top-3 com menos
    informação. Somados em ordens diferentes, os empates podem inverter só no arredondamento."""
    if value - ceiling > ROUNDING_TOLERANCE:
        raise ValueError(f"Ordem do oráculo quebrada: {broken}.")
    return min(value, ceiling)


def popular_top(counts: Sequence[float], tie_keys: Sequence[str]) -> tuple[int, ...]:
    """As até três posições com maior contagem, sem as zeradas, como uma lista curta servida."""
    ranked = sorted(
        (position for position, count in enumerate(counts) if count > 0),
        key=lambda position: (-counts[position], tie_keys[position]),
    )
    return tuple(ranked[:TOP_K])


@dataclass(frozen=True)
class ClinicSummary:
    tenant_id: str
    patients: int
    without_birth_date: int
    evaluation_units: int
    appointments: int


@dataclass(frozen=True)
class HoldoutMassV2:
    seed: int
    cutoff: date
    sql: str
    clinics: list[ClinicSummary]
    oracle: dict[str, ClinicOracle] = field(repr=False)


class HoldoutMassError(ValueError):
    """Parâmetro que impede gerar a massa."""


def professionals_for(patients: int) -> int:
    """Profissionais bastantes para a clínica ter a carga do v1, e nunca menos que os 4 dele."""
    return max(PROFESSIONALS_PER_CLINIC, math.ceil(patients / PATIENTS_PER_PROFESSIONAL))


def clinic_slug(number: int) -> str:
    return f"{SLUG_PREFIX}{number}"


def clinic_id(seed: int, number: int) -> str:
    return make_uuid(seed, "clinic", clinic_slug(number))


def clinic_document(seed: int, number: int) -> str:
    return f"{DOCUMENT_PREFIX}-{seed}-{number}"


def build_holdout_mass_v2(seed: int, cutoff: date, today: date) -> HoldoutMassV2:
    """Gera o SQL, o resumo e o oráculo das oito clínicas; a mesma entrada devolve o mesmo SQL."""
    validate_common(seed, cutoff, today, HoldoutMassError)
    numbers = range(1, CLINICS_PER_MASS + 1)
    guard = guard_statement(
        seed,
        [clinic_id(seed, number) for number in numbers],
        [clinic_document(seed, number) for number in numbers],
    )
    statements: list[str] = []
    summaries = []
    oracle = {}
    for number in numbers:
        clinic_sql, summary, clinic_oracle = _clinic(seed, number, cutoff)
        statements.extend(clinic_sql)
        summaries.append(summary)
        oracle[summary.tenant_id] = clinic_oracle
    return HoldoutMassV2(
        seed=seed,
        cutoff=cutoff,
        sql=wrap_transaction(guard, statements),
        clinics=summaries,
        oracle=oracle,
    )


def _clinic(seed: int, number: int, cutoff: date) -> tuple[list[str], ClinicSummary, ClinicOracle]:
    parameters = clinic_parameters(seed, number)
    slug = clinic_slug(number)
    identity = ClinicIdentity(
        seed=seed,
        slug=slug,
        tenant_id=clinic_id(seed, number),
        name=f"{NAME_PREFIX} v2 — Clínica {number} {NAME_SUFFIX}",
        document=clinic_document(seed, number),
    )
    professionals = professional_ids(seed, slug, professionals_for(parameters.patients))
    procedures = [REPERTOIRE[index] for index in parameters.catalog]
    procedure_ids = [make_uuid(seed, "procedure", slug, str(index)) for index in parameters.catalog]
    statements = clinic_statements(
        identity,
        cutoff - timedelta(days=HISTORY_MAX_DAYS),
        professionals,
        procedures,
        procedure_ids,
    )
    generator = _ClinicGenerator(
        _rng(seed, number, "massa"),
        seed,
        slug,
        identity.tenant_id,
        cutoff,
        cutoff + timedelta(days=LAST_VISIT_AFTER_CUTOFF),
        professionals,
        parameters,
    )
    rows = generator.generate(procedures, procedure_ids)
    statements.extend(patient_statements(rows))
    summary = ClinicSummary(
        tenant_id=identity.tenant_id,
        patients=parameters.patients,
        without_birth_date=generator.without_birth_date,
        evaluation_units=len(generator.units),
        appointments=len(rows.appointments),
    )
    return statements, summary, generator.oracle(procedure_ids)


class _ClinicGenerator(ClinicMassGenerator):
    def __init__(
        self,
        rng: random.Random,
        seed: int,
        slug: str,
        tenant_id: str,
        cutoff: date,
        last_visit: date,
        professionals: list[str],
        parameters: ClinicParameters,
    ) -> None:
        super().__init__(rng, seed, slug, tenant_id, cutoff, last_visit, professionals)
        self._parameters = parameters
        self._positions = range(len(parameters.catalog))
        self.units: list[EvaluationUnit] = []

    @property
    def without_birth_date(self) -> int:
        return self._without_birth_date

    def generate(self, procedures: Sequence[Procedure], procedure_ids: list[str]) -> ClinicRows:
        rows = ClinicRows()
        for index in range(self._parameters.patients):
            age = random_age(self._rng)
            recorded = not self._chance(MISSING_BIRTH_DATE)
            if not recorded:
                self._without_birth_date += 1
            birth = birth_date(self._rng, self._cutoff, age) if recorded else None
            visits = self._history_visits(returns=self._chance(RETURN_CHANCE))
            client_id = self._patient(rows, index, birth, visits)
            profile = self._parameters.profile_of(age)
            band = ml_band(age) if recorded else None
            history = self._appointments(
                index,
                client_id,
                band,
                visits,
                self._parameters.signal,
                partial(self._successor, profile),
                procedures,
                procedure_ids,
            )
            rows.appointments.extend(history.rows)
            if history.is_unit and history.last_before_cutoff is not None:
                self.units.append(EvaluationUnit(profile, band, history.last_before_cutoff))
        return rows

    def oracle(self, procedure_ids: Sequence[str]) -> ClinicOracle:
        if not self.units:
            return ClinicOracle(units=0, oracle_i=None, oracle_ii=None, popularity=None)
        size = len(self._positions)
        band_counts: dict[int, list[float]] = {}
        clinic_patients: list[set[int]] = [set() for _ in self._positions]
        for (band, position), patients in self._cohorts.items():
            clinic_patients[position] |= patients
            if band is not None:
                band_counts.setdefault(band, [0.0] * size)[position] = len(patients)
        solution = solve_oracle(
            self._parameters,
            Counter(self.units),
            band_counts,
            [len(patients) for patients in clinic_patients],
            procedure_ids,
        )
        return ClinicOracle(
            units=len(self.units),
            oracle_i=solution.oracle_i,
            oracle_ii=solution.oracle_ii,
            popularity=solution.popularity,
        )

    def _successor(self, profile: int, last: int) -> int:
        weights = self._parameters.successors[profile][last]
        return self._rng.choices(self._positions, weights=weights)[0]

    def _popular(self) -> int:
        return self._rng.choices(self._positions, weights=self._parameters.popularity)[0]


def render_summary(mass: HoldoutMassV2) -> str:
    lines = [
        f"Semente: {mass.seed}",
        f"T (corte): {mass.cutoff.isoformat()}",
        f"Janela do desfecho: ({mass.cutoff.isoformat()}, "
        f"{(mass.cutoff + timedelta(days=HORIZON_DAYS)).isoformat()}]",
    ]
    lines.extend(
        f"{clinic.tenant_id}: {clinic.patients} pacientes, {clinic.without_birth_date} sem "
        f"nascimento, {clinic.evaluation_units} unidades em T, {clinic.appointments} atendimentos"
        for clinic in mass.clinics
    )
    return "\n".join(lines) + "\n"


def render_oracle(mass: HoldoutMassV2) -> str:
    document = {
        "seed": mass.seed,
        "cutoff": mass.cutoff.isoformat(),
        "clinics": {
            tenant_id: {
                "units": clinic.units,
                "oracle_i": clinic.oracle_i,
                "oracle_ii": clinic.oracle_ii,
                "popularity": clinic.popularity,
            }
            for tenant_id, clinic in mass.oracle.items()
        },
    }
    return json.dumps(document, indent=2) + "\n"


def parse_args(argv: Sequence[str], today: date) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.dev.holdout_mass_v2",
        description=(
            "Imprime em stdout o SQL de uma massa sintética v2, com oito clínicas de padrão "
            "sorteado, e grava o oráculo delas num arquivo JSON. Só de desenvolvimento; quem roda "
            "o psql é o operador."
        ),
    )
    parser.add_argument(
        "--cutoff",
        required=True,
        type=date.fromisoformat,
        metavar="AAAA-MM-DD",
        help=f"data de corte T, com T + {LAST_VISIT_AFTER_CUTOFF} dias antes de hoje",
    )
    parser.add_argument("--seed", required=True, type=int, help="semente da massa")
    parser.add_argument(
        "--oracle",
        required=True,
        type=Path,
        metavar="ARQUIVO",
        help="arquivo em que o oráculo é gravado; nunca o stdout nem o stderr",
    )
    parser.add_argument(
        "--today",
        type=date.fromisoformat,
        default=today,
        metavar="AAAA-MM-DD",
        help="data de hoje, para conferir que o histórico inteiro já passou",
    )
    return parser.parse_args(list(argv))


def run(
    argv: Sequence[str],
    *,
    today: date | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
) -> int:
    """SQL em stdout, resumo em stderr e oráculo no arquivo; 0, 1 sem gravar o oráculo, ou 2."""
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            args = parse_args(argv, today if today is not None else date.today())
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else EXIT_USAGE
    oracle_path: Path = args.oracle
    if _is_standard_output(oracle_path, (out, err)):
        err.write(
            "O oráculo vai num arquivo comum, e não no stdout, no stderr nem em outro fluxo.\n"
        )
        return EXIT_USAGE
    try:
        mass = build_holdout_mass_v2(args.seed, args.cutoff, args.today)
    except HoldoutMassError as exc:
        err.write(f"{exc}\n")
        return EXIT_USAGE
    try:
        oracle_path.write_text(render_oracle(mass), encoding="utf-8")
    except OSError as exc:
        err.write(
            f"Não foi possível gravar o oráculo: {exc.strerror or exc}. Nenhum SQL foi impresso.\n"
        )
        return EXIT_WRITE_FAILED
    out.write(mass.sql)
    err.write(render_summary(mass))
    return EXIT_OK


def _is_standard_output(path: Path, streams: Sequence[TextIO]) -> bool:
    """`-`, um arquivo que não é comum (terminal, pipe, dispositivo) ou o mesmo do stdout/stderr."""
    if str(path) == "-":
        return True
    try:
        target = path.stat()
    except OSError:
        return False
    if not stat.S_ISREG(target.st_mode):
        return True
    for stream in streams:
        try:
            descriptor = stream.fileno()
        except (OSError, ValueError):
            continue
        opened = os.fstat(descriptor)
        if (opened.st_dev, opened.st_ino) == (target.st_dev, target.st_ino):
            return True
    return False


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
