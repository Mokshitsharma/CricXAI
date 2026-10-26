# ADR 0001: Model Artifact Integrity Verification and Zero-Downtime Rollback

## Status
Accepted

## Context
Model artifacts serialized via `joblib` or `pickle` are executable Python bytecode. If an attacker tampers with a model file in S3 or local disk storage, loading it executes arbitrary code with the web process's permissions. Furthermore, deploying a degraded model in production requires instant, zero-downtime rollback without full container redeployment.

## Options Considered
1. **Unchecked Joblib Loading with Git Tracking:** Store `.joblib` files in the repository and load directly.
   - *Rejected:* Binary bloat in git history, vulnerable to tampered files, slow rollbacks requiring code reverts.
2. **Dynamic Cloud S3 Fetching on Every Request:**
   - *Rejected:* Adds 150-300 ms network latency to every prediction; introduces S3 outage vulnerability to the critical path.
3. **Cryptographic SHA-256 Manifest Verification with `active.json` Pointer:**
   - Pre-compute SHA-256 digests for all trained model artifacts in `manifest.json`.
   - On container startup or reload, verify file digests against `manifest.json` before calling `joblib.load()`.
   - An `active.json` pointer specifies the currently active model version; rolling back is an atomic pointer change without process restart.
   - *Selected:* High security with instant, sub-second model rollback capability.

## Decision
Enforce SHA-256 hash checking at model loading time in `app.ml.registry`. Use `active.json` for model version resolution and rollbacks.

## Consequences
- Tampered or corrupted model files fail fast at boot time rather than causing runtime errors or exploits.
- Rolling back to a previous model version takes < 1 second.
