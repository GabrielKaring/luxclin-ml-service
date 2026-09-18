import logging
from datetime import date
from typing import Protocol

from app.core.config import Settings
from app.models.features import FeatureSnapshot, FeatureVector
from app.services.feature_completeness import log_completeness

logger = logging.getLogger(__name__)


class FutureFeatureDateError(ValueError):
    """Pediram o vetor de uma data que ainda não aconteceu."""


class FeatureDateNotHonoredError(RuntimeError):
    """A fonte devolveu um snapshot posterior à data de corte pedida."""


class SnapshotIdentityMismatchError(RuntimeError):
    """A fonte devolveu o snapshot de outra clínica ou de outra pessoa."""


class FeatureSource(Protocol):
    """O que esta camada precisa de uma fonte de features, e nada além disso."""

    async def fetch_snapshot(
        self, *, tenant_id: str, client_id: str, feature_date: date | None
    ) -> FeatureSnapshot: ...


async def get_feature_vector(
    source: FeatureSource,
    settings: Settings,
    tenant_id: str,
    client_id: str,
    feature_date: date | None = None,
) -> FeatureVector:
    """Monta o vetor vigente de um cliente, ou declara que não há base para ele."""
    reject_future_date(feature_date)
    snapshot = await source.fetch_snapshot(
        tenant_id=tenant_id, client_id=client_id, feature_date=feature_date
    )
    require_matching_identity(snapshot, tenant_id=tenant_id, client_id=client_id)
    require_honored_date(snapshot.feature_date, feature_date)
    has_enough_history = snapshot.history_days >= settings.feature_min_history_days
    log_completeness(
        snapshot.values,
        settings.feature_min_completeness,
        history_is_sufficient=has_enough_history,
        history_days=snapshot.history_days,
        minimum_history_days=settings.feature_min_history_days,
    )
    return FeatureVector(
        client_id=snapshot.client_id,
        feature_date=snapshot.feature_date,
        feature_version=snapshot.feature_version,
        insufficient_data=not has_enough_history,
        values=snapshot.values if has_enough_history else {},
    )


def reject_future_date(feature_date: date | None) -> None:
    """Recusa data posterior a hoje, sendo "hoje" o dia do relógio do processo."""
    if feature_date is not None and feature_date > date.today():
        raise FutureFeatureDateError("feature_date não pode ser posterior a hoje.")


def require_matching_identity(snapshot: FeatureSnapshot, *, tenant_id: str, client_id: str) -> None:
    """Confere que o snapshot recebido é da clínica e da pessoa que foram pedidas."""
    _reject_if_diverged(
        [
            field
            for field, requested, received in (
                ("tenant_id", tenant_id, snapshot.tenant_id),
                ("client_id", client_id, snapshot.client_id),
            )
            if requested != received
        ]
    )


def require_honored_date(received: date, requested: date | None) -> None:
    """Confere que a data recebida da fonte respeita o corte pedido."""
    if requested is not None and received > requested:
        raise FeatureDateNotHonoredError("A fonte não respeitou a data de corte pedida.")


def _reject_if_diverged(diverged: list[str]) -> None:
    """Recusa nomeando o campo que divergiu, sem escrever o valor que veio da fonte."""
    if diverged:
        logger.warning(
            "A fonte devolveu snapshot que não corresponde ao pedido: %s.", ", ".join(diverged)
        )
        raise SnapshotIdentityMismatchError(
            "A fonte devolveu snapshot que não corresponde ao pedido."
        )
