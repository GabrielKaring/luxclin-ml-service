from datetime import date
from typing import Self

from pydantic import BaseModel, Field, model_validator

from app.models.propensity import ClinicalAgeRestriction, PropensityEvidence


class ProcedureTransition(ClinicalAgeRestriction):
    """Quantas pacientes da coorte fizeram Y depois de X, e em quantos dias, como a fonte conta.

    `patients_count` é quem fez X e depois Y dentro do horizonte; `band_count`, quem da faixa fez Y
    depois do primeiro atendimento, na mesma janela. Os dias são percentis do intervalo entre a
    primeira X e a primeira Y seguinte.
    """

    procedure_id: str
    procedure_name: str
    patients_count: int = Field(ge=0)
    band_count: int = Field(ge=0)
    days_p25: float = Field(ge=0)
    days_median: float = Field(ge=0)
    days_p75: float = Field(ge=0)

    @model_validator(mode="after")
    def _reject_unordered_percentiles(self) -> Self:
        """Recusa percentis fora de ordem, que dariam uma janela invertida e passariam como boa."""
        if not self.days_p25 <= self.days_median <= self.days_p75:
            raise ValueError("Os percentis de dias precisam estar em ordem crescente.")
        return self


class ProcedureSequenceSnapshot(BaseModel):
    """O que a fonte devolve para um procedimento X, numa faixa ou no geral, numa data de corte."""

    tenant_id: str
    age_band: str | None
    procedure_id: str
    procedure_name: str
    feature_date: date
    feature_version: str
    horizon_days: int = Field(gt=0)
    cohort_size: int = Field(ge=0)
    band_size: int = Field(ge=0)
    next_procedures: list[ProcedureTransition]

    @model_validator(mode="after")
    def _reject_inconsistent_counts(self) -> Self:
        """Recusa contagem maior que o conjunto de que ela é parte.

        Toda paciente da coorte de X está na base da faixa, e cada contagem de Y é parte do seu
        conjunto. Fonte que manda o contrário daria `confidence` acima de 1 ou `lift` distorcido, e
        o número sairia como se fosse bom.
        """
        if self.cohort_size > self.band_size:
            raise ValueError("cohort_size não pode ser maior que band_size.")
        for transition in self.next_procedures:
            if transition.patients_count > self.cohort_size:
                raise ValueError("patients_count não pode ser maior que cohort_size.")
            if transition.band_count > self.band_size:
                raise ValueError("band_count não pode ser maior que band_size.")
        return self


class NextProcedureRule(BaseModel):
    """Uma sequência X→Y da coorte, com a força dela e a janela típica em dias."""

    procedure_id: str
    procedure_name: str
    support_count: int = Field(ge=0)
    confidence: float = Field(ge=0.0, le=1.0)
    lift: float | None = Field(ge=0.0)
    days_p25: float = Field(ge=0)
    days_median: float = Field(ge=0)
    days_p75: float = Field(ge=0)
    evidence: PropensityEvidence


class ProcedureRules(BaseModel):
    """As sequências que partem de um procedimento numa faixa etária da clínica, ou no geral.

    `cohort_size` é nulo quando a coorte fica abaixo do piso de divulgação: publicar o tamanho
    exato de uma coorte pequena diria quantas pacientes daquela faixa fizeram o procedimento.
    """

    procedure_id: str
    procedure_name: str
    age_band: str | None
    feature_date: date
    feature_version: str
    model_version: str
    horizon_days: int
    cohort_size: int | None
    low_confidence: bool
    rules: list[NextProcedureRule]
