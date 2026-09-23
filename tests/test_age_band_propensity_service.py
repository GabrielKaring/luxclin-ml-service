import asyncio
import logging
from datetime import date, timedelta

import pytest

from app.core.config import Settings
from app.models.features import FeatureSnapshot
from app.models.propensity import AgeBandPropensity, AgeBandPropensitySnapshot, ProcedureShare
from app.services.cohort import AggregateIdentityMismatchError, UnknownAgeBandError
from app.services.feature_service import FeatureDateNotHonoredError, FutureFeatureDateError
from app.services.propensity_service import (
    MODEL_VERSION,
    AgeBandAggregateNotFoundError,
    get_age_band_propensity,
)

TENANT = "tenant-1"
AGE_BAND = "25-34"
FEATURE_DATE = date(2026, 9, 1)
FEATURE_VERSION = "v1"


class FonteFalsa:
    def __init__(
        self,
        agregados: dict[str | None, AgeBandPropensitySnapshot | None] | None = None,
    ) -> None:
        self._agregados = agregados or {}
        self.chamadas: list[tuple[str, str | None, date | None]] = []

    async def fetch_snapshot(
        self, *, tenant_id: str, client_id: str, feature_date: date | None = None
    ) -> FeatureSnapshot:
        raise AssertionError("get_age_band_propensity não deve buscar snapshot de paciente")

    async def fetch_age_band_propensity(
        self, *, tenant_id: str, age_band: str | None, feature_date: date | None = None
    ) -> AgeBandPropensitySnapshot | None:
        self.chamadas.append((tenant_id, age_band, feature_date))
        return self._agregados.get(age_band)


