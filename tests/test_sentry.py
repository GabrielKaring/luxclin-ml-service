import json
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core import sentry as sentry_ml
from app.core.config import get_settings
from app.main import create_app

CLIENT_ID = "cli-7f3a9e21"
TOKEN_DE_SERVICO = "token-servico-b81c4d"  # noqa: S105
FEATURES_DO_CLIENTE = {"dias_desde_ultimo_atendimento": 4127.5, "frequencia_anual": 0.73519}


class SentrySdkFalso:
    """Registra as chamadas a `init` sem abrir conexão.

    Não reproduz o SDK real: não instala integração nem hook, e não envia nada.
    """

    def __init__(self) -> None:
        self.chamadas: list[dict[str, object]] = []

    def init(self, **opcoes: object) -> None:
        self.chamadas.append(opcoes)


@pytest.fixture
def sdk_falso(monkeypatch: pytest.MonkeyPatch) -> Iterator[SentrySdkFalso]:
    falso = SentrySdkFalso()
    monkeypatch.setattr(sentry_ml, "sentry_sdk", falso)
    get_settings.cache_clear()
    yield falso
    get_settings.cache_clear()


def aplica(hook: Callable[..., object], dado: dict[str, Any]) -> dict[str, Any] | None:
    resultado = hook(dado, {})
    assert resultado is None or isinstance(resultado, dict)
    return resultado


def evento_de_erro_na_rota_do_cliente() -> dict[str, Any]:
    corpo = {"client_id": CLIENT_ID, "features": FEATURES_DO_CLIENTE}
    return {
        "level": "error",
        "transaction": "/api/ml/next-procedure/{client_id}",
        "request": {
            "method": "POST",
            "url": f"http://testserver/api/ml/next-procedure/{CLIENT_ID}",
            "query_string": f"client_id={CLIENT_ID}",
            "data": corpo,
            "headers": {
                "X-Tenant-Id": "clinica-42",
                "X-Request-Id": "req-1",
                "Authorization": f"Bearer {TOKEN_DE_SERVICO}",
                "Cookie": f"sessao={TOKEN_DE_SERVICO}",
            },
            "cookies": {"sessao": TOKEN_DE_SERVICO},
            "env": {"REMOTE_ADDR": "203.0.113.9"},
        },
        "user": {"id": CLIENT_ID, "ip_address": "203.0.113.9"},
        "tags": {"request_id": "req-1", "tenant_id": "clinica-42", "client_id": CLIENT_ID},
        "extra": {"request_id": "req-1", "payload": corpo},
        "exception": {
            "values": [
                {
                    "type": "KeyError",
                    "value": "'procedure_id'",
                    "stacktrace": {
                        "frames": [
                            {
                                "function": "suggest",
                                "vars": {"client_id": CLIENT_ID, "features": FEATURES_DO_CLIENTE},
                            }
                        ]
                    },
                }
            ]
        },
    }


@pytest.mark.parametrize("dsn", [None, ""], ids=["ausente", "vazio"])
def test_sem_dsn_o_sentry_nao_inicializa_e_o_servico_sobe_igual(
    monkeypatch: pytest.MonkeyPatch, sdk_falso: SentrySdkFalso, dsn: str | None
) -> None:
    if dsn is None:
        monkeypatch.delenv("ML_SENTRY_DSN", raising=False)
    else:
        monkeypatch.setenv("ML_SENTRY_DSN", dsn)

    resposta = TestClient(create_app()).get("/health")

    assert sdk_falso.chamadas == []
    assert resposta.status_code == 200
    assert resposta.json()["status"] == "ok"


def test_com_dsn_inicializa_uma_vez_sem_pii_padrao_com_identidade_e_hooks_do_servico(
    monkeypatch: pytest.MonkeyPatch, sdk_falso: SentrySdkFalso
) -> None:
    monkeypatch.setenv("ML_SENTRY_DSN", "https://chave@o0.ingest.sentry.io/1")
    monkeypatch.setenv("ML_ENVIRONMENT", "staging")
    monkeypatch.setenv("ML_RELEASE", "luxclin-ml-service@1.2.3")
    monkeypatch.setenv("ML_TRACES_SAMPLE_RATE", "0.25")

    create_app()

    assert len(sdk_falso.chamadas) == 1
    opcoes = sdk_falso.chamadas[0]
    assert opcoes["dsn"] == "https://chave@o0.ingest.sentry.io/1"
    assert opcoes["send_default_pii"] is False
    assert opcoes["environment"] == "staging"
    assert opcoes["release"] == "luxclin-ml-service@1.2.3"
    assert opcoes["traces_sample_rate"] == 0.25
    assert opcoes["before_send"] is sentry_ml.before_send
    assert opcoes["before_send_transaction"] is sentry_ml.before_send_transaction
    assert opcoes["before_breadcrumb"] is sentry_ml.before_breadcrumb


def test_evento_sai_sem_corpo_headers_cookies_query_e_usuario_e_so_com_contexto_da_allowlist() -> (
    None
):
    resultado = aplica(sentry_ml.before_send, evento_de_erro_na_rota_do_cliente())

    assert resultado is not None
    requisicao = resultado.get("request", {})
    for campo in ("data", "headers", "cookies", "query_string"):
        assert campo not in requisicao
    assert "user" not in resultado
    assert resultado["tags"] == {"request_id": "req-1", "tenant_id": "clinica-42"}
    assert set(resultado.get("extra", {})) <= {"request_id", "tenant_id"}


@pytest.mark.parametrize(
    "breadcrumb",
    [
        {
            "type": "http",
            "category": "httplib",
            "data": {
                "url": f"http://backend/api/internal/feature-store/clients/{CLIENT_ID}",
                "method": "GET",
                "http.query": f"client_id={CLIENT_ID}",
            },
        },
        {
            "type": "log",
            "category": "app.services",
            "level": "warning",
            "message": "feature store respondeu fora do contrato",
            "data": {"features": FEATURES_DO_CLIENTE, "Authorization": TOKEN_DE_SERVICO},
        },
    ],
    ids=["http", "log"],
)
def test_breadcrumb_http_e_de_log_sai_sem_data(breadcrumb: dict[str, Any]) -> None:
    resultado = aplica(sentry_ml.before_breadcrumb, breadcrumb)

    assert resultado is not None
    assert resultado["category"] == breadcrumb["category"]
    assert "data" not in resultado


@pytest.mark.parametrize(
    ("hook", "tipo"),
    [("before_send", None), ("before_send_transaction", "transaction")],
    ids=["erro", "transacao"],
)
def test_evento_e_transacao_da_rota_health_sao_descartados(hook: str, tipo: str | None) -> None:
    evento: dict[str, Any] = {
        "transaction": "/health",
        "request": {"method": "GET", "url": "http://testserver/health"},
    }
    if tipo is not None:
        evento["type"] = tipo

    assert aplica(getattr(sentry_ml, hook), evento) is None


@pytest.mark.parametrize(
    "hook", ["before_send", "before_send_transaction"], ids=["erro", "transacao"]
)
def test_evento_da_rota_do_cliente_e_enviado_sem_client_id_features_nem_token(hook: str) -> None:
    evento = evento_de_erro_na_rota_do_cliente()
    if hook == "before_send_transaction":
        evento["type"] = "transaction"

    resultado = aplica(getattr(sentry_ml, hook), evento)

    assert resultado is not None
    serializado = json.dumps(resultado, default=str)
    assert CLIENT_ID not in serializado
    assert TOKEN_DE_SERVICO not in serializado
    for valor in FEATURES_DO_CLIENTE.values():
        assert str(valor) not in serializado
