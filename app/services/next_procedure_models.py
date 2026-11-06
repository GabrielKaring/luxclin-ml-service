"""Os modelos que servem a rota do paciente do próximo procedimento, e a carga dos artefatos.

A regra v0.3 serve toda clínica por padrão. Com `ML_NEXT_PROCEDURE_SERVED_MODEL=trained`, a clínica
com artefato em `ML_NEXT_PROCEDURE_MODEL_DIR/<tenant_id>/` é servida pelo modelo treinado dela, e a
sem artefato recai na regra (ADR 0025, itens 5 a 7).
"""

import hashlib
import io
import json
import logging
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from types import MappingProxyType
from typing import Any, Protocol

import joblib

from app.core.config import Settings
from app.gateways.feature_store import is_safe_identifier
from app.models.features import FeatureSnapshot, FeatureValues
from app.models.next_procedure import (
    NextProcedureRule,
    NextProcedureSuggestion,
    ProcedureSequenceSnapshot,
    ProcedureTransition,
)
from app.models.propensity import AgeBand, PropensityEvidence
from app.services.cohort import is_allowed_for, require_compatible_axes
from app.services.feature_service import SnapshotIdentityMismatchError
from app.services.next_procedure_service import (
    MODEL_VERSION,
    NextProcedureSource,
    ProcedureHistory,
    ServedSuggestions,
    evidence_for,
    fetch_sequences,
    rule_suggestions,
    suggestion_for,
)
from app.services.next_procedure_vector import (
    age_band_of,
    build_feature_vector,
    feature_column_names,
    feature_vector,
)

logger = logging.getLogger(__name__)

_LIST_LENGTH = 3
_SHA256_HEX_LENGTH = 64


class InconsistentArtifactError(RuntimeError):
    """Um artefato não confere com o próprio manifest, ou colide com outro: a subida para."""


class NextProcedureModel(Protocol):
    """O que a rota do paciente precisa de um modelo do próximo procedimento."""

    @property
    def model_version(self) -> str: ...

    def require_compatible(self, snapshot: FeatureSnapshot) -> None:
        """Recusa o snapshot cuja definição de feature o modelo não conhece."""
        ...

    async def suggest(
        self,
        source: NextProcedureSource,
        settings: Settings,
        snapshot: FeatureSnapshot,
        *,
        tenant_id: str,
        last: ProcedureHistory,
        band: AgeBand | None,
        feature_date: date | None,
    ) -> ServedSuggestions: ...


class RuleModel:
    """A regra v0.3: o que a coorte da paciente costuma fazer depois do último procedimento."""

    model_version = MODEL_VERSION

    def require_compatible(self, snapshot: FeatureSnapshot) -> None:
        """A regra confere cada agregado contra o snapshot quando o lê."""

    async def suggest(
        self,
        source: NextProcedureSource,
        settings: Settings,
        snapshot: FeatureSnapshot,
        *,
        tenant_id: str,
        last: ProcedureHistory,
        band: AgeBand | None,
        feature_date: date | None,
    ) -> ServedSuggestions:
        return await rule_suggestions(
            source,
            settings,
            snapshot,
            tenant_id=tenant_id,
            last=last,
            band=band,
            feature_date=feature_date,
        )


RULE_MODEL = RuleModel()


