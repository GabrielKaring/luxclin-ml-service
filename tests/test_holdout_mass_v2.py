import hashlib
import io
import json
import math
import os
import random
import re
import subprocess
import sys
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from scripts.dev import criteria_viability, holdout_common, holdout_mass_v2
from scripts.dev.holdout_mass import build_holdout_mass
from scripts.dev.holdout_mass import run as run_v1
from scripts.dev.holdout_mass_v2 import (
    ClinicParameters,
    EvaluationUnit,
    HoldoutMassV2,
    build_holdout_mass_v2,
    clinic_id,
    professionals_for,
    render_oracle,
    run,
    sample_clinic_parameters,
    solve_oracle,
)
from tests.test_holdout_mass import EMAIL, UUID, linhas_inseridas

RAIZ = Path(__file__).resolve().parents[1]
T = date(2026, 4, 18)
HOJE = date(2026, 11, 4)
SEMENTE = 7001
OUTRA_SEMENTE = 7002
CLINICAS_POR_MASSA = 8
TAMANHO_DO_REPERTORIO = 16
SEMENTE_DA_MEDICAO_DO_V1 = 20261231
SHA256_DO_SQL_DA_MEDICAO_DO_V1 = "bb75822ef4d730ce4a4513e6230c5b03d635ce6f98fe26a75c41508fa9326cf3"
SEMENTES_DO_PROTOCOLO = (101, 102, 201, 202, 203)
NUMERO_FRACIONARIO = re.compile(r"\d[.,]\d")
LINHA_DE_VOLUMES = re.compile(rf"({UUID.pattern}): \d+ [^\d,]+(, \d+ [^\d,]+)*")
CHAVES_POR_CLINICA = {"units", "oracle_i", "oracle_ii", "popularity"}
MAIOR_CLINICA = 2800
FIM_DA_JANELA = T + timedelta(days=180)


@dataclass(frozen=True)
class Execucao:
    codigo: int
    stdout: str
    stderr: str
    diretorio: Path
    oraculo: Path


@pytest.fixture(scope="module")
def massa() -> HoldoutMassV2:
    return build_holdout_mass_v2(SEMENTE, T, HOJE)


@pytest.fixture(scope="module")
def execucao(tmp_path_factory: pytest.TempPathFactory) -> Execucao:
    diretorio = tmp_path_factory.mktemp("oraculo")
    oraculo = diretorio / "oraculo.json"
    stdout, stderr = io.StringIO(), io.StringIO()
    codigo = run(
        ["--cutoff", T.isoformat(), "--seed", str(SEMENTE), "--oracle", str(oraculo)],
        today=HOJE,
        stdout=stdout,
        stderr=stderr,
    )
    return Execucao(codigo, stdout.getvalue(), stderr.getvalue(), diretorio, oraculo)


def executar_como_processo(destino: str, diretorio: Path) -> tuple[int, str]:
    saida, erro = diretorio / "massa.sql", diretorio / "erro.txt"
    with saida.open("w") as stdout, erro.open("w") as stderr:
        resultado = subprocess.run(  # noqa: S603
            [
                sys.executable,
                "-m",
                "scripts.dev.holdout_mass_v2",
                "--cutoff",
                T.isoformat(),
                "--seed",
                str(SEMENTE),
                "--today",
                HOJE.isoformat(),
                "--oracle",
                destino,
            ],
            cwd=RAIZ,
            stdout=stdout,
            stderr=stderr,
            timeout=120,
            check=False,
        )
    return resultado.returncode, saida.read_text()


def test_a_mesma_semente_gera_o_mesmo_sql_e_oraculo_e_outra_semente_nao_reaproveita_uuid(
    massa: HoldoutMassV2, execucao: Execucao
) -> None:
    outra = build_holdout_mass_v2(OUTRA_SEMENTE, T, HOJE)

    assert execucao.codigo == 0
    assert execucao.stdout == massa.sql
    assert execucao.oraculo.read_text(encoding="utf-8") == render_oracle(massa)
    assert set(UUID.findall(outra.sql)).isdisjoint(UUID.findall(massa.sql))


