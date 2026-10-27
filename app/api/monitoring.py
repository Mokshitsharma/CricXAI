"""Runtime monitoring: per-request latency and input-feature drift (Evidently).

Both are in-process and bounded (ring buffers), so they cost nothing to run
on a single free-tier instance and reset on restart. Exposed at
``/v1/monitoring/latency`` and ``/v1/monitoring/drift``.

- **Latency** - an HTTP middleware times every request, logs one line per
  request (``method path status ms``) and sets ``X-Response-Time-ms``.
- **Drift** - every scored request records the situation features it sent to
  M1 (the candidate length/line columns are excluded, the engine sweeps them).
  On demand, that window is compared with a reference sample of the training
  feature table: a Population Stability Index (PSI) per key feature (always,
  pure numpy) plus Evidently's ``DataDriftPreset`` when Evidently is installed.

PSI = sum((cur% - ref%) * ln(cur% / ref%)) over 10 reference-quantile bins
(or one bin per value for low-cardinality features). Conventional reading:
< 0.10 stable, 0.10-0.25 moderate shift, > 0.25 major shift.
"""

from __future__ import annotations

import threading
from collections import deque

import numpy as np
import pandas as pd

from app.ml.features import CANDIDATE_FEATURES

LATENCY_WINDOW = 10_000
DRIFT_WINDOW = 5_000
REFERENCE_ROWS = 5_000
DEFAULT_MIN_ROWS = 30
PSI_BINS = 10
PSI_EPS = 1e-4
PSI_MODERATE = 0.10
PSI_MAJOR = 0.25
# Situation / history features the model leans on most (see the SHAP vs
# permutation comparison in the eval report). PSI is reported for these.
KEY_DRIFT_FEATURES = (
    "over", "innings", "innings_score", "innings_wickets", "pressure_index",
    "batsman_balls_faced", "batsman_strike_rate", "hist_phase_avg", "hist_avg_normal",
)


def psi(reference: np.ndarray, current: np.ndarray, bins: int = PSI_BINS) -> float:
    """Population Stability Index of ``current`` against ``reference``."""
    ref = np.asarray(reference, dtype=float)
    cur = np.asarray(current, dtype=float)
    ref, cur = ref[~np.isnan(ref)], cur[~np.isnan(cur)]
    if len(ref) == 0 or len(cur) == 0:
        return float("nan")
    uniq = np.unique(ref)
    if len(uniq) <= bins:
        # Low cardinality: one bin per reference value (+ "other" for unseen values).
        ref_counts = np.array([(ref == u).sum() for u in uniq] + [0], dtype=float)
        cur_counts = np.array([(cur == u).sum() for u in uniq] + [0], dtype=float)
        cur_counts[-1] = len(cur) - cur_counts[:-1].sum()
    else:
        edges = np.unique(np.quantile(ref, np.linspace(0, 1, bins + 1)[1:-1]))
        ref_counts = np.bincount(np.searchsorted(edges, ref, side="right"),
                                 minlength=len(edges) + 1).astype(float)
        cur_counts = np.bincount(np.searchsorted(edges, cur, side="right"),
                                 minlength=len(edges) + 1).astype(float)
    r = np.clip(ref_counts / ref_counts.sum(), PSI_EPS, None)
    c = np.clip(cur_counts / cur_counts.sum(), PSI_EPS, None)
    return float(np.sum((c - r) * np.log(c / r)))


def psi_status(value: float) -> str:
    if np.isnan(value):
        return "unknown"
    if value >= PSI_MAJOR:
        return "major"
    if value >= PSI_MODERATE:
        return "moderate"
    return "stable"


def psi_report(reference: pd.DataFrame, current: pd.DataFrame,
               features=KEY_DRIFT_FEATURES) -> dict:
    out = {}
    for col in features:
        if col in reference.columns and col in current.columns:
            v = psi(reference[col].to_numpy(), current[col].to_numpy())
            out[col] = {"psi": None if np.isnan(v) else round(v, 4), "status": psi_status(v)}
    flagged = [c for c, v in out.items() if v["status"] in ("moderate", "major")]
    return {"bins": PSI_BINS, "thresholds": {"moderate": PSI_MODERATE, "major": PSI_MAJOR},
            "features": out, "flagged": flagged}


