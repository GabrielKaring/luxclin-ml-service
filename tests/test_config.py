from collections.abc import Iterator

import pytest
from pydantic import ValidationError

from app.core.config import DEFAULT_AGE_BANDS, Settings, get_settings


@pytest.fixture(autouse=True)
def cache_de_settings_isolado() -> Iterator[None]:
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_usa_padroes_quando_variaveis_ausentes_do_ambiente(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ML_FEATURE_STORE_TIMEOUT_SECONDS", raising=False)
    monkeypatch.delenv("ML_FEATURE_MIN_HISTORY_DAYS", raising=False)

    settings = Settings(_env_file=None)

    assert settings.feature_store_timeout_seconds == 5.0
    assert settings.feature_min_history_days == 90


def test_get_settings_le_valores_validos_do_ambiente_apos_limpar_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ML_FEATURE_STORE_TIMEOUT_SECONDS", "12.5")
    monkeypatch.setenv("ML_FEATURE_MIN_HISTORY_DAYS", "30")
    get_settings.cache_clear()

    settings = get_settings()

    assert settings.feature_store_timeout_seconds == 12.5
    assert isinstance(settings.feature_store_timeout_seconds, float)
    assert settings.feature_min_history_days == 30
    assert isinstance(settings.feature_min_history_days, int)


@pytest.mark.parametrize(
    "variavel",
    ["ML_FEATURE_STORE_TIMEOUT_SECONDS", "ML_FEATURE_MIN_HISTORY_DAYS"],
)
@pytest.mark.parametrize("valor_invalido", ["0", "-1"])
def test_rejeita_zero_e_negativo_na_construcao(
    monkeypatch: pytest.MonkeyPatch, variavel: str, valor_invalido: str
) -> None:
    monkeypatch.setenv(variavel, valor_invalido)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


@pytest.mark.parametrize(
    "variavel",
    ["ML_FEATURE_STORE_TIMEOUT_SECONDS", "ML_FEATURE_MIN_HISTORY_DAYS"],
)
def test_rejeita_valor_nao_numerico_na_construcao(
    monkeypatch: pytest.MonkeyPatch, variavel: str
) -> None:
    monkeypatch.setenv(variavel, "abc")

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


@pytest.mark.parametrize("valor_valido", ["0", "1", "0.5"])
def test_aceita_feature_min_completeness_nos_limites_do_intervalo(
    monkeypatch: pytest.MonkeyPatch, valor_valido: str
) -> None:
    monkeypatch.setenv("ML_FEATURE_MIN_COMPLETENESS", valor_valido)

    settings = Settings(_env_file=None)

    assert settings.feature_min_completeness == float(valor_valido)


@pytest.mark.parametrize("valor_invalido", ["-0.1", "1.1"])
def test_rejeita_feature_min_completeness_fora_do_intervalo(
    monkeypatch: pytest.MonkeyPatch, valor_invalido: str
) -> None:
    monkeypatch.setenv("ML_FEATURE_MIN_COMPLETENESS", valor_invalido)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_usa_padrao_de_suporte_minimo_do_proximo_procedimento_quando_variavel_ausente(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ML_NEXT_PROCEDURE_MIN_SUPPORT", raising=False)

    settings = Settings(_env_file=None)

    assert settings.next_procedure_min_support == 20


@pytest.mark.parametrize("valor_invalido", ["0", "-1"])
def test_rejeita_suporte_minimo_do_proximo_procedimento_zero_ou_negativo(
    monkeypatch: pytest.MonkeyPatch, valor_invalido: str
) -> None:
    monkeypatch.setenv("ML_NEXT_PROCEDURE_MIN_SUPPORT", valor_invalido)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_usa_as_seis_faixas_padrao_na_ordem_declarada_quando_variavel_ausente(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ML_AGE_BANDS", raising=False)

    settings = Settings(_env_file=None)

    assert [band.label for band in settings.age_bands] == [
        "18-24",
        "25-34",
        "35-44",
        "45-54",
        "55-64",
        "65+",
    ]
    assert settings.age_bands[-1].max_age is None


def test_le_faixas_etarias_da_variavel_de_ambiente_tolerando_espaco(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ML_AGE_BANDS", "18-24, 25-34 ,35+")

    settings = Settings(_env_file=None)

    assert [band.label for band in settings.age_bands] == ["18-24", "25-34", "35+"]
    assert settings.age_bands[0].min_age == 18
    assert settings.age_bands[0].max_age == 24
    assert settings.age_bands[-1].max_age is None


def test_aceita_faixa_aberta_unica_cobrindo_desde_zero(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ML_AGE_BANDS", "0-17,18+")

    settings = Settings(_env_file=None)

    assert [band.label for band in settings.age_bands] == ["0-17", "18+"]


@pytest.mark.parametrize(
    "valor_invalido",
    ["018-024", "1000-2000", "abc"],
)
def test_rejeita_faixa_etaria_fora_do_formato_esperado(
    monkeypatch: pytest.MonkeyPatch, valor_invalido: str
) -> None:
    monkeypatch.setenv("ML_AGE_BANDS", valor_invalido)

    with pytest.raises(ValidationError, match="fora do formato esperado"):
        Settings(_env_file=None)


def test_rejeita_variavel_de_faixas_etarias_vazia_por_nao_sobrar_faixa_alguma(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ML_AGE_BANDS", "")

    with pytest.raises(ValidationError, match="at least 1 item"):
        Settings(_env_file=None)


def test_rejeita_buraco_entre_faixas_etarias_vizinhas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ML_AGE_BANDS", "18-24,30-40")

    with pytest.raises(ValidationError, match="não são contíguas"):
        Settings(_env_file=None)


def test_rejeita_sobreposicao_entre_faixas_etarias_vizinhas(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ML_AGE_BANDS", "18-24,20-30")

    with pytest.raises(ValidationError, match="não são contíguas"):
        Settings(_env_file=None)


def test_rejeita_faixa_aberta_que_nao_seja_a_ultima(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ML_AGE_BANDS", "65+,18-24")

    with pytest.raises(ValidationError, match="Só a última faixa"):
        Settings(_env_file=None)


@pytest.mark.parametrize("valor_invalido", ["101+", "999+"])
def test_rejeita_faixa_etaria_alem_do_limite_configuravel(
    monkeypatch: pytest.MonkeyPatch, valor_invalido: str
) -> None:
    monkeypatch.setenv("ML_AGE_BANDS", valor_invalido)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_aceita_faixa_etaria_exatamente_no_limite_configuravel(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ML_AGE_BANDS", "0-99,100+")

    settings = Settings(_env_file=None)

    assert settings.age_bands[-1].min_age == 100
    assert settings.age_bands[-1].max_age is None


def test_variavel_de_ambiente_para_faixas_etarias_reproduz_o_default_declarado(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ML_AGE_BANDS", DEFAULT_AGE_BANDS)

    settings = Settings(_env_file=None)

    assert [band.label for band in settings.age_bands] == DEFAULT_AGE_BANDS.split(",")


@pytest.mark.parametrize("valor_invalido", ["-0.1", "1.5"])
def test_rejeita_traces_sample_rate_fora_do_intervalo(
    monkeypatch: pytest.MonkeyPatch, valor_invalido: str
) -> None:
    monkeypatch.setenv("ML_TRACES_SAMPLE_RATE", valor_invalido)

    with pytest.raises(ValidationError):
        Settings(_env_file=None)
