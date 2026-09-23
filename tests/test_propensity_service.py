import asyncio
import logging
import math
from datetime import date, timedelta

import pytest

from app.core.config import Settings
from app.gateways.feature_store import ClientNotFoundError
from app.models.features import FeatureSnapshot
from app.models.propensity import AgeBandPropensitySnapshot, PatientPropensity, ProcedureShare
from app.services.cohort import AggregateIdentityMismatchError
from app.services.feature_service import (
    FeatureDateNotHonoredError,
    FutureFeatureDateError,
    SnapshotIdentityMismatchError,
)
from app.services.propensity_service import (
    MODEL_VERSION,
    get_age_band_propensity,
    get_patient_propensity,
    rank_procedures,
)
from tests.conftest import CapturaDeLogger, ultima_linha_json

TENANT = "tenant-1"
CLIENT = "cliente-1"
FEATURE_DATE = date(2026, 9, 1)
FEATURE_VERSION = "v1"


class FonteFalsa:
    """Duplo de `PropensitySource`: devolve agregados diferentes por faixa, provando isolamento."""

    def __init__(
        self,
        snapshot: FeatureSnapshot | None = None,
        erro_snapshot: Exception | None = None,
        agregados: dict[str | None, AgeBandPropensitySnapshot | None] | None = None,
    ) -> None:
        self._snapshot = snapshot
        self._erro_snapshot = erro_snapshot
        self._agregados = agregados or {}
        self.chamadas_agregado: list[tuple[str, str | None, date | None]] = []

    async def fetch_snapshot(
        self, *, tenant_id: str, client_id: str, feature_date: date | None = None
    ) -> FeatureSnapshot:
        if self._erro_snapshot is not None:
            raise self._erro_snapshot
        assert self._snapshot is not None
        return self._snapshot

    async def fetch_age_band_propensity(
        self, *, tenant_id: str, age_band: str | None, feature_date: date | None = None
    ) -> AgeBandPropensitySnapshot | None:
        self.chamadas_agregado.append((tenant_id, age_band, feature_date))
        return self._agregados.get(age_band)


def snapshot_com(
    *,
    age_band_years: float | None = 25.0,
    omit_age: bool = False,
    tenant_id: str = TENANT,
    client_id: str = CLIENT,
    feature_date: date = FEATURE_DATE,
    feature_version: str = FEATURE_VERSION,
) -> FeatureSnapshot:
    values = {} if omit_age else {"age_band_years": age_band_years}
    return FeatureSnapshot(
        tenant_id=tenant_id,
        client_id=client_id,
        feature_date=feature_date,
        feature_version=feature_version,
        history_days=120,
        values=values,
    )


def agregado_com(
    *,
    age_band: str | None = "25-34",
    tenant_id: str = TENANT,
    feature_date: date = FEATURE_DATE,
    feature_version: str = FEATURE_VERSION,
    sample_size: int = 30,
    procedures: list[ProcedureShare] | None = None,
) -> AgeBandPropensitySnapshot:
    return AgeBandPropensitySnapshot(
        tenant_id=tenant_id,
        age_band=age_band,
        feature_date=feature_date,
        feature_version=feature_version,
        sample_size=sample_size,
        procedures=procedures
        or [ProcedureShare(procedure_id="proc-1", procedure_name="Peeling", share=0.5)],
    )


def obter_propensao(
    fonte: FonteFalsa,
    settings: Settings | None = None,
    *,
    tenant_id: str = TENANT,
    client_id: str = CLIENT,
    feature_date: date | None = None,
) -> PatientPropensity:
    return asyncio.run(
        get_patient_propensity(
            fonte,
            settings or Settings(),
            tenant_id,
            client_id,
            feature_date=feature_date,
        )
    )


def test_ranking_usa_agregado_da_faixa_etaria_correspondente_a_idade_do_paciente() -> None:
    procedimentos = [
        ProcedureShare(procedure_id="proc-baixo", procedure_name="A", share=0.2),
        ProcedureShare(procedure_id="proc-alto", procedure_name="B", share=0.8),
    ]
    fonte = FonteFalsa(
        snapshot_com(age_band_years=25.0),
        agregados={"25-34": agregado_com(age_band="25-34", procedures=procedimentos)},
    )

    resultado = obter_propensao(fonte, Settings())

    assert resultado.age_band == "25-34"
    assert resultado.missing_age is False
    assert resultado.low_confidence is False
    assert [item.procedure_id for item in resultado.recommendations] == [
        "proc-alto",
        "proc-baixo",
    ]
    assert resultado.model_version == MODEL_VERSION


