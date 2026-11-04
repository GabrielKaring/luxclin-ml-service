"""Massa sintética de holdout do próximo procedimento, em SQL para o Postgres local do backend.

Só de desenvolvimento: é a exceção de fronteira do ADR 0022 §7. Nada do serviço importa este módulo.
"""

import argparse
import contextlib
import random
import sys
import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import TextIO

EXIT_OK = 0
EXIT_USAGE = 2

DEFAULT_SEED = 20261231
HORIZON_DAYS = 180
LOCAL_DB_USER = "sail"
LOOPBACK_V4 = "127.0.0.0/8"
LOOPBACK_V6 = "::1"
MIN_CLINICS = 2
MAX_CLINICS = 3
MAX_SEED = 99_999_999

_UUID_NAMESPACE = uuid.UUID("6f1c2b7e-3d4a-5e8f-9a0b-1c2d3e4f5a6b")

EMAIL_DOMAIN = "holdout-ml.test"
NAME_PREFIX = "Holdout sintético ML"
NAME_SUFFIX = "(não representa clínica real)"
DOCUMENT_PREFIX = "SINT"
CLIENT_ROLE = "client"
CLIENT_ROLE_GUARD = "api"
USER_MORPH_TYPE = "App\\Models\\User"

HISTORY_MIN_DAYS = 30
HISTORY_MAX_DAYS = 380
LAST_VISIT_AFTER_CUTOFF = 195
RETURN_MIN_DAYS = 7
RETURN_MAX_DAYS = 150
VISIT_GAP_MIN_DAYS = 20
VISIT_GAP_MAX_DAYS = 90
FIRST_HOUR_UTC = 11
LAST_HOUR_UTC = 20
PROFESSIONALS_PER_CLINIC = 4
INSERT_CHUNK = 500

FOLLOW_PATTERN = 0.5
SAME_DAY_EXTRA = 0.08
NOT_COMPLETED = 0.08
MISSING_BIRTH_DATE = 0.12
RETURN_CHANCE = 0.55
NON_RETURNER_NOISE = 0.25
OLDER_PROFILE_FROM_AGE = 45


@dataclass(frozen=True)
class Procedure:
    name: str
    duration_minutes: int
    price: str
    popularity: int


PROCEDURES: tuple[Procedure, ...] = (
    Procedure("Hidratação facial", 60, "190.00", 24),
    Procedure("Laser de rejuvenescimento", 60, "680.00", 20),
    Procedure("Radiofrequência facial", 45, "390.00", 16),
    Procedure("Carboxiterapia", 30, "280.00", 12),
    Procedure("Criolipólise", 60, "950.00", 10),
    Procedure("Skinbooster", 45, "1350.00", 8),
    Procedure("Fios de PDO", 60, "1900.00", 6),
    Procedure("Ultrassom microfocado", 60, "2600.00", 4),
)

# Sucessor preferido de cada procedimento (por índice em PROCEDURES), por perfil etário.
NEXT_YOUNGER: tuple[int, ...] = (1, 5, 0, 6, 7, 3, 4, 0)
NEXT_OLDER: tuple[int, ...] = (6, 4, 7, 0, 1, 0, 5, 2)

# (idade mínima, idade máxima, peso): idades de 18 a 70 anos no corte.
AGE_BANDS: tuple[tuple[int, int, int], ...] = (
    (18, 24, 8),
    (25, 34, 22),
    (35, 44, 26),
    (45, 54, 24),
    (55, 64, 14),
    (65, 70, 6),
)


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


@dataclass(frozen=True)
class _Visit:
    day: date
    must_complete: bool
    must_cancel: bool = False


@dataclass
class _ClinicRows:
    users: list[str] = field(default_factory=list)
    roles: list[str] = field(default_factory=list)
    appointments: list[str] = field(default_factory=list)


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

    statements = [
        "\\set ON_ERROR_STOP on",
        "BEGIN;",
        _guard_statement(seed, specs),
    ]
    summaries = []
    for spec in specs:
        clinic_sql, summary = _clinic(rng, seed, spec, cutoff, history_start, last_visit)
        statements.extend(clinic_sql)
        summaries.append(summary)
    statements.append("COMMIT;")
    statements.append("ANALYZE users, model_has_roles, procedures, appointments;")
    return HoldoutMass(
        seed=seed, cutoff=cutoff, sql="\n".join(statements) + "\n", clinics=summaries
    )


