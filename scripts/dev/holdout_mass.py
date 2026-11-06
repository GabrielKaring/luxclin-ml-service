"""Massa sintética de holdout do próximo procedimento, em SQL para o Postgres local do backend.

Só de desenvolvimento: é a exceção de fronteira do ADR 0022 §7. Nada do serviço importa este módulo.
"""

import argparse
import contextlib
import random
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import TextIO

from scripts.dev.holdout_common import (
    AGE_BANDS,
    HISTORY_MAX_DAYS,
    HORIZON_DAYS,
    LAST_VISIT_AFTER_CUTOFF,
    MISSING_BIRTH_DATE,
    NAME_PREFIX,
    NAME_SUFFIX,
    REPERTOIRE,
    RETURN_CHANCE,
    ClinicIdentity,
    ClinicMassGenerator,
    ClinicRows,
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
EXIT_USAGE = 2

DEFAULT_SEED = 20261231
MIN_CLINICS = 2
MAX_CLINICS = 3
DOCUMENT_PREFIX = "SINT"

FOLLOW_PATTERN = 0.5
OLDER_PROFILE_FROM_AGE = 45

PROCEDURES = REPERTOIRE[:8]
POPULARITY: tuple[int, ...] = (24, 20, 16, 12, 10, 8, 6, 4)

# Sucessor preferido de cada procedimento (por índice em PROCEDURES), por perfil etário.
NEXT_YOUNGER: tuple[int, ...] = (1, 5, 0, 6, 7, 3, 4, 0)
NEXT_OLDER: tuple[int, ...] = (6, 4, 7, 0, 1, 0, 5, 2)


@dataclass(frozen=True)
class ClinicSpec:
    slug: str
    name: str
    patients: int


CLINICS: tuple[ClinicSpec, ...] = (
    ClinicSpec("delta", "Clínica Delta", 620),
    ClinicSpec("epsilon", "Clínica Épsilon", 500),
    ClinicSpec("zeta", "Clínica Zeta", 420),
)


@dataclass(frozen=True)
class ClinicSummary:
    """O que foi gerado numa clínica, contado sobre a própria massa."""

    tenant_id: str
    name: str
    document: str
    patients: int
    without_birth_date: int
    evaluation_units: int
    appointments: int
    cohort_sizes: dict[tuple[int | None, str], int]


@dataclass(frozen=True)
class HoldoutMass:
    seed: int
    cutoff: date
    sql: str
    clinics: list[ClinicSummary]


class HoldoutMassError(ValueError):
    """Parâmetro que impede gerar a massa."""


def build_holdout_mass(seed: int, cutoff: date, today: date, clinics: int) -> HoldoutMass:
    """Gera o SQL da massa e o resumo por clínica; a mesma entrada devolve o mesmo SQL."""
    _validate(seed, cutoff, today, clinics)
    # Massa sintética reproduzível pela semente, não segredo: o PRNG determinístico é o requisito.
    rng = random.Random(seed)  # noqa: S311
    specs = CLINICS[:clinics]
    history_start = cutoff - timedelta(days=HISTORY_MAX_DAYS)
    last_visit = cutoff + timedelta(days=LAST_VISIT_AFTER_CUTOFF)

    guard = guard_statement(
        seed,
        [clinic_id(seed, spec.slug) for spec in specs],
        [clinic_document(seed, spec.slug) for spec in specs],
    )
    clinic_sql: list[str] = []
    summaries = []
    for spec in specs:
        statements, summary = _clinic(rng, seed, spec, cutoff, history_start, last_visit)
        clinic_sql.extend(statements)
        summaries.append(summary)
    return HoldoutMass(
        seed=seed, cutoff=cutoff, sql=wrap_transaction(guard, clinic_sql), clinics=summaries
    )


def _validate(seed: int, cutoff: date, today: date, clinics: int) -> None:
    validate_common(seed, cutoff, today, HoldoutMassError)
    if not MIN_CLINICS <= clinics <= MAX_CLINICS:
        raise HoldoutMassError(f"O número de clínicas precisa ser {MIN_CLINICS} ou {MAX_CLINICS}.")


def clinic_id(seed: int, slug: str) -> str:
    return make_uuid(seed, "clinic", slug)


def clinic_document(seed: int, slug: str) -> str:
    return f"{DOCUMENT_PREFIX}-{seed}-{CLINICS.index(_spec(slug)) + 1}"


def _spec(slug: str) -> ClinicSpec:
    return next(spec for spec in CLINICS if spec.slug == slug)


def _clinic(
    rng: random.Random,
    seed: int,
    spec: ClinicSpec,
    cutoff: date,
    history_start: date,
    last_visit: date,
) -> tuple[list[str], ClinicSummary]:
    identity = ClinicIdentity(
        seed=seed,
        slug=spec.slug,
        tenant_id=clinic_id(seed, spec.slug),
        name=f"{NAME_PREFIX} — {spec.name} {NAME_SUFFIX}",
        document=clinic_document(seed, spec.slug),
    )
    professionals = professional_ids(seed, spec.slug)
    procedure_ids = [
        make_uuid(seed, "procedure", spec.slug, str(i)) for i in range(len(PROCEDURES))
    ]
    statements = clinic_statements(
        identity, history_start, professionals, PROCEDURES, procedure_ids
    )
    generator = _ClinicGenerator(
        rng, seed, spec, identity.tenant_id, cutoff, last_visit, professionals
    )
    rows = generator.generate(procedure_ids)
    statements.extend(patient_statements(rows))
    return statements, generator.summary(identity.name, identity.document, len(rows.appointments))


class _ClinicGenerator(ClinicMassGenerator):
    def __init__(
        self,
        rng: random.Random,
        seed: int,
        spec: ClinicSpec,
        tenant_id: str,
        cutoff: date,
        last_visit: date,
        professionals: list[str],
    ) -> None:
        super().__init__(rng, seed, spec.slug, tenant_id, cutoff, last_visit, professionals)
        self._spec = spec

    def generate(self, procedure_ids: list[str]) -> ClinicRows:
        rows = ClinicRows()
        for index in range(self._spec.patients):
            age = self._age()
            birth = None if age is None else birth_date(self._rng, self._cutoff, age)
            visits = self._history_visits(returns=self._chance(RETURN_CHANCE))
            client_id = self._patient(rows, index, birth, visits)
            next_map = self._next_map(age)
            history = self._appointments(
                index,
                client_id,
                _band_floor(age),
                visits,
                FOLLOW_PATTERN,
                next_map.__getitem__,
                PROCEDURES,
                procedure_ids,
            )
            rows.appointments.extend(history.rows)
        return rows

    def summary(self, name: str, document: str, appointments: int) -> ClinicSummary:
        named = {
            (band, PROCEDURES[procedure].name): len(patients)
            for (band, procedure), patients in self._cohorts.items()
        }
        return ClinicSummary(
            tenant_id=self._tenant_id,
            name=name,
            document=document,
            patients=self._spec.patients,
            without_birth_date=self._without_birth_date,
            evaluation_units=self._units,
            appointments=appointments,
            cohort_sizes={key: named[key] for key in sorted(named, key=_cohort_order)},
        )

    def _age(self) -> int | None:
        if self._chance(MISSING_BIRTH_DATE):
            self._without_birth_date += 1
            return None
        return random_age(self._rng)

    def _next_map(self, age: int | None) -> tuple[int, ...]:
        older = self._chance(0.5) if age is None else age >= OLDER_PROFILE_FROM_AGE
        return NEXT_OLDER if older else NEXT_YOUNGER

    def _popular(self) -> int:
        return self._rng.choices(range(len(PROCEDURES)), weights=POPULARITY)[0]


def _band_floor(age: int | None) -> int | None:
    if age is None:
        return None
    return next(low for low, high, _ in AGE_BANDS if low <= age <= high)


def _cohort_order(key: tuple[int | None, str]) -> tuple[int, str]:
    band, procedure = key
    return (-1 if band is None else band, procedure)


def parse_args(argv: Sequence[str], today: date) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m scripts.dev.holdout_mass",
        description=(
            "Imprime em stdout o SQL de uma massa sintética de holdout para o Postgres local do "
            "backend. Só de desenvolvimento; quem roda o psql é o operador."
        ),
    )
    parser.add_argument(
        "--cutoff",
        required=True,
        type=date.fromisoformat,
        metavar="AAAA-MM-DD",
        help=f"data de corte T, com T + {LAST_VISIT_AFTER_CUTOFF} dias antes de hoje",
    )
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED, help="semente da massa")
    parser.add_argument(
        "--clinics",
        type=int,
        choices=range(MIN_CLINICS, MAX_CLINICS + 1),
        default=MAX_CLINICS,
        help="número de clínicas sintéticas",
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
    """Imprime o SQL em stdout e o resumo em stderr; devolve 0, ou 2 com parâmetro recusado."""
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            args = parse_args(argv, today if today is not None else date.today())
    except SystemExit as exc:
        return exc.code if isinstance(exc.code, int) else EXIT_USAGE
    try:
        mass = build_holdout_mass(args.seed, args.cutoff, args.today, args.clinics)
    except HoldoutMassError as exc:
        err.write(f"{exc}\n")
        return EXIT_USAGE
    out.write(mass.sql)
    err.write(render_summary(mass))
    return EXIT_OK


def render_summary(mass: HoldoutMass) -> str:
    lines = [
        f"Semente: {mass.seed}",
        f"T (corte): {mass.cutoff.isoformat()}",
        f"Janela do desfecho: ({mass.cutoff.isoformat()}, "
        f"{(mass.cutoff + timedelta(days=HORIZON_DAYS)).isoformat()}]",
    ]
    for clinic in mass.clinics:
        cohorts = clinic.cohort_sizes.values()
        lines.append(
            f"{clinic.tenant_id}  {clinic.name}: {clinic.patients} pacientes, "
            f"{clinic.without_birth_date} sem nascimento, {clinic.evaluation_units} unidades em T, "
            f"{clinic.appointments} atendimentos, coortes (faixa, procedimento) com 20 ou mais: "
            f"{sum(1 for size in cohorts if size >= 20)} de {len(cohorts)}"
        )
    lines.append(f"Próximo passo: sail artisan ml:build-features --date={mass.cutoff.isoformat()}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    sys.exit(run(sys.argv[1:]))
