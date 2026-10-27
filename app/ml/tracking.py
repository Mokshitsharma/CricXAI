"""MLflow experiment tracking + model registry (local, free, no server).

MLflow 3.x refuses the plain ``./mlruns`` file backend, so runs are stored in a
local SQLite file ``./mlflow.db`` (artifacts under ``./mlruns``), both
git-ignored, unless ``MLFLOW_TRACKING_URI`` is set. Browse with::

    mlflow ui --backend-store-uri sqlite:///mlflow.db

MLflow is optional at serve time: it is imported lazily, only by the training
and evaluation scripts.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

EXPERIMENT_TRAIN = "cricxai-train"
EXPERIMENT_BASELINES = "cricxai-baselines"


def _mlflow():
    import mlflow

    uri = os.environ.get("MLFLOW_TRACKING_URI") or f"sqlite:///{Path('mlflow.db').resolve().as_posix()}"
    mlflow.set_tracking_uri(uri)
    return mlflow


def _flat_numeric(d: dict, prefix: str = "") -> dict[str, float]:
    out: dict[str, float] = {}
    for k, v in d.items():
        key = f"{prefix}{k}"
        if isinstance(v, bool):
            continue
        if isinstance(v, (int, float)) and v is not None:
            out[key] = float(v)
        elif isinstance(v, dict):
            out.update(_flat_numeric(v, f"{key}."))
    return out


def log_training(
    version: str,
    params: dict[str, Any],
    metrics: dict[str, dict],
    saved: dict[str, Path],
    tags: dict[str, str],
    models: dict[str, Any] | None = None,
    register: bool = False,
) -> str:
    """One MLflow run per training job. Returns the run id.

    ``models`` maps model_id -> fitted sklearn-API estimator; when given and
    ``register`` is true each is logged with ``mlflow.sklearn`` and registered
    as ``cricxai-<model_id>`` in the local model registry.
    """
    mlflow = _mlflow()
    mlflow.set_experiment(EXPERIMENT_TRAIN)
    with mlflow.start_run(run_name=version) as run:
        mlflow.set_tags({"version": version, **tags})
        mlflow.log_params(params)
        for model_id, m in metrics.items():
            mlflow.log_metrics(_flat_numeric(m, f"{model_id}."))
        for model_id, path in saved.items():
            for name in ("meta.json", "eval.md"):
                if (path / name).exists():
                    mlflow.log_artifact(str(path / name), artifact_path=model_id)
        if register and models:
            import mlflow.sklearn

            for model_id, est in models.items():
                mlflow.sklearn.log_model(
                    est, name=model_id, registered_model_name=f"cricxai-{model_id}"
                )
        return run.info.run_id


def log_baselines(report: dict, artifacts: list[Path], params: dict[str, Any]) -> str:
    mlflow = _mlflow()
    mlflow.set_experiment(EXPERIMENT_BASELINES)
    with mlflow.start_run() as run:
        mlflow.log_params(params)
        for model_id, block in report.items():
            for name, m in block["models"].items():
                mlflow.log_metrics(_flat_numeric(m, f"{model_id}.{name}."))
        for a in artifacts:
            mlflow.log_artifact(str(a))
        return run.info.run_id


EXPERIMENT_EVAL = "cricxai-eval"


def log_eval(run_id: str, metrics: dict[str, dict], config: dict, artifacts: list[Path]) -> str:
    """Log one ``scripts/evaluate.py`` run (point values + CI bounds) to the local store."""
    mlflow = _mlflow()
    mlflow.set_experiment(EXPERIMENT_EVAL)
    with mlflow.start_run(run_name=run_id) as run:
        mlflow.set_tags({"results_run_id": run_id})
        mlflow.log_params({k: str(v)[:250] for k, v in config.items()})
        flat: dict[str, float] = {}
        for name, m in metrics.items():
            for part in ("value", "ci_low", "ci_high"):
                if m.get(part) is not None:
                    flat[f"{name}.{part}" if part != "value" else name] = float(m[part])
        mlflow.log_metrics(flat)
        for a in artifacts:
            if Path(a).exists():
                mlflow.log_artifact(str(a))
        return run.info.run_id
