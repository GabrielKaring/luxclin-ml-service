import asyncio
import json
import logging
import math
from datetime import date, timedelta
from typing import Any

import pytest

from app.core.config import Settings
from app.models.features import FeatureSnapshot
from app.models.next_procedure import ProcedureSequenceSnapshot, ProcedureTransition
from app.models.propensity import MAX_PLAUSIBLE_AGE
from app.services.cohort import AggregateIdentityMismatchError
from app.services.feature_service import (
    FeatureDateNotHonoredError,
    FutureFeatureDateError,
    SnapshotIdentityMismatchError,
)
from app.services.next_procedure_service import (
    MODEL_VERSION,
    ProcedureSequenceNotFoundError,
    build_rules,
    get_patient_next_procedure,
    get_procedure_rules,
    round_half_up,
)
from tests.conftest import CapturaDeLogger, ultima_linha_json

TENANT = "tenant-1"
CLIENT = "cliente-1"
PROCEDURE_ID = "proc-1"
AGE_BAND = "25-34"
FEATURE_DATE = date(2026, 9, 1)
FEATURE_VERSION = "v1"
PROC_A = "11111111-1111-1111-1111-111111111111"
PROC_B = "22222222-2222-2222-2222-222222222222"


class FonteFalsa:
    """Duplo de `NextProcedureSource`: devolve agregados diferentes por faixa, como a fonte real."""

    def __init__(
        self, agregados: dict[str | None, ProcedureSequenceSnapshot | None] | None = None
    ) -> None:
        self._agregados = agregados or {}
        self.chamadas: list[tuple[str, str, str | None, date | None]] = []

    async def fetch_procedure_sequences(
        self,
        *,
        tenant_id: str,
        procedure_id: str,
        age_band: str | None,
        feature_date: date | None,
    ) -> ProcedureSequenceSnapshot | None:
        self.chamadas.append((tenant_id, procedure_id, age_band, feature_date))
        return self._agregados.get(age_band)


def transicao(**overrides: Any) -> ProcedureTransition:
    payload: dict[str, Any] = {
        "procedure_id": "proc-2",
        "procedure_name": "Botox",
        "patients_count": 25,
        "band_count": 100,
        "days_p25": 30.0,
        "days_median": 60.0,
        "days_p75": 90.0,
    }
    payload.update(overrides)
    return ProcedureTransition.model_validate(payload)


def agregado(
    *,
    age_band: str | None = AGE_BAND,
    tenant_id: str = TENANT,
    procedure_id: str = PROCEDURE_ID,
    feature_date: date = FEATURE_DATE,
    feature_version: str = FEATURE_VERSION,
    cohort_size: int = 50,
    band_size: int = 200,
    transitions: list[ProcedureTransition] | None = None,
) -> ProcedureSequenceSnapshot:
    return ProcedureSequenceSnapshot(
        tenant_id=tenant_id,
        age_band=age_band,
        procedure_id=procedure_id,
        procedure_name="Peeling",
        feature_date=feature_date,
        feature_version=feature_version,
        horizon_days=180,
        cohort_size=cohort_size,
        band_size=band_size,
        next_procedures=transitions if transitions is not None else [transicao()],
    )


def obter_regras(
    fonte: FonteFalsa,
    settings: Settings | None = None,
    *,
    tenant_id: str = TENANT,
    procedure_id: str = PROCEDURE_ID,
    age_band: str = AGE_BAND,
    feature_date: date | None = None,
) -> Any:
    return asyncio.run(
        get_procedure_rules(
            fonte,
            settings or Settings(),
            tenant_id,
            procedure_id,
            age_band,
            feature_date=feature_date,
        )
    )


def test_regra_traz_confidence_lift_e_ordena_por_confidence_decrescente_com_desempate_por_id() -> (
    None
):
    transicoes = [
        transicao(procedure_id="proc-c", patients_count=20, band_count=50),
        transicao(procedure_id="proc-a", patients_count=40, band_count=50),
        transicao(procedure_id="proc-b", patients_count=40, band_count=50),
    ]
    fonte = FonteFalsa({AGE_BAND: agregado(cohort_size=200, band_size=200, transitions=transicoes)})

    resultado = obter_regras(fonte, Settings())

    assert [rule.procedure_id for rule in resultado.rules] == ["proc-a", "proc-b", "proc-c"]
    regra_a = resultado.rules[0]
    assert regra_a.support_count == 40
    assert regra_a.confidence == pytest.approx(0.2)
    assert regra_a.lift == pytest.approx(0.2 / (50 / 200))
    assert resultado.model_version == MODEL_VERSION


@pytest.mark.parametrize(
    ("patients_count", "min_support", "min_disclosure", "sai"),
    [
        (5, 20, 10, False),
        (15, 5, 20, False),
        (25, 20, 10, True),
    ],
    ids=[
        "abaixo_do_piso_de_suporte",
        "abaixo_do_piso_de_divulgacao",
        "acima_dos_dois_pisos",
    ],
)
def test_par_so_sai_quando_alcanca_os_dois_pisos_independentemente(
    patients_count: int, min_support: int, min_disclosure: int, sai: bool
) -> None:
    aggregate = agregado(
        cohort_size=100,
        band_size=200,
        transitions=[transicao(patients_count=patients_count)],
    )

    regras = build_rules(
        aggregate, age_band=AGE_BAND, min_support=min_support, min_disclosure_sample=min_disclosure
    )

    assert bool(regras) is sai