class LatencyTracker:
    def __init__(self, maxlen: int = LATENCY_WINDOW):
        self._buf: deque[tuple[str, int, float]] = deque(maxlen=maxlen)
        self._lock = threading.Lock()

    def record(self, route: str, status: int, ms: float) -> None:
        with self._lock:
            self._buf.append((route, status, ms))

    def summary(self) -> dict:
        with self._lock:
            rows = list(self._buf)
        by_route: dict[str, list[float]] = {}
        errors: dict[str, int] = {}
        for route, status, ms in rows:
            by_route.setdefault(route, []).append(ms)
            if status >= 500:
                errors[route] = errors.get(route, 0) + 1
        routes = {}
        for route, vals in sorted(by_route.items()):
            a = np.asarray(vals)
            routes[route] = {
                "count": int(a.size),
                "p50_ms": round(float(np.percentile(a, 50)), 2),
                "p95_ms": round(float(np.percentile(a, 95)), 2),
                "p99_ms": round(float(np.percentile(a, 99)), 2),
                "max_ms": round(float(a.max()), 2),
                "errors_5xx": errors.get(route, 0),
            }
        return {"window": len(rows), "routes": routes}


class DriftMonitor:
    def __init__(self, reference: pd.DataFrame | None, maxlen: int = DRIFT_WINDOW):
        self.columns: list[str] = []
        self.reference: pd.DataFrame | None = None
        if reference is not None and len(reference):
            ref = reference.drop(columns=[c for c in CANDIDATE_FEATURES if c in reference])
            # A column with one value in the reference can't be tested for drift.
            keep = [c for c in ref.columns if ref[c].nunique(dropna=True) > 1]
            self.columns = keep
            self.reference = ref[keep].astype("float64").reset_index(drop=True)
        self._buf: deque[dict] = deque(maxlen=maxlen)
        self._lock = threading.Lock()

    def record(self, row: dict) -> None:
        if not self.columns:
            return
        with self._lock:
            self._buf.append({c: float(row.get(c, 0.0) or 0.0) for c in self.columns})

    def current(self) -> pd.DataFrame:
        with self._lock:
            return pd.DataFrame(list(self._buf), columns=self.columns)

    def report(self, min_rows: int = DEFAULT_MIN_ROWS) -> dict:
        cur = self.current()
        base = {"current_rows": len(cur),
                "reference_rows": 0 if self.reference is None else len(self.reference),
                "columns": self.columns}
        if self.reference is None:
            return {**base, "status": "no_reference"}
        if len(cur) < min_rows:
            return {**base, "status": "insufficient_data", "min_rows": min_rows}
        out = {**base, "status": "ok", "psi": psi_report(self.reference, cur)}
        try:
            out.update(run_evidently_drift(self.reference, cur))
        except ImportError as exc:  # Evidently is optional; PSI alone still answers
            out["evidently"] = f"unavailable: {exc}"
        return out


def run_evidently_drift(reference: pd.DataFrame, current: pd.DataFrame) -> dict:
    """Evidently ``DataDriftPreset`` -> compact JSON summary."""
    from evidently import Report
    from evidently.presets import DataDriftPreset

    snapshot = Report([DataDriftPreset()]).run(
        current_data=current, reference_data=reference
    )
    raw = snapshot.dict()
    share = count = None
    columns: dict[str, dict] = {}
    for m in raw.get("metrics", []):
        name = str(m.get("metric_name") or m.get("metric_id") or "")
        value = m.get("value")
        if name.startswith("DriftedColumnsCount"):
            share = float(value.get("share")) if isinstance(value, dict) else None
            count = int(value.get("count")) if isinstance(value, dict) else None
        elif name.startswith("ValueDrift"):
            cfg = m.get("config", {}) or {}
            col = cfg.get("column")
            if col is None and "column=" in name:
                col = name.split("column=", 1)[1].split(",")[0].rstrip(")")
            thr = cfg.get("threshold")
            method = cfg.get("method")
            score = float(value) if value is not None else None
            drifted = None
            if score is not None and thr is not None:
                # Evidently names p-value tests "... p_value" (drift when below the
                # threshold); distance methods (Wasserstein, Jensen-Shannon, ...) drift
                # when at/above it.
                is_pvalue = "p_value" in str(method).lower()
                drifted = bool(score < thr) if is_pvalue else bool(score >= thr)
            columns[col] = {"score": score, "method": method, "threshold": thr,
                            "drift_detected": drifted}
    return {"drift_share": share, "drifted_columns": count, "per_column": columns}


def build_reference(store, feature_names: list[str], n: int = REFERENCE_ROWS,
                    seed: int = 42) -> pd.DataFrame | None:
    """Reference sample from the training feature table held by the data store."""
    feats = getattr(store, "features", None)
    if feats is None or feats.empty:
        return None
    cols = [c for c in feature_names if c in feats.columns]
    sample = feats.sample(n=min(n, len(feats)), random_state=seed)
    return sample[cols].astype("float64").fillna(0.0)