def agregado_com(
    *,
    age_band: str | None = AGE_BAND,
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


def obter_propensao_da_faixa(
    fonte: FonteFalsa,
    settings: Settings | None = None,
    *,
    tenant_id: str = TENANT,
    age_band: str = AGE_BAND,
    feature_date: date | None = None,
) -> AgeBandPropensity:
    return asyncio.run(
        get_age_band_propensity(
            fonte,
            settings or Settings(),
            tenant_id,
            age_band,
            feature_date=feature_date,
        )
    )


def test_ranking_ordenado_com_desempate_e_eixos_vindos_do_agregado_nao_do_pedido() -> None:
    procedimentos = [
        ProcedureShare(procedure_id="proc-c", procedure_name="C", share=0.5),
        ProcedureShare(procedure_id="proc-alto", procedure_name="Alto", share=0.9),
        ProcedureShare(procedure_id="proc-a", procedure_name="A", share=0.5),
    ]
    fonte = FonteFalsa(
        {
            AGE_BAND: agregado_com(
                procedures=procedimentos,
                feature_date=date(2026, 8, 15),
                feature_version="v2",
            )
        }
    )

    resultado = obter_propensao_da_faixa(fonte, feature_date=date(2026, 9, 1))

    assert [item.procedure_id for item in resultado.recommendations] == [
        "proc-alto",
        "proc-a",
        "proc-c",
    ]
    assert resultado.age_band == AGE_BAND
    assert resultado.model_version == MODEL_VERSION
    assert resultado.feature_version == "v2"
    assert resultado.feature_date == date(2026, 8, 15)


@pytest.mark.parametrize(("sample_size", "esperado"), [(29, True), (30, False), (31, False)])
def test_low_confidence_e_comparacao_estrita_contra_o_minimo_configurado(
    sample_size: int, esperado: bool
) -> None:
    fonte = FonteFalsa({AGE_BAND: agregado_com(sample_size=sample_size)})
    settings = Settings(propensity_min_sample=30)

    resultado = obter_propensao_da_faixa(fonte, settings)

    assert resultado.low_confidence is esperado


@pytest.mark.parametrize(("sample_size", "divulga"), [(10, True), (9, False)])
def test_celula_abaixo_do_piso_de_divulgacao_sai_sem_recomendacao_nenhuma(
    sample_size: int, divulga: bool
) -> None:
    fonte = FonteFalsa({AGE_BAND: agregado_com(sample_size=sample_size)})
    settings = Settings(propensity_min_disclosure_sample=10)

    resultado = obter_propensao_da_faixa(fonte, settings)

    assert bool(resultado.recommendations) is divulga


@pytest.mark.parametrize("rotulo_invalido", ["30-39", "25-34 ", " 25-34", "65+ "])
def test_rotulo_fora_das_faixas_configuradas_levanta_erro(rotulo_invalido: str) -> None:
    fonte = FonteFalsa({AGE_BAND: agregado_com()})

    with pytest.raises(UnknownAgeBandError):
        obter_propensao_da_faixa(fonte, age_band=rotulo_invalido)


def test_agregado_ausente_levanta_erro_sem_recair_no_geral_da_clinica() -> None:
    fonte = FonteFalsa({})

    with pytest.raises(AgeBandAggregateNotFoundError):
        obter_propensao_da_faixa(fonte)

    assert len(fonte.chamadas) == 1
    assert fonte.chamadas[0][1] == AGE_BAND
    assert all(age_band is not None for _, age_band, _ in fonte.chamadas)


def test_busca_do_agregado_usa_o_tenant_id_pedido() -> None:
    fonte = FonteFalsa({AGE_BAND: agregado_com(tenant_id="tenant-abc")})

    obter_propensao_da_faixa(fonte, tenant_id="tenant-abc")

    assert fonte.chamadas[0][0] == "tenant-abc"


def test_agregado_de_outra_clinica_e_recusado() -> None:
    fonte = FonteFalsa({AGE_BAND: agregado_com(tenant_id="outra-clinica")})

    with pytest.raises(AggregateIdentityMismatchError):
        obter_propensao_da_faixa(fonte)


def test_agregado_geral_devolvido_no_lugar_da_faixa_pedida_e_recusado() -> None:
    fonte = FonteFalsa({AGE_BAND: agregado_com(age_band=None)})

    with pytest.raises(AggregateIdentityMismatchError):
        obter_propensao_da_faixa(fonte)


def test_agregado_de_faixa_diferente_da_pedida_e_recusado() -> None:
    fonte = FonteFalsa({AGE_BAND: agregado_com(age_band="35-44")})

    with pytest.raises(AggregateIdentityMismatchError):
        obter_propensao_da_faixa(fonte)


def test_recusa_feature_date_no_futuro_sem_chamar_a_fonte() -> None:
    fonte = FonteFalsa({AGE_BAND: agregado_com()})
    amanha = date.today() + timedelta(days=1)

    with pytest.raises(FutureFeatureDateError):
        obter_propensao_da_faixa(fonte, feature_date=amanha)

    assert fonte.chamadas == []


def test_agregado_posterior_ao_corte_pedido_e_recusado() -> None:
    fonte = FonteFalsa({AGE_BAND: agregado_com(feature_date=date(2026, 9, 2))})

    with pytest.raises(FeatureDateNotHonoredError):
        obter_propensao_da_faixa(fonte, feature_date=date(2026, 9, 1))


def test_agregado_anterior_ao_corte_pedido_e_aceito_como_defasagem_normal() -> None:
    fonte = FonteFalsa({AGE_BAND: agregado_com(feature_date=date(2026, 8, 1))})

    resultado = obter_propensao_da_faixa(fonte, feature_date=date(2026, 9, 1))

    assert resultado.feature_date == date(2026, 8, 1)


def test_mesma_entrada_produz_o_mesmo_ranking_com_share_empatado() -> None:
    procedimentos = [
        ProcedureShare(procedure_id="proc-c", procedure_name="C", share=0.5),
        ProcedureShare(procedure_id="proc-a", procedure_name="A", share=0.5),
        ProcedureShare(procedure_id="proc-b", procedure_name="B", share=0.5),
    ]
    fonte = FonteFalsa({AGE_BAND: agregado_com(procedures=procedimentos)})

    primeira = obter_propensao_da_faixa(fonte)
    segunda = obter_propensao_da_faixa(fonte)

    esperado = ["proc-a", "proc-b", "proc-c"]
    assert [item.procedure_id for item in primeira.recommendations] == esperado
    assert [item.procedure_id for item in segunda.recommendations] == esperado


def test_log_da_propensao_da_faixa_carrega_os_tres_eixos_de_identidade(
    caplog: pytest.LogCaptureFixture,
) -> None:
    fonte = FonteFalsa(
        {AGE_BAND: agregado_com(feature_version="v7", feature_date=date(2026, 8, 20))}
    )

    with caplog.at_level(logging.INFO, logger="app.services.propensity_service"):
        obter_propensao_da_faixa(fonte)

    mensagens = [registro.getMessage() for registro in caplog.records]
    assert any(
        MODEL_VERSION in mensagem and "v7" in mensagem and "2026-08-20" in mensagem
        for mensagem in mensagens
    )
