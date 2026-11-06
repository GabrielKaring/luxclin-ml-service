import asyncio
import contextlib
import json
from collections.abc import Iterator
from datetime import date
from typing import Any

import httpx
import pytest
import sentry_sdk
from fastapi.testclient import TestClient
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport

from app.core import sentry as sentry_ml
from app.core.config import Settings, get_settings
from app.gateways.feature_store import ClientNotFoundError, HttpFeatureStoreGateway
from app.main import create_app
from tests.test_sentry import SentrySdkFalso, aplica

CLIENT_ID = "cli-7f3a9e21"
TENANT_ID = "clinica-42"
SENHA_NA_URL = "senha-fs-91d2"
TRANSACAO_DE_ROTA_NAO_CASADA = "<rota não casada>"
FEATURES_DO_CLIENTE = {"dias_desde_ultimo_atendimento": 4127.5, "frequencia_anual": 0.73519}


class TransporteCapturador(Transport):
    """Guarda os envelopes que o SDK real entregaria ao Sentry.

    Não reproduz o transporte HTTP: não serializa para a rede, não tem fila nem limite de taxa.
    """

    def __init__(self) -> None:
        super().__init__()
        self.envelopes: list[Envelope] = []

    def capture_envelope(self, envelope: Envelope) -> None:
        self.envelopes.append(envelope)

    def bytes_enviados(self) -> bytes:
        return b"".join(envelope.serialize() for envelope in self.envelopes)

    def itens(self, tipo: str) -> list[dict[str, Any]]:
        return [
            json.loads(item.payload.get_bytes())
            for envelope in self.envelopes
            for item in envelope.items
            if item.type == tipo
        ]

    def transacoes(self) -> list[dict[str, Any]]:
        return self.itens("transaction")


class SentrySdkComTransporteCapturador:
    """Encaminha o `init` ao SDK real trocando só o transporte."""

    def __init__(self, transporte: TransporteCapturador) -> None:
        self.transporte = transporte

    def init(self, **opcoes: Any) -> None:
        sentry_sdk.init(**opcoes, transport=self.transporte)


@pytest.fixture
def transporte_do_sdk_real(monkeypatch: pytest.MonkeyPatch) -> Iterator[TransporteCapturador]:
    transporte = TransporteCapturador()
    escopo_global = sentry_sdk.get_global_scope()
    cliente_anterior = escopo_global.client
    monkeypatch.setattr(sentry_ml, "sentry_sdk", SentrySdkComTransporteCapturador(transporte))
    yield transporte
    escopo_global.set_client(cliente_anterior)


def busca_snapshot_dentro_de_uma_transacao(feature_store_url: str) -> None:
    cliente_http = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda request: httpx.Response(404, json={}))
    )
    gateway = HttpFeatureStoreGateway(
        Settings(_env_file=None, feature_store_url=feature_store_url), client=cliente_http
    )
    with (
        sentry_sdk.start_transaction(name="/api/ml/features/{client_id}", op="http.server"),
        contextlib.suppress(ClientNotFoundError),
    ):
        asyncio.run(
            gateway.fetch_snapshot(
                tenant_id=TENANT_ID, client_id=CLIENT_ID, feature_date=date(2026, 10, 1)
            )
        )


@pytest.mark.parametrize(
    "feature_store_url",
    [
        "http://feature-store:8000/api/internal/feature-store",
        f"http://ml:{SENHA_NA_URL}@feature-store:8000/api/internal/feature-store",
    ],
    ids=["sem-credencial", "com-credencial"],
)
def test_span_da_chamada_a_feature_store_sai_so_com_metodo_e_destino_sem_client_id(
    transporte_do_sdk_real: TransporteCapturador, feature_store_url: str
) -> None:
    sentry_ml.configure_sentry(
        Settings(
            _env_file=None, sentry_dsn="https://chave@o0.ingest.sentry.io/1", traces_sample_rate=1
        )
    )

    busca_snapshot_dentro_de_uma_transacao(feature_store_url)

    transacoes = transporte_do_sdk_real.transacoes()
    assert len(transacoes) == 1
    spans_http = [span for span in transacoes[0]["spans"] if span.get("op") == "http.client"]
    assert [span["description"] for span in spans_http] == ["GET http://feature-store:8000"]
    assert all("data" not in span for span in transacoes[0]["spans"])
    serializado = json.dumps(transacoes[0], default=str)
    assert CLIENT_ID not in serializado
    assert SENHA_NA_URL not in serializado


