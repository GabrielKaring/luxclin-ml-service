from datetime import date
from typing import Self

from pydantic import BaseModel, Field, model_validator


class AgeBand(BaseModel):
    """Uma faixa etária configurada, com o rótulo que a consulta e a resposta usam."""

    label: str = Field(min_length=1, max_length=16)
    min_age: int = Field(ge=0, le=150)
    max_age: int | None = Field(default=None, ge=0, le=150)

    @model_validator(mode="after")
    def _reject_inverted_bounds(self) -> Self:
        """Recusa faixa invertida, que não conteria idade alguma e passaria como boa."""
        if self.max_age is not None and self.max_age < self.min_age:
            raise ValueError("max_age não pode ser menor que min_age.")
        return self


class ProcedurePropensity(BaseModel):
    """Um procedimento recomendado e o quanto ele é provável para quem está sendo avaliado."""

    procedure_id: str
    procedure_name: str
    propensity_score: float = Field(ge=0.0, le=1.0)


class PatientPropensity(BaseModel):
    """O ranking servido para um paciente, com os três eixos de identidade do resultado."""

    client_id: str
    feature_date: date
    feature_version: str
    model_version: str
    age_band: str | None
    missing_age: bool
    low_confidence: bool
    recommendations: list[ProcedurePropensity]


class AgeBandPropensity(BaseModel):
    """O ranking agregado de uma faixa etária na clínica, sem recorte por paciente."""

    age_band: str
    feature_date: date
    feature_version: str
    model_version: str
    low_confidence: bool
    recommendations: list[ProcedurePropensity]
