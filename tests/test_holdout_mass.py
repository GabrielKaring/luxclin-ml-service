import io
import random
import re
from collections import defaultdict
from datetime import date, datetime, timedelta
from itertools import pairwise

import pytest

from scripts.dev.holdout_mass import (
    CLINICS,
    DEFAULT_SEED,
    OLDER_PROFILE_FROM_AGE,
    HoldoutMass,
    _ClinicGenerator,
    build_holdout_mass,
    clinic_document,
    clinic_id,
    run,
)

T = date(2026, 4, 18)
HOJE = date(2026, 11, 4)
FIM_DA_JANELA = T + timedelta(days=180)
FIM_DO_HISTORICO = T + timedelta(days=195)
PRIMEIRO_DIA_COM_HISTORICO_FECHADO = FIM_DO_HISTORICO + timedelta(days=1)
HORARIOS_POR_DIA = 4 * 10
OUTRA_SEMENTE = 4242
CORTE_DE_IDADE_DO_SEEDER = 35
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
EMAIL = re.compile(r"[\w.+-]+@[\w.-]+")
CPF_FORMATADO = re.compile(r"\b\d{3}\.\d{3}\.\d{3}-\d{2}\b")
CABECALHO_DO_INSERT = re.compile(r"INSERT INTO (\w+) \(([^)]*)\) VALUES")
STATUS_FORA_DA_RESTRICAO_DE_SOBREPOSICAO = {"cancelled", "no_show"}


def _valores(linha: str) -> list[str]:
    corpo = linha.rstrip(",;")[1:-1]
    valores: list[str] = []
    atual: list[str] = []
    profundidade = 0
    em_aspas = False
    for caractere in corpo:
        if caractere == "'":
            em_aspas = not em_aspas
        elif not em_aspas and caractere == "(":
            profundidade += 1
        elif not em_aspas and caractere == ")":
            profundidade -= 1
        elif not em_aspas and profundidade == 0 and caractere == ",":
            valores.append("".join(atual).strip())
            atual = []
            continue
        atual.append(caractere)
    valores.append("".join(atual).strip())
    return valores


def linhas_inseridas(sql: str, tabela: str) -> list[dict[str, str]]:
    linhas: list[dict[str, str]] = []
    colunas: list[str] | None = None
    for linha in sql.splitlines():
        cabecalho = CABECALHO_DO_INSERT.fullmatch(linha)
        if cabecalho:
            colunas = (
                [coluna.strip() for coluna in cabecalho.group(2).split(",")]
                if cabecalho.group(1) == tabela
                else None
            )
            continue
        if colunas is not None and linha.startswith("("):
            linhas.append(dict(zip(colunas, _valores(linha), strict=True)))
            if linha.endswith(";"):
                colunas = None
    return linhas


def _sem_aspas(literal: str) -> str:
    return literal.strip("'")


@pytest.fixture(scope="module")
def massa_padrao() -> HoldoutMass:
    return build_holdout_mass(DEFAULT_SEED, T, HOJE, 3)


def executar(argv: list[str], hoje: date = HOJE) -> tuple[int, str, str]:
    stdout, stderr = io.StringIO(), io.StringIO()
    codigo = run(argv, today=hoje, stdout=stdout, stderr=stderr)
    return codigo, stdout.getvalue(), stderr.getvalue()


def test_a_mesma_semente_gera_o_mesmo_sql_e_outra_semente_nao_reaproveita_nenhum_uuid(
    massa_padrao: HoldoutMass,
) -> None:
    de_novo = build_holdout_mass(DEFAULT_SEED, T, HOJE, 3)
    outra = build_holdout_mass(OUTRA_SEMENTE, T, HOJE, 3)

    assert de_novo.sql == massa_padrao.sql
    assert set(UUID.findall(outra.sql)).isdisjoint(UUID.findall(massa_padrao.sql))


@pytest.mark.parametrize(
    ("argv", "hoje"),
    [
        pytest.param([], FIM_DO_HISTORICO, id="historico-terminando-hoje"),
        pytest.param(["--clinics", "1"], HOJE, id="uma-clinica"),
        pytest.param(["--clinics", "4"], HOJE, id="quatro-clinicas"),
        pytest.param(["--seed", "0"], HOJE, id="semente-zero"),
        pytest.param(["--seed", "100000000"], HOJE, id="semente-acima-do-teto"),
    ],
)
def test_recusa_parametro_fora_do_permitido_com_codigo_2_e_sem_escrever_sql(
    argv: list[str], hoje: date
) -> None:
    codigo, stdout, stderr = executar(["--cutoff", T.isoformat(), *argv], hoje)

    assert codigo == 2
    assert stdout == ""
    assert stderr