@pytest.mark.parametrize("onde", ["threads", "stacktrace"])
def test_frames_das_threads_e_do_stacktrace_do_evento_saem_sem_vars(onde: str) -> None:
    stacktrace = {
        "frames": [{"function": "suggest", "vars": {"client_id": CLIENT_ID, **FEATURES_DO_CLIENTE}}]
    }
    evento: dict[str, Any] = {"level": "error", "transaction": "/api/ml/next-procedure/{client_id}"}
    if onde == "threads":
        evento["threads"] = {"values": [{"id": 1, "stacktrace": stacktrace}]}
    else:
        evento["stacktrace"] = stacktrace

    resultado = aplica(sentry_ml.before_send, evento)

    assert resultado is not None
    serializado = json.dumps(resultado, default=str)
    assert '"function": "suggest"' in serializado
    assert CLIENT_ID not in serializado
    assert '"vars"' not in serializado


def test_release_vazia_deixa_a_release_para_a_deteccao_do_sdk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    falso = SentrySdkFalso()
    monkeypatch.setattr(sentry_ml, "sentry_sdk", falso)

    sentry_ml.configure_sentry(
        Settings(_env_file=None, sentry_dsn="https://chave@o0.ingest.sentry.io/1", release="")
    )

    assert len(falso.chamadas) == 1
    assert falso.chamadas[0]["release"] is None


@pytest.mark.parametrize(
    ("caminho", "status_esperado"),
    [(f"/api/ml/features/{CLIENT_ID}/extra", 404), (f"/api/ml/features/{CLIENT_ID}/", 307)],
    ids=["404", "redirect-da-barra-final"],
)
def test_requisicao_que_nao_casa_com_rota_sai_com_transacao_de_nome_fixo_sem_client_id(
    monkeypatch: pytest.MonkeyPatch,
    transporte_do_sdk_real: TransporteCapturador,
    caminho: str,
    status_esperado: int,
) -> None:
    monkeypatch.setenv("ML_SENTRY_DSN", "https://chave@o0.ingest.sentry.io/1")
    monkeypatch.setenv("ML_TRACES_SAMPLE_RATE", "1.0")
    get_settings.cache_clear()
    try:
        resposta = TestClient(create_app()).get(
            caminho, headers={"X-Tenant-Id": TENANT_ID}, follow_redirects=False
        )
    finally:
        get_settings.cache_clear()

    assert resposta.status_code == status_esperado
    transacoes = transporte_do_sdk_real.transacoes()
    assert [transacao["transaction"] for transacao in transacoes] == [TRANSACAO_DE_ROTA_NAO_CASADA]
    assert CLIENT_ID.encode() not in transporte_do_sdk_real.bytes_enviados()


@pytest.mark.parametrize(
    "hook", ["before_send", "before_send_transaction"], ids=["erro", "transacao"]
)
@pytest.mark.parametrize(
    ("origem", "transacao", "transacao_esperada"),
    [
        (
            "url",
            f"http://testserver/api/ml/features/{CLIENT_ID}/",
            TRANSACAO_DE_ROTA_NAO_CASADA,
        ),
        ("route", "/api/ml/features/{client_id}", "/api/ml/features/{client_id}"),
    ],
    ids=["url", "route"],
)
def test_so_o_nome_de_transacao_vindo_de_rota_ou_componente_e_mantido(
    hook: str, origem: str, transacao: str, transacao_esperada: str
) -> None:
    evento: dict[str, Any] = {
        "level": "error",
        "transaction": transacao,
        "transaction_info": {"source": origem},
    }
    if hook == "before_send_transaction":
        evento["type"] = "transaction"

    resultado = aplica(getattr(sentry_ml, hook), evento)

    assert resultado is not None
    assert resultado["transaction"] == transacao_esperada


def test_erro_dentro_de_rota_casada_mantem_o_template_da_rota_sem_client_id(
    monkeypatch: pytest.MonkeyPatch, transporte_do_sdk_real: TransporteCapturador
) -> None:
    monkeypatch.setenv("ML_SENTRY_DSN", "https://chave@o0.ingest.sentry.io/1")
    monkeypatch.setenv("ML_TRACES_SAMPLE_RATE", "1.0")
    get_settings.cache_clear()
    try:
        app = create_app()
    finally:
        get_settings.cache_clear()

    @app.get("/api/ml/falha/{client_id}")
    def rota_que_falha(client_id: str) -> None:
        raise KeyError("procedure_id")

    resposta = TestClient(app, raise_server_exceptions=False).get(f"/api/ml/falha/{CLIENT_ID}")

    assert resposta.status_code == 500
    erros = transporte_do_sdk_real.itens("event")
    assert erros
    assert {erro["transaction"] for erro in erros} == {"/api/ml/falha/{client_id}"}
    assert CLIENT_ID.encode() not in transporte_do_sdk_real.bytes_enviados()
