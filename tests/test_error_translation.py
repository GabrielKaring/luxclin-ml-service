import pytest
from fastapi import HTTPException, status

from app.api.error_translation import translate_domain_errors
from app.gateways.feature_store import (
    ClientNotFoundError,
    FeatureStoreError,
    FeatureStoreTimeoutError,
    FeatureStoreUnavailableError,
    InvalidIdentifierError,
)
from app.services.cohort import AggregateIdentityMismatchError, UnknownAgeBandError
from app.services.feature_service import (
    FeatureDateNotHonoredError,
    FutureFeatureDateError,
    SnapshotIdentityMismatchError,
)
from app.services.next_procedure_service import ProcedureSequenceNotFoundError
from app.services.propensity_service import AgeBandAggregateNotFoundError


def test_timeout_traduz_para_504_mesmo_herdando_de_indisponivel() -> None:
    with pytest.raises(HTTPException) as excinfo, translate_domain_errors():
        raise FeatureStoreTimeoutError("sem resposta")

    assert excinfo.value.status_code == status.HTTP_504_GATEWAY_TIMEOUT


@pytest.mark.parametrize(
    ("erro", "status_esperado", "detail_esperado"),
    [
        (
            FutureFeatureDateError("data futura"),
            status.HTTP_400_BAD_REQUEST,
            "feature_date não pode ser posterior a hoje.",
        ),
        (
            InvalidIdentifierError("id inválido"),
            status.HTTP_400_BAD_REQUEST,
            "Identificador inválido na requisição.",
        ),
        (
            ClientNotFoundError("sem cliente"),
            status.HTTP_404_NOT_FOUND,
            "Cliente sem features nesta clínica.",
        ),
        (
            FeatureDateNotHonoredError("data ignorada"),
            status.HTTP_502_BAD_GATEWAY,
            "Feature store não respeitou a data de corte pedida.",
        ),
        (
            SnapshotIdentityMismatchError("snapshot errado"),
            status.HTTP_502_BAD_GATEWAY,
            "Feature store devolveu dado que não corresponde ao pedido.",
        ),
        (
            FeatureStoreUnavailableError("fora do ar"),
            status.HTTP_502_BAD_GATEWAY,
            "Feature store indisponível.",
        ),
        (
            AggregateIdentityMismatchError("agregado de propensão sem correspondência"),
            status.HTTP_502_BAD_GATEWAY,
            "Feature store devolveu agregado que não corresponde ao pedido.",
        ),
        (
            UnknownAgeBandError("faixa fora de ML_AGE_BANDS"),
            status.HTTP_400_BAD_REQUEST,
            "Faixa etária não configurada neste serviço.",
        ),
        (
            AgeBandAggregateNotFoundError("clínica sem agregado da faixa"),
            status.HTTP_404_NOT_FOUND,
            "Clínica sem agregado para essa faixa etária.",
        ),
        (
            ProcedureSequenceNotFoundError("clínica sem sequência para o procedimento"),
            status.HTTP_404_NOT_FOUND,
            "Clínica sem sequência para esse procedimento.",
        ),
    ],
)
def test_traduz_erro_de_dominio_no_status_e_detail_do_contrato(
    erro: Exception, status_esperado: int, detail_esperado: str
) -> None:
    with pytest.raises(HTTPException) as excinfo, translate_domain_errors():
        raise erro

    assert excinfo.value.status_code == status_esperado
    assert excinfo.value.detail == detail_esperado


def test_erro_traduzido_preserva_a_causa_original_para_o_log() -> None:
    causa = ClientNotFoundError("sem cliente")

    with pytest.raises(HTTPException) as excinfo, translate_domain_errors():
        raise causa

    assert excinfo.value.__cause__ is causa


@pytest.mark.parametrize(
    "erro",
    [
        FeatureStoreError("base genérica"),
        RuntimeError("erro qualquer, fora do mapa"),
    ],
)
def test_erro_fora_do_mapa_escapa_intacto_para_o_middleware(erro: Exception) -> None:
    with pytest.raises(type(erro)) as excinfo, translate_domain_errors():
        raise erro

    assert excinfo.value is erro


def test_http_exception_levantada_no_escopo_sai_sem_reembrulho() -> None:
    original = HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="sem credencial")

    with pytest.raises(HTTPException) as excinfo, translate_domain_errors():
        raise original

    assert excinfo.value is original
    assert excinfo.value.status_code == status.HTTP_401_UNAUTHORIZED
    assert excinfo.value.detail == "sem credencial"
