"""Operational monitoring endpoints: request latency and input drift."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query, Request

from app.api.monitoring import DEFAULT_MIN_ROWS

router = APIRouter(prefix="/monitoring", tags=["monitoring"])


@router.get("/latency")
def latency(request: Request) -> dict:
    """p50/p95/p99 latency per route over the last requests (in-memory window)."""
    return request.app.state.latency.summary()


@router.get("/drift")
def drift(request: Request, min_rows: int = Query(DEFAULT_MIN_ROWS, ge=1)) -> dict:
    """Evidently data-drift report: served situation features vs a training sample."""
    monitor = getattr(request.app.state, "drift", None)
    if monitor is None:
        raise HTTPException(status_code=503, detail="Drift monitor not initialised.")
    try:
        return monitor.report(min_rows=min_rows)
    except ImportError as exc:  # evidently not installed
        raise HTTPException(status_code=503, detail=f"evidently unavailable: {exc}") from exc