def _validate(seed: int, cutoff: date, today: date, clinics: int) -> None:
    if not 0 < seed <= MAX_SEED:
        raise HoldoutMassError(f"A semente precisa estar entre 1 e {MAX_SEED}.")
    if not MIN_CLINICS <= clinics <= MAX_CLINICS:
        raise HoldoutMassError(f"O número de clínicas precisa ser {MIN_CLINICS} ou {MAX_CLINICS}.")
    if cutoff + timedelta(days=LAST_VISIT_AFTER_CUTOFF) >= today:
        raise HoldoutMassError(
            f"O histórico vai até T + {LAST_VISIT_AFTER_CUTOFF} dias, que precisa ser anterior a "
            f"hoje ({today.isoformat()})."
        )


def clinic_id(seed: int, slug: str) -> str:
    return _uuid(seed, "clinic", slug)


def clinic_document(seed: int, slug: str) -> str:
    return f"{DOCUMENT_PREFIX}-{seed}-{CLINICS.index(_spec(slug)) + 1}"


def _spec(slug: str) -> ClinicSpec:
    return next(spec for spec in CLINICS if spec.slug == slug)


def _uuid(seed: int, *parts: str) -> str:
    return str(uuid.uuid5(_UUID_NAMESPACE, "/".join((str(seed), *parts))))


def _guard_statement(seed: int, specs: Sequence[ClinicSpec]) -> str:
    ids = ", ".join(f"{_literal(clinic_id(seed, spec.slug))}::uuid" for spec in specs)
    documents = ", ".join(_literal(clinic_document(seed, spec.slug)) for spec in specs)
    existing = f"SELECT 1 FROM clinics WHERE id IN ({ids}) OR document IN ({documents})"
    return (
        "DO $$\nBEGIN\n"
        f"{_local_server_guard()}"
        f"  IF EXISTS ({existing}) THEN\n"
        f"    RAISE EXCEPTION 'As clínicas da semente {seed} já existem; nada foi gravado.';\n"
        "  END IF;\n"
        f"  IF NOT EXISTS ({_client_role_select()}) THEN\n"
        "    RAISE EXCEPTION 'O papel global client (guard api) não existe; nada foi gravado.';\n"
        "  END IF;\n"
        "END\n$$;"
    )


def _local_server_guard() -> str:
    """Recusa usuário que não seja o do Sail e conexão de rede que não seja loopback."""
    refusal = (
        "    RAISE EXCEPTION 'A massa de holdout só roda no Postgres local do Sail "
        f"(usuário {LOCAL_DB_USER}, por socket ou loopback); nada foi gravado.';\n"
    )
    loopback = (
        f"inet_server_addr() <<= {_literal(LOOPBACK_V4)}::inet "
        f"OR inet_server_addr() = {_literal(LOOPBACK_V6)}::inet"
    )
    return (
        f"  IF current_user <> {_literal(LOCAL_DB_USER)} THEN\n{refusal}  END IF;\n"
        f"  IF inet_server_addr() IS NOT NULL AND NOT ({loopback}) THEN\n{refusal}  END IF;\n"
    )


def _client_role_select() -> str:
    return (
        f"SELECT id FROM roles WHERE name = {_literal(CLIENT_ROLE)} "
        f"AND guard_name = {_literal(CLIENT_ROLE_GUARD)} AND clinic_id IS NULL"
    )