def test_rank_procedures_desempata_share_igual_pelo_procedure_id_de_forma_reproduzivel() -> None:
    empatados = [
        ProcedureShare(procedure_id="proc-c", procedure_name="C", share=0.5),
        ProcedureShare(procedure_id="proc-a", procedure_name="A", share=0.5),
        ProcedureShare(procedure_id="proc-b", procedure_name="B", share=0.5),
    ]

    primeira_chamada = [
        item.procedure_id
        for item in rank_procedures(
            empatados, age_band="25-34", sample_size=100, min_disclosure_sample=10
        )
    ]
    segunda_chamada = [
        item.procedure_id
        for item in rank_procedures(
            list(reversed(empatados)),
            age_band="25-34",
            sample_size=100,
            min_disclosure_sample=10,
        )
    ]

    assert primeira_chamada == ["proc-a", "proc-b", "proc-c"]
    assert segunda_chamada == ["proc-a", "proc-b", "proc-c"]


@pytest.mark.parametrize(("sample_size", "divulga"), [(10, True), (9, False)])
def test_rank_procedures_suprime_a_celula_inteira_abaixo_do_piso_de_divulgacao(
    sample_size: int, divulga: bool
) -> None:
    procedimentos = [ProcedureShare(procedure_id="proc-1", procedure_name="Peeling", share=0.5)]

    resultado = rank_procedures(
        procedimentos, age_band="25-34", sample_size=sample_size, min_disclosure_sample=10
    )

    assert bool(resultado) is divulga


def test_paciente_sem_feature_de_idade_recebe_baseline_geral_com_aviso(
    caplog: pytest.LogCaptureFixture,
) -> None:
    fonte = FonteFalsa(
        snapshot_com(omit_age=True),
        agregados={None: agregado_com(age_band=None)},
    )

    with caplog.at_level(logging.WARNING, logger="app.services.propensity_service"):
        resultado = obter_propensao(fonte, Settings())

    assert resultado.missing_age is True
    assert resultado.below_minimum_age is False
    assert resultado.age_band is None
    assert resultado.low_confidence is True
    assert any("age_band_years" in registro.getMessage() for registro in caplog.records)


def test_idade_presente_e_nula_no_snapshot_nao_gera_aviso(
    caplog: pytest.LogCaptureFixture,
) -> None:
    fonte = FonteFalsa(
        snapshot_com(age_band_years=None),
        agregados={None: agregado_com(age_band=None)},
    )

    with caplog.at_level(logging.WARNING, logger="app.services.propensity_service"):
        resultado = obter_propensao(fonte, Settings())

    assert resultado.missing_age is True
    assert caplog.records == []


@pytest.mark.parametrize("idade_invalida", [800.0, math.nan, math.inf, 120.1])
def test_idade_fora_da_faixa_possivel_cai_no_geral_com_aviso_e_sem_expor_o_valor(
    idade_invalida: float, caplog: pytest.LogCaptureFixture
) -> None:
    fonte = FonteFalsa(
        snapshot_com(age_band_years=idade_invalida),
        agregados={None: agregado_com(age_band=None)},
    )

    with caplog.at_level(logging.WARNING, logger="app.services.propensity_service"):
        resultado = obter_propensao(fonte, Settings())

    assert resultado.age_band is None
    assert resultado.missing_age is False
    assert resultado.below_minimum_age is False
    assert resultado.low_confidence is True
    assert len(caplog.records) == 1
    assert str(idade_invalida) not in caplog.records[0].getMessage()


def test_idade_negativa_barra_como_abaixo_do_minimo_sem_consultar_agregado() -> None:
    fonte = FonteFalsa(snapshot_com(age_band_years=-1.0))

    resultado = obter_propensao(fonte, Settings())

    assert resultado.below_minimum_age is True
    assert resultado.low_confidence is False
    assert resultado.age_band is None
    assert resultado.recommendations == []
    assert fonte.chamadas_agregado == []


def test_faixa_de_menor_de_idade_barra_como_abaixo_do_minimo_sem_consultar_agregado() -> None:
    fonte = FonteFalsa(snapshot_com(age_band_years=0.0))

    resultado = obter_propensao(fonte, Settings())

    assert resultado.below_minimum_age is True
    assert resultado.low_confidence is False
    assert resultado.age_band is None
    assert resultado.recommendations == []
    assert fonte.chamadas_agregado == []


