import re
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from app.models.propensity import (
    CLOSED_BAND_PATTERN,
    MAX_CONFIGURABLE_AGE,
    OPEN_BAND_PATTERN,
    AgeBand,
)

DEFAULT_AGE_BANDS = "18-24,25-34,35-44,45-54,55-64,65+"

_CLOSED_BAND = re.compile(CLOSED_BAND_PATTERN)
_OPEN_BAND = re.compile(OPEN_BAND_PATTERN)


class Settings(BaseSettings):
    """Configuração do serviço, carregada de variáveis de ambiente."""

    model_config = SettingsConfigDict(env_file=".env", env_prefix="ML_", extra="ignore")

    app_name: str = "luxclin-ml-service"
    version: str = "0.1.0"
    environment: str = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    # Vazio desliga o Sentry: sem DSN, nenhum evento sai do processo.
    sentry_dsn: str = ""
    # Vazio deixa a release com a detecção do próprio SDK.
    release: str = ""
    traces_sample_rate: float = Field(default=0.2, ge=0, le=1)
    # O serviço nunca fala com o banco transacional do Laravel;
    # os dados chegam pela feature store / API interna.
    feature_store_url: str = "http://localhost:8000/api/internal/feature-store"
    # Sem teto de espera, uma feature store lenta segura o worker e derruba o serviço inteiro.
    feature_store_timeout_seconds: float = Field(default=5.0, gt=0)
    feature_min_history_days: int = Field(default=90, gt=0)
    feature_min_completeness: float = Field(default=0.8, ge=0, le=1)
    feature_store_token: str = ""
    # Sem padrão de propósito: token com valor default vira token em produção.
    # Aceita mais de um valor para que a troca do segredo seja feita em duas etapas,
    # com o token novo publicado ao lado do antigo antes de o antigo sair.
    service_token: Annotated[list[str], NoDecode] = Field(default_factory=list)
    propensity_min_sample: int = Field(default=30, gt=0)
    propensity_min_age: int = Field(default=18, ge=0, le=MAX_CONFIGURABLE_AGE)
    propensity_min_disclosure_sample: int = Field(default=10, gt=0)
    # Desligado até o catálogo ter a restrição por idade declarada: ligado antes, todo procedimento
    # sem `min_age` sai da lista, pela regra 3 do ADR 0017.
    propensity_clinical_filter_enabled: bool = False
    next_procedure_min_support: int = Field(default=20, gt=0)
    # A regra v0.3 até a medição aprovar o modelo treinado (ADR 0025, item 7).
    next_procedure_served_model: Literal["rule", "trained"] = "rule"
    next_procedure_model_dir: Path = Path("artifacts/next-procedure")
    age_bands: Annotated[list[AgeBand], NoDecode] = Field(
        default_factory=lambda: parse_age_bands(DEFAULT_AGE_BANDS), min_length=1
    )

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_level(cls, value: object) -> object:
        """Aceita o nível em qualquer caixa: `info` e `INFO` são o mesmo nível."""
        return value.upper() if isinstance(value, str) else value

    @field_validator("service_token", mode="before")
    @classmethod
    def _split_service_tokens(cls, value: object) -> object:
        """Lê os tokens aceitos da variável, que chega como uma linha separada por vírgula."""
        return value.split(",") if isinstance(value, str) else value

    @field_validator("service_token", mode="after")
    @classmethod
    def _drop_blank_service_tokens(cls, value: list[str]) -> list[str]:
        """Descarta token em branco, venha a lista da variável ou do construtor.

        Uma lista só de brancos não deixa nenhum token utilizável, e o resultado vazio é o mesmo
        de nunca ter configurado a variável: a rota protegida nega a chamada.
        """
        return [token.strip() for token in value if token.strip()]

    @field_validator("age_bands", mode="before")
    @classmethod
    def _split_age_bands(cls, value: object) -> object:
        """Lê as faixas da variável de ambiente, que chega como uma linha de rótulos."""
        return parse_age_bands(value) if isinstance(value, str) else value

    @model_validator(mode="after")
    def _require_contiguous_bands(self) -> Self:
        """Recusa buraco e sobreposição entre faixas vizinhas, que deixariam idade sem faixa."""
        for previous, current in zip(self.age_bands, self.age_bands[1:], strict=False):
            if previous.max_age is None:
                raise ValueError("Só a última faixa etária pode ser aberta.")
            if current.min_age != previous.max_age + 1:
                raise ValueError(f"As faixas {previous.label} e {current.label} não são contíguas.")
        return self


def parse_age_bands(raw: str) -> list[AgeBand]:
    """Converte `18-24,25-34,35+` nas faixas correspondentes, preservando a ordem declarada."""
    return [_parse_age_band(label.strip()) for label in raw.split(",") if label.strip()]


def _parse_age_band(label: str) -> AgeBand:
    """Lê um rótulo só, fechado (`25-34`) ou aberto (`65+`), recusando zero à esquerda."""
    closed = _CLOSED_BAND.fullmatch(label)
    if closed:
        return AgeBand(label=label, min_age=int(closed[1]), max_age=int(closed[2]))
    open_ended = _OPEN_BAND.fullmatch(label)
    if open_ended:
        return AgeBand(label=label, min_age=int(open_ended[1]), max_age=None)
    raise ValueError(f"Faixa etária fora do formato esperado: {label}.")


@lru_cache
def get_settings() -> Settings:
    return Settings()