@pytest.mark.parametrize("semente", [7001, 7002, 7003])
def test_os_parametros_sorteados_ficam_dentro_das_faixas_do_gerador(semente: int) -> None:
    rng = random.Random(semente)  # noqa: S311
    sorteados = [sample_clinic_parameters(rng) for _ in range(150)]

    for p in sorteados:
        tamanho = len(p.catalog)
        assert 6 <= tamanho <= 12
        assert len(set(p.catalog)) == tamanho
        assert set(p.catalog) <= set(range(TAMANHO_DO_REPERTORIO))
        assert len(p.popularity) == tamanho
        assert sum(p.popularity) == pytest.approx(1.0)
        assert 1 <= len(p.successors) <= 3
        assert len(p.profile_cuts) == len(p.successors) - 1
        assert len(set(p.profile_cuts)) == len(p.profile_cuts)
        assert all(25 <= corte <= 60 for corte in p.profile_cuts)
        assert 0.1 <= p.successor_concentration <= 1.0
        assert 0.2 <= p.signal <= 0.7
        assert 1200 <= p.patients <= 2800
        for perfil in p.successors:
            assert len(perfil) == tamanho
            for sucessor in perfil:
                assert len(sucessor) == tamanho
                assert sum(sucessor) == pytest.approx(1.0)
    assert {len(p.catalog) for p in sorteados} >= {6, 12}
    assert {len(p.successors) for p in sorteados} == {1, 2, 3}
    assert any(
        perfil[x][x] > 0 for p in sorteados for perfil in p.successors for x in range(len(perfil))
    )


def _parametros_de_dois_perfis() -> ClinicParameters:
    uniforme = (0.25, 0.25, 0.25, 0.25)
    return ClinicParameters(
        catalog=(0, 1, 2, 3),
        popularity=(0.4, 0.3, 0.2, 0.1),
        profile_cuts=(30,),
        successor_concentration=0.5,
        successors=(
            ((0.0, 0.0, 0.0, 1.0), uniforme, uniforme, uniforme),
            ((0.0, 0.0, 1.0, 0.0), uniforme, uniforme, uniforme),
        ),
        signal=0.5,
        patients=0,
    )


def test_o_oraculo_bate_com_a_conta_fechada_e_supera_o_oraculo_por_faixa_e_a_popularidade() -> None:
    unidades = {EvaluationUnit(0, 25, 0): 3.0, EvaluationUnit(1, 25, 0): 1.0}

    solucao = solve_oracle(
        _parametros_de_dois_perfis(),
        unidades,
        {25: [40.0, 30.0, 20.0, 10.0]},
        [40.0, 30.0, 20.0, 10.0],
        ["a", "b", "c", "d"],
    )

    assert solucao.oracle_i == pytest.approx(0.9182)
    assert solucao.oracle_ii == pytest.approx(0.8584)
    assert solucao.popularity == pytest.approx(0.6056)
    assert solucao.oracle_i > solucao.oracle_ii > solucao.popularity


def test_a_popularidade_de_quem_nao_tem_faixa_usa_o_top_3_da_clinica_inteira() -> None:
    solucao = solve_oracle(
        _parametros_de_dois_perfis(),
        {EvaluationUnit(0, None, 0): 1.0},
        {25: [40.0, 30.0, 20.0, 10.0]},
        [10.0, 20.0, 30.0, 40.0],
        ["a", "b", "c", "d"],
    )

    assert solucao.popularity == pytest.approx(0.8096)


def test_o_oraculo_e_gravado_so_no_arquivo_dado_e_nunca_no_stdout_nem_no_stderr(
    massa: HoldoutMassV2, execucao: Execucao
) -> None:
    documento = json.loads(execucao.oraculo.read_text(encoding="utf-8"))
    unidades = {clinica.tenant_id: clinica.evaluation_units for clinica in massa.clinics}

    assert list(execucao.diretorio.iterdir()) == [execucao.oraculo]
    assert set(documento) == {"seed", "cutoff", "clinics"}
    assert documento["seed"] == SEMENTE
    assert documento["cutoff"] == T.isoformat()
    assert set(documento["clinics"]) == {clinic_id(SEMENTE, n) for n in range(1, 9)}
    for tenant, valores in documento["clinics"].items():
        assert set(valores) == CHAVES_POR_CLINICA
        assert valores["units"] == unidades[tenant]
        assert 0 <= valores["popularity"] <= valores["oracle_ii"] <= valores["oracle_i"] <= 1
        for chave in ("oracle_i", "oracle_ii", "popularity"):
            assert repr(valores[chave]) not in execucao.stdout
            assert repr(valores[chave]) not in execucao.stderr
    for saida in (execucao.stdout, execucao.stderr):
        assert "oracle_i" not in saida
        assert "popularity" not in saida