@pytest.mark.parametrize(("band_count", "lift_nulo"), [(0, True), (9, True), (10, False)])
def test_lift_e_nulo_so_quando_band_count_fica_abaixo_do_piso_de_divulgacao(
    band_count: int, lift_nulo: bool
) -> None:
    aggregate = agregado(transitions=[transicao(patients_count=25, band_count=band_count)])

    regras = build_rules(aggregate, age_band=AGE_BAND, min_support=20, min_disclosure_sample=10)

    assert len(regras) == 1
    assert (regras[0].lift is None) is lift_nulo


def test_coorte_abaixo_do_piso_de_divulgacao_devolve_regras_vazias_e_cohort_size_nulo() -> None:
    fonte = FonteFalsa({AGE_BAND: agregado(cohort_size=9, transitions=[])})
    settings = Settings(propensity_min_disclosure_sample=10, next_procedure_min_support=1)

    resultado = obter_regras(fonte, settings)

    assert resultado.rules == []
    assert resultado.cohort_size is None


def test_coorte_acima_do_piso_de_divulgacao_preenche_cohort_size() -> None:
    fonte = FonteFalsa({AGE_BAND: agregado(cohort_size=10, transitions=[])})
    settings = Settings(propensity_min_disclosure_sample=10, next_procedure_min_support=1)

    resultado = obter_regras(fonte, settings)

    assert resultado.cohort_size == 10


def test_faixa_abaixo_do_piso_de_suporte_recai_no_geral_com_baixa_confianca() -> None:
    fonte = FonteFalsa(
        {
            AGE_BAND: agregado(age_band=AGE_BAND, cohort_size=19, transitions=[]),
            None: agregado(age_band=None, cohort_size=200),
        }
    )
    settings = Settings(next_procedure_min_support=20)

    resultado = obter_regras(fonte, settings)

    assert resultado.age_band is None
    assert resultado.low_confidence is True
    assert fonte.chamadas[-1][2] is None


def test_faixa_servida_quando_cohort_size_alcanca_o_piso_de_suporte() -> None:
    fonte = FonteFalsa({AGE_BAND: agregado(age_band=AGE_BAND, cohort_size=20, transitions=[])})
    settings = Settings(next_procedure_min_support=20)

    resultado = obter_regras(fonte, settings)

    assert resultado.age_band == AGE_BAND
    assert resultado.low_confidence is False


def test_faixa_ausente_na_fonte_recai_no_geral() -> None:
    fonte = FonteFalsa({None: agregado(age_band=None, cohort_size=200)})

    resultado = obter_regras(fonte, Settings())

    assert resultado.age_band is None
    assert resultado.low_confidence is True


def test_geral_tambem_ausente_levanta_erro_de_sequencia_nao_encontrada() -> None:
    fonte = FonteFalsa({})

    with pytest.raises(ProcedureSequenceNotFoundError):
        obter_regras(fonte, Settings())


@pytest.mark.parametrize(
    "agregado_divergente",
    [
        agregado(tenant_id="outra-clinica"),
        agregado(procedure_id="proc-outro"),
        agregado(age_band="35-44"),
    ],
    ids=["tenant_id", "procedure_id", "age_band"],
)
def test_agregado_que_diverge_do_pedido_e_recusado(
    agregado_divergente: ProcedureSequenceSnapshot,
) -> None:
    fonte = FonteFalsa({AGE_BAND: agregado_divergente})

    with pytest.raises(AggregateIdentityMismatchError):
        obter_regras(fonte, Settings())


def test_agregado_posterior_a_data_pedida_e_recusado() -> None:
    fonte = FonteFalsa({AGE_BAND: agregado(feature_date=date(2026, 9, 10))})

    with pytest.raises(FeatureDateNotHonoredError):
        obter_regras(fonte, Settings(), feature_date=date(2026, 9, 1))


def test_log_da_identidade_registra_os_tres_eixos_sem_identificador_de_paciente(
    fabrica_logger_json_capturado: CapturaDeLogger,
) -> None:
    _, stream = fabrica_logger_json_capturado("app.services.next_procedure_service")
    fonte = FonteFalsa({AGE_BAND: agregado()})

    obter_regras(fonte, Settings())

    mensagem = str(ultima_linha_json(stream.getvalue())["message"])
    assert MODEL_VERSION in mensagem
    assert FEATURE_VERSION in mensagem
    assert FEATURE_DATE.isoformat() in mensagem
    assert TENANT not in mensagem


def test_evidence_traz_share_percent_com_uma_casa_e_resumo_com_faixa_dias_e_procedimentos() -> None:
    aggregate = agregado(
        cohort_size=100,
        transitions=[transicao(patients_count=33, days_median=45.0)],
    )

    regras = build_rules(aggregate, age_band=AGE_BAND, min_support=20, min_disclosure_sample=10)

    evidence = regras[0].evidence
    assert evidence.share_percent == 33.0
    assert evidence.sample_size == 100
    assert evidence.summary == (
        "De 100 pacientes de 25-34 anos que fizeram Peeling nesta clínica, "
        "33.0% fizeram Botox em cerca de 45 dias."
    )


