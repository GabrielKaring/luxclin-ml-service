import asyncio
import logging
from datetime import date

import pytest

from app.core.config import Settings
from app.gateways.feature_store import (
    ClientNotFoundError,
    FeatureStoreUnavailableError,
    InvalidIdentifierError,
)
from app.models.features import FeatureSnapshot, FeatureVector
from app.services.feature_service import get_feature_vector


class FonteFalsa:
    """Duplo de `FeatureSource` que registra os argumentos recebidos.

    Quando `erro` é informado, `fetch_snapshot` o levanta em vez de devolver o
    snapshot, reproduzindo os mesmos erros de domínio que `HttpFeatureStoreGateway`
    levanta em `app/gateways/feature_store.py`, o que o teste precisa para provar
    que o serviço propaga sem capturar.
    """

    def __init__(
        self, snapshot: FeatureSnapshot | None = None, erro: Exception | None = None
    ) -> None:
        self._snapshot = snapshot
        self._erro = erro
        self.chamadas: list[tuple[str, str]] = []

    async def fetch_snapshot(self, tenant_id: str, client_id: str) -> FeatureSnapshot:
        self.chamadas.append((tenant_id, client_id))
        if self._erro is not None:
            raise self._erro
        assert self._snapshot is not None
        return self._snapshot


def snapshot_com(history_days: int) -> FeatureSnapshot:
    return FeatureSnapshot(
        feature_date=date(2026, 9, 1),
        feature_version="v1",
        history_days=history_days,
        values={"idade": 30.0},
    )


def buscar_vetor(
    fonte: FonteFalsa, settings: Settings, tenant_id: str, client_id: str
) -> FeatureVector:
    return asyncio.run(get_feature_vector(fonte, settings, tenant_id, client_id))


def test_historico_suficiente_devolve_dado_nao_insuficiente_com_valores_do_snapshot() -> None:
    fonte = FonteFalsa(snapshot_com(history_days=120))
    settings = Settings()

    vetor = buscar_vetor(fonte, settings, "tenant-1", "cliente-1")

    assert vetor.insufficient_data is False
    assert vetor.values == {"idade": 30.0}


def test_historico_igual_ao_minimo_configurado_e_suficiente() -> None:
    fonte = FonteFalsa(snapshot_com(history_days=90))
    settings = Settings(feature_min_history_days=90)

    vetor = buscar_vetor(fonte, settings, "tenant-1", "cliente-1")

    assert vetor.insufficient_data is False
    assert vetor.values == {"idade": 30.0}


def test_historico_um_dia_abaixo_do_minimo_e_insuficiente() -> None:
    fonte = FonteFalsa(snapshot_com(history_days=89))
    settings = Settings(feature_min_history_days=90)

    vetor = buscar_vetor(fonte, settings, "tenant-1", "cliente-1")

    assert vetor.insufficient_data is True
    assert vetor.values == {}


def test_dado_insuficiente_descarta_os_valores_do_snapshot() -> None:
    fonte = FonteFalsa(snapshot_com(history_days=10))
    settings = Settings(feature_min_history_days=90)

    vetor = buscar_vetor(fonte, settings, "tenant-1", "cliente-1")

    assert vetor.insufficient_data is True
    assert vetor.values == {}


@pytest.mark.parametrize("history_days", [90, 10])
def test_eixos_de_identidade_vem_do_snapshot_em_qualquer_caso(history_days: int) -> None:
    fonte = FonteFalsa(snapshot_com(history_days=history_days))
    settings = Settings(feature_min_history_days=90)

    vetor = buscar_vetor(fonte, settings, "tenant-1", "cliente-1")

    assert vetor.feature_date == date(2026, 9, 1)
    assert vetor.feature_version == "v1"


def test_client_id_da_resposta_e_o_recebido_no_parametro() -> None:
    fonte = FonteFalsa(snapshot_com(history_days=120))
    settings = Settings()

    vetor = buscar_vetor(fonte, settings, "tenant-1", "cliente-42")

    assert vetor.client_id == "cliente-42"


def test_repassa_tenant_id_e_client_id_recebidos_para_a_fonte() -> None:
    fonte = FonteFalsa(snapshot_com(history_days=120))
    settings = Settings()

    buscar_vetor(fonte, settings, "tenant-abc", "cliente-42")

    assert fonte.chamadas == [("tenant-abc", "cliente-42")]


@pytest.mark.parametrize(
    "erro",
    [
        ClientNotFoundError("cliente sem registro"),
        InvalidIdentifierError("identificador inválido"),
        FeatureStoreUnavailableError("feature store indisponível"),
    ],
)
def test_propaga_erro_de_dominio_da_fonte_sem_capturar(erro: Exception) -> None:
    fonte = FonteFalsa(erro=erro)
    settings = Settings()

    with pytest.raises(type(erro)):
        buscar_vetor(fonte, settings, "tenant-1", "cliente-1")


def test_completude_logada_mede_os_valores_do_snapshot_mesmo_com_historico_insuficiente(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.services.feature_completeness")
    snapshot = FeatureSnapshot(
        feature_date=date(2026, 9, 1),
        feature_version="v1",
        history_days=10,
        values={"idade": 30.0, "peso": None},
    )
    fonte = FonteFalsa(snapshot)
    settings = Settings(feature_min_history_days=90)

    buscar_vetor(fonte, settings, "tenant-1", "cliente-1")

    registro = caplog.records[-1]
    assert "0.50" in registro.getMessage()
