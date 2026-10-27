"""Core endpoints: delivery recommendation, grid and single-delivery dismissal odds.

Every scoring call goes through :func:`_score`: input hash -> TTL cache
(single-flight) -> compute -> prediction log. See app/api/cache.py.
"""

from __future__ import annotations

from collections.abc import Callable

from fastapi import APIRouter, HTTPException, Request

from app.api.cache import input_hash
from app.api.prediction_log import summarize
from app.api.schemas import (
    DismissalPredictRequest,
    DismissalPredictResponse,
    GridResponse,
    RecommendationRequest,
    RecommendationResponse,
)
from app.api.service import RecommendationService
from app.utils.logger import get_logger

router = APIRouter(tags=["recommendation"])
logger = get_logger("cricxai.api.recommendation")


def _service(request: Request) -> RecommendationService:
    models = getattr(request.app.state, "models", None)
    store = getattr(request.app.state, "store", None)
    if models is None:
        raise HTTPException(status_code=503, detail="Models are not loaded yet.")
    if store is None:
        raise HTTPException(status_code=503, detail="Data store not loaded.")
    return RecommendationService(store, models, drift=getattr(request.app.state, "drift", None))


def score_cached(app_state, service: RecommendationService, route: str, body,
                 compute: Callable[[], dict], request_id: str | None = None) -> dict:
    """Cache + prediction log around one scoring call. Raises LookupError / ValueError."""
    version = service.models.version
    key = input_hash(route, version, body.model_dump(mode="json"))
    cache = getattr(app_state, "cache", None)
    if cache is not None:
        result, hit = cache.get_or_compute(key, compute)
    else:
        result, hit = compute(), False
    service.record_drift(body)
    plog = getattr(app_state, "prediction_log", None)
    if plog is not None:
        plog.record(route=route, input_hash=key, model_version=version,
                    prediction=summarize(route, result), cache_hit=hit, request_id=request_id)
    return result


def _score(request: Request, route: str, body, compute_name: str) -> dict:
    service = _service(request)
    method = getattr(service, compute_name)

    def compute() -> dict:
        if compute_name == "grid":
            return method(body)
        return method(body, logger=logger)

    try:
        return score_cached(request.app.state, service, route, body, compute,
                            getattr(request.state, "request_id", None))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail="Unknown batsman.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/recommendation", response_model=RecommendationResponse)
def recommendation(request: Request, body: RecommendationRequest) -> dict:
    return _score(request, "/v1/recommendation", body, "recommend")


@router.post("/grid", response_model=GridResponse)
def grid(request: Request, body: RecommendationRequest) -> dict:
    """Every candidate delivery scored (P wicket + E runs) — drives the heatmap."""
    return _score(request, "/v1/grid", body, "grid")


@router.post("/predict/dismissal", response_model=DismissalPredictResponse)
def predict_dismissal(request: Request, body: DismissalPredictRequest) -> dict:
    return _score(request, "/v1/predict/dismissal", body, "predict_dismissal")