def test_evidence_no_geral_usa_a_frase_atendidas_em_vez_da_faixa() -> None:
    aggregate = agregado(age_band=None, cohort_size=100)

    regras = build_rules(aggregate, age_band=None, min_support=20, min_disclosure_sample=10)

    assert "pacientes atendidas que fizeram" in regras[0].evidence.summary


def test_evidence_na_faixa_aberta_usa_a_frase_de_65_anos_ou_mais() -> None:
    aggregate = agregado(age_band="65+", cohort_size=100)

    regras = build_rules(aggregate, age_band="65+", min_support=20, min_disclosure_sample=10)

    assert "de 65 anos ou mais" in regras[0].evidence.summary


@pytest.mark.parametrize(
    ("dias", "arredondado"), [(30.5, 31), (29.5, 30), (60.0, 60), (60.4, 60), (60.5, 61)]
)
def test_round_half_up_arredonda_o_meio_sempre_para_cima(dias: float, arredondado: int) -> None:
    assert round_half_up(dias) == arredondado


def test_recusa_feature_date_no_futuro_sem_chamar_a_fonte() -> None:
    fonte = FonteFalsa({AGE_BAND: agregado()})
    amanha = date.today() + timedelta(days=1)

    with pytest.raises(FutureFeatureDateError):
        obter_regras(fonte, Settings(), feature_date=amanha)

    assert fonte.chamadas == []


def test_busca_do_agregado_usa_o_tenant_id_e_o_procedure_id_pedidos() -> None:
    fonte = FonteFalsa({AGE_BAND: agregado()})

    obter_regras(fonte, Settings(), tenant_id=TENANT, procedure_id=PROCEDURE_ID)

    assert fonte.chamadas[0][0] == TENANT
    assert fonte.chamadas[0][1] == PROCEDURE_ID


class FontePacienteFalsa:
    """Duplo de `PatientNextProcedureSource`: snapshot fixo e agregado por faixa, como a fonte."""

    def __init__(
        self,
        snapshot: FeatureSnapshot | None = None,
        erro_snapshot: Exception | None = None,
        agregados: dict[str | None, ProcedureSequenceSnapshot | None] | None = None,
    ) -> None:
        self._snapshot = snapshot
        self._erro_snapshot = erro_snapshot
        self._agregados = agregados or {}
        self.chamadas_sequencias: list[tuple[str, str, str | None, date | None]] = []

    async def fetch_snapshot(
        self, *, tenant_id: str, client_id: str, feature_date: date | None = None
    ) -> FeatureSnapshot:
        if self._erro_snapshot is not None:
            raise self._erro_snapshot
        assert self._snapshot is not None
        return self._snapshot

    async def fetch_procedure_sequences(
        self,
        *,
        tenant_id: str,
        procedure_id: str,
        age_band: str | None,
        feature_date: date | None,
    ) -> ProcedureSequenceSnapshot | None:
        self.chamadas_sequencias.append((tenant_id, procedure_id, age_band, feature_date))
        return self._agregados.get(age_band)


def snapshot_paciente(
    *,
    values: dict[str, float | None] | None = None,
    tenant_id: str = TENANT,
    client_id: str = CLIENT,
    feature_date: date = FEATURE_DATE,
    feature_version: str = FEATURE_VERSION,
) -> FeatureSnapshot:
    return FeatureSnapshot(
        tenant_id=tenant_id,
        client_id=client_id,
        feature_date=feature_date,
        feature_version=feature_version,
        history_days=120,
        values=values or {},
    )


def obter_proximo_procedimento(
    fonte: FontePacienteFalsa,
    settings: Settings | None = None,
    *,
    tenant_id: str = TENANT,
    client_id: str = CLIENT,
    feature_date: date | None = None,
) -> Any:
    return asyncio.run(
        get_patient_next_procedure(
            fonte,
            settings or Settings(),
            tenant_id,
            client_id,
            feature_date=feature_date,
        )
    )


def test_ultimo_procedimento_e_o_de_menor_dias_desde_a_ultima_ocorrencia() -> None:
    fonte = FontePacienteFalsa(
        snapshot_paciente(
            values={
                f"procedure_{PROC_A}_days_since_last": 10.0,
                f"procedure_{PROC_B}_days_since_last": 5.0,
                "age_band_years": 25.0,
            }
        )
    )

    resultado = obter_proximo_procedimento(fonte)

    assert resultado.last_procedure is not None
    assert resultado.last_procedure.procedure_id == PROC_B
    assert resultado.last_procedure.days_since == 5


@pytest.mark.parametrize(
    ("count_a", "count_b", "esperado"),
    [(2.0, 5.0, PROC_B), (3.0, 3.0, PROC_A)],
    ids=["desempata_pelo_maior_count_lifetime", "empate_total_desempata_pelo_menor_procedure_id"],
)
def test_empate_em_dias_since_desempata_por_count_e_depois_por_id(
    count_a: float, count_b: float, esperado: str
) -> None:
    fonte = FontePacienteFalsa(
        snapshot_paciente(
            values={
                f"procedure_{PROC_A}_days_since_last": 10.0,
                f"procedure_{PROC_A}_count_lifetime": count_a,
                f"procedure_{PROC_B}_days_since_last": 10.0,
                f"procedure_{PROC_B}_count_lifetime": count_b,
                "age_band_years": 25.0,
            }
        )
    )

    resultado = obter_proximo_procedimento(fonte)

    assert resultado.last_procedure is not None
    assert resultado.last_procedure.procedure_id == esperado


