from datetime import date

from pydantic import BaseModel, Field

from app.models.features import FeatureValues


class EvaluationUnit(BaseModel):
    """Uma paciente vista em T, sem identificação: o vetor em T e o que ela fez depois."""

    unit_id: str
    history_days: int = Field(ge=0)
    values: FeatureValues
    outcome_procedure_ids: list[str] = Field(min_length=1)


class EvaluationUnitsSnapshot(BaseModel):
    """O que a feature store devolve como unidades de avaliação de uma clínica em T."""

    tenant_id: str
    feature_date: date
    feature_version: str
    horizon_days: int = Field(gt=0)
    suppressed: bool
    units: list[EvaluationUnit]
