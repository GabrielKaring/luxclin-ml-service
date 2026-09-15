from collections.abc import Iterator

import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings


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
