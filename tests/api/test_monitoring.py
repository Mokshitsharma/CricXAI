"""Latency logging + Evidently drift monitoring."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from app.api.monitoring import DriftMonitor, LatencyTracker


def _rec_body(api_client) -> dict:
    bid = api_client.get("/v1/batsmen?limit=1").json()["batsmen"][0]["id"]
    return {
        "batsman_id": bid,
        "bowler_type": "pace_right_arm",
        "match": {"innings": 1, "over": 12, "ball_in_over": 3, "score": 60, "wickets": 2},
    }


def test_latency_tracker_percentiles():
    t = LatencyTracker()
    for ms in range(1, 101):
        t.record("GET /x", 200, float(ms))
    t.record("GET /x", 500, 1000.0)
    s = t.summary()["routes"]["GET /x"]
    assert s["count"] == 101
    assert s["p50_ms"] == pytest.approx(51.0)
    assert s["max_ms"] == 1000.0
    assert s["errors_5xx"] == 1


def test_response_time_header_and_latency_endpoint(api_client):
    r = api_client.get("/healthz")
    assert float(r.headers["X-Response-Time-ms"]) >= 0
    api_client.get("/v1/reference")
    body = api_client.get("/v1/monitoring/latency").json()
    assert "GET /healthz" in body["routes"]
    assert body["routes"]["GET /v1/reference"]["count"] >= 1
    assert body["routes"]["GET /healthz"]["p95_ms"] >= 0


def test_latency_uses_route_template(api_client):
    bid = api_client.get("/v1/batsmen?limit=1").json()["batsmen"][0]["id"]
    api_client.get(f"/v1/batsmen/{bid}/profile")
    routes = api_client.get("/v1/monitoring/latency").json()["routes"]
    assert "GET /v1/batsmen/{batsman_id}/profile" in routes


def test_drift_needs_minimum_rows(api_client):
    body = api_client.get("/v1/monitoring/drift").json()
    assert body["status"] == "insufficient_data"
    assert body["reference_rows"] > 0
    assert "ball_length_encoded" not in body["columns"]


def test_drift_report_after_traffic(api_client):
    pytest.importorskip("evidently")
    body = _rec_body(api_client)
    for over in range(0, 40):
        body["match"]["over"] = over
        assert api_client.post("/v1/grid", json=body).status_code == 200
    rep = api_client.get("/v1/monitoring/drift?min_rows=20").json()
    assert rep["status"] == "ok"
    assert rep["current_rows"] == 40
    assert 0.0 <= rep["drift_share"] <= 1.0
    assert set(rep["per_column"]) == set(rep["columns"])


def test_drift_monitor_flags_shifted_feature():
    pytest.importorskip("evidently")
    rng = np.random.default_rng(0)
    ref = pd.DataFrame({"a": rng.normal(0, 1, 1000), "b": rng.normal(0, 1, 1000),
                        "ball_length_encoded": rng.integers(0, 5, 1000)})
    mon = DriftMonitor(ref)
    assert mon.columns == ["a", "b"]
    for a, b in zip(rng.normal(5, 1, 300), rng.normal(0, 1, 300), strict=True):
        mon.record({"a": a, "b": b})
    rep = mon.report()
    assert rep["per_column"]["a"]["drift_detected"] is True
    assert rep["per_column"]["b"]["drift_detected"] is False
    assert rep["drifted_columns"] == 1
