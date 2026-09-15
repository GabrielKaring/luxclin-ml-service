from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuração do serviço, carregada de variáveis de ambiente."""

    model_config = SettingsConfigDict(env_file=".env", env_prefix="ML_", extra="ignore")

    app_name: str = "luxclin-ml-service"
    version: str = "0.1.0"
    environment: str = "local"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    # O serviço nunca fala com o banco transacional do Laravel;
    # os dados chegam pela feature store / API interna.
    feature_store_url: str = "http://localhost:8000/api/internal/feature-store"
    # Sem teto de espera, uma feature store lenta segura o worker e derruba o serviço inteiro.
    feature_store_timeout_seconds: float = Field(default=5.0, gt=0)
    feature_min_history_days: int = Field(default=90, gt=0)
    feature_min_completeness: float = Field(default=0.8, ge=0, le=1)
    feature_store_token: str = ""
    # Sem padrão de propósito: token com valor default vira token em produção.
    service_token: str = ""

    @field_validator("log_level", mode="before")
    @classmethod
    def _normalize_level(cls, value: object) -> object:
        """Aceita o nível em qualquer caixa: `info` e `INFO` são o mesmo nível."""
        return value.upper() if isinstance(value, str) else value


@lru_cache
def get_settings() -> Settings:
    return Settings()
