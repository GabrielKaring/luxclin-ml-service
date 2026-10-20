from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from app.models.features import FeatureSnapshot, FeatureVector


def test_feature_vector_exige_insufficient_data_e_values() -> None:
    payload: dict[str, Any] = {
        "client_id": "cliente-1",
        "feature_date": "2026-09-01",
        "feature_version": "v1",
    }

    with pytest.raises(ValidationError) as excinfo:
        FeatureVector.model_validate(payload)

    campos_com_erro = {erro["loc"][0] for erro in excinfo.value.errors()}
    assert {"insufficient_data", "values"} <= campos_com_erro


def test_feature_snapshot_exige_tenant_id_e_client_id() -> None:
    payload: dict[str, Any] = {
        "feature_date": "2026-09-01",
        "feature_version": "v1",
        "history_days": 10,
        "values": {},
    }

    with pytest.raises(ValidationError) as excinfo:
        FeatureSnapshot.model_validate(payload)

    campos_com_erro = {erro["loc"][0] for erro in excinfo.value.errors()}
    assert {"tenant_id", "client_id"} <= campos_com_erro


def test_feature_snapshot_rejeita_history_days_negativo() -> None:
    payload: dict[str, Any] = {
        "tenant_id": "tenant-1",
        "client_id": "cliente-1",
        "feature_date": "2026-09-01",
        "feature_version": "v1",
        "history_days": -1,
        "values": {},
    }

    with pytest.raises(ValidationError):
        FeatureSnapshot.model_validate(payload)


def test_feature_snapshot_aceita_history_days_zero() -> None:
    payload: dict[str, Any] = {
        "tenant_id": "tenant-1",
        "client_id": "cliente-1",
        "feature_date": "2026-09-01",
        "feature_version": "v1",
        "history_days": 0,
        "values": {},
    }

    snapshot = FeatureSnapshot.model_validate(payload)

    assert snapshot.history_days == 0


def test_feature_snapshot_converte_string_iso_em_date() -> None:
    payload: dict[str, Any] = {
        "tenant_id": "tenant-1",
        "client_id": "cliente-1",
        "feature_date": "2026-09-01",
        "feature_version": "v1",
        "history_days": 10,
        "values": {},
    }

    snapshot = FeatureSnapshot.model_validate(payload)

    assert snapshot.feature_date == date(2026, 9, 1)


def test_feature_snapshot_aceita_none_como_valor_de_feature() -> None:
    payload: dict[str, Any] = {
        "tenant_id": "tenant-1",
        "client_id": "cliente-1",
        "feature_date": "2026-09-01",
        "feature_version": "v1",
        "history_days": 10,
        "values": {"idade": None, "ticket_medio": 120.5},
    }

    snapshot = FeatureSnapshot.model_validate(payload)

    assert snapshot.values["idade"] is None


def test_feature_snapshot_rejeita_valor_nao_numerico_em_values() -> None:
    payload: dict[str, Any] = {
        "tenant_id": "tenant-1",
        "client_id": "cliente-1",
        "feature_date": "2026-09-01",
        "feature_version": "v1",
        "history_days": 10,
        "values": {"idade": "trinta"},
    }

    with pytest.raises(ValidationError):
        FeatureSnapshot.model_validate(payload)


def test_feature_vector_representa_cold_start_com_values_vazio() -> None:
    payload: dict[str, Any] = {
        "client_id": "cliente-1",
        "feature_date": "2026-09-01",
        "feature_version": "v1",
        "insufficient_data": True,
        "values": {},
    }

    vector = FeatureVector.model_validate(payload)

    assert vector.insufficient_data is True
    assert vector.values == {}


def test_feature_snapshot_ignora_campo_extra_da_feature_store() -> None:
    payload: dict[str, Any] = {
        "tenant_id": "tenant-1",
        "client_id": "cliente-1",
        "feature_date": "2026-09-01",
        "feature_version": "v1",
        "history_days": 10,
        "values": {},
        "campo_novo_da_fonte": "qualquer-coisa",
    }

    snapshot = FeatureSnapshot.model_validate(payload)

    assert not hasattr(snapshot, "campo_novo_da_fonte")
