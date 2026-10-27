"""Reproducible evaluation of M1 (dismissal probability) and M3 (expected runs).

``make eval`` runs this, then ``scripts/update_readme.py``. Everything is
out-of-fold from ``GroupKFold(5)`` by ``match_id`` (the same protocol as
``scripts/train.py``); the shipped artifacts in ``data/models`` are *not*
retrained or touched.

What it reports (each as value + 95% CI + n):

- M1 LightGBM (isotonic, mirrors the shipped artifact) vs a prior-rate
  baseline (training-fold wicket rate) and a logistic regression on the same
  features: ROC-AUC, Brier, log loss, ECE; paired differences.
- M3 LightGBM vs training-fold mean and linear regression: MAE; paired diffs.
- Reliability curve + ECE for M1.
- Slices by phase and by innings (bowler type is not in the data, see README).
- LightGBM repeated with 5 seeds: spread of the point metrics.
- SHAP mean |value| vs permutation importance on a held-out fold: Spearman
  rank correlation and top-k overlap.

CIs: cluster bootstrap over matches, 10,000 resamples, seed 42 (scripts/stats.py).

    python -m scripts.evaluate                       # full data (slow, ~1 h on a laptop)
    python -m scripts.evaluate --max-matches 300 --n-boot 1000   # quick look
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier, LGBMRegressor
from sklearn.calibration import CalibratedClassifierCV
from sklearn.frozen import FrozenEstimator
from sklearn.inspection import permutation_importance
from sklearn.linear_model import LinearRegression, LogisticRegression
from sklearn.model_selection import GroupKFold, GroupShuffleSplit
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from app.ml.features import select_features
from app.utils.cricket_constants import PHASES
from app.utils.file_io import read_frame
from app.utils.logger import get_logger
from scripts import results_store as rs
from scripts import stats
from scripts.train import _CLF_PARAMS, N_SPLITS

SEEDS = (42, 43, 44, 45, 46)
PRIMARY_SEED = 42
N_BOOT = 10_000
BOOT_SEED = 42
IMPORTANCE_ROWS = 20_000
TOP_K = (5, 10)


def _lgbm_params(seed: int) -> dict:
    return {**_CLF_PARAMS, "random_state": seed}


def _subsample(df: pd.DataFrame, max_matches: int | None) -> pd.DataFrame:
    if not max_matches:
        return df
    ids = pd.Series(df["match_id"].unique()).sample(
        n=min(max_matches, df["match_id"].nunique()), random_state=PRIMARY_SEED)
    return df[df["match_id"].isin(ids)].reset_index(drop=True)


# ---------------------------------------------------------------------------
# Out-of-fold predictions
# ---------------------------------------------------------------------------

def oof_m1(x: pd.DataFrame, y: np.ndarray, groups: np.ndarray, seeds, logger):
    folds = list(GroupKFold(n_splits=N_SPLITS).split(x, y, groups))
    out = {"base_rate": np.zeros(len(y)), "logreg": np.zeros(len(y))}
    for s in seeds:
        out[f"lgbm_s{s}"] = np.zeros(len(y))
    importance_model = None
    for k, (tr, va) in enumerate(folds):
        out["base_rate"][va] = y[tr].mean()
        lr = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000))
        out["logreg"][va] = lr.fit(x.iloc[tr], y[tr]).predict_proba(x.iloc[va])[:, 1]
        for s in seeds:
            t0 = time.perf_counter()
            gss = GroupShuffleSplit(n_splits=1, test_size=0.2, random_state=s)
            fi, ci = next(gss.split(tr, groups=groups[tr]))
            fi, ci = tr[fi], tr[ci]
            base = LGBMClassifier(**_lgbm_params(s)).fit(x.iloc[fi], y[fi])
            cal = CalibratedClassifierCV(FrozenEstimator(base), method="isotonic")
            cal.fit(x.iloc[ci], y[ci])
            out[f"lgbm_s{s}"][va] = cal.predict_proba(x.iloc[va])[:, 1]
            if k == 0 and s == PRIMARY_SEED:
                importance_model = (base, va)
            logger.info("  M1 fold %d/%d seed %d: %.1fs", k + 1, N_SPLITS, s,
                        time.perf_counter() - t0)
    return out, importance_model


def oof_m3(x: pd.DataFrame, y: np.ndarray, groups: np.ndarray, seeds, logger):
    folds = list(GroupKFold(n_splits=N_SPLITS).split(x, y, groups))
    out = {"train_mean": np.zeros(len(y)), "linreg": np.zeros(len(y))}
    for s in seeds:
        out[f"lgbm_s{s}"] = np.zeros(len(y))
    for k, (tr, va) in enumerate(folds):
        out["train_mean"][va] = y[tr].mean()
        lin = make_pipeline(StandardScaler(), LinearRegression())
        out["linreg"][va] = lin.fit(x.iloc[tr], y[tr]).predict(x.iloc[va])
        for s in seeds:
            t0 = time.perf_counter()
            reg = LGBMRegressor(**_lgbm_params(s)).fit(x.iloc[tr], y[tr])
            out[f"lgbm_s{s}"][va] = np.clip(reg.predict(x.iloc[va]), 0.0, 6.0)
            logger.info("  M3 fold %d/%d seed %d: %.1fs", k + 1, N_SPLITS, s,
                        time.perf_counter() - t0)
    return out


# ---------------------------------------------------------------------------
# Bootstrap summaries
# ---------------------------------------------------------------------------

def _binary_block(p: np.ndarray, y: np.ndarray, g: np.ndarray, W: np.ndarray,
                  with_ece: bool = True) -> tuple[dict, dict]:
    """Point + CI for AUC / Brier / log loss (/ ECE). Also returns the bootstrap samples."""
    n = len(y)
    samples = {
        "auc": stats.boot_auc(p, y, g, W),
        "brier": stats.boot_mean_loss(stats.per_row_loss("brier", y, p), g, W),
        "log_loss": stats.boot_mean_loss(stats.per_row_loss("log_loss", y, p), g, W),
    }
    points = {
        "auc": stats.auc(p, y),
        "brier": float(stats.per_row_loss("brier", y, p).mean()),
        "log_loss": float(stats.per_row_loss("log_loss", y, p).mean()),
    }
    if with_ece:
        samples["ece"] = stats.boot_ece(p, y, g, W)
        points["ece"] = stats.ece(p, y, stats.ece_bins(p))
    return {k: stats.summarize(points[k], samples[k], n) for k in points}, samples


def _delta(a: dict, b: dict, point_a: dict, point_b: dict, n: int) -> dict:
    return {k: stats.summarize(point_a[k]["value"] - point_b[k]["value"], a[k] - b[k], n)
            for k in a if k in b}


def importance_agreement(model, x_va: pd.DataFrame, y_va: np.ndarray, seed: int) -> dict:
    """SHAP mean |value| vs permutation importance (neg log loss) on held-out rows."""
    import shap
    from scipy.stats import spearmanr

    rng = np.random.default_rng(seed)
    idx = rng.choice(len(x_va), size=min(IMPORTANCE_ROWS, len(x_va)), replace=False)
    xs, ys = x_va.iloc[idx], y_va[idx]
    sv = shap.TreeExplainer(model).shap_values(xs)
    if isinstance(sv, list):
        sv = sv[1]
    sv = np.asarray(sv)
    if sv.ndim == 3:
        sv = sv[:, :, 1]
    shap_imp = np.abs(sv).mean(axis=0)
    perm = permutation_importance(model, xs, ys, scoring="neg_log_loss", n_repeats=5,
                                  random_state=seed, n_jobs=1)
    names = list(xs.columns)
    varying = [i for i, c in enumerate(names) if xs[c].nunique() > 1]
    s_v, p_v = shap_imp[varying], perm.importances_mean[varying]
    rho, pval = spearmanr(s_v, p_v)
    order_s = [names[i] for i in np.array(varying)[np.argsort(-s_v)]]
    order_p = [names[i] for i in np.array(varying)[np.argsort(-p_v)]]
    overlap = {f"top{k}_overlap": len(set(order_s[:k]) & set(order_p[:k])) / k for k in TOP_K}
    return {
        "n_rows": int(len(xs)),
        "n_features_compared": len(varying),
        "constant_features_excluded": [names[i] for i in range(len(names)) if i not in varying],
        "spearman_rho": float(rho),
        "spearman_p": float(pval),
        **overlap,
        "shap_rank": order_s,
        "permutation_rank": order_p,
        "shap_mean_abs": {names[i]: float(shap_imp[i]) for i in varying},
        "permutation_mean": {names[i]: float(perm.importances_mean[i]) for i in varying},
        "permutation_std": {names[i]: float(perm.importances_std[i]) for i in varying},
    }


def plot_reliability(curves: dict[str, list[dict]], out: Path, n: int) -> Path:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(6, 5.5))
    hi = 0.0
    for name, pts in curves.items():
        xs = [b["mean_pred"] for b in pts]
        ys = [b["observed"] for b in pts]
        hi = max(hi, *xs, *ys)
        ax.plot(xs, ys, marker="o", label=name)
    ax.plot([0, hi], [0, hi], "k--", lw=1, label="perfect calibration")
    ax.set_xlabel("mean predicted P(wicket) [10 equal-count bins]")
    ax.set_ylabel("observed wicket rate")
    ax.set_title(f"M1 reliability, grouped 5-fold OOF (n={n:,})")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out, dpi=110)
    plt.close(fig)
    return out


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def run(input_stem: Path, *, seeds=SEEDS, n_boot: int = N_BOOT, max_matches: int | None = None,
        results_root: Path = rs.RESULTS_DIR, use_mlflow: bool = True, logger=None,
        command: str | None = None) -> tuple[str, dict]:
    logger = logger or get_logger(__name__)
    started = datetime.now(UTC).isoformat()
    config = {"input": str(input_stem), "seeds": list(seeds), "n_boot": n_boot,
              "boot_seed": BOOT_SEED, "max_matches": max_matches, "n_splits": N_SPLITS,
              "lgbm_params": _CLF_PARAMS, "importance_rows": IMPORTANCE_ROWS}
    parquet = input_stem.with_suffix(".parquet")
    dataset_hash = rs.file_hash(parquet) if parquet.exists() else rs.file_hash(
        input_stem.with_suffix(".csv"))

    df = _subsample(read_frame(input_stem), max_matches)
    df["is_wicket"] = df["is_wicket"].astype(bool)
    x, feature_names = select_features(df)
    y1 = df["will_dismiss"].astype(int).to_numpy()
    groups = df["match_id"].astype(str).to_numpy()
    _, g = np.unique(groups, return_inverse=True)
    n_matches = int(g.max()) + 1
    logger.info("Evaluating on %s rows / %s matches, %s features", len(df), n_matches,
                len(feature_names))

    t0 = time.perf_counter()
    m1, imp_model = oof_m1(x, y1, groups, seeds, logger)
    nw = (~df["is_wicket"]).to_numpy()
    x3 = x[nw].reset_index(drop=True)
    y3 = df.loc[nw, "total_runs"].fillna(0).clip(0, 6).to_numpy(dtype=float)
    g3 = g[nw]
    m3 = oof_m3(x3, y3, groups[nw], seeds, logger)
    fit_seconds = time.perf_counter() - t0
    logger.info("OOF predictions done in %.0fs; bootstrapping (%d resamples)", fit_seconds,
                n_boot)

    W = stats.resample_matrix(n_matches, n_boot, BOOT_SEED).astype(np.float64)
    prim = f"lgbm_s{PRIMARY_SEED}"
    metrics: dict[str, dict] = {}
    detail: dict = {"n_rows": len(df), "n_matches": n_matches,
                    "wicket_rate": float(y1.mean()), "feature_names": feature_names}

    # --- M1 headline + baselines --------------------------------------------------
    blocks, samples = {}, {}
    for name in (prim, "logreg", "base_rate"):
        blocks[name], samples[name] = _binary_block(m1[name], y1, g, W)
        logger.info("  M1 %s: %s", name, {k: round(v["value"], 5) for k, v in blocks[name].items()})
    label = {prim: "lgbm", "logreg": "logreg", "base_rate": "prior_rate"}
    for name, blk in blocks.items():
        for k, v in blk.items():
            metrics[f"m1_{label[name]}_{k}"] = v
    for base in ("logreg", "base_rate"):
        d = _delta(samples[prim], samples[base], blocks[prim], blocks[base], len(y1))
        for k, v in d.items():
            metrics[f"m1_delta_lgbm_minus_{label[base]}_{k}"] = v

    # --- M3 ----------------------------------------------------------------------
    m3_blocks, m3_samples = {}, {}
    for name in (prim, "linreg", "train_mean"):
        loss = stats.per_row_loss("mae", y3, m3[name])
        m3_samples[name] = stats.boot_mean_loss(loss, g3, W)
        m3_blocks[name] = stats.summarize(loss.mean(), m3_samples[name], len(y3))
    lab3 = {prim: "lgbm", "linreg": "linreg", "train_mean": "train_mean"}
    for name, v in m3_blocks.items():
        metrics[f"m3_{lab3[name]}_mae"] = v
    for base in ("linreg", "train_mean"):
        metrics[f"m3_delta_lgbm_minus_{lab3[base]}_mae"] = stats.summarize(
            m3_blocks[prim]["value"] - m3_blocks[base]["value"],
            m3_samples[prim] - m3_samples[base], len(y3))

    # --- Calibration ----------------------------------------------------------------
    detail["reliability"] = {label[n]: stats.reliability_curve(m1[n], y1)
                             for n in (prim, "logreg")}

    # --- Slices -----------------------------------------------------------------------
    slices = {}
    phase = df["phase"].astype(str).to_numpy()
    phase3 = phase[nw]
    innings = df["innings"].astype(int).to_numpy()
    for kind, values, values3, levels in (
        ("phase", phase, phase3, [p for p in PHASES if (phase == p).any()]),
        ("innings", innings, innings[nw], sorted(set(innings.tolist()))),
    ):
        for lvl in levels:
            m = values == lvl
            m3_ = values3 == lvl
            if m.sum() == 0 or len(np.unique(y1[m])) < 2:
                continue
            blk, _ = _binary_block(m1[prim][m], y1[m], g[m], W, with_ece=False)
            base_blk, _ = _binary_block(m1["base_rate"][m], y1[m], g[m], W, with_ece=False)
            loss3 = stats.per_row_loss("mae", y3[m3_], m3[prim][m3_])
            mae = stats.summarize(loss3.mean(), stats.boot_mean_loss(loss3, g3[m3_], W),
                                  int(m3_.sum()))
            key = f"{kind}={lvl}"
            slices[key] = {"m1_lgbm": blk, "m1_prior_rate_brier": base_blk["brier"],
                           "m3_lgbm_mae": mae, "wicket_rate": float(y1[m].mean())}
            for k, v in blk.items():
                metrics[f"slice_{kind}_{lvl}_m1_lgbm_{k}"] = v
            metrics[f"slice_{kind}_{lvl}_m3_lgbm_mae"] = mae
            logger.info("  slice %s: AUC %.4f Brier %.5f MAE %.4f", key, blk["auc"]["value"],
                        blk["brier"]["value"], mae["value"])
    detail["slices"] = slices

    # --- Seed spread ----------------------------------------------------------------------
    seed_rows = []
    for s in seeds:
        p = m1[f"lgbm_s{s}"]
        seed_rows.append({
            "seed": s,
            "m1_auc": stats.auc(p, y1),
            "m1_brier": float(stats.per_row_loss("brier", y1, p).mean()),
            "m1_log_loss": float(stats.per_row_loss("log_loss", y1, p).mean()),
            "m1_ece": stats.ece(p, y1, stats.ece_bins(p)),
            "m3_mae": float(stats.per_row_loss("mae", y3, m3[f"lgbm_s{s}"]).mean()),
        })
    spread = {}
    for k in ("m1_auc", "m1_brier", "m1_log_loss", "m1_ece", "m3_mae"):
        vals = np.array([r[k] for r in seed_rows])
        spread[k] = {"mean": float(vals.mean()), "sd": float(vals.std(ddof=1)) if len(vals) > 1
                     else 0.0, "min": float(vals.min()), "max": float(vals.max()),
                     "n_seeds": len(vals)}
        metrics[f"seeds_{k}_sd"] = {"value": spread[k]["sd"], "ci_low": None, "ci_high": None,
                                    "n": len(vals)}
    detail["seeds"] = {"per_seed": seed_rows, "spread": spread}

    # --- SHAP vs permutation --------------------------------------------------------------
    base_model, va = imp_model
    imp = importance_agreement(base_model, x.iloc[va], y1[va], PRIMARY_SEED)
    detail["importance"] = imp
    metrics["importance_spearman_rho"] = {"value": imp["spearman_rho"], "ci_low": None,
                                          "ci_high": None, "n": imp["n_features_compared"]}
    metrics["importance_top5_overlap"] = {"value": imp["top5_overlap"], "ci_low": None,
                                          "ci_high": None, "n": 5}

    metrics["n_matches"] = {"value": n_matches, "ci_low": None, "ci_high": None, "n": n_matches}
    metrics["n_deliveries"] = {"value": len(df), "ci_low": None, "ci_high": None, "n": len(df)}
    detail["fit_seconds"] = round(fit_seconds, 1)

    # --- Persist ---------------------------------------------------------------------------
    run_id, run_dir = rs.new_run_dir("eval", results_root)
    plot_reliability(detail["reliability"], run_dir / "reliability_m1.png", len(y1))
    (run_dir / "details.json").write_text(json.dumps(detail, indent=2, default=float),
                                          encoding="utf-8")
    items = [{"match_index": int(gi), "y": int(yy), "p_lgbm": round(float(pp), 6),
              "p_logreg": round(float(pl), 6)}
             for gi, yy, pp, pl in zip(g, y1, m1[prim], m1["logreg"], strict=True)]
    rs.write_run(
        run_id, run_dir, kind="eval", started_at=started, config=config,
        dataset_hash=dataset_hash, seed=BOOT_SEED,
        command=command or "python -m scripts.evaluate",
        metrics=metrics, report_md=render_report(run_id, metrics, detail), items=items,
        extra_manifest={"data_note": "Cricsheet men's ODI ball-by-ball (real, not synthetic)"
                        if not max_matches else f"subsample of {max_matches} matches"},
        root=results_root,
    )
    if use_mlflow:
        try:
            from app.ml.tracking import log_eval

            log_eval(run_id, metrics, config, [run_dir / "report.md", run_dir / "metrics.json",
                                               run_dir / "reliability_m1.png"])
        except Exception as exc:  # noqa: BLE001 - tracking must not lose a finished run
            logger.warning("MLflow logging failed: %s", exc)
    logger.info("Wrote %s", run_dir)
    return run_id, metrics


def _fmt(m: dict, digits: int = 4) -> str:
    if m.get("ci_low") is None:
        return f"{m['value']:.{digits}f}"
    return f"{m['value']:.{digits}f} [{m['ci_low']:.{digits}f}, {m['ci_high']:.{digits}f}]"


def render_report(run_id: str, metrics: dict, detail: dict) -> str:
    M = metrics
    lines = [
        f"# CricXAI evaluation - {run_id}",
        "",
        f"Out-of-fold, GroupKFold(5) by match_id. n = {detail['n_rows']:,} deliveries, "
        f"{detail['n_matches']:,} matches, wicket rate {detail['wicket_rate']:.4f}. "
        "95% CIs: cluster bootstrap over matches (10,000 resamples unless the manifest says "
        "otherwise). Paired differences use the same resamples.",
        "",
        "## M1 dismissal probability",
        "",
        "| Model | ROC-AUC | Brier | Log loss | ECE |",
        "|---|---|---|---|---|",
    ]
    for lab in ("lgbm", "logreg", "prior_rate"):
        lines.append(f"| {lab} | {_fmt(M[f'm1_{lab}_auc'])} | {_fmt(M[f'm1_{lab}_brier'], 5)} | "
                     f"{_fmt(M[f'm1_{lab}_log_loss'], 5)} | {_fmt(M[f'm1_{lab}_ece'], 5)} |")
    lines += ["", "Paired differences (LightGBM minus baseline; negative Brier/log loss = better):",
              "", "| Baseline | dAUC | dBrier | dLog loss | dECE |", "|---|---|---|---|---|"]
    for lab in ("logreg", "prior_rate"):
        p = f"m1_delta_lgbm_minus_{lab}_"
        lines.append(f"| {lab} | {_fmt(M[p + 'auc'])} | {_fmt(M[p + 'brier'], 6)} | "
                     f"{_fmt(M[p + 'log_loss'], 5)} | {_fmt(M[p + 'ece'], 5)} |")
    lines += ["", "## M3 expected runs (non-wicket balls)", "", "| Model | MAE |", "|---|---|"]
    for lab in ("lgbm", "linreg", "train_mean"):
        lines.append(f"| {lab} | {_fmt(M[f'm3_{lab}_mae'])} |")
    for lab in ("linreg", "train_mean"):
        lines.append(f"| dMAE lgbm - {lab} | {_fmt(M[f'm3_delta_lgbm_minus_{lab}_mae'])} |")
    lines += ["", "## Slices (LightGBM)", "",
              "| Slice | n | wicket rate | AUC | Brier | prior-rate Brier | M3 MAE |",
              "|---|---|---|---|---|---|---|"]
    for key, s in detail["slices"].items():
        lines.append(f"| {key} | {s['m1_lgbm']['auc']['n']:,} | {s['wicket_rate']:.4f} | "
                     f"{_fmt(s['m1_lgbm']['auc'])} | {_fmt(s['m1_lgbm']['brier'], 5)} | "
                     f"{_fmt(s['m1_prior_rate_brier'], 5)} | {_fmt(s['m3_lgbm_mae'])} |")
    lines += ["", "Bowler type: not available in Cricsheet data, so no bowler-type slice.", "",
              "## Seed spread (LightGBM, seeds " +
              ", ".join(str(r["seed"]) for r in detail["seeds"]["per_seed"]) + ")", "",
              "| Metric | mean | sd | min | max |", "|---|---|---|---|---|"]
    for k, v in detail["seeds"]["spread"].items():
        lines.append(f"| {k} | {v['mean']:.5f} | {v['sd']:.6f} | {v['min']:.5f} | {v['max']:.5f} |")
    imp = detail["importance"]
    lines += ["", "## SHAP vs permutation importance (M1 base LightGBM, fold 1 held-out)", "",
              f"- rows: {imp['n_rows']:,}; features compared: {imp['n_features_compared']} "
              f"(constant, excluded: {', '.join(imp['constant_features_excluded']) or 'none'})",
              f"- Spearman rank correlation: {imp['spearman_rho']:.3f} (p = {imp['spearman_p']:.2g})",
              f"- top-5 overlap: {imp['top5_overlap']:.2f}; top-10 overlap: {imp['top10_overlap']:.2f}",
              f"- SHAP top 5: {', '.join(imp['shap_rank'][:5])}",
              f"- permutation top 5: {', '.join(imp['permutation_rank'][:5])}",
              "", "## Reliability (M1, 10 equal-count bins)", "",
              "| bin | n | mean pred (lgbm) | observed |", "|---|---|---|---|"]
    for b in detail["reliability"]["lgbm"]:
        lines.append(f"| {b['bin']} | {b['n']:,} | {b['mean_pred']:.4f} | {b['observed']:.4f} |")
    lines += ["", "![reliability](reliability_m1.png)", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--input", type=Path, default=Path("data/processed/delivery_features"))
    p.add_argument("--max-matches", type=int, default=None)
    p.add_argument("--n-boot", type=int, default=N_BOOT)
    p.add_argument("--seeds", type=int, nargs="+", default=list(SEEDS))
    p.add_argument("--results-dir", type=Path, default=rs.RESULTS_DIR)
    p.add_argument("--no-mlflow", action="store_true")
    a = p.parse_args(argv)
    cmd = "python -m scripts.evaluate " + " ".join(argv if argv is not None else sys.argv[1:])
    run(a.input.with_suffix(""), seeds=tuple(a.seeds), n_boot=a.n_boot,
        max_matches=a.max_matches, results_root=a.results_dir, use_mlflow=not a.no_mlflow,
        command=cmd.strip())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