@dataclass(frozen=True)
class TrainedModel:
    """O modelo treinado de uma clínica, carregado do artefato dela e só lido depois disso."""

    model_version: str
    model_sha256: str
    feature_version: str
    feature_date: date
    catalog: tuple[str, ...]
    classes: tuple[str, ...]
    training_units: int
    estimator: Any

    def require_compatible(self, snapshot: FeatureSnapshot) -> None:
        """Recusa o snapshot de outra `feature_version`: o vetor sairia de outra definição."""
        if snapshot.feature_version != self.feature_version:
            logger.warning(
                "A fonte devolveu snapshot que não corresponde ao modelo servido: feature_version."
            )
            raise SnapshotIdentityMismatchError(
                "A fonte devolveu snapshot que não corresponde ao modelo servido."
            )

    def ranking(
        self, values: FeatureValues, age_bands: Sequence[AgeBand]
    ) -> list[tuple[str, float]]:
        """O catálogo inteiro por probabilidade decrescente, e no empate pelo menor id.

        Procedimento do catálogo que nunca foi rótulo não é classe do modelo e fica com zero.
        """
        return self._ranked(build_feature_vector(values, self.catalog, age_bands=age_bands))

    def ranking_after(
        self, values: FeatureValues, age_bands: Sequence[AgeBand], last: ProcedureHistory
    ) -> list[tuple[str, float]]:
        """A ordem do modelo com o último procedimento `last`, antes do filtro do par."""
        return self._ranked(
            feature_vector(
                age_band_of(values, age_bands), last.procedure_id, self.catalog, age_bands=age_bands
            )
        )

    def _ranked(self, vector: list[float]) -> list[tuple[str, float]]:
        probabilities = dict(
            zip(
                self.classes,
                (float(value) for value in self.estimator.predict_proba([vector])[0]),
                strict=True,
            )
        )
        candidates = set(self.catalog) | set(self.classes)
        return sorted(
            ((candidate, probabilities.get(candidate, 0.0)) for candidate in candidates),
            key=lambda item: (-item[1], item[0]),
        )

    async def suggest(
        self,
        source: NextProcedureSource,
        settings: Settings,
        snapshot: FeatureSnapshot,
        *,
        tenant_id: str,
        last: ProcedureHistory,
        band: AgeBand | None,
        feature_date: date | None,
    ) -> ServedSuggestions:
        """Segue a ordem do modelo e serve só o par que a faixa ou o geral divulgaria.

        O par vem da faixa quando ela sai e o tem acima do piso de divulgação, e do geral quando
        não. O geral só é buscado quando a faixa não serve o candidato, e com a faixa servida ele só
        entra se a diferença entre as duas coortes também alcança o piso.
        """
        cohorts = _DisclosedCohorts(
            source,
            settings,
            snapshot,
            tenant_id=tenant_id,
            procedure_id=last.procedure_id,
            band=band,
            feature_date=feature_date,
        )
        await cohorts.load_band()
        last_date = snapshot.feature_date - timedelta(days=last.days_since)
        suggestions: list[NextProcedureSuggestion] = []
        for procedure_id, probability in self.ranking_after(
            snapshot.values, settings.age_bands, last
        ):
            if len(suggestions) == _LIST_LENGTH:
                break
            pair = await cohorts.pair_for(procedure_id)
            if pair is None:
                continue
            transition, aggregate, age_band = pair
            rule = self._rule_for(transition, aggregate, probability=probability, age_band=age_band)
            suggestions.append(
                suggestion_for(
                    rule,
                    age_band=age_band,
                    last_date=last_date,
                    feature_date=snapshot.feature_date,
                )
            )
        return ServedSuggestions(
            aggregate=await cohorts.served_aggregate(),
            served_band=cohorts.served_band,
            suggestions=tuple(suggestions),
        )

    def _rule_for(
        self,
        transition: ProcedureTransition,
        aggregate: ProcedureSequenceSnapshot,
        *,
        probability: float,
        age_band: str | None,
    ) -> NextProcedureRule:
        """A sugestão com a probabilidade do modelo, a janela do agregado e a frase dele."""
        cohort_evidence = evidence_for(
            transition,
            aggregate,
            confidence=transition.patients_count / aggregate.cohort_size,
            age_band=age_band,
        )
        return NextProcedureRule(
            procedure_id=transition.procedure_id,
            procedure_name=transition.procedure_name,
            support_count=transition.patients_count,
            confidence=probability,
            lift=None,
            days_p25=transition.days_p25,
            days_median=transition.days_median,
            days_p75=transition.days_p75,
            evidence=PropensityEvidence(
                share_percent=cohort_evidence.share_percent,
                sample_size=cohort_evidence.sample_size,
                summary=(
                    f"Modelo treinado com {self.training_units} retornos desta clínica; "
                    f"{_lowercase_first(cohort_evidence.summary)}"
                ),
            ),
        )


