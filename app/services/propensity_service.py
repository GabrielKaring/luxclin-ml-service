import logging
import math
from datetime import date
from typing import Protocol

from app.core.config import Settings
from app.models.features import FeatureSnapshot
from app.models.propensity import (
    MAX_PLAUSIBLE_AGE,
    AgeBand,
    AgeBandPropensity,
    AgeBandPropensitySnapshot,
    PatientPropensity,
    ProcedurePropensity,
    ProcedureShare,
    PropensityEvidence,
)
from app.services.feature_service import (
    FeatureSource,
    reject_future_date,
    require_honored_date,
    require_matching_identity,
)

logger = logging.getLogger(__name__)

MODEL_VERSION = "age-band-popularity-0.1.0"
AGE_FEATURE = "age_band_years"


class AggregateIdentityMismatchError(RuntimeError):
    """A fonte devolveu agregado de outra clínica, de outra faixa ou de outra versão."""


class UnknownAgeBandError(RuntimeError):
    """A faixa pedida não está entre as configuradas em `ML_AGE_BANDS`."""


class AgeBandAggregateNotFoundError(RuntimeError):
    """A clínica não tem agregado para a faixa pedida."""


class PropensitySource(FeatureSource, Protocol):
    """O que esta camada precisa de uma fonte, além do snapshot que a de features já pede."""

    async def fetch_age_band_propensity(
        self, *, tenant_id: str, age_band: str | None, feature_date: date | None
    ) -> AgeBandPropensitySnapshot | None: ...


async def get_patient_propensity(
    source: PropensitySource,
    settings: Settings,
    tenant_id: str,
    client_id: str,
    feature_date: date | None = None,
) -> PatientPropensity:
    """Ranqueia os procedimentos de um paciente pela propensão da faixa etária dele."""
    reject_future_date(feature_date)
    snapshot = await source.fetch_snapshot(
        tenant_id=tenant_id, client_id=client_id, feature_date=feature_date
    )
    require_matching_identity(snapshot, tenant_id=tenant_id, client_id=client_id)
    require_honored_date(snapshot.feature_date, feature_date)
    age = _age_of(snapshot)
    below_minimum_age = _is_below_minimum_age(age, settings.propensity_min_age)
    band = _band_containing(age, settings.age_bands)
    aggregate: AgeBandPropensitySnapshot | None = None
    served_band: str | None = None
    if not below_minimum_age:
        aggregate, served_band = await _aggregate_for(
            source, settings, tenant_id=tenant_id, band=band, feature_date=feature_date
        )
    recommendations: list[ProcedurePropensity] = []
    if aggregate is not None:
        _require_compatible_axes(snapshot, aggregate)
        procedures = aggregate.procedures
        if settings.propensity_clinical_filter_enabled:
            procedures = [item for item in procedures if _is_allowed_for(band, item)]
        recommendations = rank_procedures(
            procedures,
            age_band=served_band,
            sample_size=aggregate.sample_size,
            min_disclosure_sample=settings.propensity_min_disclosure_sample,
        )
    _log_identity(snapshot.feature_version, snapshot.feature_date)
    return PatientPropensity(
        client_id=snapshot.client_id,
        feature_date=snapshot.feature_date,
        feature_version=snapshot.feature_version,
        model_version=MODEL_VERSION,
        age_band=served_band,
        missing_age=age is None,
        below_minimum_age=below_minimum_age,
        low_confidence=not below_minimum_age and served_band is None,
        recommendations=recommendations,
    )


async def get_age_band_propensity(
    source: PropensitySource,
    settings: Settings,
    tenant_id: str,
    age_band: str,
    feature_date: date | None = None,
) -> AgeBandPropensity:
    """Ranqueia os procedimentos de uma faixa etária na clínica, sem recorte por paciente."""
    reject_future_date(feature_date)
    band = _configured_band(age_band, settings.age_bands)
    aggregate = await _fetch(
        source, tenant_id=tenant_id, age_band=band.label, feature_date=feature_date
    )
    if aggregate is None:
        raise AgeBandAggregateNotFoundError("A clínica não tem agregado para a faixa pedida.")
    require_honored_date(aggregate.feature_date, feature_date)
    _log_identity(aggregate.feature_version, aggregate.feature_date)
    return AgeBandPropensity(
        age_band=band.label,
        feature_date=aggregate.feature_date,
        feature_version=aggregate.feature_version,
        model_version=MODEL_VERSION,
        low_confidence=aggregate.sample_size < settings.propensity_min_sample,
        recommendations=rank_procedures(
            aggregate.procedures,
            age_band=band.label,
            sample_size=aggregate.sample_size,
            min_disclosure_sample=settings.propensity_min_disclosure_sample,
        ),
    )


