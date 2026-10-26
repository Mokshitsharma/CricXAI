"""Compare the LightGBM models against simple baselines, with calibration.

Every number this script prints is out-of-fold from the same
``GroupKFold(5)`` by ``match_id`` that ``scripts/train.py`` uses, so no match
contributes to both the fit and the score of a prediction.

M1 ``dismissal_prob`` (binary, the headline model):

- ``base_rate``        - predict the training-fold wicket rate for every ball
- ``logreg_simple``    - standardised logistic regression on 5 situation
                         features (``SIMPLE_FEATURES``)
- ``logreg_all``       - same, on the full model feature set
- ``lgbm_raw``         - LightGBM with the shipped hyper-parameters
- ``lgbm_isotonic``    - LightGBM fit on 80% of the training fold's matches,
                         isotonic-calibrated on the other 20% (mirrors how the
                         shipped M1 artifact is built)

Reported: Brier, log loss, ROC-AUC, PR-AUC, expected calibration error (ECE,
10 equal-count bins), a reliability curve, and a match-level paired bootstrap
of the Brier difference against ``logreg_simple``.

M2 ``dismissal_type`` and M3 ``expected_runs`` get the matching baselines
(majority class / logistic regression; training-fold mean / linear
regression).

Outputs ``reports/baselines.json`` and ``reports/calibration_m1.png``; logs to
MLflow (local SQLite store ``./mlflow.db``) unless ``--no-mlflow``.

    python -m scripts.evaluate_baselines                 # full data (~20 min)
    python -m scripts.evaluate_baselines --max-matches 300   # quick look
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier, LGBMRegressor
from sklearn.calibration import CalibratedClassifierCV
from sklearn.frozen import FrozenEstimator
from sklearn.linear_model import LinearRegression, LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    brier_score_loss,
    f1_score,
    log_loss,
    mean_absolute_error,
    roc_auc_score,
)
from sklearn.model_selection import GroupKFold, GroupShuffleSplit
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from app.ml.features import select_features
from app.utils.file_io import read_frame
from app.utils.logger import get_logger
from scripts.train import _CLF_PARAMS, N_SPLITS, RANDOM_STATE

SIMPLE_FEATURES = [
    "over",
    "innings",
    "innings_wickets",
    "batsman_balls_faced",
    "pressure_index",
]
N_BOOT = 200


def _logreg():
    return make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))


def _linreg():
    return make_pipeline(StandardScaler(), LinearRegression())


def expected_calibration_error(y: np.ndarray, p: np.ndarray, n_bins: int = 10) -> float:
    """ECE over equal-count (quantile) bins, weighted by bin size."""
    order = np.argsort(p, kind="stable")
    ece = 0.0
    for idx in np.array_split(order, n_bins):
        if len(idx):
            ece += len(idx) / len(p) * abs(p[idx].mean() - y[idx].mean())
    return float(ece)


def reliability_curve(y: np.ndarray, p: np.ndarray, n_bins: int = 10) -> list[dict]:
    order = np.argsort(p, kind="stable")
    out = []
    for idx in np.array_split(order, n_bins):
        if len(idx):
            out.append({
                "n": int(len(idx)),
                "mean_pred": float(p[idx].mean()),
                "observed": float(y[idx].mean()),
            })
    return out


def _paired_bootstrap_brier(
    y: np.ndarray, p_a: np.ndarray, p_b: np.ndarray, groups: np.ndarray, n_boot: int, seed: int
) -> dict:
    """Bootstrap over matches of Brier(a) - Brier(b). Negative = a is better."""
    codes, inv = np.unique(groups, return_inverse=True)
    n_g = len(codes)
    se_a = np.bincount(inv, weights=(y - p_a) ** 2, minlength=n_g)
    se_b = np.bincount(inv, weights=(y - p_b) ** 2, minlength=n_g)
    cnt = np.bincount(inv, minlength=n_g).astype(float)
    rng = np.random.default_rng(seed)
    deltas = np.empty(n_boot)
    for i in range(n_boot):
        w = np.bincount(rng.integers(0, n_g, n_g), minlength=n_g)
        n = (w * cnt).sum()
        deltas[i] = ((w * se_a).sum() - (w * se_b).sum()) / n
    point = float(((y - p_a) ** 2).mean() - ((y - p_b) ** 2).mean())
    lo, hi = np.percentile(deltas, [2.5, 97.5])
    return {"delta": point, "ci95": [float(lo), float(hi)], "n_boot": n_boot,
            "share_a_better": float((deltas < 0).mean())}


def _binary_metrics(y: np.ndarray, p: np.ndarray) -> dict:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return {
        "brier": float(brier_score_loss(y, p)),
        "log_loss": float(log_loss(y, p)),
        "roc_auc": float(roc_auc_score(y, p)) if len(np.unique(y)) > 1 else None,
        "pr_auc": float(average_precision_score(y, p)),
        "ece": expected_calibration_error(y, p),
    }


# ---------------------------------------------------------------------------
# M1
# ---------------------------------------------------------------------------

def eval_m1(df: pd.DataFrame, logger, n_boot: int = N_BOOT) -> tuple[dict, dict]:
    x_all, _ = select_features(df)
    x_simple = x_all[SIMPLE_FEATURES]
    y = df["will_dismiss"].astype(int).to_numpy()
    groups = df["match_id"].to_numpy()

    oof = {k: np.zeros(len(y)) for k in
           ("base_rate", "logreg_simple", "logreg_all", "lgbm_raw", "lgbm_isotonic")}
    for fold, (tr, va) in enumerate(GroupKFold(n_splits=N_SPLITS).split(x_all, y, groups), 1):
        oof["base_rate"][va] = y[tr].mean()
        oof["logreg_simple"][va] = _logreg().fit(x_simple.iloc[tr], y[tr]).predict_proba(
            x_simple.iloc[va])[:, 1]
        oof["logreg_all"][va] = _logreg().fit(x_all.iloc[tr], y[tr]).predict_proba(
            x_all.iloc[va])[:, 1]
        oof["lgbm_raw"][va] = LGBMClassifier(**_CLF_PARAMS).fit(
            x_all.iloc[tr], y[tr]).predict_proba(x_all.iloc[va])[:, 1]

        gss = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=RANDOM_STATE)
        fit_i, cal_i = next(gss.split(tr, groups=groups[tr]))
        fit_i, cal_i = tr[fit_i], tr[cal_i]
        base = LGBMClassifier(**_CLF_PARAMS).fit(x_all.iloc[fit_i], y[fit_i])
        cal = CalibratedClassifierCV(FrozenEstimator(base), method="isotonic")
        cal.fit(x_all.iloc[cal_i], y[cal_i])
        oof["lgbm_isotonic"][va] = cal.predict_proba(x_all.iloc[va])[:, 1]
        logger.info("  M1 fold %s/%s done", fold, N_SPLITS)

    models = {k: _binary_metrics(y, p) for k, p in oof.items()}
    br = models["base_rate"]["brier"]
    for m in models.values():
        m["brier_skill_vs_base_rate_pct"] = round(100 * (1 - m["brier"] / br), 3)
    result = {
        "n_rows": int(len(y)),
        "n_matches": int(len(np.unique(groups))),
        "wicket_rate": float(y.mean()),
        "simple_features": SIMPLE_FEATURES,
        "models": models,
        "reliability": {k: reliability_curve(y, p) for k, p in oof.items()},
        "bootstrap_brier_vs_logreg_simple": {
            k: _paired_bootstrap_brier(y, oof[k], oof["logreg_simple"], groups, n_boot, RANDOM_STATE)
            for k in ("lgbm_raw", "lgbm_isotonic", "logreg_all")
        },
    }
    return result, oof


# ---------------------------------------------------------------------------
# M2 / M3
# ---------------------------------------------------------------------------

def eval_m2(df: pd.DataFrame, logger) -> dict:
    wk = df[df["is_wicket"].astype(bool) & (df["dismissal_type_encoded"] >= 0)]
    x_all, _ = select_features(wk)
    y = wk["dismissal_type_encoded"].astype(int).to_numpy()
    groups = wk["match_id"].to_numpy()
    n_splits = min(N_SPLITS, len(np.unique(groups)))
    pred = {k: np.zeros(len(y), dtype=int) for k in ("majority_class", "logreg_simple", "lgbm")}
    for tr, va in GroupKFold(n_splits=n_splits).split(x_all, y, groups):
        pred["majority_class"][va] = np.bincount(y[tr]).argmax()
        pred["logreg_simple"][va] = _logreg().fit(
            x_all[SIMPLE_FEATURES].iloc[tr], y[tr]).predict(x_all[SIMPLE_FEATURES].iloc[va])
        pred["lgbm"][va] = LGBMClassifier(objective="multiclass", **_CLF_PARAMS).fit(
            x_all.iloc[tr], y[tr]).predict(x_all.iloc[va])
    logger.info("  M2 done")
    return {
        "n_rows": int(len(y)),
        "models": {k: {"accuracy": float(accuracy_score(y, p)),
                       "macro_f1": float(f1_score(y, p, average="macro"))}
                   for k, p in pred.items()},
    }


def eval_m3(df: pd.DataFrame, logger) -> dict:
    frame = df[~df["is_wicket"].astype(bool)]
    x_all, _ = select_features(frame)
    y = frame["total_runs"].fillna(0).clip(0, 6).to_numpy(dtype=float)
    groups = frame["match_id"].to_numpy()
    pred = {k: np.zeros(len(y)) for k in ("train_mean", "linreg_simple", "lgbm")}
    for tr, va in GroupKFold(n_splits=N_SPLITS).split(x_all, y, groups):
        pred["train_mean"][va] = y[tr].mean()
        pred["linreg_simple"][va] = _linreg().fit(
            x_all[SIMPLE_FEATURES].iloc[tr], y[tr]).predict(x_all[SIMPLE_FEATURES].iloc[va])
        pred["lgbm"][va] = LGBMRegressor(**_CLF_PARAMS).fit(
            x_all.iloc[tr], y[tr]).predict(x_all.iloc[va])
    logger.info("  M3 done")
    return {
        "n_rows": int(len(y)),
        "models": {k: {"mae": float(mean_absolute_error(y, p)),
                       "rmse": float(np.sqrt(np.mean((y - p) ** 2)))}
                   for k, p in pred.items()},
    }


# ---------------------------------------------------------------------------
# Plot / entry point
# ---------------------------------------------------------------------------

def plot_reliability(m1: dict, out: Path) -> Path:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(6, 5.5))
    hi = 0.0
    for name in ("logreg_simple", "lgbm_raw", "lgbm_isotonic"):
        pts = m1["reliability"][name]
        xs = [b["mean_pred"] for b in pts]
        ys = [b["observed"] for b in pts]
        hi = max(hi, *xs, *ys)
        b = m1["models"][name]["brier"]
        ax.plot(xs, ys, marker="o", label=f"{name} (Brier {b:.5f})")
    ax.axhline(m1["wicket_rate"], color="grey", ls=":", label="base rate")
    ax.plot([0, hi], [0, hi], "k--", lw=1, label="perfect calibration")
    ax.set_xlabel("mean predicted P(wicket)  [10 equal-count bins]")
    ax.set_ylabel("observed wicket rate")
    ax.set_title(f"M1 reliability, grouped 5-fold OOF (n={m1['n_rows']:,})")
    ax.legend(fontsize=8)
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, dpi=120)
    plt.close(fig)
    return out


def _subsample_matches(df: pd.DataFrame, max_matches: int | None) -> pd.DataFrame:
    if not max_matches:
        return df
    ids = pd.Series(df["match_id"].unique()).sample(
        n=min(max_matches, df["match_id"].nunique()), random_state=RANDOM_STATE)
    return df[df["match_id"].isin(ids)].reset_index(drop=True)


def run(input_stem: Path, out_dir: Path, logger, max_matches: int | None = None,
        use_mlflow: bool = True, n_boot: int = N_BOOT) -> dict:
    df = _subsample_matches(read_frame(input_stem), max_matches)
    logger.info("Evaluating baselines on %s rows / %s matches",
                len(df), df["match_id"].nunique())
    m1, _ = eval_m1(df, logger, n_boot=n_boot)
    report = {"dismissal_prob": m1, "dismissal_type": eval_m2(df, logger),
              "expected_runs": eval_m3(df, logger)}
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "baselines.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    png = plot_reliability(m1, out_dir / "calibration_m1.png")

    if use_mlflow:
        from app.ml.tracking import log_baselines

        log_baselines(report, [out_dir / "baselines.json", png],
                      params={"max_matches": max_matches or "all", "n_splits": N_SPLITS})
    return report


def main() -> int:
    p = argparse.ArgumentParser(description="Baselines + calibration for CricXAI models.")
    p.add_argument("--input", type=Path, default=Path("data/processed/delivery_features"))
    p.add_argument("--out-dir", type=Path, default=Path("reports"))
    p.add_argument("--max-matches", type=int, default=None)
    p.add_argument("--n-boot", type=int, default=N_BOOT)
    p.add_argument("--no-mlflow", action="store_true")
    args = p.parse_args()
    logger = get_logger(__name__)
    report = run(args.input.with_suffix(""), args.out_dir, logger, args.max_matches,
                 not args.no_mlflow, args.n_boot)
    for name, m in report["dismissal_prob"]["models"].items():
        logger.info("M1 %-14s Brier %.6f  logloss %.5f  AUC %s  ECE %.5f", name,
                    m["brier"], m["log_loss"], m["roc_auc"], m["ece"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