def test_ultimo_procedimento_e_o_de_menor_dias_bruto_mesmo_com_arredondado_favorecendo_outro() -> (
    None
):
    fonte = FontePacienteFalsa(
        snapshot_paciente(
            values={
                f"procedure_{PROC_A}_days_since_last": 4.6,
                f"procedure_{PROC_A}_count_lifetime": 1.0,
                f"procedure_{PROC_B}_days_since_last": 5.4,
                f"procedure_{PROC_B}_count_lifetime": 3.0,
                "age_band_years": 25.0,
            }
        )
    )

    resultado = obter_proximo_procedimento(fonte)

    assert resultado.last_procedure is not None
    assert resultado.last_procedure.procedure_id == PROC_A
    assert resultado.last_procedure.days_since == 5


@pytest.mark.parametrize(
    ("count_a", "count_b", "esperado"),
    [(2.0, 5.0, PROC_B), (3.0, 3.0, PROC_A)],
    ids=["desempata_pelo_maior_count_lifetime", "empate_total_desempata_pelo_menor_procedure_id"],
)
def test_empate_em_dias_since_fracionarios_iguais_desempata_por_count_e_depois_por_id(
    count_a: float, count_b: float, esperado: str
) -> None:
    fonte = FontePacienteFalsa(
        snapshot_paciente(
            values={
                f"procedure_{PROC_A}_days_since_last": 7.5,
                f"procedure_{PROC_A}_count_lifetime": count_a,
                f"procedure_{PROC_B}_days_since_last": 7.5,
                f"procedure_{PROC_B}_count_lifetime": count_b,
                "age_band_years": 25.0,
            }
        )
    )

    resultado = obter_proximo_procedimento(fonte)

    assert resultado.last_procedure is not None
    assert resultado.last_procedure.procedure_id == esperado


def test_datas_esperadas_partem_do_dia_arredondado_do_ultimo_procedimento_nao_do_bruto() -> None:
    fonte = FontePacienteFalsa(
        snapshot_paciente(
            values={
                f"procedure_{PROC_A}_days_since_last": 4.5,
                f"procedure_{PROC_A}_count_lifetime": 1.0,
                "age_band_years": 25.0,
            }
        ),
        agregados={
            None: agregado(
                procedure_id=PROC_A,
                age_band=None,
                cohort_size=200,
                transitions=[transicao(days_p25=0.0, days_median=0.0, days_p75=0.0)],
            )
        },
    )

    resultado = obter_proximo_procedimento(fonte)

    ultimo = FEATURE_DATE - timedelta(days=5)
    assert resultado.last_procedure is not None
    assert resultado.last_procedure.days_since == 5
    sugestao = resultado.suggestions[0]
    assert sugestao.expected_from == ultimo
    assert sugestao.expected_on == ultimo
    assert sugestao.expected_to == ultimo


def test_chave_fora_do_padrao_e_valor_invalido_sao_ignorados_como_historico() -> None:
    fonte = FontePacienteFalsa(
        snapshot_paciente(
            values={
                f"procedure_{PROC_A}_days_since_last": 5.0,
                "procedure_mix_days_since_last": 1.0,
                "procedure_33333333-3333-3333-3333-333333333333_days_since_last": None,
                "procedure_44444444-4444-4444-4444-444444444444_days_since_last": math.nan,
                "procedure_55555555-5555-5555-5555-555555555555_days_since_last": -1.0,
                "age_band_years": 25.0,
            }
        )
    )

    resultado = obter_proximo_procedimento(fonte)

    assert resultado.last_procedure is not None
    assert resultado.last_procedure.procedure_id == PROC_A
    assert resultado.last_procedure.days_since == 5


@pytest.mark.parametrize(
    ("valor", "descricao"),
    [
        (math.nan, "não finito"),
        (-1.0, "negativo"),
        (MAX_PLAUSIBLE_AGE * 366 + 1, "acima do teto plausível"),
    ],
    ids=["nao_finito", "negativo", "acima_do_teto_plausivel"],
)
def test_dias_desde_o_ultimo_fora_da_faixa_possivel_e_descartado_com_aviso_sem_procedimento_no_log(
    valor: float, descricao: str, fabrica_logger_json_capturado: CapturaDeLogger
) -> None:
    _, stream = fabrica_logger_json_capturado("app.services.next_procedure_service")
    chave = f"procedure_{PROC_A}_days_since_last"
    fonte = FontePacienteFalsa(snapshot_paciente(values={chave: valor}))

    resultado = obter_proximo_procedimento(fonte)

    assert resultado.last_procedure is None
    linha_completa = stream.getvalue()
    linhas = [json.loads(linha) for linha in linha_completa.splitlines() if linha]
    avisos = [linha for linha in linhas if linha["level"] == "WARNING"]
    assert len(avisos) == 1
    assert PROC_A not in linha_completa
    assert "_days_since_last" not in linha_completa