def test_o_resumo_no_stderr_so_traz_semente_t_janela_e_volumes_inteiros_por_clinica(
    execucao: Execucao,
) -> None:
    cabecalho, volumes = (
        execucao.stderr.splitlines()[:3],
        execucao.stderr.splitlines()[3:],
    )

    assert not NUMERO_FRACIONARIO.search(execucao.stderr)
    assert cabecalho == [
        f"Semente: {SEMENTE}",
        f"T (corte): {T.isoformat()}",
        "Janela do desfecho: (2026-04-18, 2026-10-15]",
    ]
    tenants = []
    for linha in volumes:
        casamento = LINHA_DE_VOLUMES.fullmatch(linha)
        assert casamento, linha
        tenants.append(casamento.group(1))
    assert sorted(tenants) == sorted(clinic_id(SEMENTE, n) for n in range(1, 9))


@pytest.mark.parametrize(
    "destino",
    ["-", "/dev/stdout", "/proc/self/fd/1", "/proc/self/fd/2", "fifo", "diretorio"],
)
def test_recusa_destino_do_oraculo_que_nao_e_arquivo_comum_com_codigo_2_e_sem_sql(
    destino: str, tmp_path: Path
) -> None:
    if destino == "fifo":
        destino = str(tmp_path / "fila")
        os.mkfifo(destino)
    elif destino == "diretorio":
        destino = str(tmp_path)

    codigo, sql = executar_como_processo(destino, tmp_path)

    assert codigo == 2
    assert sql == ""


def test_falha_ao_gravar_o_oraculo_sai_com_1_e_sem_sql(tmp_path: Path) -> None:
    stdout, stderr = io.StringIO(), io.StringIO()

    codigo = run(
        [
            "--cutoff",
            T.isoformat(),
            "--seed",
            str(SEMENTE),
            "--oracle",
            str(tmp_path / "nao-existe" / "oraculo.json"),
        ],
        today=HOJE,
        stdout=stdout,
        stderr=stderr,
    )

    assert codigo == 1
    assert stdout.getvalue() == ""
    assert stderr.getvalue()


def test_o_sql_abre_a_transacao_com_as_quatro_recusas_e_so_insere_com_papel_por_subselect(
    massa: HoldoutMassV2,
) -> None:
    sql = massa.sql
    guarda = sql[sql.index("DO $$") : sql.index("$$;") + 3]
    papeis = linhas_inseridas(sql, "model_has_roles")

    assert sql.startswith("\\set ON_ERROR_STOP on\nBEGIN;\nDO $$")
    assert sql.index("$$;") < sql.index("INSERT INTO")
    assert sql.rindex("INSERT INTO") < sql.index("COMMIT;")
    assert guarda.count("RAISE EXCEPTION") == 4
    assert "IF current_user <> 'sail' THEN" in guarda
    assert "'127.0.0.0/8'::inet" in guarda
    assert "name = 'client'" in guarda
    for clinica in linhas_inseridas(sql, "clinics"):
        assert clinica["id"] in guarda
        assert clinica["document"] in guarda
    assert not re.search(r"\b(UPDATE|DELETE|TRUNCATE|DROP|ALTER)\b", sql, re.IGNORECASE)
    assert papeis
    assert all(papel["role_id"].startswith("(SELECT id FROM roles ") for papel in papeis)


def test_as_clinicas_saem_marcadas_como_sinteticas_e_nao_colidem_com_o_v1_da_mesma_semente(
    massa: HoldoutMassV2,
) -> None:
    v1 = build_holdout_mass(SEMENTE, T, HOJE, 3).sql
    clinicas = linhas_inseridas(massa.sql, "clinics")
    documentos = {clinica["document"].strip("'") for clinica in clinicas}

    assert len(clinicas) == CLINICAS_POR_MASSA
    for clinica in clinicas:
        assert "não representa clínica real" in clinica["name"]
    assert all(documento.startswith(f"SINT2-{SEMENTE}-") for documento in documentos)
    assert not any(documento in v1 for documento in documentos)
    assert set(UUID.findall(massa.sql)).isdisjoint(UUID.findall(v1))
    assert set(EMAIL.findall(massa.sql)).isdisjoint(EMAIL.findall(v1))


def test_o_sql_do_v1_continua_o_mesmo_da_massa_medida() -> None:
    stdout, stderr = io.StringIO(), io.StringIO()

    codigo = run_v1(
        ["--cutoff", T.isoformat(), "--seed", str(SEMENTE_DA_MEDICAO_DO_V1), "--clinics", "3"],
        today=HOJE,
        stdout=stdout,
        stderr=stderr,
    )

    assert codigo == 0
    assert hashlib.sha256(stdout.getvalue().encode()).hexdigest() == SHA256_DO_SQL_DA_MEDICAO_DO_V1


