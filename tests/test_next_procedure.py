from typing import Any

import pytest
from pydantic import ValidationError

from app.models.next_procedure import (
    MAX_HORIZON_DAYS,
    ProcedureSequenceSnapshot,
    ProcedureTransition,
)


def transition_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "procedure_id": "proc-2",
        "procedure_name": "Botox",
        "patients_count": 10,
        "band_count": 40,
        "days_p25": 30.0,
        "days_median": 60.0,
        "days_p75": 90.0,
    }
    payload.update(overrides)
    return payload


def snapshot_payload(**overrides: Any) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "tenant_id": "tenant-1",
        "age_band": "18-24",
        "procedure_id": "proc-1",
        "procedure_name": "Peeling",
        "feature_date": "2026-09-01",
        "feature_version": "v1",
        "horizon_days": 180,
        "cohort_size": 50,
        "band_size": 200,
        "next_procedures": [transition_payload()],
    }
    payload.update(overrides)
    return payload


def test_procedure_transition_recusa_percentis_fora_de_ordem() -> None:
    with pytest.raises(ValidationError):
        ProcedureTransition.model_validate(
            transition_payload(days_p25=90.0, days_median=60.0, days_p75=30.0)
        )


def test_procedure_transition_aceita_percentis_iguais() -> None:
    transicao = ProcedureTransition.model_validate(
        transition_payload(days_p25=45.0, days_median=45.0, days_p75=45.0)
    )

    assert transicao.days_p25 == transicao.days_median == transicao.days_p75 == 45.0


def test_procedure_transition_recusa_limite_maximo_de_idade_menor_que_o_minimo() -> None:
    with pytest.raises(ValidationError):
        ProcedureTransition.model_validate(transition_payload(min_age=30, max_age=24))


def test_procedure_transition_aceita_min_age_nulo_como_restricao_nao_declarada() -> None:
    transicao = ProcedureTransition.model_validate(transition_payload())

    assert transicao.min_age is None
    assert transicao.max_age is None


@pytest.mark.parametrize("campo_negativo", ["patients_count", "band_count"])
def test_procedure_transition_recusa_contagem_negativa(campo_negativo: str) -> None:
    with pytest.raises(ValidationError):
        ProcedureTransition.model_validate(transition_payload(**{campo_negativo: -1}))


@pytest.mark.parametrize(
    "campo_ausente",
    ["tenant_id", "procedure_id", "feature_date", "feature_version"],
)
def test_procedure_sequence_snapshot_exige_identidade_completa(campo_ausente: str) -> None:
    payload = snapshot_payload()
    del payload[campo_ausente]

    with pytest.raises(ValidationError) as excinfo:
        ProcedureSequenceSnapshot.model_validate(payload)

    campos_com_erro = {erro["loc"][0] for erro in excinfo.value.errors()}
    assert campo_ausente in campos_com_erro


def test_procedure_sequence_snapshot_aceita_age_band_nulo_para_agregado_geral() -> None:
    snapshot = ProcedureSequenceSnapshot.model_validate(snapshot_payload(age_band=None))

    assert snapshot.age_band is None


@pytest.mark.parametrize("horizon_days", [0, -30])
def test_procedure_sequence_snapshot_recusa_horizon_days_zero_ou_negativo(
    horizon_days: int,
) -> None:
    with pytest.raises(ValidationError):
        ProcedureSequenceSnapshot.model_validate(snapshot_payload(horizon_days=horizon_days))


def test_procedure_sequence_snapshot_recusa_horizon_days_acima_do_teto() -> None:
    with pytest.raises(ValidationError):
        ProcedureSequenceSnapshot.model_validate(
            snapshot_payload(horizon_days=MAX_HORIZON_DAYS + 1)
        )


def test_procedure_sequence_snapshot_aceita_horizon_days_no_teto() -> None:
    snapshot = ProcedureSequenceSnapshot.model_validate(
        snapshot_payload(horizon_days=MAX_HORIZON_DAYS)
    )

    assert snapshot.horizon_days == MAX_HORIZON_DAYS


def test_procedure_sequence_snapshot_recusa_days_p75_maior_que_horizon_days() -> None:
    with pytest.raises(ValidationError):
        ProcedureSequenceSnapshot.model_validate(
            snapshot_payload(
                horizon_days=180,
                next_procedures=[
                    transition_payload(days_p25=170.0, days_median=175.0, days_p75=181.0)
                ],
            )
        )


def test_procedure_sequence_snapshot_aceita_days_p75_igual_a_horizon_days() -> None:
    snapshot = ProcedureSequenceSnapshot.model_validate(
        snapshot_payload(
            horizon_days=180,
            next_procedures=[transition_payload(days_p25=170.0, days_median=175.0, days_p75=180.0)],
        )
    )

    assert snapshot.next_procedures[0].days_p75 == 180.0


def test_procedure_sequence_snapshot_aceita_cohort_size_zero_com_contagens_consistentes() -> None:
    snapshot = ProcedureSequenceSnapshot.model_validate(
        snapshot_payload(cohort_size=0, next_procedures=[transition_payload(patients_count=0)])
    )

    assert snapshot.cohort_size == 0


def test_procedure_sequence_snapshot_aceita_band_size_zero_com_contagens_consistentes() -> None:
    snapshot = ProcedureSequenceSnapshot.model_validate(
        snapshot_payload(
            cohort_size=0,
            band_size=0,
            next_procedures=[transition_payload(patients_count=0, band_count=0)],
        )
    )

    assert snapshot.band_size == 0


def test_procedure_sequence_snapshot_recusa_cohort_size_maior_que_band_size() -> None:
    with pytest.raises(ValidationError):
        ProcedureSequenceSnapshot.model_validate(snapshot_payload(cohort_size=201, band_size=200))


def test_procedure_sequence_snapshot_recusa_patients_count_maior_que_cohort_size() -> None:
    with pytest.raises(ValidationError):
        ProcedureSequenceSnapshot.model_validate(
            snapshot_payload(
                cohort_size=50, next_procedures=[transition_payload(patients_count=51)]
            )
        )


def test_procedure_sequence_snapshot_recusa_band_count_maior_que_band_size() -> None:
    with pytest.raises(ValidationError):
        ProcedureSequenceSnapshot.model_validate(
            snapshot_payload(band_size=200, next_procedures=[transition_payload(band_count=201)])
        )


def test_procedure_sequence_snapshot_aceita_contagens_iguais_aos_seus_limites() -> None:
    snapshot = ProcedureSequenceSnapshot.model_validate(
        snapshot_payload(
            cohort_size=200,
            band_size=200,
            next_procedures=[transition_payload(patients_count=200, band_count=200)],
        )
    )

    assert snapshot.cohort_size == snapshot.band_size == 200
    assert snapshot.next_procedures[0].patients_count == 200
    assert snapshot.next_procedures[0].band_count == 200
