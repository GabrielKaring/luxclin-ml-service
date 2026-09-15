import asyncio
import logging
from datetime import date, timedelta

import pytest

from app.core.config import Settings
from app.gateways.feature_store import (
    ClientNotFoundError,
    FeatureStoreUnavailableError,
    InvalidIdentifierError,
)
from app.models.features import FeatureSnapshot, FeatureVector
from app.services.feature_service import (
    FeatureDateNotHonoredError,
    FutureFeatureDateError,
    SnapshotIdentityMismatchError,
    get_feature_vector,
)
from tests.conftest import CapturaDeLogger, ultima_linha_json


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

    async def fetch_snapshot(
        self, *, tenant_id: str, client_id: str, feature_date: date | None = None
    ) -> FeatureSnapshot:
        self.chamadas.append((tenant_id, client_id))
        if self._erro is not None:
            raise self._erro
        assert self._snapshot is not None
        return self._snapshot


def snapshot_com(
    history_days: int, *, tenant_id: str = "tenant-1", client_id: str = "cliente-1"
) -> FeatureSnapshot:
    return FeatureSnapshot(
        tenant_id=tenant_id,
        client_id=client_id,
        feature_date=date(2026, 9, 1),
        feature_version="v1",
        history_days=history_days,
        values={"idade": 30.0},
    )


def buscar_vetor(
    fonte: FonteFalsa,
    settings: Settings,
    tenant_id: str,
    client_id: str,
    feature_date: date | None = None,
) -> FeatureVector:
    return asyncio.run(
        get_feature_vector(fonte, settings, tenant_id, client_id, feature_date=feature_date)
    )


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


