import logging

import pytest

from app.models.features import FeatureValues
from app.services.feature_completeness import completeness, log_completeness

HISTORY_DAYS = 45
MINIMUM_HISTORY_DAYS = 90

TODAS_SEMPRE_PREENCHIDAS: FeatureValues = {
    "appointments_count_lifetime": 12.0,
    "appointments_count_365d": 4.0,
    "completed_appointments_count_lifetime": 10.0,
    "revenue_365d": 999.0,
    "distinct_procedures_lifetime": 3.0,
}


def test_completude_de_vetor_vazio_e_zero() -> None:
    assert completeness({}) == 0.0


def test_completude_com_todas_as_features_sempre_preenchidas_nulas_e_zero() -> None:
    valores: FeatureValues = {nome: None for nome in TODAS_SEMPRE_PREENCHIDAS}

    assert completeness(valores) == 0.0


def test_completude_com_as_cinco_sempre_preenchidas_presentes_e_um() -> None:
    assert completeness(TODAS_SEMPRE_PREENCHIDAS) == 1.0


def test_completude_com_duas_de_cinco_sempre_preenchidas_devolve_fracao_sobre_cinco() -> None:
    valores: FeatureValues = {
        "appointments_count_lifetime": 12.0,
        "appointments_count_365d": 4.0,
        "completed_appointments_count_lifetime": None,
        "revenue_365d": None,
        "distinct_procedures_lifetime": None,
    }

    assert completeness(valores) == pytest.approx(0.4)


def test_feature_sempre_preenchida_ausente_do_vetor_conta_como_nao_preenchida() -> None:
    valores = dict(TODAS_SEMPRE_PREENCHIDAS)
    del valores["revenue_365d"]

    assert completeness(valores) == pytest.approx(0.8)


def test_chaves_esparsas_de_procedimento_nao_alteram_a_completude() -> None:
    valores = dict(TODAS_SEMPRE_PREENCHIDAS)
    valores["procedure_11111111-1111-1111-1111-111111111111_count"] = None
    valores["procedure_22222222-2222-2222-2222-222222222222_count"] = 5.0

    assert completeness(valores) == 1.0


def test_muitas_chaves_esparsas_de_procedimento_preenchidas_nao_elevam_a_completude() -> None:
    valores: FeatureValues = {
        "appointments_count_lifetime": 12.0,
        "appointments_count_365d": None,
        "completed_appointments_count_lifetime": None,
        "revenue_365d": None,
        "distinct_procedures_lifetime": None,
    }
    for indice in range(20):
        valores[f"procedure_{indice}_count"] = float(indice)

    assert completeness(valores) == pytest.approx(0.2)


def test_avisa_quando_historico_e_suficiente_e_vetor_esta_abaixo_do_minimo(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.services.feature_completeness")
    valores = dict(TODAS_SEMPRE_PREENCHIDAS)
    valores["revenue_365d"] = None

    log_completeness(
        valores,
        0.9,
        history_is_sufficient=True,
        history_days=HISTORY_DAYS,
        minimum_history_days=MINIMUM_HISTORY_DAYS,
    )

    assert caplog.records[-1].levelno == logging.WARNING


def test_nao_avisa_quando_historico_e_insuficiente_mesmo_com_vetor_furado(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.services.feature_completeness")
    valores = dict(TODAS_SEMPRE_PREENCHIDAS)
    valores["revenue_365d"] = None

    log_completeness(
        valores,
        0.9,
        history_is_sufficient=False,
        history_days=HISTORY_DAYS,
        minimum_history_days=MINIMUM_HISTORY_DAYS,
    )

    assert caplog.records[-1].levelno == logging.INFO


def test_nao_avisa_quando_vetor_esta_completo(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.services.feature_completeness")

    log_completeness(
        TODAS_SEMPRE_PREENCHIDAS,
        0.8,
        history_is_sufficient=True,
        history_days=HISTORY_DAYS,
        minimum_history_days=MINIMUM_HISTORY_DAYS,
    )

    assert caplog.records[-1].levelno == logging.INFO


def test_avisa_para_vetor_vazio_com_historico_suficiente_sem_contagens_de_completude(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.services.feature_completeness")

    log_completeness(
        {},
        0.8,
        history_is_sufficient=True,
        history_days=HISTORY_DAYS,
        minimum_history_days=MINIMUM_HISTORY_DAYS,
    )

    registro = caplog.records[-1]
    assert registro.levelno == logging.WARNING
    texto = registro.getMessage()
    assert "preenchidas" not in texto


def test_ratio_igual_ao_minimo_nao_avisa(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.services.feature_completeness")

    valores: FeatureValues = {"appointments_count_lifetime": 12.0}

    log_completeness(
        valores,
        0.2,
        history_is_sufficient=True,
        history_days=HISTORY_DAYS,
        minimum_history_days=MINIMUM_HISTORY_DAYS,
    )

    assert caplog.records[-1].levelno == logging.INFO


def test_minimo_zero_desliga_o_aviso_mesmo_com_vetor_sem_nenhuma_sempre_preenchida(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.services.feature_completeness")
    valores: FeatureValues = {nome: None for nome in TODAS_SEMPRE_PREENCHIDAS}

    log_completeness(
        valores,
        0.0,
        history_is_sufficient=True,
        history_days=HISTORY_DAYS,
        minimum_history_days=MINIMUM_HISTORY_DAYS,
    )

    assert caplog.records[-1].levelno == logging.INFO


def test_mensagem_nao_expoe_nomes_nem_valores_das_features(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.services.feature_completeness")
    valores: FeatureValues = {
        "appointments_count_lifetime": None,
        "revenue_365d": 12345.0,
        "distinct_procedures_lifetime": 1.0,
    }

    log_completeness(
        valores,
        0.9,
        history_is_sufficient=True,
        history_days=HISTORY_DAYS,
        minimum_history_days=MINIMUM_HISTORY_DAYS,
    )

    texto = caplog.records[-1].getMessage()
    assert "appointments_count_lifetime" not in texto
    assert "revenue_365d" not in texto
    assert "distinct_procedures_lifetime" not in texto
    assert "12345" not in texto


@pytest.mark.parametrize("valores", [{}, {"appointments_count_lifetime": 12.0}])
def test_linha_de_log_registra_o_historico_recebido_e_a_janela_minima_aplicada(
    caplog: pytest.LogCaptureFixture, valores: dict[str, float | None]
) -> None:
    caplog.set_level(logging.INFO, logger="app.services.feature_completeness")

    log_completeness(
        valores,
        0.8,
        history_is_sufficient=True,
        history_days=HISTORY_DAYS,
        minimum_history_days=MINIMUM_HISTORY_DAYS,
    )

    texto = caplog.records[-1].getMessage()
    assert str(HISTORY_DAYS) in texto
    assert str(MINIMUM_HISTORY_DAYS) in texto


def test_vetor_vazio_com_historico_insuficiente_registra_a_janela_em_info(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.services.feature_completeness")

    log_completeness(
        {},
        0.8,
        history_is_sufficient=False,
        history_days=HISTORY_DAYS,
        minimum_history_days=MINIMUM_HISTORY_DAYS,
    )

    registro = caplog.records[-1]
    assert registro.levelno == logging.INFO
    texto = registro.getMessage()
    assert str(HISTORY_DAYS) in texto
    assert str(MINIMUM_HISTORY_DAYS) in texto