def _clinic(
    rng: random.Random,
    seed: int,
    spec: ClinicSpec,
    cutoff: date,
    history_start: date,
    last_visit: date,
) -> tuple[list[str], ClinicSummary]:
    tenant_id = clinic_id(seed, spec.slug)
    document = clinic_document(seed, spec.slug)
    name = f"{NAME_PREFIX} — {spec.name} {NAME_SUFFIX}"
    created_at = _timestamp(history_start - timedelta(days=30), time(9, 0))
    statements = [
        _insert(
            "clinics",
            ("id", "name", "document", "email", "is_active", "created_at", "updated_at"),
            [
                _row(
                    _literal(tenant_id),
                    _literal(name),
                    _literal(document),
                    _literal(f"clinica-{spec.slug}.s{seed}@{EMAIL_DOMAIN}"),
                    "true",
                    created_at,
                    created_at,
                )
            ],
        ),
        _insert(
            "clinic_subscriptions",
            (
                "id",
                "clinic_id",
                "plan",
                "source",
                "status",
                "current_period_start",
                "current_period_end",
                "created_at",
                "updated_at",
            ),
            [
                _row(
                    _literal(_uuid(seed, "subscription", spec.slug)),
                    _literal(tenant_id),
                    "'premium'",
                    "'manual'",
                    "'active'",
                    "now()",
                    "NULL",
                    "now()",
                    "now()",
                )
            ],
        ),
    ]

    professionals = [
        _uuid(seed, "professional", spec.slug, str(index))
        for index in range(1, PROFESSIONALS_PER_CLINIC + 1)
    ]
    statements.append(
        _insert(
            "users",
            ("id", "clinic_id", "name", "email", "is_active", "created_at", "updated_at"),
            [
                _row(
                    _literal(professional),
                    _literal(tenant_id),
                    _literal(f"Profissional sintética {index}"),
                    _literal(f"profissional-{index}.s{seed}@{spec.slug}.{EMAIL_DOMAIN}"),
                    "true",
                    created_at,
                    created_at,
                )
                for index, professional in enumerate(professionals, start=1)
            ],
        )
    )

    procedure_ids = [_uuid(seed, "procedure", spec.slug, str(i)) for i in range(len(PROCEDURES))]
    statements.append(
        _insert(
            "procedures",
            (
                "id",
                "clinic_id",
                "name",
                "description",
                "duration_minutes",
                "price",
                "commission_type",
                "commission_value",
                "available_online",
                "is_active",
                "created_at",
                "updated_at",
            ),
            [
                _row(
                    _literal(procedure_ids[index]),
                    _literal(tenant_id),
                    _literal(procedure.name),
                    _literal("Procedimento da massa sintética de holdout do ML."),
                    str(procedure.duration_minutes),
                    procedure.price,
                    "'percentage'",
                    "10.00",
                    "true",
                    "true",
                    created_at,
                    created_at,
                )
                for index, procedure in enumerate(PROCEDURES)
            ],
        )
    )

    generator = _ClinicGenerator(rng, seed, spec, tenant_id, cutoff, last_visit, professionals)
    rows = generator.generate(procedure_ids)
    statements.append(
        _insert(
            "users",
            (
                "id",
                "clinic_id",
                "name",
                "email",
                "cpf",
                "is_active",
                "birth_date",
                "created_at",
                "updated_at",
            ),
            rows.users,
        )
    )
    statements.append(
        _insert(
            "model_has_roles",
            ("role_id", "model_type", "model_uuid", "clinic_id"),
            rows.roles,
        )
    )
    statements.append(
        _insert(
            "appointments",
            (
                "id",
                "clinic_id",
                "client_id",
                "professional_id",
                "procedure_id",
                "starts_at",
                "ends_at",
                "status",
                "price",
                "cancelled_at",
                "created_at",
                "updated_at",
            ),
            rows.appointments,
        )
    )
    return statements, generator.summary(name, document, len(rows.appointments))