def test_mais_de_um_valor_descartado_no_mesmo_snapshot_produz_um_so_aviso_com_a_contagem(
    fabrica_logger_json_capturado: CapturaDeLogger,
) -> None:
    _, stream = fabrica_logger_json_capturado("app.services.next_procedure_service")
    fonte = FontePacienteFalsa(
        snapshot_paciente(
            values={
                f"procedure_{PROC_A}_days_since_last": -1.0,
                f"procedure_{PROC_B}_days_since_last": math.nan,
            }
        )
    )

    resultado = obter_proximo_procedimento(fonte)

    assert resultado.last_procedure is None
    linhas = [json.loads(linha) for linha in stream.getvalue().splitlines() if linha]
    avisos = [linha for linha in linhas if linha["level"] == "WARNING"]
    assert len(avisos) == 1
    assert "2" in str(avisos[0]["message"])


def test_dias_desde_o_ultimo_ausente_e_descartado_sem_aviso_no_log(
    fabrica_logger_json_capturado: CapturaDeLogger,
) -> None:
    _, stream = fabrica_logger_json_capturado("app.services.next_procedure_service")
    fonte = FontePacienteFalsa(
        snapshot_paciente(values={f"procedure_{PROC_A}_days_since_last": None})
    )

    resultado = obter_proximo_procedimento(fonte)

    assert resultado.last_procedure is None
    linhas = [json.loads(linha) for linha in stream.getvalue().splitlines() if linha]
    assert all(linha["level"] != "WARNING" for linha in linhas)


def test_snapshot_sem_descarte_nao_emite_aviso_no_log(
    fabrica_logger_json_capturado: CapturaDeLogger,
) -> None:
    _, stream = fabrica_logger_json_capturado("app.services.next_procedure_service")
    fonte = FontePacienteFalsa(
        snapshot_paciente(
            values={
                f"procedure_{PROC_A}_days_since_last": 10.0,
                "age_band_years": 25.0,
            }
        )
    )

    resultado = obter_proximo_procedimento(fonte)

    assert resultado.last_procedure is not None
    linhas = [json.loads(linha) for linha in stream.getvalue().splitlines() if linha]
    assert all(linha["level"] != "WARNING" for linha in linhas)


def test_valor_valido_no_meio_de_descartes_ainda_e_escolhido_como_ultimo_procedimento(
    fabrica_logger_json_capturado: CapturaDeLogger,
) -> None:
    _, stream = fabrica_logger_json_capturado("app.services.next_procedure_service")
    fonte = FontePacienteFalsa(
        snapshot_paciente(
            values={
                f"procedure_{PROC_A}_days_since_last": -1.0,
                f"procedure_{PROC_B}_days_since_last": 5.0,
                "age_band_years": 25.0,
            }
        )
    )

    resultado = obter_proximo_procedimento(fonte)

    assert resultado.last_procedure is not None
    assert resultado.last_procedure.procedure_id == PROC_B
    assert resultado.last_procedure.days_since == 5
    linhas = [json.loads(linha) for linha in stream.getvalue().splitlines() if linha]
    avisos = [linha for linha in linhas if linha["level"] == "WARNING"]
    assert len(avisos) == 1


def test_sem_nenhuma_chave_de_historico_last_procedure_e_nulo_e_sequencias_nao_e_consultada() -> (
    None
):
    fonte = FontePacienteFalsa(
        snapshot_paciente(values={"age_band_years": 25.0}),
        agregados={None: agregado(age_band=None)},
    )

    resultado = obter_proximo_procedimento(fonte)

    assert resultado.last_procedure is None
    assert resultado.suggestions == []
    assert resultado.low_confidence is False
    assert fonte.chamadas_sequencias == []


def test_idade_ausente_recai_no_agregado_geral_com_low_confidence_verdadeiro() -> None:
    fonte = FontePacienteFalsa(
        snapshot_paciente(
            values={
                f"procedure_{PROC_A}_days_since_last": 5.0,
                f"procedure_{PROC_A}_count_lifetime": 1.0,
            }
        ),
        agregados={None: agregado(procedure_id=PROC_A, age_band=None, cohort_size=200)},
    )

    resultado = obter_proximo_procedimento(fonte)

    assert resultado.missing_age is True
    assert resultado.age_band is None
    assert resultado.low_confidence is True
    assert resultado.suggestions != []


def test_idade_abaixo_do_minimo_zera_sugestoes_sem_consultar_sequencias() -> None:
    fonte = FontePacienteFalsa(
        snapshot_paciente(
            values={
                f"procedure_{PROC_A}_days_since_last": 5.0,
                f"procedure_{PROC_A}_count_lifetime": 1.0,
                "age_band_years": 0.0,
            }
        ),
        agregados={None: agregado(procedure_id=PROC_A, age_band=None)},
    )

    resultado = obter_proximo_procedimento(fonte, Settings(propensity_min_age=18))

    assert resultado.below_minimum_age is True
    assert resultado.low_confidence is False
    assert resultado.suggestions == []
    assert resultado.last_procedure is not None
    assert resultado.last_procedure.procedure_name is None
    assert fonte.chamadas_sequencias == []