class _DisclosedCohorts:
    """Os agregados da faixa e do geral do último procedimento, lidos uma vez por resposta."""

    def __init__(
        self,
        source: NextProcedureSource,
        settings: Settings,
        snapshot: FeatureSnapshot,
        *,
        tenant_id: str,
        procedure_id: str,
        band: AgeBand | None,
        feature_date: date | None,
    ) -> None:
        self._source = source
        self._settings = settings
        self._snapshot = snapshot
        self._tenant_id = tenant_id
        self._procedure_id = procedure_id
        self._band = band
        self._feature_date = feature_date
        self._band_aggregate: ProcedureSequenceSnapshot | None = None
        self._general: ProcedureSequenceSnapshot | None = None
        self._general_fetched = False

    @property
    def served_band(self) -> str | None:
        """A faixa da paciente, quando a coorte dela sai; nulo quando quem serve é o geral."""
        served = self._served_band_aggregate()
        return served.age_band if served is not None else None

    async def load_band(self) -> None:
        if self._band is not None:
            self._band_aggregate = await self._fetch(self._band.label)

    async def served_aggregate(self) -> ProcedureSequenceSnapshot | None:
        """A coorte servida: a faixa quando ela sai, e o geral quando não."""
        return self._served_band_aggregate() or await self._general_aggregate()

    async def pair_for(
        self, procedure_id: str
    ) -> tuple[ProcedureTransition, ProcedureSequenceSnapshot, str | None] | None:
        """O par (último → candidato) divulgável, da faixa antes do geral, com a faixa de origem."""
        band_aggregate = self._served_band_aggregate()
        if band_aggregate is not None:
            transition = self._disclosed(band_aggregate, procedure_id)
            if transition is not None:
                return transition, band_aggregate, band_aggregate.age_band
        general = await self._general_aggregate()
        if general is None or not self._general_completes(general):
            return None
        transition = self._disclosed(general, procedure_id)
        return None if transition is None else (transition, general, None)

    def _served_band_aggregate(self) -> ProcedureSequenceSnapshot | None:
        """O agregado da faixa quando a coorte dela sai."""
        band_aggregate = self._band_aggregate
        if band_aggregate is None or not self._is_disclosed(band_aggregate):
            return None
        return band_aggregate

    def _general_completes(self, general: ProcedureSequenceSnapshot) -> bool:
        """Com a faixa servida, a diferença entre as coortes é uma célula e segue o mesmo piso."""
        if not self._is_disclosed(general):
            return False
        band_aggregate = self._served_band_aggregate()
        if band_aggregate is None:
            return True
        difference = general.cohort_size - band_aggregate.cohort_size
        return difference >= self._settings.propensity_min_disclosure_sample

    def _disclosed(
        self, aggregate: ProcedureSequenceSnapshot, procedure_id: str
    ) -> ProcedureTransition | None:
        """A transição do candidato, se a célula dela sai e o filtro clínico a deixa passar."""
        return next(
            (
                transition
                for transition in aggregate.next_procedures
                if transition.procedure_id == procedure_id
                and transition.patients_count >= self._settings.propensity_min_disclosure_sample
                and (
                    not self._settings.propensity_clinical_filter_enabled
                    or is_allowed_for(self._band, transition)
                )
            ),
            None,
        )

    def _is_disclosed(self, aggregate: ProcedureSequenceSnapshot) -> bool:
        return aggregate.cohort_size >= self._settings.propensity_min_disclosure_sample

    async def _general_aggregate(self) -> ProcedureSequenceSnapshot | None:
        if not self._general_fetched:
            self._general = await self._fetch(None)
            self._general_fetched = True
        return self._general

    async def _fetch(self, age_band: str | None) -> ProcedureSequenceSnapshot | None:
        aggregate = await fetch_sequences(
            self._source,
            tenant_id=self._tenant_id,
            procedure_id=self._procedure_id,
            age_band=age_band,
            feature_date=self._feature_date,
        )
        if aggregate is not None:
            require_compatible_axes(
                self._snapshot,
                feature_version=aggregate.feature_version,
                feature_date=aggregate.feature_date,
            )
        return aggregate


def _lowercase_first(sentence: str) -> str:
    return sentence[:1].lower() + sentence[1:]


@dataclass(frozen=True)
class NextProcedureModels:
    """Os modelos treinados carregados, por clínica, e a regra para a clínica sem artefato."""

    trained: Mapping[str, TrainedModel]

    def model_for(self, tenant_id: str) -> NextProcedureModel:
        return self.trained.get(tenant_id, RULE_MODEL)


RULE_ONLY = NextProcedureModels(trained=MappingProxyType({}))


def load_next_procedure_models(settings: Settings) -> NextProcedureModels:
    """Carrega os artefatos quando o modelo servido é o treinado; com a regra, nada é lido.

    O formato do artefato é o do treino, importado aqui para que a regra não carregue o pacote de
    treino nem o scikit-learn.
    """
    if settings.next_procedure_served_model == "rule":
        return RULE_ONLY
    from app.training.artifact import MANIFEST_FILENAME, MODEL_FILENAME, model_version_for

    root = settings.next_procedure_model_dir.resolve()
    if not root.is_dir():
        raise InconsistentArtifactError("Diretório de modelos do próximo procedimento ausente.")
    trained: dict[str, TrainedModel] = {}
    for directory in sorted(path for path in root.iterdir() if path.is_dir()):
        manifest_path = directory / MANIFEST_FILENAME
        model_path = directory / MODEL_FILENAME
        if not manifest_path.exists() and not model_path.exists():
            continue
        tenant_id = directory.name
        if not is_safe_identifier(tenant_id) or directory.is_symlink():
            raise InconsistentArtifactError("Artefato em diretório que não é de uma clínica.")
        tenant_root = directory.resolve()
        manifest = _read_manifest(_inside(tenant_root, manifest_path), tenant_id)
        feature_date = _feature_date_of(manifest, tenant_id)
        if manifest["model_version"] != model_version_for(manifest["model_sha256"]):
            raise InconsistentArtifactError(
                f"model_version do artefato de {tenant_id} não corresponde ao desenho e ao sha256."
            )
        expected_columns = feature_column_names(manifest["catalog"], age_bands=settings.age_bands)
        if manifest["feature_columns"] != expected_columns:
            raise InconsistentArtifactError(
                f"Colunas do modelo de {tenant_id} divergem das faixas configuradas."
            )
        estimator = _load_estimator(_inside(tenant_root, model_path), tenant_id, manifest)
        trained[tenant_id] = TrainedModel(
            model_version=manifest["model_version"],
            model_sha256=manifest["model_sha256"],
            feature_version=manifest["feature_version"],
            feature_date=feature_date,
            catalog=tuple(manifest["catalog"]),
            classes=tuple(manifest["classes"]),
            training_units=manifest["training_units"],
            estimator=estimator,
        )
    _reject_shared_identity(trained)
    for tenant_id, model in trained.items():
        logger.info(
            "Modelo do próximo procedimento carregado: tenant_id=%s model_version=%s "
            "model_sha256=%s feature_date=%s.",
            tenant_id,
            model.model_version,
            model.model_sha256,
            model.feature_date.isoformat(),
        )
    logger.info("Modelos do próximo procedimento carregados: clinicas=%d.", len(trained))
    return NextProcedureModels(trained=MappingProxyType(trained))