class _ClinicGenerator:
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
        self._rng = rng
        self._seed = seed
        self._spec = spec
        self._tenant_id = tenant_id
        self._cutoff = cutoff
        self._last_visit = last_visit
        self._professionals = professionals
        self._occupied: set[tuple[str, date, int]] = set()
        self._without_birth_date = 0
        self._units = 0
        self._cohorts: dict[tuple[int | None, str], set[int]] = {}
        self._appointment_count = 0

    def generate(self, procedure_ids: list[str]) -> _ClinicRows:
        rows = _ClinicRows()
        role_id = f"({_client_role_select()})"
        for index in range(self._spec.patients):
            age = self._age()
            birth_date = None if age is None else _birth_date(self._rng, self._cutoff, age)
            visits = self._history_visits(returns=self._chance(RETURN_CHANCE))
            client_id = _uuid(self._seed, "patient", self._spec.slug, str(index))
            created = visits[0].day - timedelta(days=self._rng.randint(0, 14))
            created_at = _timestamp(created, time(10, 0))
            rows.users.append(
                _row(
                    _literal(client_id),
                    _literal(self._tenant_id),
                    _literal(f"Paciente sintética {self._spec.slug.capitalize()} {index + 1:04d}"),
                    _literal(
                        f"paciente-{index + 1:04d}.s{self._seed}@{self._spec.slug}.{EMAIL_DOMAIN}"
                    ),
                    "NULL",
                    "true",
                    "NULL" if birth_date is None else _literal(birth_date.isoformat()),
                    created_at,
                    created_at,
                )
            )
            rows.roles.append(
                _row(
                    role_id,
                    _literal(USER_MORPH_TYPE),
                    _literal(client_id),
                    _literal(self._tenant_id),
                )
            )
            next_map = self._next_map(age)
            rows.appointments.extend(
                self._appointments(index, client_id, age, visits, next_map, procedure_ids)
            )
        return rows

    def summary(self, name: str, document: str, appointments: int) -> ClinicSummary:
        return ClinicSummary(
            tenant_id=self._tenant_id,
            name=name,
            document=document,
            patients=self._spec.patients,
            without_birth_date=self._without_birth_date,
            evaluation_units=self._units,
            appointments=appointments,
            cohort_sizes={
                key: len(patients)
                for key, patients in sorted(self._cohorts.items(), key=_cohort_order)
            },
        )

    def _age(self) -> int | None:
        if self._chance(MISSING_BIRTH_DATE):
            self._without_birth_date += 1
            return None
        low, high, _ = self._rng.choices(AGE_BANDS, weights=[band[2] for band in AGE_BANDS])[0]
        return self._rng.randint(low, high)

    def _next_map(self, age: int | None) -> tuple[int, ...]:
        older = self._chance(0.5) if age is None else age >= OLDER_PROFILE_FROM_AGE
        return NEXT_OLDER if older else NEXT_YOUNGER

    def _history_visits(self, *, returns: bool) -> list[_Visit]:
        start = self._cutoff - timedelta(days=self._rng.randint(HISTORY_MIN_DAYS, HISTORY_MAX_DAYS))
        visits = self._visits_from(start, self._cutoff)
        horizon_end = self._cutoff + timedelta(days=HORIZON_DAYS)
        if returns:
            first_return = self._cutoff + timedelta(
                days=self._rng.randint(RETURN_MIN_DAYS, RETURN_MAX_DAYS)
            )
            return visits + self._visits_from(first_return, self._last_visit)
        if self._chance(NON_RETURNER_NOISE):
            outside_horizon = self._chance(0.5)
            if outside_horizon:
                day = horizon_end + timedelta(
                    days=self._rng.randint(1, (self._last_visit - horizon_end).days)
                )
            else:
                day = self._cutoff + timedelta(days=self._rng.randint(1, HORIZON_DAYS))
            visits.append(
                _Visit(day, must_complete=outside_horizon, must_cancel=not outside_horizon)
            )
        return visits

    def _visits_from(self, day: date, until: date) -> list[_Visit]:
        visits = [_Visit(day, must_complete=True)]
        while (
            day := day + timedelta(days=self._rng.randint(VISIT_GAP_MIN_DAYS, VISIT_GAP_MAX_DAYS))
        ) <= until:
            visits.append(_Visit(day, must_complete=False))
        return visits

    def _appointments(
        self,
        patient: int,
        client_id: str,
        age: int | None,
        visits: list[_Visit],
        next_map: tuple[int, ...],
        procedure_ids: list[str],
    ) -> list[str]:
        rows = []
        last: int | None = None
        completed_before_cutoff = False
        returned = False
        horizon_end = self._cutoff + timedelta(days=HORIZON_DAYS)
        for visit in visits:
            status = self._status(visit)
            chosen = [
                next_map[last]
                if last is not None and self._chance(FOLLOW_PATTERN)
                else self._popular()
            ]
            if status == "completed" and self._chance(SAME_DAY_EXTRA):
                extra = self._popular()
                if extra != chosen[0]:
                    chosen.append(extra)
            until = self._cutoff if visit.day <= self._cutoff else self._last_visit
            booking = self._book(visit.day, until, len(chosen))
            if booking is None:
                continue
            professional, starts_at = booking
            for position, procedure in enumerate(chosen):
                rows.append(
                    self._appointment_row(
                        client_id,
                        professional,
                        starts_at + timedelta(hours=position),
                        status,
                        PROCEDURES[procedure],
                        procedure_ids[procedure],
                    )
                )
            if status != "completed":
                continue
            last = chosen[-1]
            if starts_at.date() <= self._cutoff:
                completed_before_cutoff = True
                for procedure in chosen:
                    self._cohorts.setdefault(
                        (_band_floor(age), PROCEDURES[procedure].name), set()
                    ).add(patient)
            elif starts_at.date() <= horizon_end:
                returned = True
        if completed_before_cutoff and returned:
            self._units += 1
        return rows

    def _status(self, visit: _Visit) -> str:
        if visit.must_cancel:
            return "cancelled"
        if visit.must_complete or not self._chance(NOT_COMPLETED):
            return "completed"
        return "cancelled" if self._chance(0.5) else "no_show"

    def _popular(self) -> int:
        return self._rng.choices(
            range(len(PROCEDURES)), weights=[procedure.popularity for procedure in PROCEDURES]
        )[0]

    def _book(self, day: date, until: date, length: int) -> tuple[str, datetime] | None:
        """Agenda no primeiro horário livre a partir de `day`, sem passar de `until`.

        `until` é T para visita até T e o fim do histórico para as de depois, para que a agenda
        cheia não leve a visita para o outro lado do corte. Sem horário, a visita não acontece.
        """
        hours = LAST_HOUR_UTC - FIRST_HOUR_UTC + 1
        slots = hours * len(self._professionals)
        while day <= until:
            offset = self._rng.randrange(slots)
            for attempt in range(slots):
                slot = (offset + attempt) % slots
                professional = self._professionals[slot // hours]
                hour = FIRST_HOUR_UTC + slot % hours
                keys = {(professional, day, hour + step) for step in range(length)}
                if hour + length - 1 <= LAST_HOUR_UTC and not keys & self._occupied:
                    self._occupied |= keys
                    return professional, datetime.combine(day, time(hour, 0))
            day += timedelta(days=1)
        return None

    def _appointment_row(
        self,
        client_id: str,
        professional: str,
        starts_at: datetime,
        status: str,
        procedure: Procedure,
        procedure_id: str,
    ) -> str:
        ends_at = starts_at + timedelta(minutes=procedure.duration_minutes)
        created_at = starts_at - timedelta(days=self._rng.randint(1, 20))
        self._appointment_count += 1
        appointment_id = _uuid(
            self._seed, "appointment", self._spec.slug, str(self._appointment_count)
        )
        cancelled_at = (
            _literal(_format(starts_at - timedelta(days=1))) if status == "cancelled" else "NULL"
        )
        return _row(
            _literal(appointment_id),
            _literal(self._tenant_id),
            _literal(client_id),
            _literal(professional),
            _literal(procedure_id),
            _literal(_format(starts_at)),
            _literal(_format(ends_at)),
            _literal(status),
            procedure.price,
            cancelled_at,
            _literal(_format(created_at)),
            _literal(_format(starts_at)),
        )

    def _chance(self, probability: float) -> bool:
        return self._rng.random() < probability


def _band_floor(age: int | None) -> int | None:
    if age is None:
        return None
    return next(low for low, high, _ in AGE_BANDS if low <= age <= high)


def _cohort_order(item: tuple[tuple[int | None, str], set[int]]) -> tuple[int, str]:
    (band, procedure), _ = item
    return (-1 if band is None else band, procedure)


def _birth_date(rng: random.Random, cutoff: date, age: int) -> date:
    year = cutoff.year - age
    anniversary = cutoff.replace(year=year) if not _is_leap_day(cutoff) else date(year, 2, 28)
    return anniversary - timedelta(days=rng.randint(1, 360))


def _is_leap_day(day: date) -> bool:
    return day.month == 2 and day.day == 29


def _timestamp(day: date, at: time) -> str:
    return _literal(_format(datetime.combine(day, at)))


def _format(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def _literal(value: str) -> str:
    """Literal de string do SQL padrão: aspas simples dobradas, sem barra invertida especial."""
    return "'" + value.replace("'", "''") + "'"


def _row(*values: str) -> str:
    return "(" + ", ".join(values) + ")"


def _insert(table: str, columns: Sequence[str], rows: Sequence[str]) -> str:
    header = f"INSERT INTO {table} ({', '.join(columns)}) VALUES\n"
    return "\n".join(
        header + ",\n".join(rows[start : start + INSERT_CHUNK]) + ";"
        for start in range(0, len(rows), INSERT_CHUNK)
    )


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
