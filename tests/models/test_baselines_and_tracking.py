"""Baseline comparison script + MLflow tracking (on the tiny mock dataset)."""

from __future__ import annotations

import json

import numpy as np
import pytest

from app.utils.logger import get_logger
from scripts import evaluate_baselines

_LOGGER = get_logger("tests")


def test_ece_is_zero_for_perfect_calibration():
    p = np.repeat([0.1, 0.5, 0.9], 1000)
    rng = np.random.default_rng(0)
    y = (rng.random(len(p)) < p).astype(int)
    assert evaluate_baselines.expected_calibration_error(y, p) < 0.03
    assert evaluate_baselines.expected_calibration_error(y, 1 - p) > 0.3


def test_evaluate_baselines_writes_report(trained_env, tmp_path):
    report = evaluate_baselines.run(
        trained_env["processed_dir"] / "delivery_features", tmp_path, _LOGGER,
        use_mlflow=False, n_boot=20,
    )
    m1 = report["dismissal_prob"]["models"]
    assert set(m1) == {"base_rate", "logreg_simple", "logreg_all", "lgbm_raw", "lgbm_isotonic"}
    for m in m1.values():
        assert 0.0 <= m["brier"] <= 1.0
    assert m1["base_rate"]["brier_skill_vs_base_rate_pct"] == 0.0
    assert (tmp_path / "calibration_m1.png").stat().st_size > 0
    saved = json.loads((tmp_path / "baselines.json").read_text())
    assert saved["expected_runs"]["models"]["train_mean"]["mae"] > 0
    assert "majority_class" in saved["dismissal_type"]["models"]


def test_training_logs_to_mlflow(trained_env, tmp_path, monkeypatch):
    mlflow = pytest.importorskip("mlflow")
    from scripts import train

    uri = f"sqlite:///{(tmp_path / 'mlflow.db').resolve().as_posix()}"
    monkeypatch.setenv("MLFLOW_TRACKING_URI", uri)
    train.run(trained_env["processed_dir"] / "delivery_features.csv",
              tmp_path / "models", _LOGGER, track=True)
    mlflow.set_tracking_uri(uri)
    runs = mlflow.search_runs(experiment_names=["cricxai-train"])
    assert len(runs) == 1
    assert runs.iloc[0]["metrics.dismissal_prob.brier"] > 0
