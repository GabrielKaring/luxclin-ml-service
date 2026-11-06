"""O ajuste do modelo do próximo procedimento de uma clínica sobre o conjunto de treino dela.

O algoritmo e os hiperparâmetros são os do ADR 0025, item 4 emendado, fixados antes de qualquer
medição. As métricas daqui são medidas dentro da amostra e não decidem nada (ADR 0025, item 6).
"""

import math
import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from threadpoolctl import threadpool_limits

from app.models.propensity import AgeBand
from app.services.next_procedure_service import TOP_K
from app.services.next_procedure_vector import feature_column_names
from app.training.dataset import TrainingSet

MINIMUM_TRAINING_UNITS = 300

ALGORITHM = "logreg"
HYPERPARAMETERS: dict[str, Any] = {
    "penalty": "l2",
    "C": 0.5,
    "solver": "lbfgs",
    "max_iter": 2000,
    "class_weight": None,
}

# As somas de ponto flutuante das bibliotecas numéricas mudam de ordem com o número de threads, e o
# arquivo mudaria de máquina para máquina sem que o dado mudasse.
_FIT_THREADS = 1


class BelowMinimumUnitsError(RuntimeError):
    """A soma dos pesos das transições da clínica fica abaixo do piso, e ela fica sem artefato."""

    def __init__(self, units: int) -> None:
        super().__init__(
            f"soma dos pesos das transições de treino {units}, abaixo do piso de "
            f"{MINIMUM_TRAINING_UNITS}"
        )


class SingleClassError(RuntimeError):
    """Todas as linhas da clínica têm o mesmo rótulo, e não há o que ordenar."""


class TrainingDidNotConvergeError(RuntimeError):
    """O ajuste parou sem convergir, e o modelo não é gravado."""


@dataclass(frozen=True)
class FittedModel:
    """O estimador ajustado e o que o manifest precisa saber dele."""

    estimator: Any
    classes: list[str]
    feature_columns: list[str]
    training_units: int
    in_sample_metrics: dict[str, Any]


def training_units(training_set: TrainingSet) -> int:
    """As unidades de treino: a soma dos `patients_count` das transições, e não o número delas."""
    return sum(training_set.weights)


def fit_model(
    training_set: TrainingSet,
    *,
    seed: int,
    age_bands: Sequence[AgeBand],
) -> FittedModel:
    """Ajusta a logística sobre as linhas da clínica, com o `patients_count` como `sample_weight`.

    Recusa antes de ajustar a clínica abaixo do piso e a que tem um rótulo só, e recusa o ajuste
    que não converge. O ajuste roda numa thread só, para que o mesmo dado e a mesma semente gravem
    o mesmo arquivo em qualquer máquina.
    """
    units = training_units(training_set)
    if units < MINIMUM_TRAINING_UNITS:
        raise BelowMinimumUnitsError(units)
    if len(set(training_set.labels)) < 2:
        raise SingleClassError("Todas as linhas de treino da clínica têm o mesmo rótulo.")
    columns = feature_column_names(training_set.catalog, age_bands=age_bands)
    rows = np.asarray(training_set.rows, dtype=np.float64)
    if rows.shape[1] != len(columns):
        raise ValueError("O vetor de treino não tem as colunas que o catálogo fixa.")
    labels = np.asarray(training_set.labels)
    weights = np.asarray(training_set.weights, dtype=np.float64)
    with threadpool_limits(limits=_FIT_THREADS):
        estimator = _fitted_estimator(seed, rows, labels, weights)
        probabilities = estimator.predict_proba(rows)
    classes = [str(label) for label in estimator.classes_]
    return FittedModel(
        estimator=estimator,
        classes=classes,
        feature_columns=columns,
        training_units=units,
        in_sample_metrics=_in_sample_metrics(probabilities, classes, training_set),
    )


def _fitted_estimator(
    seed: int,
    rows: np.ndarray[Any, Any],
    labels: np.ndarray[Any, Any],
    weights: np.ndarray[Any, Any],
) -> LogisticRegression:
    """Ajusta sem padronização, porque toda coluna é 0 ou 1, e o não convergir vira erro."""
    estimator = LogisticRegression(**HYPERPARAMETERS, random_state=seed)
    with warnings.catch_warnings():
        warnings.simplefilter("error", ConvergenceWarning)
        try:
            estimator.fit(rows, labels, sample_weight=weights)
        except ConvergenceWarning:
            raise TrainingDidNotConvergeError(
                "O ajuste do modelo não convergiu dentro de max_iter."
            ) from None
    return estimator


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
        scores = [-float(probability) for probability in row]
        top = sorted(range(len(classes)), key=scores.__getitem__)[:TOP_K]
        hits += weight * (index_of[label] in top)
    return {
        "scope": "in_sample",
        "description": (
            "medidas sobre as próprias transições de treino, ponderadas pelo patients_count; não "
            "são validação e não decidem nada"
        ),
        "log_loss": log_loss / total_weight,
        "hit_at_3": hits / total_weight,
    }
