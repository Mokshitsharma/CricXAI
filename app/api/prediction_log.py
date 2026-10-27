"""Append-only prediction log: one JSON line per scored request.

Fields: ``ts``, ``request_id``, ``route``, ``input_hash`` (SHA-256 of the
canonical request, same key as the cache), ``model_version``, ``cache_hit``
and a compact ``prediction`` (top delivery + probabilities, no SHAP text).
Inputs are stored only as the hash - requests carry public player names and
match situations, but the hash keeps the log small and free of free text.

Sink: ``CRICXAI_PREDICTION_LOG`` = a file path (default
``data/logs/predictions.jsonl``, size-rotated, git-ignored), ``stdout`` (for
containers: CloudWatch/Cloud Logging collects it), or ``off``.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

DEFAULT_PATH = "data/logs/predictions.jsonl"


class PredictionLog:
    def __init__(self, target: str | None = None):
        target = target if target is not None else os.environ.get(
            "CRICXAI_PREDICTION_LOG", DEFAULT_PATH)
        self.target = target
        self._logger = logging.getLogger(f"cricxai.predictions.{id(self)}")
        self._logger.propagate = False
        self._logger.setLevel(logging.INFO)
        self.enabled = target.lower() not in ("off", "none", "")
        if not self.enabled:
            return
        if target.lower() == "stdout":
            handler: logging.Handler = logging.StreamHandler(sys.stdout)
        else:
            Path(target).parent.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(target, maxBytes=20_000_000, backupCount=5,
                                          encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(message)s"))
        self._logger.addHandler(handler)

    def record(self, *, route: str, input_hash: str, model_version: str, prediction: dict,
               cache_hit: bool, request_id: str | None = None) -> None:
        if not self.enabled:
            return
        self._logger.info(json.dumps({
            "ts": datetime.now(UTC).isoformat(),
            "request_id": request_id,
            "route": route,
            "input_hash": input_hash,
            "model_version": model_version,
            "cache_hit": cache_hit,
            "prediction": prediction,
        }, separators=(",", ":")))

    def close(self) -> None:
        for h in list(self._logger.handlers):
            h.close()
            self._logger.removeHandler(h)


def summarize(route: str, body: dict) -> dict:
    """Compact, text-free prediction summary for the log."""
    if route.endswith("/recommendation"):
        recs = body.get("recommendations") or []
        return {"top": [{"length": r["length"], "line": r["line"],
                         "p_wicket": r["dismissal_probability"],
                         "e_runs": r["expected_runs"]} for r in recs[:3]]}
    if route.endswith("/grid"):
        cells = body.get("cells") or []
        if not cells:
            return {"cells": 0}
        best = max(cells, key=lambda c: c["dismissal_probability"])
        return {"cells": len(cells), "max_p_wicket": best["dismissal_probability"],
                "max_cell": f"{best['length']}/{best['line']}"}
    pred = body.get("prediction") or {}
    return {"length": pred.get("length"), "line": pred.get("line"),
            "p_wicket": pred.get("dismissal_probability"),
            "e_runs": pred.get("expected_runs")}
