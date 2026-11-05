"""O ajuste do modelo do próximo procedimento de uma clínica sobre o conjunto de treino dela.

Os dois candidatos e os hiperparâmetros são os do ADR 0025, item 4, fixados antes de qualquer
medição. As métricas daqui são medidas dentro da amostra e não decidem nada (ADR 0025, item 6).
"""

import math
import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal

import numpy as np
from sklearn import config_context
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from app.models.propensity import AgeBand
from app.training.dataset import VOLUME_FEATURES, TrainingSet

Algorithm = Literal["hgb", "logreg"]

ALGORITHMS: tuple[Algorithm, ...] = ("hgb", "logreg")
MINIMUM_TRAINING_UNITS = 300
TOP_K = 3

HYPERPARAMETERS: dict[Algorithm, dict[str, Any]] = {
    "logreg": {
        "penalty": "l2",
        "C": 0.5,
        "solver": "lbfgs",
        "max_iter": 2000,
        "class_weight": None,
    },
    "hgb": {
        "learning_rate": 0.05,
        "max_iter": 200,
        "max_leaf_nodes": 15,
        "min_samples_leaf": 40,
        "l2_regularization": 1.0,
        "early_stopping": False,
        "class_weight": None,
    },
}

_UNITS_DECIMALS = 6
# O gradient boosting grava no estimador quantas threads usou, e o arquivo mudaria de máquina para
# máquina sem que o modelo mudasse.
_FIT_THREADS = 1


class BelowMinimumUnitsError(RuntimeError):
    """A clínica tem menos unidades de treino que o piso, e fica sem artefato."""

    def __init__(self, units: int) -> None:
        super().__init__(f"{units} unidades de treino, abaixo do piso de {MINIMUM_TRAINING_UNITS}")


class SingleClassError(RuntimeError):
    """Todas as linhas da clínica têm o mesmo rótulo, e não há o que ordenar."""


class TrainingDidNotConvergeError(RuntimeError):
    """O ajuste parou sem convergir, e o modelo não é gravado."""


@dataclass(frozen=True)
class FeatureColumn:
    name: str
    standardized: bool


@dataclass(frozen=True)
class FittedModel:
    """O estimador ajustado e o que o manifest precisa saber dele."""

    estimator: Any
    classes: list[str]
    feature_columns: list[str]
    training_units: int
    in_sample_metrics: dict[str, Any]


def feature_columns(catalog: Sequence[str], age_bands: Sequence[AgeBand]) -> list[FeatureColumn]:
    """Os nomes das colunas na ordem do `build_feature_vector`, e quais delas são padronizadas.

    Só as contagens, os `log1p` dos dias e os volumes são padronizados; o one-hot, a interação e o
    indicador de nunca feito ficam em 0 e 1.
    """
    bands = [f"age_band={band.label}" for band in age_bands] + ["age_band=none"]
    last = [f"last_procedure={procedure_id}" for procedure_id in catalog]
    interaction = [f"{band}&{procedure}" for band in bands for procedure in last]
    columns = [FeatureColumn(name, standardized=False) for name in bands + last + interaction]
    for procedure_id in catalog:
        columns += [
            FeatureColumn(f"count_lifetime={procedure_id}", standardized=True),
            FeatureColumn(f"log1p_days_since_last={procedure_id}", standardized=True),
            FeatureColumn(f"never_done={procedure_id}", standardized=False),
        ]
    columns += [FeatureColumn(feature, standardized=True) for feature in VOLUME_FEATURES]
    return columns


def training_units(training_set: TrainingSet) -> int:
    """As unidades de treino: a soma dos pesos, que é 1 por unidade, e não o número de linhas."""
    return math.floor(round(sum(training_set.weights), _UNITS_DECIMALS))