@pytest.mark.parametrize("semente", SEMENTES_DO_PROTOCOLO)
def test_a_simulacao_recusa_as_sementes_do_protocolo(semente: int) -> None:
    stdout, stderr = io.StringIO(), io.StringIO()

    codigo = criteria_viability.run(
        ["--seed", str(semente), "--masses", "1", "--clinics", "1", "--sizes", "300"],
        stdout=stdout,
        stderr=stderr,
    )

    assert codigo == 2
    assert stdout.getvalue() == ""


def test_a_simulacao_pequena_e_deterministica_e_imprime_uma_linha_por_faixa_nas_duas_tabelas() -> (
    None
):
    argv = ["--seed", str(SEMENTE), "--masses", "3", "--clinics", "2", "3", "--sizes", "300-400"]
    saidas = []
    for _ in range(2):
        stdout = io.StringIO()
        assert criteria_viability.run(argv, stdout=stdout, stderr=io.StringIO()) == 0
        saidas.append(stdout.getvalue())

    linhas = [linha for linha in saidas[0].splitlines() if linha.startswith("| 300 a 400 |")]

    assert saidas[0] == saidas[1]
    assert str(SEMENTE) in saidas[0]
    assert len(linhas) == 2
    for linha in linhas:
        chances = [float(valor) for valor in re.findall(r"\d+\.\d+", linha)]
        assert len(chances) == 4
        assert all(0 <= chance <= 1 for chance in chances)


@dataclass(frozen=True)
class ClinicaCheia:
    sql: str
    ultimos_das_unidades: list[str]
    pedidos_de_agenda: int
    adiadas: int
    descartadas: int


def _gerar_clinica_cheia() -> ClinicaCheia:
    ultimos: list[str] = []
    agenda = Counter[str]()
    original_book = holdout_common.ClinicMassGenerator._book
    original_parametros = holdout_mass_v2.clinic_parameters

    class GeradorObservado(holdout_mass_v2._ClinicGenerator):
        def generate(
            self, procedures: Sequence[holdout_common.Procedure], procedure_ids: list[str]
        ) -> holdout_common.ClinicRows:
            linhas = super().generate(procedures, procedure_ids)
            ultimos.extend(procedure_ids[unidade.last] for unidade in self.units)
            return linhas

    def book(
        self: holdout_common.ClinicMassGenerator, day: date, until: date, length: int
    ) -> tuple[str, datetime] | None:
        reserva = original_book(self, day, until, length)
        agenda["pedidos"] += 1
        if reserva is None:
            agenda["descartadas"] += 1
        elif reserva[1].date() > day:
            agenda["adiadas"] += 1
        return reserva

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(holdout_common.ClinicMassGenerator, "_book", book)
        mp.setattr(holdout_mass_v2, "_ClinicGenerator", GeradorObservado)
        mp.setattr(
            holdout_mass_v2,
            "clinic_parameters",
            lambda semente, numero: replace(
                original_parametros(semente, numero), patients=MAIOR_CLINICA
            ),
        )
        comandos, _, _ = holdout_mass_v2._clinic(SEMENTE, 1, T)
    return ClinicaCheia(
        "\n".join(comandos), ultimos, agenda["pedidos"], agenda["adiadas"], agenda["descartadas"]
    )


@pytest.fixture(scope="module")
def clinica_cheia() -> ClinicaCheia:
    return _gerar_clinica_cheia()


@pytest.mark.parametrize(
    ("pacientes", "profissionais"), [(1, 4), (620, 4), (621, 5), (1240, 8), (2800, 19)]
)
def test_a_clinica_tem_4_profissionais_ate_620_pacientes_e_um_a_cada_155_acima_disso(
    pacientes: int, profissionais: int
) -> None:
    assert professionals_for(pacientes) == profissionais


def test_cada_clinica_insere_os_profissionais_proporcionais_ao_seu_tamanho(
    massa: HoldoutMassV2,
) -> None:
    profissionais = Counter(
        u["clinic_id"].strip("'")
        for u in linhas_inseridas(massa.sql, "users")
        if u["name"].startswith("'Profissional sintética")
    )

    assert profissionais == {
        clinica.tenant_id: max(4, math.ceil(clinica.patients / 155)) for clinica in massa.clinics
    }