def test_limite_inferior_de_faixa_valido_e_barrado_quando_abaixo_do_minimo_configurado() -> None:
    fonte = FonteFalsa(snapshot_com(age_band_years=18.0))

    resultado = obter_propensao(fonte, Settings(propensity_min_age=21))

    assert resultado.below_minimum_age is True
    assert resultado.low_confidence is False
    assert resultado.recommendations == []
    assert fonte.chamadas_agregado == []


def test_idade_acima_do_minimo_configurado_nao_barra() -> None:
    fonte = FonteFalsa(
        snapshot_com(age_band_years=18.0),
        agregados={"18-24": agregado_com(age_band="18-24")},
    )

    resultado = obter_propensao(fonte, Settings(propensity_min_age=18))

    assert resultado.below_minimum_age is False


def test_faixa_de_sessenta_e_cinco_anos_casa_com_a_faixa_aberta() -> None:
    fonte = FonteFalsa(
        snapshot_com(age_band_years=65.0),
        agregados={"65+": agregado_com(age_band="65+")},
    )

    resultado = obter_propensao(fonte, Settings())

    assert resultado.age_band == "65+"
    assert resultado.low_confidence is False


def test_idade_no_teto_maximo_plausivel_ainda_casa_com_a_faixa_aberta() -> None:
    fonte = FonteFalsa(
        snapshot_com(age_band_years=120.0),
        agregados={"65+": agregado_com(age_band="65+")},
    )

    resultado = obter_propensao(fonte, Settings())

    assert resultado.age_band == "65+"
    assert resultado.low_confidence is False


def test_idade_acima_do_teto_configuravel_mas_ainda_plausivel_casa_com_a_faixa_aberta_sem_aviso(
    caplog: pytest.LogCaptureFixture,
) -> None:
    fonte = FonteFalsa(
        snapshot_com(age_band_years=110.0),
        agregados={"65+": agregado_com(age_band="65+")},
    )

    with caplog.at_level(logging.WARNING, logger="app.services.propensity_service"):
        resultado = obter_propensao(fonte, Settings())

    assert resultado.age_band == "65+"
    assert resultado.low_confidence is False
    assert caplog.records == []


def test_snapshot_so_com_a_chave_antiga_de_idade_e_tratado_como_idade_ausente(
    caplog: pytest.LogCaptureFixture,
) -> None:
    fonte = FonteFalsa(
        FeatureSnapshot(
            tenant_id=TENANT,
            client_id=CLIENT,
            feature_date=FEATURE_DATE,
            feature_version=FEATURE_VERSION,
            history_days=120,
            values={"age_years": 25.0},
        ),
        agregados={None: agregado_com(age_band=None)},
    )

    with caplog.at_level(logging.WARNING, logger="app.services.propensity_service"):
        resultado = obter_propensao(fonte, Settings())

    assert resultado.missing_age is True
    assert resultado.age_band is None
    assert any("age_band_years" in registro.getMessage() for registro in caplog.records)


@pytest.mark.parametrize(("sample_size", "faixa_servida"), [(5, "25-34"), (4, None)])
def test_amostra_da_faixa_so_e_servida_quando_alcanca_o_minimo_configurado(
    sample_size: int, faixa_servida: str | None
) -> None:
    fonte = FonteFalsa(
        snapshot_com(age_band_years=25.0),
        agregados={
            "25-34": agregado_com(age_band="25-34", sample_size=sample_size),
            None: agregado_com(age_band=None, sample_size=1000),
        },
    )
    settings = Settings(propensity_min_sample=5)

    resultado = obter_propensao(fonte, settings)

    assert resultado.age_band == faixa_servida
    assert resultado.low_confidence == (faixa_servida is None)


def test_faixa_casada_sem_agregado_proprio_recai_no_geral_da_clinica() -> None:
    fonte = FonteFalsa(
        snapshot_com(age_band_years=25.0),
        agregados={None: agregado_com(age_band=None, sample_size=1000)},
    )

    resultado = obter_propensao(fonte, Settings())

    assert resultado.age_band is None
    assert resultado.low_confidence is True
    assert resultado.recommendations != []


