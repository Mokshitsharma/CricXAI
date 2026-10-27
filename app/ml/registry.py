"""Load the active model set from disk (or an override directory).

Layout written by ``scripts/train.py``::

    data/models/active.json
    data/models/<model_id>/<version>/model.pkl        # joblib dict
    data/models/<model_id>/<version>/meta.json
    data/models/<model_id>/<version>/shap_background.parquet

``model.pkl`` is a dict with at least ``model``, ``feature_names``, ``kind``;
the ``dismissal_prob`` artifact also carries ``base_model`` (the raw LightGBM
tree for SHAP). The API calls :func:`load_active_models` once at boot.

Integrity: every file is checked against ``data/models/manifest.json``
(SHA-256, see :mod:`app.ml.integrity`) *before* ``joblib.load`` - a pickle is
executable code. Loading fails closed if the manifest is missing or a digest
differs, unless ``CRICXAI_ALLOW_UNVERIFIED_MODELS=1`` (local experiments only).
Rollback = point ``active.json`` at an older version (``scripts/rollback.py``)
and restart or call ``POST /v1/admin/reload``.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import joblib
import pandas as pd

from app.ml.integrity import IntegrityError, load_manifest, verification_required, verify_file
from app.utils.file_io import read_json
from app.utils.logger import get_logger


def _default_model_dir() -> Path:
    return Path(os.environ.get("CRICXAI_MODEL_DIR", "data/models"))


class NoActiveModelError(RuntimeError):
    """Raised when there is no usable active model set (fresh checkout)."""


@dataclass
class LoadedModel:
    model_id: str
    version: str
    kind: str
    estimator: object
    base_model: object | None
    feature_names: list[str]
    class_labels: list[str] | None
    shap_background: pd.DataFrame | None
    meta: dict


@dataclass
class ActiveModels:
    version: str
    dismissal_prob: LoadedModel
    dismissal_type: LoadedModel
    expected_runs: LoadedModel

    def as_dict(self) -> dict[str, LoadedModel]:
        return {
            "dismissal_prob": self.dismissal_prob,
            "dismissal_type": self.dismissal_type,
            "expected_runs": self.expected_runs,
        }


def _load_one(
    model_dir: Path, model_id: str, rel_path: str, logger, manifest: dict | None
) -> LoadedModel:
    # Pointers written on Windows may use backslashes; normalise so they resolve on Linux too.
    rel = rel_path.replace("\\", "/")
    if rel.startswith("/") or ".." in Path(rel).parts:
        raise NoActiveModelError(f"active.json path escapes the model dir: {rel_path}")
    path = model_dir / rel
    pkl = path / "model.pkl"
    if not pkl.exists():
        raise NoActiveModelError(f"Missing artifact: {pkl}")

    def _check(p: Path) -> None:
        if manifest is not None:
            verify_file(model_dir, p, manifest)

    _check(pkl)  # before unpickling: this is the code-execution boundary
    payload = joblib.load(pkl)  # nosec B301 - digest verified against the manifest above
    meta = {}
    if (path / "meta.json").exists():
        _check(path / "meta.json")
        meta = read_json(path / "meta.json")

    background = None
    bg_path = path / "shap_background.parquet"
    if bg_path.exists():
        _check(bg_path)
        try:
            background = pd.read_parquet(bg_path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not read SHAP background for %s: %s", model_id, exc)

    return LoadedModel(
        model_id=model_id,
        version=meta.get("version", path.name),
        kind=payload.get("kind", "unknown"),
        estimator=payload["model"],
        base_model=payload.get("base_model"),
        feature_names=list(payload["feature_names"]),
        class_labels=payload.get("class_labels") or meta.get("class_labels"),
        shap_background=background,
        meta=meta,
    )


def _manifest_for(model_dir: Path, verify: bool | None, logger) -> dict | None:
    verify = verification_required() if verify is None else verify
    if not verify:
        logger.warning("Model integrity verification DISABLED (CRICXAI_ALLOW_UNVERIFIED_MODELS)")
        return None
    try:
        return load_manifest(model_dir, os.environ.get("CRICXAI_MANIFEST_SHA256") or None)
    except IntegrityError as exc:
        raise NoActiveModelError(f"Refusing to load models: {exc}") from exc


def load_active_models(
    model_dir: Path | None = None, logger=None, verify: bool | None = None
) -> ActiveModels:
    """Load the set ``active.json`` points at. Raises on any integrity failure."""
    logger = logger or get_logger(__name__)
    model_dir = Path(model_dir or _default_model_dir())
    active_file = model_dir / "active.json"
    if not active_file.exists():
        raise NoActiveModelError(
            f"No active.json in {model_dir}. Run `python -m scripts.train` first."
        )
    manifest = _manifest_for(model_dir, verify, logger)

    active = read_json(active_file)
    models = active.get("models", {})
    required = ("dismissal_prob", "dismissal_type", "expected_runs")
    if not all(k in models for k in required):
        raise NoActiveModelError(f"active.json missing one of {required}: {list(models)}")

    try:
        loaded = {
            mid: _load_one(model_dir, mid, models[mid], logger, manifest) for mid in required
        }
    except IntegrityError as exc:
        logger.error("Model integrity check failed: %s", exc)
        raise NoActiveModelError(f"Refusing to load models: {exc}") from exc
    logger.info("Loaded active models, version %s", active.get("version"))
    return ActiveModels(
        version=active.get("version", "unknown"),
        dismissal_prob=loaded["dismissal_prob"],
        dismissal_type=loaded["dismissal_type"],
        expected_runs=loaded["expected_runs"],
    )