def test_aceita_o_primeiro_dia_depois_do_historico_e_imprime_o_sql_da_massa() -> None:
    codigo, stdout, _ = executar(
        ["--cutoff", T.isoformat(), "--clinics", "2", "--seed", "7"],
        PRIMEIRO_DIA_COM_HISTORICO_FECHADO,
    )

    assert codigo == 0
    assert stdout == build_holdout_mass(7, T, PRIMEIRO_DIA_COM_HISTORICO_FECHADO, 2).sql


def test_o_sql_nao_depende_da_data_de_hoje(massa_padrao: HoldoutMass) -> None:
    outro_dia = build_holdout_mass(DEFAULT_SEED, T, PRIMEIRO_DIA_COM_HISTORICO_FECHADO, 3)

    assert outro_dia.sql == massa_padrao.sql


def test_a_guarda_recusa_usuario_que_nao_e_o_do_sail_e_servidor_fora_do_loopback_antes_de_tudo(
    massa_padrao: HoldoutMass,
) -> None:
    sql = massa_padrao.sql
    guarda = sql[sql.index("DO $$") : sql.index("$$;")]
    usuario = guarda.index("IF current_user <> 'sail' THEN")
    servidor = guarda.index("IF inet_server_addr() IS NOT NULL AND NOT (")
    clinicas = guarda.index("SELECT 1 FROM clinics")

    assert "'127.0.0.0/8'::inet" in guarda[servidor:clinicas]
    assert "'::1'::inet" in guarda[servidor:clinicas]
    assert usuario < clinicas
    assert servidor < clinicas
    assert sql.index("$$;") < sql.index("INSERT INTO")


def test_as_recusas_da_guarda_tem_mensagem_fixa_sem_ecoar_host_nem_usuario(
    massa_padrao: HoldoutMass,
) -> None:
    sql = massa_padrao.sql
    guarda = sql[sql.index("DO $$") : sql.index("$$;")]
    mensagens = re.findall(r"RAISE EXCEPTION (.*);", guarda)

    assert mensagens
    for mensagem in mensagens:
        assert re.fullmatch(r"'[^'%]*'", mensagem)


def test_o_sql_abre_a_transacao_com_a_guarda_das_clinicas_e_do_papel_client_antes_de_inserir(
    massa_padrao: HoldoutMass,
) -> None:
    sql = massa_padrao.sql
    primeiro_insert = sql.index("INSERT INTO")
    guarda = sql[sql.index("DO $$") : sql.index("$$;") + 3]

    assert sql.startswith("\\set ON_ERROR_STOP on\nBEGIN;\nDO $$")
    assert sql.index("$$;") < primeiro_insert
    assert sql.rindex("INSERT INTO") < sql.index("COMMIT;")
    for spec in CLINICS:
        assert clinic_id(DEFAULT_SEED, spec.slug) in guarda
        assert clinic_document(DEFAULT_SEED, spec.slug) in guarda
    assert guarda.count("RAISE EXCEPTION") == 4
    assert "name = 'client'" in guarda


def test_o_sql_so_insere_e_le_o_papel_client_por_subselect(massa_padrao: HoldoutMass) -> None:
    sql = massa_padrao.sql
    papeis = linhas_inseridas(sql, "model_has_roles")

    assert not re.search(r"\b(UPDATE|DELETE|TRUNCATE|DROP|ALTER)\b", sql, re.IGNORECASE)
    assert papeis
    assert all(papel["role_id"].startswith("(SELECT id FROM roles ") for papel in papeis)


def test_os_dados_saem_marcados_como_sinteticos_sem_cpf_nem_email_de_dominio_real(
    massa_padrao: HoldoutMass,
) -> None:
    sql = massa_padrao.sql
    clinicas = linhas_inseridas(sql, "clinics")
    pacientes = [u for u in linhas_inseridas(sql, "users") if "cpf" in u]

    assert pacientes
    assert all(paciente["cpf"] == "NULL" for paciente in pacientes)
    assert not CPF_FORMATADO.search(sql)
    assert all(email.endswith("holdout-ml.test") for email in EMAIL.findall(sql))
    assert len(clinicas) == 3
    for clinica in clinicas:
        assert _sem_aspas(clinica["document"]).startswith(f"SINT-{DEFAULT_SEED}-")
        assert "não representa clínica real" in clinica["name"]