def test_clinica_sem_agregado_nenhum_devolve_recomendacao_vazia_com_baixa_confianca(
    caplog: pytest.LogCaptureFixture,
) -> None:
    fonte = FonteFalsa(snapshot_com(age_band_years=25.0), agregados={})

    with caplog.at_level(logging.WARNING, logger="app.services.propensity_service"):
        resultado = obter_propensao(fonte, Settings())

    assert resultado.recommendations == []
    assert resultado.low_confidence is True
    assert resultado.age_band is None
    assert any("agregado" in registro.getMessage() for registro in caplog.records)


@pytest.mark.parametrize("feature_date_do_agregado", [date(2026, 9, 1), date(2026, 8, 1)])
def test_feature_date_servida_e_sempre_a_do_snapshot_nao_a_do_agregado(
    feature_date_do_agregado: date,
) -> None:
    fonte = FonteFalsa(
        snapshot_com(age_band_years=25.0, feature_date=date(2026, 9, 1)),
        agregados={"25-34": agregado_com(age_band="25-34", feature_date=feature_date_do_agregado)},
    )

    resultado = obter_propensao(fonte, Settings())

    assert resultado.feature_date == date(2026, 9, 1)


def test_agregado_com_feature_version_divergente_da_do_snapshot_e_recusado() -> None:
    fonte = FonteFalsa(
        snapshot_com(age_band_years=25.0, feature_version="v1"),
        agregados={"25-34": agregado_com(age_band="25-34", feature_version="v2")},
    )

    with pytest.raises(AggregateIdentityMismatchError):
        obter_propensao(fonte, Settings())


def test_agregado_posterior_ao_snapshot_e_recusado_por_seria_dado_do_futuro() -> None:
    fonte = FonteFalsa(
        snapshot_com(age_band_years=25.0, feature_date=date(2026, 9, 1)),
        agregados={"25-34": agregado_com(age_band="25-34", feature_date=date(2026, 9, 2))},
    )

    with pytest.raises(AggregateIdentityMismatchError):
        obter_propensao(fonte, Settings())


def test_agregado_anterior_ao_snapshot_e_aceito_como_defasagem_normal() -> None:
    fonte = FonteFalsa(
        snapshot_com(age_band_years=25.0, feature_date=date(2026, 9, 10)),
        agregados={"25-34": agregado_com(age_band="25-34", feature_date=date(2026, 9, 1))},
    )

    resultado = obter_propensao(fonte, Settings())

    assert resultado.low_confidence is False
    assert resultado.feature_date == date(2026, 9, 10)


def test_agregado_de_outra_clinica_e_recusado() -> None:
    fonte = FonteFalsa(
        snapshot_com(age_band_years=25.0),
        agregados={"25-34": agregado_com(age_band="25-34", tenant_id="outra-clinica")},
    )

    with pytest.raises(AggregateIdentityMismatchError):
        obter_propensao(fonte, Settings())


def test_baseline_devolvido_com_age_band_preenchido_em_vez_de_nulo_e_recusado() -> None:
    fonte = FonteFalsa(
        snapshot_com(omit_age=True),
        agregados={None: agregado_com(age_band="18-24")},
    )

    with pytest.raises(AggregateIdentityMismatchError):
        obter_propensao(fonte, Settings())


def test_log_da_recusa_do_agregado_nomeia_o_eixo_divergente_sem_expor_os_valores(
    fabrica_logger_json_capturado: CapturaDeLogger,
) -> None:
    _, stream = fabrica_logger_json_capturado("app.services.cohort")
    fonte = FonteFalsa(
        snapshot_com(age_band_years=25.0, tenant_id="tenant-abc"),
        agregados={"25-34": agregado_com(age_band="25-34", tenant_id="outra-clinica")},
    )

    with pytest.raises(AggregateIdentityMismatchError):
        obter_propensao(fonte, Settings(), tenant_id="tenant-abc")

    mensagem = str(ultima_linha_json(stream.getvalue())["message"])
    assert "tenant_id" in mensagem
    assert "outra-clinica" not in mensagem
    assert "tenant-abc" not in mensagem


def test_busca_do_agregado_usa_o_tenant_id_pedido_nunca_outro() -> None:
    fonte = FonteFalsa(
        snapshot_com(age_band_years=25.0, tenant_id="tenant-abc"),
        agregados={"25-34": agregado_com(age_band="25-34", tenant_id="tenant-abc")},
    )

    obter_propensao(fonte, Settings(), tenant_id="tenant-abc")

    assert fonte.chamadas_agregado[0][0] == "tenant-abc"


