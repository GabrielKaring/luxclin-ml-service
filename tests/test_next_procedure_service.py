import asyncio
from datetime import date, timedelta
from typing import Any

import pytest

from app.core.config import Settings
from app.models.next_procedure import ProcedureSequenceSnapshot, ProcedureTransition
from app.services.feature_service import FeatureDateNotHonoredError, FutureFeatureDateError
from app.services.next_procedure_service import (
    MODEL_VERSION,
    ProcedureSequenceNotFoundError,
    build_rules,
    get_procedure_rules,
    round_half_up,
)
from app.services.propensity_service import AggregateIdentityMismatchError
from tests.conftest import CapturaDeLogger, ultima_linha_json

TENANT = "tenant-1"
PROCEDURE_ID = "proc-1"
AGE_BAND = "25-34"
FEATURE_DATE = date(2026, 9, 1)
FEATURE_VERSION = "v1"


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