def _inside(root: Path, path: Path) -> Path:
    """O arquivo resolvido, que tem de continuar dentro do diretório da própria clínica."""
    resolved = path.resolve()
    if not resolved.is_relative_to(root) or not resolved.is_file():
        raise InconsistentArtifactError(f"Artefato incompleto ou fora do diretório: {path.name}.")
    return resolved


_MANIFEST_FIELDS: dict[str, type] = {
    "model_version": str,
    "model_sha256": str,
    "feature_version": str,
    "feature_date": str,
    "catalog": list,
    "classes": list,
    "feature_columns": list,
    "training_units": int,
}


def _read_manifest(path: Path, tenant_id: str) -> dict[str, Any]:
    """Lê o manifest e confere os campos que a carga e a rota usam, antes de tocar no modelo."""
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise InconsistentArtifactError(f"Manifest ilegível no artefato de {tenant_id}.") from exc
    if not isinstance(manifest, dict) or any(
        not isinstance(manifest.get(field), kind) or isinstance(manifest.get(field), bool)
        for field, kind in _MANIFEST_FIELDS.items()
    ):
        raise InconsistentArtifactError(f"Manifest incompleto no artefato de {tenant_id}.")
    if len(manifest["model_sha256"]) != _SHA256_HEX_LENGTH or not all(
        isinstance(item, str) for item in manifest["catalog"] + manifest["classes"]
    ):
        raise InconsistentArtifactError(f"Manifest incompleto no artefato de {tenant_id}.")
    return manifest


def _feature_date_of(manifest: dict[str, Any], tenant_id: str) -> date:
    """A data de referência do treino, que a avaliação confere contra o T dela."""
    try:
        return date.fromisoformat(manifest["feature_date"])
    except ValueError as exc:
        raise InconsistentArtifactError(f"Manifest incompleto no artefato de {tenant_id}.") from exc


def _load_estimator(path: Path, tenant_id: str, manifest: dict[str, Any]) -> Any:
    """Desserializa só os bytes cujo sha256 confere com o manifest: o joblib executa código."""
    content = path.read_bytes()
    if hashlib.sha256(content).hexdigest() != manifest["model_sha256"]:
        raise InconsistentArtifactError(
            f"sha256 do modelo de {tenant_id} diverge do manifest do artefato."
        )
    estimator = joblib.load(io.BytesIO(content))
    if [str(label) for label in getattr(estimator, "classes_", [])] != manifest["classes"]:
        raise InconsistentArtifactError(
            f"Classes do modelo de {tenant_id} divergem do manifest do artefato."
        )
    return estimator


def _reject_shared_identity(trained: Mapping[str, TrainedModel]) -> None:
    """Cada clínica tem o próprio artefato, e cada artefato o próprio `model_version`.

    O mesmo sha256 em duas clínicas é o modelo de uma servindo a outra; o mesmo `model_version` com
    sha256 diferentes são dois artefatos indistinguíveis na resposta (ADR 0025, itens 6 e 7).
    """
    versions: set[str] = set()
    hashes: set[str] = set()
    for model in trained.values():
        if model.model_sha256 in hashes:
            raise InconsistentArtifactError("O mesmo artefato em duas clínicas.")
        if model.model_version in versions:
            raise InconsistentArtifactError(
                f"Dois artefatos diferentes com o model_version {model.model_version}."
            )
        hashes.add(model.model_sha256)
        versions.add(model.model_version)