def test_recusa_feature_date_no_futuro_sem_chamar_a_fonte() -> None:
    fonte = FonteFalsa(snapshot_com(age_band_years=25.0))
    amanha = date.today() + timedelta(days=1)

    with pytest.raises(FutureFeatureDateError):
        obter_propensao(fonte, Settings(), feature_date=amanha)

    assert fonte.chamadas_agregado == []


def test_identidade_do_snapshot_divergente_e_recusada_antes_de_buscar_agregado() -> None:
    fonte = FonteFalsa(
        snapshot_com(age_band_years=25.0, tenant_id="outra-clinica"),
    )

    with pytest.raises(SnapshotIdentityMismatchError):
        obter_propensao(fonte, Settings())

    assert fonte.chamadas_agregado == []


def test_snapshot_posterior_ao_corte_pedido_e_recusado_antes_de_buscar_agregado() -> None:
    fonte = FonteFalsa(snapshot_com(age_band_years=25.0, feature_date=date(2026, 9, 1)))

    with pytest.raises(FeatureDateNotHonoredError):
        obter_propensao(fonte, Settings(), feature_date=date(2026, 8, 20))

    assert fonte.chamadas_agregado == []


def test_erro_de_dominio_da_busca_do_snapshot_se_propaga_sem_captura() -> None:
    fonte = FonteFalsa(erro_snapshot=ClientNotFoundError("cliente sem registro"))

    with pytest.raises(ClientNotFoundError):
        obter_propensao(fonte, Settings())


def test_log_da_propensao_servida_nao_expoe_idade_nem_client_id(
    caplog: pytest.LogCaptureFixture,
) -> None:
    fonte = FonteFalsa(
        snapshot_com(age_band_years=25.0, client_id="cliente-super-secreto"),
        agregados={"25-34": agregado_com(age_band="25-34")},
    )

    with caplog.at_level(logging.INFO, logger="app.services.propensity_service"):
        obter_propensao(fonte, Settings(), client_id="cliente-super-secreto")

    texto_dos_logs = "\n".join(registro.getMessage() for registro in caplog.records)
    assert "cliente-super-secreto" not in texto_dos_logs
    assert "25.0" not in texto_dos_logs


def test_filtro_clinico_desligado_por_padrao_mantem_procedimento_sem_restricao_declarada() -> None:
    procedimentos = [
        ProcedureShare(procedure_id="proc-1", procedure_name="Peeling", share=0.5, min_age=None)
    ]
    fonte = FonteFalsa(
        snapshot_com(age_band_years=25.0),
        agregados={"25-34": agregado_com(age_band="25-34", procedures=procedimentos)},
    )

    resultado = obter_propensao(fonte, Settings(propensity_clinical_filter_enabled=False))

    assert [item.procedure_id for item in resultado.recommendations] == ["proc-1"]


@pytest.mark.parametrize(
    ("min_age", "max_age", "mantido"),
    [
        (None, None, False),
        (0, None, True),
        (25, None, True),
        (26, None, False),
        (20, 34, True),
        (20, 33, False),
    ],
    ids=[
        "restricao_nao_declarada_e_removida",
        "livre_para_qualquer_idade_passa",
        "no_limite_inferior_da_faixa_passa",
        "acima_do_limite_inferior_da_faixa_e_removido",
        "no_limite_superior_da_faixa_passa",
        "abaixo_do_limite_superior_da_faixa_e_removido",
    ],
)
def test_filtro_clinico_ligado_decide_pela_faixa_inteira_da_paciente_contra_a_restricao(
    min_age: int | None, max_age: int | None, mantido: bool
) -> None:
    procedimento = ProcedureShare(
        procedure_id="proc-1",
        procedure_name="Peeling",
        share=0.5,
        min_age=min_age,
        max_age=max_age,
    )
    fonte = FonteFalsa(
        snapshot_com(age_band_years=25.0),
        agregados={"25-34": agregado_com(age_band="25-34", procedures=[procedimento])},
    )

    resultado = obter_propensao(fonte, Settings(propensity_clinical_filter_enabled=True))

    assert bool(resultado.recommendations) is mantido


