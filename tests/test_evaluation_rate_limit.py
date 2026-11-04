import asyncio
from collections.abc import Callable, Coroutine, Mapping
from datetime import date
from typing import Any, cast

import pytest

from app.evaluation.rate_limit import RateLimitRetryingSource, RetryAfterAboveCeilingError
from app.gateways.feature_store import (
    ClientNotFoundError,
    EvaluationRequestRejectedError,
    FeatureDateNotMaterializedError,
    FeatureStoreRateLimitedError,
    FeatureStoreTimeoutError,
    FeatureStoreUnavailableError,
)
from app.models.evaluation import EvaluationUnitsSnapshot
from app.models.features import FeatureSnapshot
from app.models.next_procedure import ProcedureSequenceSnapshot
from app.models.propensity import AgeBandPropensitySnapshot

DIA = date(2026, 4, 18)


class SonoFalso:
    def __init__(self) -> None:
        self.esperas: list[float] = []

    async def __call__(self, segundos: float) -> None:
        self.esperas.append(segundos)


class FonteRoteirizada:
    """Dublê de `EvaluationSource` que devolve, em ordem, o próximo desfecho do roteiro.

    O roteiro é único para os quatro métodos e não olha os argumentos: quem confere o repasse dos
    argumentos é o teste, pela lista de chamadas.
    """

    def __init__(self, *desfechos: object) -> None:
        self._desfechos = list(desfechos)
        self.chamadas: list[tuple[str, dict[str, object]]] = []

    def _proximo(self, metodo: str, argumentos: Mapping[str, object]) -> object:
        self.chamadas.append((metodo, dict(argumentos)))
        desfecho = self._desfechos.pop(0)
        if isinstance(desfecho, BaseException):
            raise desfecho
        return desfecho

    async def fetch_evaluation_units(
        self, *, tenant_id: str, feature_date: date
    ) -> EvaluationUnitsSnapshot:
        argumentos = {"tenant_id": tenant_id, "feature_date": feature_date}
        return cast(EvaluationUnitsSnapshot, self._proximo("fetch_evaluation_units", argumentos))

    async def fetch_snapshot(
        self, *, tenant_id: str, client_id: str, feature_date: date | None
    ) -> FeatureSnapshot:
        argumentos = {"tenant_id": tenant_id, "client_id": client_id, "feature_date": feature_date}
        return cast(FeatureSnapshot, self._proximo("fetch_snapshot", argumentos))

    async def fetch_procedure_sequences(
        self,
        *,
        tenant_id: str,
        procedure_id: str,
        age_band: str | None,
        feature_date: date | None,
    ) -> ProcedureSequenceSnapshot | None:
        argumentos = {
            "tenant_id": tenant_id,
            "procedure_id": procedure_id,
            "age_band": age_band,
            "feature_date": feature_date,
        }
        return cast(
            ProcedureSequenceSnapshot | None,
            self._proximo("fetch_procedure_sequences", argumentos),
        )

    async def fetch_age_band_propensity(
        self, *, tenant_id: str, age_band: str | None, feature_date: date | None
    ) -> AgeBandPropensitySnapshot | None:
        argumentos = {"tenant_id": tenant_id, "age_band": age_band, "feature_date": feature_date}
        return cast(
            AgeBandPropensitySnapshot | None,
            self._proximo("fetch_age_band_propensity", argumentos),
        )


Busca = Callable[[RateLimitRetryingSource], Coroutine[Any, Any, object]]

