from datetime import date
from typing import Self

from pydantic import BaseModel, Field, model_validator

MAX_CONFIGURABLE_AGE = 100
MAX_PLAUSIBLE_AGE = 120

AGE_PATTERN = r"(0|[1-9]\d{0,2})"
CLOSED_BAND_PATTERN = rf"{AGE_PATTERN}-{AGE_PATTERN}"
OPEN_BAND_PATTERN = rf"{AGE_PATTERN}\+"
AGE_BAND_PATTERN = rf"(?:{CLOSED_BAND_PATTERN}|{OPEN_BAND_PATTERN})"


class AgeBand(BaseModel):
    """Uma faixa etária configurada, com o rótulo que a consulta e a resposta usam."""

    label: str = Field(min_length=1, max_length=16)
    min_age: int = Field(ge=0, le=MAX_CONFIGURABLE_AGE)
    max_age: int | None = Field(default=None, ge=0, le=MAX_CONFIGURABLE_AGE)

    @model_validator(mode="after")
    def _reject_inverted_bounds(self) -> Self:
        """Recusa faixa invertida, que não conteria idade alguma e passaria como boa."""
        if self.max_age is not None and self.max_age < self.min_age:
            raise ValueError("max_age não pode ser menor que min_age.")
        return self


class PropensityEvidence(BaseModel):
    """A base agregada de uma recomendação, em percentual e tamanho de amostra."""

    share_percent: float = Field(ge=0.0, le=100.0)
    sample_size: int = Field(ge=0)
    summary: str = Field(min_length=1)


class ProcedurePropensity(BaseModel):
    """Um procedimento recomendado e o quanto ele é provável para quem está sendo avaliado."""

    procedure_id: str
    procedure_name: str
    propensity_score: float = Field(ge=0.0, le=1.0)
    evidence: PropensityEvidence


class PatientPropensity(BaseModel):
    """O ranking servido para um paciente, com os três eixos de identidade do resultado."""

    client_id: str
    feature_date: date
    feature_version: str
    model_version: str
    age_band: str | None
    missing_age: bool
    below_minimum_age: bool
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


class ClinicalAgeRestriction(BaseModel):
    """As idades em que um procedimento do catálogo pode ser recomendado.

    A semântica é a do cadastro do Laravel: `min_age` nulo é restrição não declarada, e `max_age`
    nulo com `min_age` preenchido é mínima sem teto.
    """

    min_age: int | None = Field(default=None, ge=0)
    max_age: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _reject_inverted_bounds(self) -> Self:
        """Recusa restrição invertida, que não permitiria idade alguma e passaria como boa."""
        if self.min_age is not None and self.max_age is not None and self.max_age < self.min_age:
            raise ValueError("max_age não pode ser menor que min_age.")
        return self


class ProcedureShare(ClinicalAgeRestriction):
    """A fração dos pacientes de uma faixa que realizou o procedimento na clínica."""

    procedure_id: str
    procedure_name: str
    share: float = Field(ge=0.0, le=1.0)


class AgeBandPropensitySnapshot(BaseModel):
    """O que a fonte devolve para uma clínica numa data de corte, com ou sem recorte etário."""

    tenant_id: str
    age_band: str | None
    feature_date: date
    feature_version: str
    sample_size: int = Field(ge=0)
    procedures: list[ProcedureShare]
