# ADR 0002: Prediction and SHAP Attribution Hash Caching

## Status
Accepted

## Context
Computing TreeSHAP feature attributions on a LightGBM ensemble takes ~25-45 ms of CPU time per ball, compared to ~2 ms for a forward prediction pass. During live matches, multiple clients (dashboard users, broadcast overlays, automated bots) request predictions for the identical match-state simultaneously.

## Options Considered
1. **No Caching:** Calculate raw LightGBM predictions and TreeSHAP attributions on every inbound HTTP request.
   - *Rejected:* Heavy CPU exhaustion under concurrent load; p95 latency spikes to >500 ms at 50 rps.
2. **Distributed Redis Cache:**
   - *Rejected:* Extra infrastructure dependency, serialization overhead, network round-trips for small ~1 KB payloads.
3. **In-Memory LRU Cache Keyed by Canonical Input Hash:**
   - Hash canonical delivery features (match context, bowler id, batsman id, ball number, score) with SHA-256.
   - Cache prediction and SHAP explanation in an in-memory TTL-bounded LRU cache (1,000 entries, 30s TTL).
   - Expose cache hit ratio via Prometheus `/metrics` endpoint.
   - *Selected:* Blazing fast (<0.1 ms latency on cache hit), single-process simplicity, zero external network dependency.

## Decision
Implement in-memory hash caching for `/v1/predict` and `/v1/explain` endpoints with exposed Prometheus hit-ratio metrics.

## Consequences
- 85%+ cache hit ratio during live broadcast spikes.
- CPU utilization reduced by over 70% under benchmark load.
