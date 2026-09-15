from datetime import date

from pydantic import BaseModel, Field

FeatureValues = dict[str, float | None]


class FeatureSnapshot(BaseModel):
    """O que a feature store devolve para um cliente numa data de corte."""

    tenant_id: str
    client_id: str
    feature_date: date
    feature_version: str
    history_days: int = Field(ge=0)
    values: FeatureValues


class FeatureVector(BaseModel):
    """O vetor de features servido pela rota interna."""

    client_id: str
    feature_date: date
    feature_version: str
    insufficient_data: bool
    values: FeatureValues