def test_a_clinica_do_maior_tamanho_nao_adia_nem_descarta_nenhuma_visita(
    clinica_cheia: ClinicaCheia,
) -> None:
    assert clinica_cheia.pedidos_de_agenda > MAIOR_CLINICA
    assert clinica_cheia.adiadas == 0
    assert clinica_cheia.descartadas == 0


def _ultimo_concluido_ate_t_das_unidades_no_sql(sql: str) -> list[str]:
    concluidos: dict[str, list[tuple[datetime, str]]] = {}
    for atendimento in linhas_inseridas(sql, "appointments"):
        if atendimento["status"] == "'completed'":
            concluidos.setdefault(atendimento["client_id"], []).append(
                (
                    datetime.fromisoformat(atendimento["starts_at"].strip("'")),
                    atendimento["procedure_id"].strip("'"),
                )
            )
    ultimos = []
    for atendimentos in concluidos.values():
        ate_t = [a for a in atendimentos if a[0].date() <= T]
        voltou = any(T < inicio.date() <= FIM_DA_JANELA for inicio, _ in atendimentos)
        if ate_t and voltou:
            ultimos.append(max(ate_t)[1])
    return ultimos


def test_o_x_de_cada_unidade_e_o_ultimo_atendimento_concluido_ate_t_no_sql(
    clinica_cheia: ClinicaCheia,
) -> None:
    assert clinica_cheia.ultimos_das_unidades
    assert Counter(clinica_cheia.ultimos_das_unidades) == Counter(
        _ultimo_concluido_ate_t_das_unidades_no_sql(clinica_cheia.sql)
    )


class _AgendaQueAdiaAPrimeiraVisita(holdout_mass_v2._ClinicGenerator):
    def __init__(self, horarios: list[datetime], procedimentos: list[int]) -> None:
        super().__init__(
            random.Random(SEMENTE),  # noqa: S311
            SEMENTE,
            "v2-1",
            clinic_id(SEMENTE, 1),
            T,
            T + timedelta(days=195),
            ["profissional"],
            _parametros_de_dois_perfis(),
        )
        self._horarios = iter(horarios)
        self._procedimentos = iter(procedimentos)

    def _book(self, day: date, until: date, length: int) -> tuple[str, datetime] | None:
        # Devolve os horários na ordem dada, sem olhar ocupação nem `until`: só reproduz o
        # efeito da agenda cheia que adia uma visita para depois da seguinte.
        return "profissional", next(self._horarios)

    def _popular(self) -> int:
        return next(self._procedimentos)

    def _chance(self, probability: float) -> bool:
        return False


def test_o_x_e_o_atendimento_mais_tarde_ate_t_quando_a_visita_adiada_passa_da_seguinte() -> None:
    adiada_para, seguinte_em, retorno_em = (
        datetime.combine(T - timedelta(days=5), datetime.min.time()),
        datetime.combine(T - timedelta(days=30), datetime.min.time()),
        datetime.combine(T + timedelta(days=10), datetime.min.time()),
    )
    gerador = _AgendaQueAdiaAPrimeiraVisita([adiada_para, seguinte_em, retorno_em], [1, 2, 3])
    visitas = [
        holdout_common.Visit(T - timedelta(days=60), must_complete=True),
        holdout_common.Visit(T - timedelta(days=30), must_complete=True),
        holdout_common.Visit(T + timedelta(days=10), must_complete=True),
    ]

    historico = gerador._appointments(
        0,
        "paciente",
        25,
        visitas,
        0.0,
        lambda ultimo: 0,
        holdout_common.REPERTOIRE[:4],
        ["p0", "p1", "p2", "p3"],
    )

    assert historico.is_unit
    assert historico.last_before_cutoff == 1


def test_o_oraculo_por_faixa_acima_do_oraculo_com_parametros_alem_do_arredondamento_aparece() -> (
    None
):
    unidades = {EvaluationUnit(0, 25, 0): 2.0, EvaluationUnit(1, 25, 0): -1.0}

    try:
        solucao = solve_oracle(
            _parametros_de_dois_perfis(),
            unidades,
            {25: [40.0, 30.0, 20.0, 10.0]},
            [40.0, 30.0, 20.0, 10.0],
            ["a", "b", "c", "d"],
        )
    except ValueError:
        return

    assert solucao.oracle_i == pytest.approx(0.8592)
    assert solucao.oracle_ii == pytest.approx(1.3744)


def test_inversao_do_oraculo_dentro_do_arredondamento_e_presa_sem_erro() -> None:
    teto = 0.8592

    assert holdout_mass_v2._not_above(teto + 5e-10, teto, "inversão de arredondamento") == teto