def _configured_band(age_band: str, bands: list[AgeBand]) -> AgeBand:
    """Aceita só rótulo configurado: faixa livre viraria consulta que a fonte nunca conheceu."""
    match = next((band for band in bands if band.label == age_band), None)
    if match is None:
        raise UnknownAgeBandError("Faixa etária não configurada neste serviço.")
    return match


def rank_procedures(
    procedures: list[ProcedureShare],
    *,
    age_band: str | None,
    sample_size: int,
    min_disclosure_sample: int,
) -> list[ProcedurePropensity]:
    """Ordena por propensão, desempatando pelo identificador para o resultado ser reproduzível.

    Célula abaixo do piso de divulgação não sai de forma alguma. Suprimir só a evidência não
    bastaria: o `propensity_score` é o mesmo `share`, e de `k/n` em ponto flutuante se recupera o
    `n` por fração contínua, então o número reconstruído diria o que a frase omitida dizia.
    """
    if sample_size < min_disclosure_sample:
        return []
    ordered = sorted(procedures, key=lambda item: (-item.share, item.procedure_id))
    return [
        ProcedurePropensity(
            procedure_id=item.procedure_id,
            procedure_name=item.procedure_name,
            propensity_score=item.share,
            evidence=_evidence_for(item, age_band=age_band, sample_size=sample_size),
        )
        for item in ordered
    ]


def _evidence_for(
    procedure: ProcedureShare, *, age_band: str | None, sample_size: int
) -> PropensityEvidence:
    """Explica a recomendação só com o agregado: percentual, recorte e tamanho da amostra."""
    share_percent = round(procedure.share * 100, 1)
    return PropensityEvidence(
        share_percent=share_percent,
        sample_size=sample_size,
        summary=(
            f"{share_percent:.1f}% das {sample_size} pacientes "
            f"{_cohort_phrase(age_band)} nesta clínica realizaram {procedure.procedure_name}."
        ),
    )


def _cohort_phrase(age_band: str | None) -> str:
    """Lê o rótulo em voz de frase: a faixa aberta `65+` não cabe num "de 65+ anos"."""
    if age_band is None:
        return "atendidas"
    if age_band.endswith("+"):
        return f"de {age_band.removesuffix('+')} anos ou mais"
    return f"de {age_band} anos"


async def _aggregate_for(
    source: PropensitySource,
    settings: Settings,
    *,
    tenant_id: str,
    band: AgeBand | None,
    feature_date: date | None,
) -> tuple[AgeBandPropensitySnapshot | None, str | None]:
    """Serve a faixa quando ela sustenta a recomendação, e recai no geral da clínica quando não."""
    if band is not None:
        aggregate = await _fetch(
            source, tenant_id=tenant_id, age_band=band.label, feature_date=feature_date
        )
        if aggregate is not None and aggregate.sample_size >= settings.propensity_min_sample:
            return aggregate, band.label
    baseline = await _fetch(source, tenant_id=tenant_id, age_band=None, feature_date=feature_date)
    if baseline is None:
        logger.warning("A clínica não tem agregado de propensão: a resposta vai sem recomendação.")
    return baseline, None


async def _fetch(
    source: PropensitySource, *, tenant_id: str, age_band: str | None, feature_date: date | None
) -> AgeBandPropensitySnapshot | None:
    """Busca um agregado e confere a identidade dele antes de deixá-lo entrar na regra."""
    aggregate = await source.fetch_age_band_propensity(
        tenant_id=tenant_id, age_band=age_band, feature_date=feature_date
    )
    if aggregate is not None:
        _require_matching_aggregate(aggregate, tenant_id=tenant_id, age_band=age_band)
    return aggregate


def _age_of(snapshot: FeatureSnapshot) -> float | None:
    """Lê a idade do snapshot, e não do vetor, que descarta os valores com histórico curto.

    A fonte não expõe a idade em anos, e sim o limite inferior da faixa etária em que a paciente
    está na `feature_date` (0 para menor de idade, 18, 25, 35, 45, 55 e 65). As guardas abaixo
    tratam esse limite como a idade: casar a faixa só é exato enquanto todo limite inferior de
    `ML_AGE_BANDS` for também um limite da fonte, e a idade mínima erra para o lado seguro,
    barrando quem está na faixa do mínimo sem tê-lo alcançado.
    """
    if AGE_FEATURE not in snapshot.values:
        logger.warning(
            "A fonte não expõe a feature %s: sem ela toda recomendação cai no geral da clínica.",
            AGE_FEATURE,
        )
        return None
    return snapshot.values[AGE_FEATURE]