def test_geral_tambem_ausente_devolve_ultimo_procedimento_sem_nome_e_sem_sugestoes() -> None:
    fonte = FontePacienteFalsa(
        snapshot_paciente(
            values={
                f"procedure_{PROC_A}_days_since_last": 5.0,
                f"procedure_{PROC_A}_count_lifetime": 1.0,
                "age_band_years": 25.0,
            }
        ),
        agregados={},
    )

    resultado = obter_proximo_procedimento(fonte)

    assert resultado.last_procedure is not None
    assert resultado.last_procedure.procedure_id == PROC_A
    assert resultado.last_procedure.days_since == 5
    assert resultado.last_procedure.procedure_name is None
    assert resultado.suggestions == []
    assert resultado.age_band is None
    assert resultado.low_confidence is False


@pytest.mark.parametrize(
    ("days_since", "esperado"),
    [(5, "upcoming"), (10, "open"), (20, "open"), (25, "overdue")],
    ids=["antes_da_janela", "borda_inicial_da_janela", "borda_final_da_janela", "depois_da_janela"],
)
def test_window_status_situa_a_feature_date_contra_a_janela_da_sugestao(
    days_since: int, esperado: str
) -> None:
    fonte = FontePacienteFalsa(
        snapshot_paciente(
            values={
                f"procedure_{PROC_A}_days_since_last": float(days_since),
                f"procedure_{PROC_A}_count_lifetime": 1.0,
                "age_band_years": 25.0,
            }
        ),
        agregados={
            None: agregado(
                procedure_id=PROC_A,
                age_band=None,
                cohort_size=200,
                transitions=[transicao(days_p25=10.0, days_median=15.0, days_p75=20.0)],
            )
        },
    )

    resultado = obter_proximo_procedimento(fonte)

    assert resultado.suggestions[0].window_status == esperado


def test_datas_esperadas_sao_contadas_a_partir_do_ultimo_procedimento_e_nao_do_relogio() -> None:
    feature_date_antiga = date(2020, 1, 1)
    fonte = FontePacienteFalsa(
        snapshot_paciente(
            feature_date=feature_date_antiga,
            values={
                f"procedure_{PROC_A}_days_since_last": 100.0,
                f"procedure_{PROC_A}_count_lifetime": 1.0,
                "age_band_years": 25.0,
            },
        ),
        agregados={
            None: agregado(
                procedure_id=PROC_A,
                age_band=None,
                cohort_size=200,
                feature_date=feature_date_antiga,
                transitions=[transicao(days_p25=30.5, days_median=45.5, days_p75=60.5)],
            )
        },
    )

    resultado = obter_proximo_procedimento(fonte)

    ultimo = feature_date_antiga - timedelta(days=100)
    sugestao = resultado.suggestions[0]
    assert sugestao.expected_from == ultimo + timedelta(days=31)
    assert sugestao.expected_on == ultimo + timedelta(days=46)
    assert sugestao.expected_to == ultimo + timedelta(days=61)


def test_faixa_servida_com_sucesso_preenche_age_band_e_zera_low_confidence() -> None:
    fonte = FontePacienteFalsa(
        snapshot_paciente(
            values={
                f"procedure_{PROC_A}_days_since_last": 5.0,
                f"procedure_{PROC_A}_count_lifetime": 1.0,
                "age_band_years": 25.0,
            }
        ),
        agregados={AGE_BAND: agregado(procedure_id=PROC_A, age_band=AGE_BAND, cohort_size=200)},
    )

    resultado = obter_proximo_procedimento(fonte)

    assert resultado.age_band == AGE_BAND
    assert resultado.low_confidence is False
    assert resultado.suggestions != []


@pytest.mark.parametrize(
    ("filtro_ligado", "esperado"),
    [(True, False), (False, True)],
    ids=["filtro_ligado_remove_sugestao_fora_da_faixa", "filtro_desligado_mantem_a_sugestao"],
)
def test_filtro_clinico_so_remove_sugestao_fora_da_faixa_quando_ligado(
    filtro_ligado: bool, esperado: bool
) -> None:
    fonte = FontePacienteFalsa(
        snapshot_paciente(
            values={
                f"procedure_{PROC_A}_days_since_last": 5.0,
                f"procedure_{PROC_A}_count_lifetime": 1.0,
                "age_band_years": 25.0,
            }
        ),
        agregados={
            AGE_BAND: agregado(
                procedure_id=PROC_A,
                age_band=AGE_BAND,
                cohort_size=200,
                transitions=[
                    transicao(procedure_id="proc-permitido", min_age=0, max_age=None),
                    transicao(procedure_id="proc-proibido", min_age=45, max_age=None),
                ],
            )
        },
    )

    resultado = obter_proximo_procedimento(
        fonte, Settings(propensity_clinical_filter_enabled=filtro_ligado)
    )

    procedimentos = [item.procedure_id for item in resultado.suggestions]
    assert "proc-permitido" in procedimentos
    assert ("proc-proibido" in procedimentos) is esperado


def test_data_do_snapshot_posterior_ao_pedido_e_recusada_na_rota_do_paciente() -> None:
    fonte = FontePacienteFalsa(
        snapshot_paciente(feature_date=FEATURE_DATE, values={"age_band_years": 25.0})
    )

    with pytest.raises(FeatureDateNotHonoredError):
        obter_proximo_procedimento(fonte, feature_date=FEATURE_DATE - timedelta(days=1))


