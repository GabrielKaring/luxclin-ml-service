from datetime import date
from typing import Annotated, Literal, Self

from pydantic import BaseModel, Field, model_validator

from app.models.features import FeatureValues
from app.models.next_procedure import MAX_HORIZON_DAYS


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
    horizon_days: int = Field(gt=0, le=MAX_HORIZON_DAYS)
    suppressed: bool
    units: list[EvaluationUnit]

    @model_validator(mode="after")
    def _reject_units_when_suppressed(self) -> Self:
        """Recusa unidades numa resposta suprimida, que o piso de privacidade manda vir vazia."""
        if self.suppressed and self.units:
            raise ValueError("Resposta suprimida não pode trazer unidades.")
        return self


ClinicStatus = Literal["sem_unidade", "suprimida", "sem_avaliacao", "avaliavel"]
GateStatus = Literal["aprovado", "reprovado", "nao_avaliado"]
ModelName = Literal["rule-0.3", "trained"]


class ComparedModel(BaseModel):
    """O hit@3 de um modelo de comparação nas mesmas unidades do modelo medido."""

    name: ModelName
    model_version: str
    hits: int = Field(ge=0)
    hit_rate: float | None
    ratio: float | None
    low_confidence: int = Field(ge=0)


class UnfilteredHits(BaseModel):
    """O hit@3 do treinado pela ordem dele, antes do filtro do par divulgável: só leitura.

    `hits` é nulo na clínica sem artefato, que o treinado serve pela regra.
    """

    hits: int | None = Field(ge=0)
    hit_rate: float | None


class BandHits(BaseModel):
    """O hit@3 das unidades de uma faixa etária, ou das sem faixa, de cada lado."""

    label: str
    evaluated_units: int = Field(ge=0)
    model_hits: int = Field(ge=0)
    compared_hits: list[Annotated[int, Field(ge=0)]]
    baseline_hits: int = Field(ge=0)


class ClinicEvaluation(BaseModel):
    """O hit@3 de uma clínica em T, do modelo e do baseline, só com contagens e taxas.

    O modelo é o medido; `compared` traz os de comparação, na ordem pedida, e `rule_ratio` é a razão
    do modelo sobre a regra v0.3 nas mesmas unidades.
    """

    tenant_id: str
    feature_date: date
    feature_version: str
    horizon_days: int
    model_version: str
    baseline_model_version: str
    status: ClinicStatus
    evaluated_units: int = Field(ge=0)
    excluded_without_last_procedure: int = Field(ge=0)
    model_hits: int = Field(ge=0)
    baseline_hits: int = Field(ge=0)
    model_hit_rate: float | None
    baseline_hit_rate: float | None
    model_low_confidence: int = Field(ge=0)
    baseline_low_confidence: int = Field(ge=0)
    ratio: float | None
    compared: list[ComparedModel] = Field(default_factory=list)
    rule_ratio: float | None = None
    unfiltered_trained: UnfilteredHits | None = None
    bands: list[BandHits] = Field(default_factory=list)


class GateResult(BaseModel):
    """O percentil 10 da razão entre as clínicas avaliáveis, e as que ficaram abaixo."""

    status: GateStatus
    threshold: float
    evaluable_clinics: int = Field(ge=0)
    p10: float | None
    below_threshold: list[str]
    below_baseline: list[str]


class RuleParityResult(BaseModel):
    """O percentil 10 da razão do modelo sobre a regra v0.3 entre as clínicas avaliáveis."""

    status: GateStatus
    threshold: float
    evaluable_clinics: int = Field(ge=0)
    p10: float | None
    below_threshold: list[str]
    applicable: bool = True