def _is_below_minimum_age(age: float | None, minimum_age: int) -> bool:
    """Idade abaixo do mínimo não recebe recomendação, e valor corrompido erra para o lado seguro.

    A idade aqui é o limite inferior da faixa que `_age_of` lê, não a idade em anos.

    A parte que depende de saber quais procedimentos são restritos a adultos não tem fonte neste
    serviço. Enquanto não tiver, a guarda é grossa: ninguém abaixo do mínimo recebe lista nenhuma.

    Idade negativa é corrompida e barra, por ser menor que o mínimo. Idade ausente ou `NaN` não
    barra, porque não dá para afirmar que é menor; acima do plausível também não, e as duas caem no
    agregado geral por não casarem faixa. A assimetria é deliberada: barrar é o erro barato, servir
    procedimento adulto a uma criança é o caro.
    """
    return age is not None and math.isfinite(age) and age < minimum_age


def _band_containing(age: float | None, bands: list[AgeBand]) -> AgeBand | None:
    """Casa o valor como inteiro, porque as faixas são contíguas em inteiros, não em reais.

    O valor é o limite inferior da faixa que `_age_of` lê, não a idade em anos.
    """
    if age is None:
        return None
    if not math.isfinite(age) or not 0 <= age <= MAX_PLAUSIBLE_AGE:
        logger.warning(
            "A fonte devolveu %s fora da faixa possível: a recomendação cai no geral da clínica.",
            AGE_FEATURE,
        )
        return None
    years = int(age)
    return next(
        (
            band
            for band in bands
            if band.min_age <= years and (band.max_age is None or years <= band.max_age)
        ),
        None,
    )


def _is_allowed_for(band: AgeBand | None, procedure: ProcedureShare) -> bool:
    """Deixa passar só o procedimento cuja faixa permitida contém a faixa inteira da paciente.

    `min_age` nulo é restrição não declarada, e não declarada não é recomendada a ninguém: só a
    clínica sabe se o procedimento é livre, e o diz com `min_age` zero. `max_age` nulo com
    `min_age` preenchido é mínima sem teto.

    A idade conhecida é a faixa, não os anos: exigir a faixa inteira dentro do permitido é o que
    impede um teto de 60 anos de alcançar uma paciente de 64 lida como 55. Sem faixa, não há idade
    para conferir, e só passa o procedimento declarado livre para qualquer idade.

    O filtro só remove: o `share` dos que ficam não é recalculado, pela regra 4 do ADR 0017.
    """
    if procedure.min_age is None:
        return False
    if procedure.min_age == 0 and procedure.max_age is None:
        return True
    if band is None or band.min_age < procedure.min_age:
        return False
    return procedure.max_age is None or (
        band.max_age is not None and band.max_age <= procedure.max_age
    )


def _require_matching_aggregate(
    aggregate: AgeBandPropensitySnapshot, *, tenant_id: str, age_band: str | None
) -> None:
    """Confere que o agregado recebido é da clínica e do recorte que foram pedidos."""
    _reject_if_diverged(
        [
            field
            for field, requested, received in (
                ("tenant_id", tenant_id, aggregate.tenant_id),
                ("age_band", age_band, aggregate.age_band),
            )
            if requested != received
        ]
    )


def _require_compatible_axes(
    snapshot: FeatureSnapshot, aggregate: AgeBandPropensitySnapshot
) -> None:
    """Recusa agregado de outra definição, ou posterior ao snapshot, que seria dado do futuro.

    A data servida é a do snapshot, a mais nova das duas: é ela que este teto prova ser o limite
    do que entrou no resultado, e é com ela que um replay devolve os mesmos dois insumos. O teto
    também dispensa conferir o corte pedido no agregado, que o snapshot já respeita.
    """
    diverged: list[str] = []
    if snapshot.feature_version != aggregate.feature_version:
        diverged.append("feature_version")
    if aggregate.feature_date > snapshot.feature_date:
        diverged.append("feature_date")
    _reject_if_diverged(diverged)


def _reject_if_diverged(diverged: list[str]) -> None:
    """Recusa nomeando o eixo que divergiu, sem escrever o valor que veio da fonte."""
    if diverged:
        logger.warning(
            "A fonte devolveu agregado que não corresponde ao pedido: %s.", ", ".join(diverged)
        )
        raise AggregateIdentityMismatchError(
            "A fonte devolveu agregado que não corresponde ao pedido."
        )


def _log_identity(feature_version: str, feature_date: date) -> None:
    """Registra os três eixos de identidade do resultado servido."""
    logger.info(
        "Propensão servida: model_version=%s feature_version=%s feature_date=%s.",
        MODEL_VERSION,
        feature_version,
        feature_date.isoformat(),
    )