def test_client_id_da_resposta_vem_do_snapshot_e_nao_e_copiado_do_parametro(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A guarda de identidade é desligada de propósito: com ela ativa, snapshot e
    parâmetro são sempre iguais em qualquer caso de sucesso, e a divergência entre
    "vem do snapshot" e "é copiado do parâmetro" fica inobservável de fora. Isolar
    esta atribuição é a única forma de provar que ela não regride para uma cópia,
    caso a guarda seja um dia removida ou contornada por engano.
    """
    monkeypatch.setattr(
        "app.services.feature_service._require_matching_identity", lambda *args, **kwargs: None
    )
    snapshot = snapshot_com(120, tenant_id="tenant-1", client_id="cliente-do-snapshot")
    fonte = FonteFalsa(snapshot)
    settings = Settings()

    vetor = buscar_vetor(fonte, settings, "tenant-1", "cliente-pedido-no-parametro")

    assert vetor.client_id == "cliente-do-snapshot"


def test_repassa_tenant_id_e_client_id_recebidos_para_a_fonte() -> None:
    fonte = FonteFalsa(snapshot_com(120, tenant_id="tenant-abc", client_id="cliente-42"))
    settings = Settings()

    buscar_vetor(fonte, settings, "tenant-abc", "cliente-42")

    assert fonte.chamadas == [("tenant-abc", "cliente-42")]


@pytest.mark.parametrize(
    ("tenant_id_do_snapshot", "client_id_do_snapshot"),
    [
        ("outra-clinica", "cliente-1"),
        ("tenant-1", "outra-paciente"),
        ("outra-clinica", "outra-paciente"),
    ],
)
def test_snapshot_com_identidade_divergente_levanta_erro_de_identidade(
    tenant_id_do_snapshot: str, client_id_do_snapshot: str
) -> None:
    fonte = FonteFalsa(
        snapshot_com(120, tenant_id=tenant_id_do_snapshot, client_id=client_id_do_snapshot)
    )
    settings = Settings()

    with pytest.raises(SnapshotIdentityMismatchError):
        buscar_vetor(fonte, settings, "tenant-1", "cliente-1")


@pytest.mark.parametrize(
    ("tenant_id_do_snapshot", "client_id_do_snapshot", "eixos_esperados"),
    [
        ("outra-clinica", "cliente-1", ["tenant_id"]),
        ("tenant-1", "outra-paciente", ["client_id"]),
        ("outra-clinica", "outra-paciente", ["tenant_id", "client_id"]),
    ],
)
def test_log_da_recusa_nomeia_o_eixo_divergente_sem_expor_os_identificadores(
    fabrica_logger_json_capturado: CapturaDeLogger,
    tenant_id_do_snapshot: str,
    client_id_do_snapshot: str,
    eixos_esperados: list[str],
) -> None:
    _, stream = fabrica_logger_json_capturado("app.services.feature_service")
    fonte = FonteFalsa(
        snapshot_com(120, tenant_id=tenant_id_do_snapshot, client_id=client_id_do_snapshot)
    )
    settings = Settings()

    with pytest.raises(SnapshotIdentityMismatchError):
        buscar_vetor(fonte, settings, "tenant-1", "cliente-1")

    mensagem = str(ultima_linha_json(stream.getvalue())["message"])
    for eixo in eixos_esperados:
        assert eixo in mensagem
    assert "outra-clinica" not in mensagem
    assert "outra-paciente" not in mensagem
    assert "tenant-1" not in mensagem
    assert "cliente-1" not in mensagem


def test_identidade_divergente_nao_gera_log_de_completude(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="app.services.feature_completeness")
    fonte = FonteFalsa(snapshot_com(120, tenant_id="outra-clinica", client_id="cliente-1"))
    settings = Settings()

    with pytest.raises(SnapshotIdentityMismatchError):
        buscar_vetor(fonte, settings, "tenant-1", "cliente-1")

    nome_do_logger_de_completude = "app.services.feature_completeness"
    registros_de_completude = [
        registro for registro in caplog.records if registro.name == nome_do_logger_de_completude
    ]
    assert registros_de_completude == []


def test_identidade_divergente_tem_prioridade_sobre_data_fora_do_corte() -> None:
    corte_pedido = date(2026, 8, 1)
    snapshot_de_outra_clinica_fora_do_corte = FeatureSnapshot(
        tenant_id="outra-clinica",
        client_id="cliente-1",
        feature_date=date(2026, 9, 1),
        feature_version="v1",
        history_days=120,
        values={"idade": 30.0},
    )
    fonte = FonteFalsa(snapshot_de_outra_clinica_fora_do_corte)
    settings = Settings()

    with pytest.raises(SnapshotIdentityMismatchError):
        buscar_vetor(fonte, settings, "tenant-1", "cliente-1", feature_date=corte_pedido)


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
        tenant_id="tenant-1",
        client_id="cliente-1",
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


def test_recusa_feature_date_no_futuro_sem_chamar_a_fonte() -> None:
    fonte = FonteFalsa(snapshot_com(history_days=120))
    settings = Settings()
    amanha = date.today() + timedelta(days=1)

    with pytest.raises(FutureFeatureDateError):
        buscar_vetor(fonte, settings, "tenant-1", "cliente-1", feature_date=amanha)

    assert fonte.chamadas == []


def test_aceita_feature_date_igual_a_hoje() -> None:
    hoje = date.today()
    snapshot_vigente = FeatureSnapshot(
        tenant_id="tenant-1",
        client_id="cliente-1",
        feature_date=hoje,
        feature_version="v1",
        history_days=120,
        values={"idade": 30.0},
    )
    fonte = FonteFalsa(snapshot_vigente)
    settings = Settings()

    vetor = buscar_vetor(fonte, settings, "tenant-1", "cliente-1", feature_date=hoje)

    assert vetor.feature_date == hoje


def test_snapshot_anterior_ao_corte_pedido_e_aceito() -> None:
    corte_pedido = date(2026, 9, 10)
    snapshot_anterior = FeatureSnapshot(
        tenant_id="tenant-1",
        client_id="cliente-1",
        feature_date=date(2026, 9, 1),
        feature_version="v1",
        history_days=120,
        values={"idade": 30.0},
    )
    fonte = FonteFalsa(snapshot_anterior)
    settings = Settings()

    vetor = buscar_vetor(fonte, settings, "tenant-1", "cliente-1", feature_date=corte_pedido)

    assert vetor.feature_date == date(2026, 9, 1)


def test_snapshot_igual_ao_corte_pedido_e_aceito() -> None:
    corte_pedido = date(2026, 9, 1)
    fonte = FonteFalsa(snapshot_com(history_days=120))
    settings = Settings()

    vetor = buscar_vetor(fonte, settings, "tenant-1", "cliente-1", feature_date=corte_pedido)

    assert vetor.feature_date == corte_pedido


def test_snapshot_posterior_ao_corte_pedido_levanta_erro_de_data_nao_honrada() -> None:
    corte_pedido = date(2026, 8, 20)
    fonte = FonteFalsa(snapshot_com(history_days=120))
    settings = Settings()

    with pytest.raises(FeatureDateNotHonoredError):
        buscar_vetor(fonte, settings, "tenant-1", "cliente-1", feature_date=corte_pedido)


def test_feature_date_devolvido_e_sempre_o_da_fonte_nunca_o_pedido() -> None:
    corte_pedido = date(2026, 9, 10)
    snapshot_anterior = FeatureSnapshot(
        tenant_id="tenant-1",
        client_id="cliente-1",
        feature_date=date(2026, 9, 3),
        feature_version="v1",
        history_days=120,
        values={"idade": 30.0},
    )
    fonte = FonteFalsa(snapshot_anterior)
    settings = Settings()

    vetor = buscar_vetor(fonte, settings, "tenant-1", "cliente-1", feature_date=corte_pedido)

    assert vetor.feature_date == date(2026, 9, 3)
    assert vetor.feature_date != corte_pedido