@pytest.mark.parametrize(
    "agregado_divergente",
    [
        agregado(age_band=None, feature_version="outra-versao"),
        agregado(age_band=None, feature_date=FEATURE_DATE + timedelta(days=1)),
    ],
    ids=["feature_version_diferente_da_do_snapshot", "feature_date_posterior_a_do_snapshot"],
)
def test_agregado_incompativel_com_o_snapshot_e_recusado(
    agregado_divergente: ProcedureSequenceSnapshot,
) -> None:
    fonte = FontePacienteFalsa(
        snapshot_paciente(
            values={
                f"procedure_{PROC_A}_days_since_last": 5.0,
                f"procedure_{PROC_A}_count_lifetime": 1.0,
                "age_band_years": 25.0,
            }
        ),
        agregados={None: agregado_divergente.model_copy(update={"procedure_id": PROC_A})},
    )

    with pytest.raises(AggregateIdentityMismatchError):
        obter_proximo_procedimento(fonte)


def test_identidade_do_snapshot_divergente_e_recusada_antes_de_buscar_sequencias() -> None:
    fonte = FontePacienteFalsa(snapshot_paciente(tenant_id="outra-clinica"))

    with pytest.raises(SnapshotIdentityMismatchError):
        obter_proximo_procedimento(fonte)

    assert fonte.chamadas_sequencias == []


def test_log_do_proximo_procedimento_registra_os_tres_eixos_sem_client_id_nem_tenant(
    fabrica_logger_json_capturado: CapturaDeLogger,
) -> None:
    _, stream = fabrica_logger_json_capturado("app.services.next_procedure_service")
    fonte = FontePacienteFalsa(
        snapshot_paciente(
            values={
                f"procedure_{PROC_A}_days_since_last": 5.0,
                f"procedure_{PROC_A}_count_lifetime": 1.0,
                "age_band_years": 25.0,
            },
            client_id="cliente-super-secreto",
        ),
        agregados={None: agregado(procedure_id=PROC_A, age_band=None)},
    )

    obter_proximo_procedimento(fonte, client_id="cliente-super-secreto")

    mensagem = str(ultima_linha_json(stream.getvalue())["message"])
    assert MODEL_VERSION in mensagem
    assert FEATURE_VERSION in mensagem
    assert FEATURE_DATE.isoformat() in mensagem
    assert "cliente-super-secreto" not in mensagem
    assert TENANT not in mensagem


VALORES_DA_PACIENTE_DA_FAIXA: dict[str, float | None] = {
    f"procedure_{PROC_A}_days_since_last": 5.0,
    f"procedure_{PROC_A}_count_lifetime": 1.0,
    "age_band_years": 25.0,
}


def coorte_de_proc_a(
    age_band: str | None, cohort_size: int, pares: dict[str, int], **overrides: Any
) -> ProcedureSequenceSnapshot:
    return agregado(
        procedure_id=PROC_A,
        age_band=age_band,
        cohort_size=cohort_size,
        transitions=[
            transicao(procedure_id=procedimento, patients_count=pacientes, min_age=0)
            for procedimento, pacientes in pares.items()
        ],
        **overrides,
    )


def fonte_da_faixa_e_do_geral(
    faixa: ProcedureSequenceSnapshot, geral: ProcedureSequenceSnapshot | None
) -> FontePacienteFalsa:
    return FontePacienteFalsa(
        snapshot_paciente(values=VALORES_DA_PACIENTE_DA_FAIXA),
        agregados={AGE_BAND: faixa, None: geral},
    )


def test_lista_curta_da_faixa_e_completada_pelo_geral_depois_dela_sem_repetir_e_sem_teto() -> None:
    fonte = fonte_da_faixa_e_do_geral(
        coorte_de_proc_a(AGE_BAND, 50, {"proc-y1": 30, "proc-y2": 20}),
        coorte_de_proc_a(None, 200, {"proc-y2": 180, "proc-g1": 40, "proc-g2": 60, "proc-g3": 100}),
    )

    resultado = obter_proximo_procedimento(fonte)

    assert [item.procedure_id for item in resultado.suggestions] == [
        "proc-y1",
        "proc-y2",
        "proc-g3",
        "proc-g2",
        "proc-g1",
    ]
    faixas = [item.age_band for item in resultado.suggestions]
    assert faixas == [AGE_BAND, AGE_BAND, None, None, None]
    assert resultado.suggestions[1].confidence == pytest.approx(0.4)
    assert "pacientes de 25-34 anos" in resultado.suggestions[0].evidence.summary
    assert "pacientes atendidas" in resultado.suggestions[2].evidence.summary
    assert resultado.suggestions[2].evidence.sample_size == 200
    assert resultado.age_band == AGE_BAND
    assert resultado.low_confidence is True
    assert [chamada[2] for chamada in fonte.chamadas_sequencias] == [AGE_BAND, None]


def test_faixa_com_tres_sugestoes_nao_busca_o_geral_nem_e_recusada_por_geral_de_outra_clinica() -> (
    None
):
    fonte = fonte_da_faixa_e_do_geral(
        coorte_de_proc_a(AGE_BAND, 50, {"proc-y1": 30, "proc-y2": 25, "proc-y3": 20}),
        coorte_de_proc_a(None, 200, {"proc-g1": 100}, tenant_id="outra-clinica"),
    )

    resultado = obter_proximo_procedimento(fonte)

    procedimentos = [item.procedure_id for item in resultado.suggestions]
    assert procedimentos == ["proc-y1", "proc-y2", "proc-y3"]
    assert all(item.age_band == AGE_BAND for item in resultado.suggestions)
    assert resultado.low_confidence is False
    assert [chamada[2] for chamada in fonte.chamadas_sequencias] == [AGE_BAND]


