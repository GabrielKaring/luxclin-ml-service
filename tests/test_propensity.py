from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from app.models.propensity import (
    AgeBand,
    AgeBandPropensity,
    AgeBandPropensitySnapshot,
    PatientPropensity,
    ProcedurePropensity,
    ProcedureShare,
)


def age_band_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {"label": "18-24", "min_age": 18, "max_age": 24}
    payload.update(overrides)
    return payload


def patient_propensity_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "client_id": "cliente-1",
        "feature_date": "2026-09-01",
        "feature_version": "v1",
        "model_version": "v1",
        "age_band": "18-24",
        "missing_age": False,
        "below_minimum_age": False,
        "low_confidence": False,
        "recommendations": [],
    }
    payload.update(overrides)
    return payload


def evidence_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "share_percent": 50.0,
        "sample_size": 30,
        "summary": "50.0% das 30 pacientes de 18-24 anos nesta clínica realizaram Peeling.",
    }
    payload.update(overrides)
    return payload


def age_band_propensity_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "age_band": "18-24",
        "feature_date": "2026-09-01",
        "feature_version": "v1",
        "model_version": "v1",
        "low_confidence": False,
        "recommendations": [],
    }
    payload.update(overrides)
    return payload


def test_age_band_recusa_limite_maximo_menor_que_o_minimo() -> None:
    with pytest.raises(ValidationError):
        AgeBand.model_validate(age_band_payload(min_age=30, max_age=24))


def test_age_band_aceita_limite_maximo_igual_ao_minimo() -> None:
    faixa = AgeBand.model_validate(age_band_payload(min_age=24, max_age=24))

    assert faixa.max_age == 24