BUSCAS: dict[str, tuple[Busca, dict[str, object]]] = {
    "fetch_evaluation_units": (
        lambda fonte: fonte.fetch_evaluation_units(tenant_id="clinica-a", feature_date=DIA),
        {"tenant_id": "clinica-a", "feature_date": DIA},
    ),
    "fetch_snapshot": (
        lambda fonte: fonte.fetch_snapshot(
            tenant_id="clinica-a", client_id="cliente-1", feature_date=DIA
        ),
        {"tenant_id": "clinica-a", "client_id": "cliente-1", "feature_date": DIA},
    ),
    "fetch_procedure_sequences": (
        lambda fonte: fonte.fetch_procedure_sequences(
            tenant_id="clinica-a", procedure_id="proc-1", age_band="25-34", feature_date=DIA
        ),
        {
            "tenant_id": "clinica-a",
            "procedure_id": "proc-1",
            "age_band": "25-34",
            "feature_date": DIA,
        },
    ),
    "fetch_age_band_propensity": (
        lambda fonte: fonte.fetch_age_band_propensity(
            tenant_id="clinica-a", age_band="25-34", feature_date=DIA
        ),
        {"tenant_id": "clinica-a", "age_band": "25-34", "feature_date": DIA},
    ),
}


def com_novas_tentativas(
    fonte: FonteRoteirizada, max_retries: int, sono: SonoFalso
) -> RateLimitRetryingSource:
    return RateLimitRetryingSource(fonte, max_retries=max_retries, sleep=sono)


@pytest.mark.parametrize("metodo", list(BUSCAS))
def test_429_seguido_de_sucesso_devolve_o_resultado_depois_de_esperar_o_retry_after(
    metodo: str,
) -> None:
    busca, argumentos = BUSCAS[metodo]
    resultado = object()
    fonte = FonteRoteirizada(FeatureStoreRateLimitedError(retry_after_seconds=7), resultado)
    sono = SonoFalso()

    obtido = asyncio.run(busca(com_novas_tentativas(fonte, 1, sono)))

    assert obtido is resultado
    assert sono.esperas == [7]
    assert fonte.chamadas == [(metodo, argumentos), (metodo, argumentos)]


def test_429_sem_retry_after_espera_60_segundos_antes_da_nova_tentativa() -> None:
    busca, _ = BUSCAS["fetch_evaluation_units"]
    fonte = FonteRoteirizada(FeatureStoreRateLimitedError(retry_after_seconds=None), object())
    sono = SonoFalso()

    asyncio.run(busca(com_novas_tentativas(fonte, 5, sono)))

    assert sono.esperas == [60]


def test_retry_after_no_teto_de_300_segundos_espera_e_tenta_de_novo() -> None:
    busca, _ = BUSCAS["fetch_evaluation_units"]
    resultado = object()
    fonte = FonteRoteirizada(FeatureStoreRateLimitedError(retry_after_seconds=300), resultado)
    sono = SonoFalso()

    obtido = asyncio.run(busca(com_novas_tentativas(fonte, 5, sono)))

    assert obtido is resultado
    assert sono.esperas == [300]


def test_retry_after_acima_do_teto_aborta_sem_esperar_nem_tentar_de_novo() -> None:
    busca, _ = BUSCAS["fetch_evaluation_units"]
    fonte = FonteRoteirizada(FeatureStoreRateLimitedError(retry_after_seconds=301), object())
    sono = SonoFalso()

    with pytest.raises(RetryAfterAboveCeilingError):
        asyncio.run(busca(com_novas_tentativas(fonte, 5, sono)))

    assert sono.esperas == []
    assert len(fonte.chamadas) == 1


@pytest.mark.parametrize(
    "erro",
    [
        ClientNotFoundError("Cliente não encontrado."),
        FeatureDateNotMaterializedError("Data de corte não materializada."),
        EvaluationRequestRejectedError("Feature store recusou o pedido."),
        FeatureStoreUnavailableError("Feature store indisponível."),
        FeatureStoreTimeoutError("Feature store não respondeu."),
    ],
    ids=["404_cliente", "404_data", "422", "indisponivel", "timeout"],
)
def test_erro_que_nao_e_429_passa_direto_sem_nova_tentativa(erro: Exception) -> None:
    busca, _ = BUSCAS["fetch_evaluation_units"]
    fonte = FonteRoteirizada(erro, object())
    sono = SonoFalso()

    with pytest.raises(type(erro)) as levantado:
        asyncio.run(busca(com_novas_tentativas(fonte, 5, sono)))

    assert levantado.value is erro
    assert len(fonte.chamadas) == 1
    assert sono.esperas == []