@pytest.mark.parametrize(
    "pares_do_geral",
    [{"proc-g1": 100}, {"proc-g1": 19}],
    ids=["geral_com_regras", "geral_sem_regra_acima_do_suporte"],
)
def test_faixa_abaixo_do_suporte_serve_o_geral_inteiro_com_low_confidence_verdadeiro(
    pares_do_geral: dict[str, int],
) -> None:
    fonte = fonte_da_faixa_e_do_geral(
        coorte_de_proc_a(AGE_BAND, 19, {"proc-y1": 19}),
        coorte_de_proc_a(None, 200, pares_do_geral),
    )

    resultado = obter_proximo_procedimento(fonte)

    esperado = [item for item, pacientes in pares_do_geral.items() if pacientes >= 20]
    assert [item.procedure_id for item in resultado.suggestions] == esperado
    assert all(item.age_band is None for item in resultado.suggestions)
    assert resultado.age_band is None
    assert resultado.low_confidence is True
    assert [chamada[2] for chamada in fonte.chamadas_sequencias] == [AGE_BAND, None]


@pytest.mark.parametrize(
    ("diferenca", "completa"),
    [(10, True), (9, False), (0, False)],
    ids=["diferenca_igual_ao_piso", "diferenca_um_abaixo_do_piso", "diferenca_zero"],
)
def test_geral_so_completa_a_faixa_quando_a_diferenca_entre_as_coortes_alcanca_o_piso(
    diferenca: int, completa: bool
) -> None:
    fonte = fonte_da_faixa_e_do_geral(
        coorte_de_proc_a(AGE_BAND, 50, {"proc-y1": 30}),
        coorte_de_proc_a(None, 50 + diferenca, {"proc-g1": 25}),
    )

    resultado = obter_proximo_procedimento(fonte, Settings(propensity_min_disclosure_sample=10))

    esperado = ["proc-y1", "proc-g1"] if completa else ["proc-y1"]
    assert [item.procedure_id for item in resultado.suggestions] == esperado
    assert resultado.low_confidence is completa
    assert resultado.age_band == AGE_BAND


@pytest.mark.parametrize(
    "divergencia",
    [
        {"tenant_id": "outra-clinica"},
        {"procedure_id": PROC_B},
        {"age_band": "35-44"},
        {"feature_version": "outra-versao"},
        {"feature_date": FEATURE_DATE + timedelta(days=1)},
    ],
    ids=["tenant_id", "procedure_id", "age_band", "feature_version", "feature_date_posterior"],
)
def test_geral_buscado_para_completar_a_faixa_com_identidade_divergente_e_recusado(
    divergencia: dict[str, Any],
) -> None:
    geral = coorte_de_proc_a(None, 200, {"proc-g1": 100}).model_copy(update=divergencia)
    fonte = fonte_da_faixa_e_do_geral(coorte_de_proc_a(AGE_BAND, 50, {"proc-y1": 30}), geral)

    with pytest.raises(AggregateIdentityMismatchError):
        obter_proximo_procedimento(fonte)


def test_geral_que_completa_a_faixa_passa_pelos_pisos_e_pelo_filtro_clinico_da_paciente() -> None:
    geral = agregado(
        procedure_id=PROC_A,
        age_band=None,
        cohort_size=200,
        transitions=[
            transicao(procedure_id="proc-livre", patients_count=100, min_age=0),
            transicao(procedure_id="proc-a-partir-de-18", patients_count=80, min_age=18),
            transicao(procedure_id="proc-abaixo-do-suporte", patients_count=19, min_age=0),
            transicao(procedure_id="proc-vetado-na-faixa", patients_count=150, min_age=45),
        ],
    )
    fonte = fonte_da_faixa_e_do_geral(coorte_de_proc_a(AGE_BAND, 50, {"proc-y1": 30}), geral)

    resultado = obter_proximo_procedimento(fonte, Settings(propensity_clinical_filter_enabled=True))

    assert [item.procedure_id for item in resultado.suggestions] == [
        "proc-y1",
        "proc-livre",
        "proc-a-partir-de-18",
    ]


def test_guarda_da_diferenca_acionada_nao_registra_client_id_nem_valores_da_paciente(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    valores: dict[str, float | None] = {
        f"procedure_{PROC_A}_days_since_last": 7.25,
        f"procedure_{PROC_A}_count_lifetime": 3.0,
        "age_band_years": 27.5,
    }
    fonte = FontePacienteFalsa(
        snapshot_paciente(values=valores, client_id="cliente-super-secreto"),
        agregados={
            AGE_BAND: coorte_de_proc_a(AGE_BAND, 50, {"proc-y1": 30}),
            None: coorte_de_proc_a(None, 55, {"proc-g1": 25}),
        },
    )

    resultado = obter_proximo_procedimento(fonte, client_id="cliente-super-secreto")

    assert [item.procedure_id for item in resultado.suggestions] == ["proc-y1"]
    assert MODEL_VERSION in caplog.text
    assert "cliente-super-secreto" not in caplog.text
    for chave, valor in valores.items():
        assert chave not in caplog.text
        assert str(valor) not in caplog.text
