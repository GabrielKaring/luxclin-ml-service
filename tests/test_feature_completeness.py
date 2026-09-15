import logging

import pytest

from app.services.feature_completeness import completeness, log_completeness

HISTORY_DAYS = 45
MINIMUM_HISTORY_DAYS = 90


def test_completude_de_vetor_vazio_e_zero() -> None:
    assert completeness({}) == 0.0


def test_completude_com_todas_as_features_nulas_e_zero() -> None:
    assert completeness({"idade": None, "peso": None}) == 0.0


def test_completude_com_nenhuma_feature_nula_e_um() -> None:
    assert completeness({"idade": 30.0, "peso": 70.0}) == 1.0


def test_completude_com_caso_misto_devolve_a_fracao_preenchida() -> None:
    valores = {"idade": 30.0, "peso": None, "altura": 1.7, "renda": None}

    assert completeness(valores) == pytest.approx(0.5)


def test_avisa_quando_historico_e_suficiente_e_vetor_esta_abaixo_do_minimo(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.services.feature_completeness")

    log_completeness(
        {"idade": 30.0, "peso": None},
        0.8,
        history_is_sufficient=True,
        history_days=HISTORY_DAYS,
        minimum_history_days=MINIMUM_HISTORY_DAYS,
    )

    assert caplog.records[-1].levelno == logging.WARNING


def test_nao_avisa_quando_historico_e_insuficiente_mesmo_com_vetor_furado(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.services.feature_completeness")

    log_completeness(
        {"idade": 30.0, "peso": None},
        0.8,
        history_is_sufficient=False,
        history_days=HISTORY_DAYS,
        minimum_history_days=MINIMUM_HISTORY_DAYS,
    )

    assert caplog.records[-1].levelno == logging.INFO


def test_nao_avisa_quando_vetor_esta_completo(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.services.feature_completeness")

    log_completeness(
        {"idade": 30.0, "peso": 70.0},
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

    log_completeness(
        {"idade": 30.0, "peso": None},
        0.5,
        history_is_sufficient=True,
        history_days=HISTORY_DAYS,
        minimum_history_days=MINIMUM_HISTORY_DAYS,
    )

    assert caplog.records[-1].levelno == logging.INFO


def test_minimo_zero_desliga_o_aviso_mesmo_com_vetor_vazio_de_valores(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.services.feature_completeness")

    log_completeness(
        {"idade": None, "peso": None},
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
    valores = {"historico_de_cancer": None, "cpf_hash": 12345.0, "gravidez_ativa": 1.0}

    log_completeness(
        valores,
        0.8,
        history_is_sufficient=True,
        history_days=HISTORY_DAYS,
        minimum_history_days=MINIMUM_HISTORY_DAYS,
    )

    texto = caplog.records[-1].getMessage()
    assert "historico_de_cancer" not in texto
    assert "cpf_hash" not in texto
    assert "gravidez_ativa" not in texto
    assert "12345" not in texto


@pytest.mark.parametrize("valores", [{}, {"idade": 30.0, "peso": None}])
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
