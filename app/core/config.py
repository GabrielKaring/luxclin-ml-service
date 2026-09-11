from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Configuração do serviço, carregada de variáveis de ambiente."""

    model_config = SettingsConfigDict(env_file=".env", env_prefix="ML_", extra="ignore")

    app_name: str = "luxclin-ml-service"
    version: str = "0.1.0"
    environment: str = "local"
    # O serviço nunca fala com o banco transacional do Laravel;
    # os dados chegam pela feature store / API interna.
    feature_store_url: str = "http://localhost:8000/api/internal/feature-store"


@lru_cache
def get_settings() -> Settings:
    return Settings()