def test_age_band_aceita_faixa_aberta_sem_limite_maximo() -> None:
    faixa = AgeBand.model_validate(age_band_payload(label="65+", min_age=65, max_age=None))

    assert faixa.max_age is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"label": ""},
        {"label": "a" * 17},
        {"min_age": -1},
        {"min_age": 151},
    ],
)
def test_age_band_recusa_valores_fora_dos_limites(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        AgeBand.model_validate(age_band_payload(**overrides))


@pytest.mark.parametrize("propensity_score", [0.0, 1.0])
def test_procedure_propensity_aceita_score_nos_limites(propensity_score: float) -> None:
    procedimento = ProcedurePropensity.model_validate(
        {
            "procedure_id": "proc-1",
            "procedure_name": "Peeling",
            "propensity_score": propensity_score,
            "evidence": evidence_payload(),
        }
    )

    assert procedimento.propensity_score == propensity_score


@pytest.mark.parametrize("propensity_score", [-0.1, 1.1])
def test_procedure_propensity_recusa_score_fora_dos_limites(propensity_score: float) -> None:
    with pytest.raises(ValidationError):
        ProcedurePropensity.model_validate(
            {
                "procedure_id": "proc-1",
                "procedure_name": "Peeling",
                "propensity_score": propensity_score,
                "evidence": evidence_payload(),
            }
        )


def test_procedure_propensity_exige_evidencia() -> None:
    with pytest.raises(ValidationError) as excinfo:
        ProcedurePropensity.model_validate(
            {"procedure_id": "proc-1", "procedure_name": "Peeling", "propensity_score": 0.5}
        )

    campos_com_erro = {erro["loc"][0] for erro in excinfo.value.errors()}
    assert "evidence" in campos_com_erro


@pytest.mark.parametrize(
    "overrides", [{"share_percent": -0.1}, {"share_percent": 100.1}, {"sample_size": -1}]
)
def test_propensity_evidence_recusa_valores_fora_dos_limites(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ProcedurePropensity.model_validate(
            {
                "procedure_id": "proc-1",
                "procedure_name": "Peeling",
                "propensity_score": 0.5,
                "evidence": evidence_payload(**overrides),
            }
        )


@pytest.mark.parametrize("campo_ausente", ["model_version", "feature_version", "feature_date"])
def test_patient_propensity_exige_os_tres_eixos_de_identidade(campo_ausente: str) -> None:
    payload = patient_propensity_payload()
    del payload[campo_ausente]

    with pytest.raises(ValidationError) as excinfo:
        PatientPropensity.model_validate(payload)

    campos_com_erro = {erro["loc"][0] for erro in excinfo.value.errors()}
    assert campo_ausente in campos_com_erro


@pytest.mark.parametrize(
    "campo_ausente", ["missing_age", "below_minimum_age", "low_confidence", "recommendations"]
)
def test_patient_propensity_nao_tem_default_para_as_flags_de_decisao(campo_ausente: str) -> None:
    payload = patient_propensity_payload()
    del payload[campo_ausente]

    with pytest.raises(ValidationError) as excinfo:
        PatientPropensity.model_validate(payload)

    campos_com_erro = {erro["loc"][0] for erro in excinfo.value.errors()}
    assert campo_ausente in campos_com_erro


def test_patient_propensity_aceita_age_band_nulo_para_paciente_sem_idade() -> None:
    paciente = PatientPropensity.model_validate(
        patient_propensity_payload(age_band=None, missing_age=True)
    )

    assert paciente.age_band is None
    assert paciente.missing_age is True


def test_patient_propensity_converte_feature_date_para_date() -> None:
    paciente = PatientPropensity.model_validate(patient_propensity_payload())

    assert paciente.feature_date == date(2026, 9, 1)


@pytest.mark.parametrize("campo_ausente", ["model_version", "feature_version", "feature_date"])
def test_age_band_propensity_exige_os_tres_eixos_de_identidade(campo_ausente: str) -> None:
    payload = age_band_propensity_payload()
    del payload[campo_ausente]

    with pytest.raises(ValidationError) as excinfo:
        AgeBandPropensity.model_validate(payload)

    campos_com_erro = {erro["loc"][0] for erro in excinfo.value.errors()}
    assert campo_ausente in campos_com_erro


@pytest.mark.parametrize("campo_ausente", ["low_confidence", "recommendations"])
def test_age_band_propensity_nao_tem_default_para_as_flags_de_decisao(campo_ausente: str) -> None:
    payload = age_band_propensity_payload()
    del payload[campo_ausente]

    with pytest.raises(ValidationError) as excinfo:
        AgeBandPropensity.model_validate(payload)

    campos_com_erro = {erro["loc"][0] for erro in excinfo.value.errors()}
    assert campo_ausente in campos_com_erro


def test_age_band_propensity_recusa_age_band_nulo() -> None:
    with pytest.raises(ValidationError):
        AgeBandPropensity.model_validate(age_band_propensity_payload(age_band=None))


def age_band_propensity_snapshot_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "tenant_id": "tenant-1",
        "age_band": "18-24",
        "feature_date": "2026-09-01",
        "feature_version": "v1",
        "sample_size": 42,
        "procedures": [
            {"procedure_id": "proc-1", "procedure_name": "Peeling", "share": 0.5},
        ],
    }
    payload.update(overrides)
    return payload


@pytest.mark.parametrize("share", [0.0, 1.0])
def test_procedure_share_aceita_share_nos_limites(share: float) -> None:
    procedimento = ProcedureShare.model_validate(
        {"procedure_id": "proc-1", "procedure_name": "Peeling", "share": share}
    )

    assert procedimento.share == share


@pytest.mark.parametrize("share", [-0.1, 1.1])
def test_procedure_share_recusa_share_fora_dos_limites(share: float) -> None:
    with pytest.raises(ValidationError):
        ProcedureShare.model_validate(
            {"procedure_id": "proc-1", "procedure_name": "Peeling", "share": share}
        )


def test_procedure_share_recusa_limite_maximo_de_idade_menor_que_o_minimo() -> None:
    with pytest.raises(ValidationError):
        ProcedureShare.model_validate(
            {
                "procedure_id": "proc-1",
                "procedure_name": "Peeling",
                "share": 0.5,
                "min_age": 30,
                "max_age": 24,
            }
        )


def test_procedure_share_aceita_min_age_nulo_como_restricao_nao_declarada() -> None:
    procedimento = ProcedureShare.model_validate(
        {"procedure_id": "proc-1", "procedure_name": "Peeling", "share": 0.5}
    )

    assert procedimento.min_age is None
    assert procedimento.max_age is None


@pytest.mark.parametrize(
    "campo_ausente", ["tenant_id", "age_band", "feature_date", "feature_version"]
)
def test_age_band_propensity_snapshot_exige_identidade_completa(campo_ausente: str) -> None:
    payload = age_band_propensity_snapshot_payload()
    del payload[campo_ausente]

    with pytest.raises(ValidationError) as excinfo:
        AgeBandPropensitySnapshot.model_validate(payload)

    campos_com_erro = {erro["loc"][0] for erro in excinfo.value.errors()}
    assert campo_ausente in campos_com_erro


def test_age_band_propensity_snapshot_recusa_sample_size_negativo() -> None:
    with pytest.raises(ValidationError):
        AgeBandPropensitySnapshot.model_validate(
            age_band_propensity_snapshot_payload(sample_size=-1)
        )


def test_age_band_propensity_snapshot_aceita_sample_size_zero() -> None:
    snapshot = AgeBandPropensitySnapshot.model_validate(
        age_band_propensity_snapshot_payload(sample_size=0)
    )

    assert snapshot.sample_size == 0