def test_a_massa_padrao_tem_volume_para_medir_e_parte_das_pacientes_sem_nascimento(
    massa_padrao: HoldoutMass,
) -> None:
    pacientes = [u for u in linhas_inseridas(massa_padrao.sql, "users") if "cpf" in u]
    inicio = min(
        datetime.fromisoformat(_sem_aspas(a["starts_at"])).date()
        for a in linhas_inseridas(massa_padrao.sql, "appointments")
    )

    for clinica in massa_padrao.clinics:
        coortes = list(clinica.cohort_sizes.values())
        assert clinica.evaluation_units >= 30
        assert sum(1 for tamanho in coortes if tamanho >= 20) > len(coortes) / 2
        assert 0 < clinica.without_birth_date < clinica.patients
    assert any(paciente["birth_date"] == "NULL" for paciente in pacientes)
    assert inicio <= T - timedelta(days=365)


def test_o_resumo_de_cada_clinica_bate_com_as_linhas_inseridas(massa_padrao: HoldoutMass) -> None:
    pacientes = [u for u in linhas_inseridas(massa_padrao.sql, "users") if "cpf" in u]
    atendimentos = linhas_inseridas(massa_padrao.sql, "appointments")

    for clinica in massa_padrao.clinics:
        tenant = f"'{clinica.tenant_id}'"
        da_clinica = [a for a in atendimentos if a["clinic_id"] == tenant]
        completados = [
            (a["client_id"], datetime.fromisoformat(_sem_aspas(a["starts_at"])).date())
            for a in da_clinica
            if a["status"] == "'completed'"
        ]
        com_historico = {cliente for cliente, dia in completados if dia <= T}
        voltaram = {cliente for cliente, dia in completados if T < dia <= FIM_DA_JANELA}

        assert clinica.appointments == len(da_clinica)
        assert clinica.evaluation_units == len(com_historico & voltaram)
        assert clinica.without_birth_date == sum(
            1 for p in pacientes if p["clinic_id"] == tenant and p["birth_date"] == "NULL"
        )


def test_nenhum_atendimento_passa_do_fim_do_historico(massa_padrao: HoldoutMass) -> None:
    ultimo = max(
        datetime.fromisoformat(_sem_aspas(a["ends_at"]))
        for a in linhas_inseridas(massa_padrao.sql, "appointments")
    )

    assert ultimo.date() <= FIM_DO_HISTORICO


def test_a_visita_ate_o_corte_com_a_agenda_cheia_nao_e_empurrada_para_depois_do_corte() -> None:
    gerador = _ClinicGenerator(
        random.SystemRandom(),
        DEFAULT_SEED,
        CLINICS[0],
        clinic_id(DEFAULT_SEED, CLINICS[0].slug),
        T,
        FIM_DO_HISTORICO,
        [f"profissional-{indice}" for indice in range(4)],
    )

    agendados = [gerador._book(T, T, 1) for _ in range(HORARIOS_POR_DIA)]

    assert all(a is not None and a[1].date() == T for a in agendados)
    assert gerador._book(T, T, 1) is None


def test_nenhuma_profissional_tem_dois_atendimentos_ativos_sobrepostos(
    massa_padrao: HoldoutMass,
) -> None:
    por_profissional: dict[str, list[tuple[datetime, datetime]]] = defaultdict(list)
    for atendimento in linhas_inseridas(massa_padrao.sql, "appointments"):
        if _sem_aspas(atendimento["status"]) in STATUS_FORA_DA_RESTRICAO_DE_SOBREPOSICAO:
            continue
        por_profissional[atendimento["professional_id"]].append(
            (
                datetime.fromisoformat(_sem_aspas(atendimento["starts_at"])),
                datetime.fromisoformat(_sem_aspas(atendimento["ends_at"])),
            )
        )

    assert por_profissional
    for intervalos in por_profissional.values():
        intervalos.sort()
        for (_, fim_anterior), (inicio, _) in pairwise(intervalos):
            assert inicio >= fim_anterior


def test_o_perfil_mais_velho_comeca_aos_45_e_nao_no_corte_do_seeder() -> None:
    assert OLDER_PROFILE_FROM_AGE == 45
    assert OLDER_PROFILE_FROM_AGE != CORTE_DE_IDADE_DO_SEEDER
