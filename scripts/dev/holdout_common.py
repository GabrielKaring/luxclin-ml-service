"""Partes comuns aos geradores de massa sintética de holdout: guarda, linhas do SQL e agenda.

Só de desenvolvimento: é a exceção de fronteira do ADR 0022 §7. Nada do serviço importa este módulo.
"""

import random
import uuid
from abc import ABC, abstractmethod
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

MAX_SEED = 99_999_999
HORIZON_DAYS = 180
LOCAL_DB_USER = "sail"
LOOPBACK_V4 = "127.0.0.0/8"
LOOPBACK_V6 = "::1"

_UUID_NAMESPACE = uuid.UUID("6f1c2b7e-3d4a-5e8f-9a0b-1c2d3e4f5a6b")

EMAIL_DOMAIN = "holdout-ml.test"
NAME_PREFIX = "Holdout sintético ML"
NAME_SUFFIX = "(não representa clínica real)"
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

SAME_DAY_EXTRA = 0.08
NOT_COMPLETED = 0.08
MISSING_BIRTH_DATE = 0.12
RETURN_CHANCE = 0.55
NON_RETURNER_NOISE = 0.25


@dataclass(frozen=True)
class Procedure:
    name: str
    duration_minutes: int
    price: str


# Os oito primeiros são os procedimentos da massa v1, na mesma ordem.
REPERTOIRE: tuple[Procedure, ...] = (
    Procedure("Hidratação facial", 60, "190.00"),
    Procedure("Laser de rejuvenescimento", 60, "680.00"),
    Procedure("Radiofrequência facial", 45, "390.00"),
    Procedure("Carboxiterapia", 30, "280.00"),
    Procedure("Criolipólise", 60, "950.00"),
    Procedure("Skinbooster", 45, "1350.00"),
    Procedure("Fios de PDO", 60, "1900.00"),
    Procedure("Ultrassom microfocado", 60, "2600.00"),
    Procedure("Peeling químico", 45, "320.00"),
    Procedure("Toxina botulínica", 30, "1200.00"),
    Procedure("Preenchimento labial", 45, "1500.00"),
    Procedure("Microagulhamento", 60, "450.00"),
    Procedure("Drenagem linfática", 60, "180.00"),
    Procedure("Limpeza de pele", 60, "160.00"),
    Procedure("Bioestimulador de colágeno", 45, "2200.00"),
    Procedure("Depilação a laser", 30, "250.00"),
)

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
class Visit:
    day: date
    must_complete: bool
    must_cancel: bool = False


@dataclass
class ClinicRows:
    users: list[str] = field(default_factory=list)
    roles: list[str] = field(default_factory=list)
    appointments: list[str] = field(default_factory=list)


def make_uuid(seed: int, *parts: str) -> str:
    return str(uuid.uuid5(_UUID_NAMESPACE, "/".join((str(seed), *parts))))


def guard_statement(seed: int, clinic_ids: Sequence[str], documents: Sequence[str]) -> str:
    ids = ", ".join(f"{literal(clinic_id)}::uuid" for clinic_id in clinic_ids)
    listed_documents = ", ".join(literal(document) for document in documents)
    existing = f"SELECT 1 FROM clinics WHERE id IN ({ids}) OR document IN ({listed_documents})"
    return (
        "DO $$\nBEGIN\n"
        f"{_local_server_guard()}"
        f"  IF EXISTS ({existing}) THEN\n"
        f"    RAISE EXCEPTION 'As clínicas da semente {seed} já existem; nada foi gravado.';\n"
        "  END IF;\n"
        f"  IF NOT EXISTS ({client_role_select()}) THEN\n"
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
        f"inet_server_addr() <<= {literal(LOOPBACK_V4)}::inet "
        f"OR inet_server_addr() = {literal(LOOPBACK_V6)}::inet"
    )
    return (
        f"  IF current_user <> {literal(LOCAL_DB_USER)} THEN\n{refusal}  END IF;\n"
        f"  IF inet_server_addr() IS NOT NULL AND NOT ({loopback}) THEN\n{refusal}  END IF;\n"
    )


def client_role_select() -> str:
    return (
        f"SELECT id FROM roles WHERE name = {literal(CLIENT_ROLE)} "
        f"AND guard_name = {literal(CLIENT_ROLE_GUARD)} AND clinic_id IS NULL"
    )


@dataclass(frozen=True)
class ClinicIdentity:
    seed: int
    slug: str
    tenant_id: str
    name: str
    document: str


