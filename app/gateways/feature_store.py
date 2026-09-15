import logging
import re
from datetime import date
from urllib.parse import quote

import httpx

from app.core.config import Settings
from app.models.features import FeatureSnapshot

logger = logging.getLogger(__name__)

FEATURE_STORE_TENANT_HEADER = "X-Tenant-Id"

_SAFE_IDENTIFIER = re.compile(r"(?!\.+$)[A-Za-z0-9._-]{1,64}")


def log_feature_store_token_status(settings: Settings) -> None:
    """Avisa, uma vez na subida, que a chamada de saída vai sem credencial.

    O aviso mora na subida, e não na chamada, pelo mesmo motivo do token de
    entrada: dentro da requisição, uma clínica ativa viraria uma linha igual
    a cada consulta para dizer sempre a mesma coisa.
    """
    if not settings.feature_store_token:
        logger.warning(
            "ML_FEATURE_STORE_TOKEN não configurado: a chamada à feature store sai sem credencial."
        )


class FeatureStoreError(RuntimeError):
    """Falha ao obter o snapshot de features.

    Erro de domínio do gateway, e não a exceção da biblioteca HTTP: a camada de
    serviço decide o que fazer sem precisar conhecer `httpx`.
    """


class FeatureStoreUnavailableError(FeatureStoreError):
    """A fonte não respondeu a tempo, ou respondeu algo que não é um snapshot."""


class FeatureStoreTimeoutError(FeatureStoreUnavailableError):
    """A fonte não respondeu dentro do teto de espera.

    Subclasse da indisponibilidade porque é um caso dela, e classe própria
    porque o chamador decide diferente: lento pede nova tentativa, quebrado
    pede desistir.
    """


class ClientNotFoundError(FeatureStoreError):
    """A fonte não conhece esse cliente nesta clínica.

    Separado de `FeatureStoreUnavailableError` porque as duas situações pedem
    respostas diferentes ao chamador, e tratar as duas como indisponibilidade
    faria um identificador errado parecer defeito do serviço.
    """


class InvalidIdentifierError(FeatureStoreError):
    """O `tenant_id` ou o `client_id` recebido não tem forma de identificador."""


class HttpFeatureStoreGateway:
    """Acesso HTTP à feature store, o único ponto do repositório que a conhece.

    Nenhuma regra mora aqui: o gateway busca, traduz para `FeatureSnapshot` e
    converte falha de rede em erro de domínio. O `tenant_id` é parâmetro
    obrigatório da operação, e não algo que o chamador possa esquecer de
    informar, porque é ele que impede uma clínica de ler o dado de outra.
    """

    def __init__(self, settings: Settings, client: httpx.AsyncClient) -> None:
        self._settings = settings
        self._client = client

    async def fetch_snapshot(
        self, *, tenant_id: str, client_id: str, feature_date: date | None
    ) -> FeatureSnapshot:
        _require_identifier(tenant_id, "tenant_id")
        _require_identifier(client_id, "client_id")
        url = self._snapshot_url(client_id)
        headers = self._headers(tenant_id)
        params = self._params(feature_date)
        try:
            response = await self._get(url, headers, params)
        except httpx.TimeoutException as exc:
            logger.warning("Feature store excedeu o tempo de espera.")
            raise FeatureStoreTimeoutError("Feature store excedeu o tempo de espera.") from exc
        except (httpx.HTTPError, httpx.InvalidURL, httpx.CookieConflict) as exc:
            logger.warning("Falha de transporte com a feature store: %s.", type(exc).__name__)
            raise FeatureStoreUnavailableError("Feature store indisponível.") from exc

        return self._to_snapshot(response)

    def _to_snapshot(self, response: httpx.Response) -> FeatureSnapshot:
        if response.status_code == httpx.codes.NOT_FOUND:
            raise ClientNotFoundError("Cliente sem registro na feature store.")
        if response.is_error:
            logger.warning("Feature store respondeu com falha: status %s.", response.status_code)
            raise FeatureStoreUnavailableError("Feature store indisponível.")

        try:
            return FeatureSnapshot.model_validate(response.json())
        except ValueError:
            logger.warning("Resposta da feature store fora do contrato esperado.")
            raise FeatureStoreUnavailableError("Resposta da feature store inválida.") from None

    async def _get(
        self, url: str, headers: dict[str, str], params: dict[str, str]
    ) -> httpx.Response:
        timeout = self._settings.feature_store_timeout_seconds
        return await self._client.get(url, headers=headers, params=params, timeout=timeout)

    def _snapshot_url(self, client_id: str) -> str:
        base = self._settings.feature_store_url.rstrip("/")
        return f"{base}/clients/{quote(client_id, safe='')}"

    def _params(self, feature_date: date | None) -> dict[str, str]:
        if feature_date is None:
            return {}
        return {"feature_date": feature_date.isoformat()}

    def _headers(self, tenant_id: str) -> dict[str, str]:
        headers = {FEATURE_STORE_TENANT_HEADER: tenant_id}
        token = self._settings.feature_store_token
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers


def _require_identifier(value: str, field: str) -> None:
    if not _SAFE_IDENTIFIER.fullmatch(value):
        raise InvalidIdentifierError(f"Valor inválido para {field}.")
