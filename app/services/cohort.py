"""O que a propensão e o próximo procedimento têm em comum: a coorte etária da paciente.

A idade lida do snapshot, a faixa que ela casa, a guarda de idade mínima, a restrição clínica por
procedimento e a conferência de que um agregado pode entrar ao lado do snapshot.
"""

import logging
import math
from datetime import date

from app.models.features import FeatureSnapshot
from app.models.propensity import MAX_PLAUSIBLE_AGE, AgeBand, ClinicalAgeRestriction

logger = logging.getLogger(__name__)

AGE_FEATURE = "age_band_years"


class AggregateIdentityMismatchError(RuntimeError):
    """A fonte devolveu agregado de outra clínica, de outra faixa ou de outra versão."""


class UnknownAgeBandError(RuntimeError):
    """A faixa pedida não está entre as configuradas em `ML_AGE_BANDS`."""


def configured_band(age_band: str, bands: list[AgeBand]) -> AgeBand:
    """Aceita só rótulo configurado: faixa livre viraria consulta que a fonte nunca conheceu."""
    match = next((band for band in bands if band.label == age_band), None)
    if match is None:
        raise UnknownAgeBandError("Faixa etária não configurada neste serviço.")
    return match


def cohort_phrase(age_band: str | None) -> str:
    """Lê o rótulo em voz de frase: a faixa aberta `65+` não cabe num "de 65+ anos"."""
    if age_band is None:
        return "atendidas"
    if age_band.endswith("+"):
        return f"de {age_band.removesuffix('+')} anos ou mais"
    return f"de {age_band} anos"


def age_of(snapshot: FeatureSnapshot) -> float | None:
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


def is_below_minimum_age(age: float | None, minimum_age: int) -> bool:
    """Idade abaixo do mínimo não recebe recomendação, e valor corrompido erra para o lado seguro.

    A idade aqui é o limite inferior da faixa que `age_of` lê, não a idade em anos.

    A parte que depende de saber quais procedimentos são restritos a adultos não tem fonte neste
    serviço. Enquanto não tiver, a guarda é grossa: ninguém abaixo do mínimo recebe lista nenhuma.

    Idade negativa é corrompida e barra, por ser menor que o mínimo. Idade ausente ou `NaN` não
    barra, porque não dá para afirmar que é menor; acima do plausível também não, e as duas caem no
    agregado geral por não casarem faixa. A assimetria é deliberada: barrar é o erro barato, servir
    procedimento adulto a uma criança é o caro.
    """
    return age is not None and math.isfinite(age) and age < minimum_age


def band_containing(age: float | None, bands: list[AgeBand]) -> AgeBand | None:
    """A faixa de `matching_band`, avisando quando o valor está fora da faixa possível."""
    if age is not None and not _is_plausible_age(age):
        logger.warning(
            "A fonte devolveu %s fora da faixa possível: a recomendação cai no geral da clínica.",
            AGE_FEATURE,
        )
    return matching_band(age, bands)


def matching_band(age: float | None, bands: list[AgeBand]) -> AgeBand | None:
    """Casa o valor como inteiro, porque as faixas são contíguas em inteiros, não em reais.

    O valor é o limite inferior da faixa que `age_of` lê, não a idade em anos. Fora da faixa
    possível, não casa nenhuma.
    """
    if age is None or not _is_plausible_age(age):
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


def _is_plausible_age(age: float) -> bool:
    return math.isfinite(age) and 0 <= age <= MAX_PLAUSIBLE_AGE


def is_allowed_for(band: AgeBand | None, procedure: ClinicalAgeRestriction) -> bool:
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


def require_compatible_axes(
    snapshot: FeatureSnapshot, *, feature_version: str, feature_date: date
) -> None:
    """Recusa agregado de outra definição, ou posterior ao snapshot, que seria dado do futuro.

    A data servida é a do snapshot, a mais nova das duas: é ela que este teto prova ser o limite
    do que entrou no resultado, e é com ela que um replay devolve os mesmos dois insumos. O teto
    também dispensa conferir o corte pedido no agregado, que o snapshot já respeita.
    """
    diverged: list[str] = []
    if snapshot.feature_version != feature_version:
        diverged.append("feature_version")
    if feature_date > snapshot.feature_date:
        diverged.append("feature_date")
    reject_diverged_aggregate(diverged)


def reject_diverged_aggregate(diverged: list[str]) -> None:
    """Recusa nomeando o eixo que divergiu, sem escrever o valor que veio da fonte."""
    if diverged:
        logger.warning(
            "A fonte devolveu agregado que não corresponde ao pedido: %s.", ", ".join(diverged)
        )
        raise AggregateIdentityMismatchError(
            "A fonte devolveu agregado que não corresponde ao pedido."
        )