def clinic_statements(
    identity: ClinicIdentity,
    history_start: date,
    professionals: Sequence[str],
    procedures: Sequence[Procedure],
    procedure_ids: Sequence[str],
) -> list[str]:
    """Clínica, assinatura, profissionais e catálogo, na ordem das chaves estrangeiras."""
    seed, slug, tenant_id = identity.seed, identity.slug, identity.tenant_id
    created_at = timestamp(history_start - timedelta(days=30), time(9, 0))
    return [
        insert(
            "clinics",
            ("id", "name", "document", "email", "is_active", "created_at", "updated_at"),
            [
                row(
                    literal(tenant_id),
                    literal(identity.name),
                    literal(identity.document),
                    literal(f"clinica-{slug}.s{seed}@{EMAIL_DOMAIN}"),
                    "true",
                    created_at,
                    created_at,
                )
            ],
        ),
        insert(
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
                row(
                    literal(make_uuid(seed, "subscription", slug)),
                    literal(tenant_id),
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
        insert(
            "users",
            ("id", "clinic_id", "name", "email", "is_active", "created_at", "updated_at"),
            [
                row(
                    literal(professional),
                    literal(tenant_id),
                    literal(f"Profissional sintética {index}"),
                    literal(f"profissional-{index}.s{seed}@{slug}.{EMAIL_DOMAIN}"),
                    "true",
                    created_at,
                    created_at,
                )
                for index, professional in enumerate(professionals, start=1)
            ],
        ),
        insert(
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
                row(
                    literal(procedure_ids[index]),
                    literal(tenant_id),
                    literal(procedure.name),
                    literal("Procedimento da massa sintética de holdout do ML."),
                    str(procedure.duration_minutes),
                    procedure.price,
                    "'percentage'",
                    "10.00",
                    "true",
                    "true",
                    created_at,
                    created_at,
                )
                for index, procedure in enumerate(procedures)
            ],
        ),
    ]


def professional_ids(seed: int, slug: str, count: int = PROFESSIONALS_PER_CLINIC) -> list[str]:
    return [make_uuid(seed, "professional", slug, str(index)) for index in range(1, count + 1)]


def patient_statements(rows: ClinicRows) -> list[str]:
    return [
        insert(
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
        ),
        insert(
            "model_has_roles",
            ("role_id", "model_type", "model_uuid", "clinic_id"),
            rows.roles,
        ),
        insert(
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
        ),
    ]


def wrap_transaction(guard: str, clinics: Sequence[str]) -> str:
    """Guarda e INSERTs numa transação só, e o ANALYZE das tabelas depois do COMMIT."""
    statements = ["\\set ON_ERROR_STOP on", "BEGIN;", guard, *clinics, "COMMIT;"]
    statements.append("ANALYZE users, model_has_roles, procedures, appointments;")
    return "\n".join(statements) + "\n"


@dataclass(frozen=True)
class PatientHistory:
    """O que a paciente deixou na massa: as linhas e o último procedimento concluído até T."""

    rows: list[str]
    last_before_cutoff: int | None
    is_unit: bool


class ClinicMassGenerator(ABC):
    """Pacientes, visitas e agenda de uma clínica; quem herda escolhe os procedimentos."""

    def __init__(
        self,
        rng: random.Random,
        seed: int,
        slug: str,
        tenant_id: str,
        cutoff: date,
        last_visit: date,
        professionals: list[str],
    ) -> None:
        self._rng = rng
        self._seed = seed
        self._slug = slug
        self._tenant_id = tenant_id
        self._cutoff = cutoff
        self._last_visit = last_visit
        self._professionals = professionals
        self._occupied: set[tuple[str, date, int]] = set()
        self._without_birth_date = 0
        self._units = 0
        self._cohorts: dict[tuple[int | None, int], set[int]] = {}
        self._appointment_count = 0

    @abstractmethod
    def _popular(self) -> int: ...

    def _patient(
        self, rows: ClinicRows, index: int, birth_date: date | None, visits: list[Visit]
    ) -> str:
        client_id = make_uuid(self._seed, "patient", self._slug, str(index))
        created = visits[0].day - timedelta(days=self._rng.randint(0, 14))
        created_at = timestamp(created, time(10, 0))
        rows.users.append(
            row(
                literal(client_id),
                literal(self._tenant_id),
                literal(f"Paciente sintética {self._slug.capitalize()} {index + 1:04d}"),
                literal(f"paciente-{index + 1:04d}.s{self._seed}@{self._slug}.{EMAIL_DOMAIN}"),
                "NULL",
                "true",
                "NULL" if birth_date is None else literal(birth_date.isoformat()),
                created_at,
                created_at,
            )
        )
        rows.roles.append(
            row(
                f"({client_role_select()})",
                literal(USER_MORPH_TYPE),
                literal(client_id),
                literal(self._tenant_id),
            )
        )
        return client_id

    def _history_visits(self, *, returns: bool) -> list[Visit]:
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
                Visit(day, must_complete=outside_horizon, must_cancel=not outside_horizon)
            )
        return visits

    def _visits_from(self, day: date, until: date) -> list[Visit]:
        visits = [Visit(day, must_complete=True)]
        while (
            day := day + timedelta(days=self._rng.randint(VISIT_GAP_MIN_DAYS, VISIT_GAP_MAX_DAYS))
        ) <= until:
            visits.append(Visit(day, must_complete=False))
        return visits

    def _appointments(
        self,
        patient: int,
        client_id: str,
        band: int | None,
        visits: list[Visit],
        follow_probability: float,
        successor: Callable[[int], int],
        procedures: Sequence[Procedure],
        procedure_ids: Sequence[str],
    ) -> PatientHistory:
        """Cada visita segue o sucessor do último concluído com `follow_probability`; senão, a
        popularidade. A paciente é unidade se concluiu algo até T e voltou dentro do horizonte.

        "Último" é pelo horário do atendimento, e não pela ordem das visitas: com a agenda cheia,
        uma visita adiada pode ficar depois de uma seguinte.
        """
        rows = []
        last: int | None = None
        last_at: datetime | None = None
        last_before_cutoff: int | None = None
        returned = False
        horizon_end = self._cutoff + timedelta(days=HORIZON_DAYS)
        for visit in visits:
            status = self._status(visit)
            chosen = [
                successor(last)
                if last is not None and self._chance(follow_probability)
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
                        procedures[procedure],
                        procedure_ids[procedure],
                    )
                )
            if status != "completed":
                continue
            ends_last_at = starts_at + timedelta(hours=len(chosen) - 1)
            if last_at is None or ends_last_at > last_at:
                last, last_at = chosen[-1], ends_last_at
            if starts_at.date() <= self._cutoff:
                last_before_cutoff = last
                for procedure in chosen:
                    self._cohorts.setdefault((band, procedure), set()).add(patient)
            elif starts_at.date() <= horizon_end:
                returned = True
        is_unit = last_before_cutoff is not None and returned
        if is_unit:
            self._units += 1
        return PatientHistory(rows, last_before_cutoff, is_unit)

    def _status(self, visit: Visit) -> str:
        if visit.must_cancel:
            return "cancelled"
        if visit.must_complete or not self._chance(NOT_COMPLETED):
            return "completed"
        return "cancelled" if self._chance(0.5) else "no_show"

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
        appointment_id = make_uuid(
            self._seed, "appointment", self._slug, str(self._appointment_count)
        )
        cancelled_at = (
            literal(format_moment(starts_at - timedelta(days=1)))
            if status == "cancelled"
            else "NULL"
        )
        return row(
            literal(appointment_id),
            literal(self._tenant_id),
            literal(client_id),
            literal(professional),
            literal(procedure_id),
            literal(format_moment(starts_at)),
            literal(format_moment(ends_at)),
            literal(status),
            procedure.price,
            cancelled_at,
            literal(format_moment(created_at)),
            literal(format_moment(starts_at)),
        )

    def _chance(self, probability: float) -> bool:
        return self._rng.random() < probability


