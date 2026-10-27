"""Pydantic request/response models for the v1 API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.utils.cricket_constants import BALL_LENGTHS, BALL_LINES, BOWLER_TYPES

# Every external input is bounded: numeric ranges, string length + charset,
# closed enums. Highest ODI innings total is under 500; 1000 leaves headroom.
MAX_SCORE = 1000
PLAYER_ID_PATTERN = r"^[a-z0-9-]{1,120}$"
PLAYER_NAME_PATTERN = r"^[\w .'()\-]{1,100}$"

BowlerType = Literal[BOWLER_TYPES]
BallLength = Literal[BALL_LENGTHS]
BallLine = Literal[BALL_LINES]


class MatchSituation(BaseModel):
    innings: int = Field(ge=1, le=2, description="1 = batting first, 2 = chasing")
    over: int = Field(ge=0, le=49)
    ball_in_over: int = Field(default=1, ge=1, le=6)
    score: int = Field(ge=0, le=MAX_SCORE)
    wickets: int = Field(default=0, ge=0, le=9)
    target: int | None = Field(default=None, ge=1, le=MAX_SCORE + 1)

    @model_validator(mode="after")
    def _check_target(self) -> MatchSituation:
        if self.innings == 2 and self.target is None:
            raise ValueError("target is required when innings == 2")
        if self.target is not None and self.target <= self.score:
            raise ValueError("target must be greater than the current score")
        return self


class RecommendationOptions(BaseModel):
    top_k: int = Field(default=3, ge=1, le=5)


class RecommendationRequest(BaseModel):
    match: MatchSituation
    batsman_id: str | None = Field(default=None, pattern=PLAYER_ID_PATTERN)
    batsman: str | None = Field(default=None, pattern=PLAYER_NAME_PATTERN)
    bowler_type: BowlerType
    options: RecommendationOptions = RecommendationOptions()

    @model_validator(mode="after")
    def _check(self) -> RecommendationRequest:
        if not (self.batsman_id or self.batsman):
            raise ValueError("provide batsman_id or batsman")
        return self


class DismissalPredictRequest(BaseModel):
    match: MatchSituation
    batsman_id: str | None = Field(default=None, pattern=PLAYER_ID_PATTERN)
    batsman: str | None = Field(default=None, pattern=PLAYER_NAME_PATTERN)
    bowler_type: BowlerType
    length: BallLength
    line: BallLine

    @model_validator(mode="after")
    def _check(self) -> DismissalPredictRequest:
        if not (self.batsman_id or self.batsman):
            raise ValueError("provide batsman_id or batsman")
        return self


class SituationSummary(BaseModel):
    phase: str
    pressure_index: float
    low_sample: bool
    batsman: str
    bowler_type: str


class FieldPosition(BaseModel):
    name: str
    x: float
    y: float


class RecommendationItem(BaseModel):
    rank: int
    length: str
    line: str
    label: str
    dismissal_probability: float
    dismissal_type_top: str
    dismissal_type_distribution: dict[str, float]
    expected_runs: float
    field_preset: str
    field_label: str
    field_positions: list[FieldPosition]
    reasons: list[str]
    confidence: str
    score: float


class RecommendationResponse(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    model_version: str
    situation: SituationSummary
    recommendations: list[RecommendationItem]


class BatchRecommendationRequest(BaseModel):
    items: list[RecommendationRequest] = Field(min_length=1, max_length=100)


class BatchJob(BaseModel):
    job_id: str
    status: Literal["queued", "running", "done", "failed"]
    n_items: int
    created_at: float
    finished_at: float | None = None
    n_failed: int | None = None
    results: list[dict] | None = None


class GridCell(BaseModel):
    length: str
    line: str
    dismissal_probability: float
    expected_runs: float


class GridResponse(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    model_version: str
    situation: SituationSummary
    cells: list[GridCell]


class DismissalPredictResponse(BaseModel):
    model_config = ConfigDict(protected_namespaces=())

    model_version: str
    situation: SituationSummary
    prediction: RecommendationItem


class ErrorBody(BaseModel):
    code: str
    message: str
    details: dict | None = None


class ErrorResponse(BaseModel):
    error: ErrorBody