@pytest.mark.parametrize(
    ("min_age", "max_age", "mantido"),
    [
        (0, None, True),
        (0, 50, False),
        (None, None, False),
        (20, None, False),
    ],
    ids=[
        "livre_para_qualquer_idade_passa_mesmo_sem_faixa",
        "livre_com_teto_e_removido_sem_faixa_para_conferir_o_teto",
        "restricao_nao_declarada_e_removida_sem_faixa",
        "restricao_com_minimo_e_removida_sem_faixa_para_conferir_o_minimo",
    ],
)
def test_filtro_clinico_ligado_para_paciente_sem_faixa_so_deixa_passar_o_livre_para_qualquer_idade(
    min_age: int | None, max_age: int | None, mantido: bool
) -> None:
    procedimento = ProcedureShare(
        procedure_id="proc-1",
        procedure_name="Peeling",
        share=0.5,
        min_age=min_age,
        max_age=max_age,
    )
    fonte = FonteFalsa(
        snapshot_com(omit_age=True),
        agregados={None: agregado_com(age_band=None, procedures=[procedimento])},
    )

    resultado = obter_propensao(fonte, Settings(propensity_clinical_filter_enabled=True))

    assert bool(resultado.recommendations) is mantido


@pytest.mark.parametrize(
    ("max_age", "mantido"),
    [(None, True), (70, False)],
    ids=["sem_teto_passa", "com_teto_e_removido_por_faixa_aberta_nao_ter_teto_para_comparar"],
)
def test_filtro_clinico_ligado_recusa_teto_configurado_para_a_faixa_etaria_aberta(
    max_age: int | None, mantido: bool
) -> None:
    procedimento = ProcedureShare(
        procedure_id="proc-1", procedure_name="Peeling", share=0.5, min_age=65, max_age=max_age
    )
    fonte = FonteFalsa(
        snapshot_com(age_band_years=65.0),
        agregados={"65+": agregado_com(age_band="65+", procedures=[procedimento])},
    )

    resultado = obter_propensao(fonte, Settings(propensity_clinical_filter_enabled=True))

    assert bool(resultado.recommendations) is mantido


def test_filtro_clinico_usa_a_faixa_da_paciente_quando_a_resposta_recai_no_agregado_geral() -> None:
    permitido = ProcedureShare(
        procedure_id="proc-permitido", procedure_name="A", share=0.4, min_age=25, max_age=None
    )
    proibido = ProcedureShare(
        procedure_id="proc-proibido", procedure_name="B", share=0.9, min_age=45, max_age=None
    )
    fonte = FonteFalsa(
        snapshot_com(age_band_years=25.0),
        agregados={
            "25-34": agregado_com(age_band="25-34", sample_size=5),
            None: agregado_com(age_band=None, sample_size=1000, procedures=[permitido, proibido]),
        },
    )
    settings = Settings(propensity_clinical_filter_enabled=True, propensity_min_sample=30)

    resultado = obter_propensao(fonte, settings)

    assert resultado.age_band is None
    assert [item.procedure_id for item in resultado.recommendations] == ["proc-permitido"]


def test_filtro_clinico_e_apenas_subtrativo_e_nao_altera_score_nem_evidencia_de_quem_fica() -> None:
    permitido = ProcedureShare(
        procedure_id="proc-permitido", procedure_name="A", share=0.4, min_age=25, max_age=None
    )
    proibido = ProcedureShare(
        procedure_id="proc-proibido", procedure_name="B", share=0.9, min_age=45, max_age=None
    )
    fonte = FonteFalsa(
        snapshot_com(age_band_years=25.0),
        agregados={
            "25-34": agregado_com(
                age_band="25-34", sample_size=42, procedures=[permitido, proibido]
            )
        },
    )

    resultado = obter_propensao(fonte, Settings(propensity_clinical_filter_enabled=True))

    assert len(resultado.recommendations) == 1
    recomendacao = resultado.recommendations[0]
    assert recomendacao.propensity_score == 0.4
    assert recomendacao.evidence.sample_size == 42


def test_get_age_band_propensity_nao_aplica_o_filtro_clinico_mesmo_com_a_flag_ligada() -> None:
    procedimento = ProcedureShare(
        procedure_id="proc-1", procedure_name="Peeling", share=0.5, min_age=None
    )
    fonte = FonteFalsa(
        agregados={"25-34": agregado_com(age_band="25-34", procedures=[procedimento])}
    )
    settings = Settings(propensity_clinical_filter_enabled=True)

    resultado = asyncio.run(
        get_age_band_propensity(fonte, settings, TENANT, "25-34", feature_date=None)
    )

    assert [item.procedure_id for item in resultado.recommendations] == ["proc-1"]