def validate_common(seed: int, cutoff: date, today: date, error: type[ValueError]) -> None:
    if not 0 < seed <= MAX_SEED:
        raise error(f"A semente precisa estar entre 1 e {MAX_SEED}.")
    if cutoff + timedelta(days=LAST_VISIT_AFTER_CUTOFF) >= today:
        raise error(
            f"O histórico vai até T + {LAST_VISIT_AFTER_CUTOFF} dias, que precisa ser anterior a "
            f"hoje ({today.isoformat()})."
        )


def random_age(rng: random.Random) -> int:
    low, high, _ = rng.choices(AGE_BANDS, weights=[band[2] for band in AGE_BANDS])[0]
    return rng.randint(low, high)


def birth_date(rng: random.Random, cutoff: date, age: int) -> date:
    year = cutoff.year - age
    anniversary = cutoff.replace(year=year) if not _is_leap_day(cutoff) else date(year, 2, 28)
    return anniversary - timedelta(days=rng.randint(1, 360))


def _is_leap_day(day: date) -> bool:
    return day.month == 2 and day.day == 29


def timestamp(day: date, at: time) -> str:
    return literal(format_moment(datetime.combine(day, at)))


def format_moment(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def literal(value: str) -> str:
    """Literal de string do SQL padrão: aspas simples dobradas, sem barra invertida especial."""
    return "'" + value.replace("'", "''") + "'"


def row(*values: str) -> str:
    return "(" + ", ".join(values) + ")"


def insert(table: str, columns: Sequence[str], rows: Sequence[str]) -> str:
    header = f"INSERT INTO {table} ({', '.join(columns)}) VALUES\n"
    return "\n".join(
        header + ",\n".join(rows[start : start + INSERT_CHUNK]) + ";"
        for start in range(0, len(rows), INSERT_CHUNK)
    )
