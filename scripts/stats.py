"""Cluster (match-level) bootstrap for the evaluation metrics.

Rows inside one match are correlated, so every interval here resamples whole
matches with replacement. One resample = a vector of per-match multiplicities
``w`` (multinomial); every metric is recomputed with row weight ``w[match]``.
The same multiplicity matrix is reused for every model, which makes model
comparisons paired.

All functions take integer match codes ``g`` (0..n_groups-1, from
``np.unique(..., return_inverse=True)``).
"""

from __future__ import annotations

import numpy as np

EPS = 1e-6


def resample_matrix(n_groups: int, n_boot: int, seed: int) -> np.ndarray:
    """(n_boot, n_groups) multiplicities: how often each match is drawn."""
    rng = np.random.default_rng(seed)
    out = np.empty((n_boot, n_groups), dtype=np.uint16)
    for i in range(n_boot):
        out[i] = np.bincount(rng.integers(0, n_groups, n_groups), minlength=n_groups)
    return out


def percentile_ci(samples: np.ndarray, alpha: float = 0.05) -> tuple[float, float]:
    lo, hi = np.nanpercentile(samples, [100 * alpha / 2, 100 * (1 - alpha / 2)])
    return float(lo), float(hi)


# ---------------------------------------------------------------------------
# Mean-decomposable losses (Brier, log loss, MAE): per-match sums.
# ---------------------------------------------------------------------------

def per_row_loss(name: str, y: np.ndarray, p: np.ndarray) -> np.ndarray:
    if name == "brier":
        return (y - p) ** 2
    if name == "log_loss":
        q = np.clip(p, EPS, 1 - EPS)
        return -(y * np.log(q) + (1 - y) * np.log(1 - q))
    if name == "mae":
        return np.abs(y - p)
    raise ValueError(name)


def boot_mean_loss(loss: np.ndarray, g: np.ndarray, W: np.ndarray) -> np.ndarray:
    n_g = W.shape[1]
    s = np.bincount(g, weights=loss, minlength=n_g)
    c = np.bincount(g, minlength=n_g).astype(float)
    return (W @ s) / (W @ c)


# ---------------------------------------------------------------------------
# ROC-AUC with tie handling, weighted by match multiplicity.
# ---------------------------------------------------------------------------

def weighted_auc(levels: np.ndarray, y: np.ndarray, w: np.ndarray, n_levels: int) -> float:
    """AUC = P(score_pos > score_neg) + 0.5 P(tie), rows weighted by ``w``.

    ``levels`` are dense ranks of the scores (0 = lowest), so ties share a level.
    """
    pos = y == 1
    pw = np.bincount(levels[pos], weights=w[pos], minlength=n_levels)
    nw = np.bincount(levels[~pos], weights=w[~pos], minlength=n_levels)
    n_pos, n_neg = pw.sum(), nw.sum()
    if n_pos == 0 or n_neg == 0:
        return float("nan")
    below = np.cumsum(nw) - nw
    return float((pw * (below + 0.5 * nw)).sum() / (n_pos * n_neg))


def dense_levels(p: np.ndarray) -> tuple[np.ndarray, int]:
    uniq, inv = np.unique(p, return_inverse=True)
    return inv.astype(np.int64), len(uniq)


def boot_auc(p: np.ndarray, y: np.ndarray, g: np.ndarray, W: np.ndarray) -> np.ndarray:
    levels, n_levels = dense_levels(p)
    # Collapse rows to (match, score level, label) cells with counts: identical
    # contribution, far fewer elements when scores are coarse (isotonic output).
    key = (g.astype(np.int64) * n_levels + levels) * 2 + y.astype(np.int64)
    cells, counts = np.unique(key, return_counts=True)
    c_y = cells % 2
    c_level = (cells // 2) % n_levels
    c_g = (cells // 2) // n_levels
    out = np.empty(W.shape[0])
    for i in range(W.shape[0]):
        out[i] = weighted_auc(c_level, c_y, W[i, c_g] * counts, n_levels)
    return out


def auc(p: np.ndarray, y: np.ndarray) -> float:
    levels, n_levels = dense_levels(p)
    return weighted_auc(levels, y, np.ones(len(y)), n_levels)


# ---------------------------------------------------------------------------
# Expected calibration error on fixed equal-count bins.
# ---------------------------------------------------------------------------

def ece_bins(p: np.ndarray, n_bins: int = 10) -> np.ndarray:
    """Bin index per row: equal-count bins on the full sample (fixed for the bootstrap)."""
    order = np.argsort(p, kind="stable")
    b = np.empty(len(p), dtype=np.int64)
    for k, idx in enumerate(np.array_split(order, n_bins)):
        b[idx] = k
    return b


def ece(p: np.ndarray, y: np.ndarray, bins: np.ndarray, w: np.ndarray | None = None) -> float:
    w = np.ones(len(p)) if w is None else w
    n_bins = int(bins.max()) + 1
    sw = np.bincount(bins, weights=w, minlength=n_bins)
    sp = np.bincount(bins, weights=w * p, minlength=n_bins)
    sy = np.bincount(bins, weights=w * y, minlength=n_bins)
    return float(np.abs(sp - sy).sum() / sw.sum())


def boot_ece(p: np.ndarray, y: np.ndarray, g: np.ndarray, W: np.ndarray, n_bins: int = 10):
    bins = ece_bins(p, n_bins)
    n_g = W.shape[1]
    cell = g * n_bins + bins
    m = n_g * n_bins
    cnt = np.bincount(cell, minlength=m).reshape(n_g, n_bins)
    sp = np.bincount(cell, weights=p, minlength=m).reshape(n_g, n_bins)
    sy = np.bincount(cell, weights=y, minlength=m).reshape(n_g, n_bins)
    tot = (W @ cnt).sum(axis=1)
    return np.abs(W @ sp - W @ sy).sum(axis=1) / tot


def reliability_curve(p: np.ndarray, y: np.ndarray, n_bins: int = 10) -> list[dict]:
    bins = ece_bins(p, n_bins)
    out = []
    for k in range(n_bins):
        m = bins == k
        if m.any():
            out.append({"bin": k, "n": int(m.sum()), "mean_pred": float(p[m].mean()),
                        "observed": float(y[m].mean())})
    return out


def summarize(point: float, samples: np.ndarray, n: int) -> dict:
    lo, hi = percentile_ci(samples)
    return {"value": float(point), "ci_low": lo, "ci_high": hi, "n": int(n)}