def fit_model(
    training_set: TrainingSet,
    *,
    algorithm: Algorithm,
    seed: int,
    age_bands: Sequence[AgeBand],
) -> FittedModel:
    """Ajusta o candidato sobre as linhas da clínica, com os pesos 1/k como `sample_weight`.

    Recusa antes de ajustar a clínica abaixo do piso de unidades e a que tem um rótulo só, e recusa
    o ajuste que não converge. O ajuste roda numa thread só, para que o mesmo dado e a mesma
    semente gravem o mesmo arquivo em qualquer máquina.
    """
    units = training_units(training_set)
    if units < MINIMUM_TRAINING_UNITS:
        raise BelowMinimumUnitsError(units)
    if len(set(training_set.labels)) < 2:
        raise SingleClassError("Todas as linhas de treino da clínica têm o mesmo rótulo.")
    columns = feature_columns(training_set.catalog, age_bands)
    rows = np.asarray(training_set.rows, dtype=np.float64)
    if rows.shape[1] != len(columns):
        raise ValueError("O vetor de treino não tem as colunas que o catálogo fixa.")
    labels = np.asarray(training_set.labels)
    weights = np.asarray(training_set.weights, dtype=np.float64)
    with threadpool_limits(limits=_FIT_THREADS):
        estimator = _fitted_estimator(algorithm, seed, columns, rows, labels, weights)
        probabilities = estimator.predict_proba(rows)
    classes = [str(label) for label in estimator.classes_]
    return FittedModel(
        estimator=estimator,
        classes=classes,
        feature_columns=[column.name for column in columns],
        training_units=units,
        in_sample_metrics=_in_sample_metrics(probabilities, classes, training_set),
    )


def _fitted_estimator(
    algorithm: Algorithm,
    seed: int,
    columns: Sequence[FeatureColumn],
    rows: np.ndarray[Any, Any],
    labels: np.ndarray[Any, Any],
    weights: np.ndarray[Any, Any],
) -> Any:
    """Ajusta com os pesos em todo passo que aprende com as linhas, e o não convergir vira erro.

    Na logística, o roteamento de metadados do scikit-learn, ligado só durante o ajuste, leva o
    mesmo `sample_weight` ao padronizador e ao classificador, e cada unidade pesa 1 nos dois.
    """
    with config_context(enable_metadata_routing=True), warnings.catch_warnings():
        warnings.simplefilter("error", ConvergenceWarning)
        estimator = _estimator(algorithm, seed, columns)
        try:
            estimator.fit(rows, labels, sample_weight=weights)
        except ConvergenceWarning:
            raise TrainingDidNotConvergeError(
                "O ajuste do modelo não convergiu dentro de max_iter."
            ) from None
    return estimator


def _estimator(algorithm: Algorithm, seed: int, columns: Sequence[FeatureColumn]) -> Any:
    if algorithm == "hgb":
        return HistGradientBoostingClassifier(**HYPERPARAMETERS["hgb"], random_state=seed)
    standardized = [index for index, column in enumerate(columns) if column.standardized]
    scaler = StandardScaler().set_fit_request(sample_weight=True)
    columns_scaler = ColumnTransformer(
        [("standardized", scaler, standardized)], remainder="passthrough"
    )
    classifier = LogisticRegression(**HYPERPARAMETERS["logreg"], random_state=seed)
    return Pipeline(
        [("scale", columns_scaler), ("classifier", classifier.set_fit_request(sample_weight=True))]
    )


def _in_sample_metrics(
    probabilities: np.ndarray[Any, Any], classes: list[str], training_set: TrainingSet
) -> dict[str, Any]:
    """Log-loss e hit@3 ponderados sobre as próprias linhas de treino."""
    index_of = {label: position for position, label in enumerate(classes)}
    smallest = float(np.finfo(np.float64).tiny)
    total_weight = sum(training_set.weights)
    log_loss = 0.0
    hits = 0.0
    for row, label, weight in zip(
        probabilities, training_set.labels, training_set.weights, strict=True
    ):
        log_loss -= weight * math.log(max(float(row[index_of[label]]), smallest))
        top = sorted(range(len(classes)), key=lambda position: -float(row[position]))[:TOP_K]
        hits += weight * (index_of[label] in top)
    return {
        "scope": "in_sample",
        "description": (
            "medidas sobre as próprias linhas de treino, ponderadas pelos pesos 1/k; não são "
            "validação e não decidem nada"
        ),
        "log_loss": log_loss / total_weight,
        "hit_at_3": hits / total_weight,
    }
