"""A gravação do artefato de uma clínica: o `model.joblib` e o `manifest.json` (ADR 0025, item 6).

O `model_version` identifica o artefato pelo sha256 do `model.joblib` gravado, e por isso vai no
manifest, e não dentro do joblib (ADR 0025, item 7).
"""

import contextlib
import hashlib
import json
import os
from pathlib import Path
from typing import Any

import joblib

from app.training.dataset import TrainingSet
from app.training.train import ALGORITHM, HYPERPARAMETERS, FittedModel

MODEL_DESIGN_VERSION = "trained-next-procedure-0.4.0"
MODEL_FILENAME = "model.joblib"
MANIFEST_FILENAME = "manifest.json"
MODEL_VERSION_HASH_LENGTH = 8

_PARTIAL_SUFFIX = ".partial"


class OutputDirectoryTakenError(RuntimeError):
    """O diretório de saída da clínica já existe, e o comando não sobrescreve artefato."""


def model_version_for(model_sha256: str) -> str:
    """O desenho seguido dos primeiros caracteres do sha256 do arquivo do modelo."""
    return f"{MODEL_DESIGN_VERSION}+{model_sha256[:MODEL_VERSION_HASH_LENGTH]}"


def write_artifact(
    directory: Path,
    fitted: FittedModel,
    training_set: TrainingSet,
    *,
    seed: int,
) -> dict[str, Any]:
    """Grava o modelo, calcula o sha256 do arquivo gravado e grava o manifest que o descreve.

    O diretório da clínica tem de ser novo: artefato anterior nunca é sobrescrito. Cada arquivo é
    escrito com outro nome e só depois ganha o definitivo; se a gravação falha, o que esta chamada
    escreveu é removido, e o erro segue. O diretório criado por outro processo depois da checagem do
    comando é dele, e fica intocado.
    """
    directory.parent.mkdir(parents=True, exist_ok=True)
    try:
        directory.mkdir()
    except FileExistsError as exc:
        raise OutputDirectoryTakenError from exc
    model_path = directory / MODEL_FILENAME
    manifest_path = directory / MANIFEST_FILENAME
    written = [_partial(model_path), _partial(manifest_path), model_path, manifest_path]
    try:
        joblib.dump(fitted.estimator, _partial(model_path))
        model_sha256 = hashlib.sha256(_partial(model_path).read_bytes()).hexdigest()
        manifest = _manifest(
            fitted,
            training_set,
            tenant_id=directory.name,
            seed=seed,
            model_sha256=model_sha256,
        )
        _partial(manifest_path).write_text(
            json.dumps(manifest, allow_nan=False, ensure_ascii=False, indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        os.replace(_partial(model_path), model_path)
        os.replace(_partial(manifest_path), manifest_path)
    except BaseException:
        _remove(written, directory)
        raise
    return manifest


def _remove(written: list[Path], directory: Path) -> None:
    """Desfaz uma gravação interrompida, só com o que ela mesma criou."""
    for path in written:
        path.unlink(missing_ok=True)
    with contextlib.suppress(OSError):
        directory.rmdir()


def _manifest(
    fitted: FittedModel,
    training_set: TrainingSet,
    *,
    tenant_id: str,
    seed: int,
    model_sha256: str,
) -> dict[str, Any]:
    return {
        "tenant_id": tenant_id,
        "model_version": model_version_for(model_sha256),
        "algorithm": ALGORITHM,
        "hyperparameters": dict(HYPERPARAMETERS),
        "seed": seed,
        "feature_date": training_set.feature_date.isoformat(),
        "training_units": fitted.training_units,
        "training_transitions": len(training_set.rows),
        "training_set_sha256": training_set.sha256,
        "catalog": training_set.catalog,
        "feature_columns": fitted.feature_columns,
        "classes": fitted.classes,
        "feature_version": training_set.feature_version,
        "in_sample_metrics": fitted.in_sample_metrics,
        "model_sha256": model_sha256,
    }


def _partial(path: Path) -> Path:
    return path.with_name(path.name + _PARTIAL_SUFFIX)
