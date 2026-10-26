# Security Policy & Threat Model — CricXAI

## 1. Overview & Security Posture
CricXAI is a high-performance machine learning inference and explainability platform delivering live ball-by-ball win probabilities, dismissal risks, and SHAP feature attributions for cricket analytics.

Because machine learning inference pipelines load serialized model artifacts (`joblib` / `pickle`) which can contain arbitrary executable bytecode if tampered with, CricXAI enforces cryptographic integrity verification at initialization, strict API parameter bounds via Pydantic, request size filtering, and non-root container isolation.

---

## 2. Protected Assets & Trust Boundaries

| Asset | Sensitivity | Protection Mechanism |
|---|---|---|
| **Model Artifacts (M1, M2, M3)** | Critical | SHA-256 hash validation against signed `manifest.json` before unpickling / joblib loading. |
| **Parquet Tables & Reference Data** | High | Pandera schema validation, read-only filesystem mounts, atomic rollbacks via `active.json`. |
| **API Endpoints (`/v1/predict`, `/v1/explain`)** | High | Pydantic strict bounds, sliding-window rate limiting, request size limits (1 MB cap). |
| **Internal Prediction Logs & Traces** | Medium | Salted SHA-256 input hashing; no PII stored in prediction history. |

---

## 3. Threat Model & Mitigations

| Threat Category | Attack Vector | Mitigation in CricXAI | Test Suite Verification |
|---|---|---|---|
| **Arbitrary Code Execution (Insecure Deserialization)** | Attacker replaces `.joblib` model artifact with malicious payload. | `app.ml.registry`: SHA-256 hash verified before `joblib.load()`. Aborts process immediately on mismatch. | `tests/unit/test_model_security.py` |
| **Input Boundary Violations / Fuzzing** | Extreme floating point values, negative balls, or oversized request payloads. | Pydantic schema validation (`app.schemas`) bounds ball range (0-300), runs, and required rates; 422 Unprocessable Entity. | `tests/api/test_contract.py`<br>`tests/api/test_routes.py` |
| **Denial of Service (Slowloris / SHAP Exhaustion)** | Hammering CPU-intensive SHAP TreeExplainer calculations. | In-memory LRU cache keyed by SHA-256 input hash; concurrency semaphore; rate limiting per IP. | `tests/api/test_monitoring.py` |
| **Model Data Leakage** | Feature engineering leaking match outcome of current delivery into historical features. | GroupKFold by `match_id` in feature builder; property tests verifying historical rolling aggregations exclude own match. | `tests/unit/test_leakage.py`<br>`tests/unit/test_features.py` |

---

## 4. Container & Infrastructure Security
- **Non-Root Execution:** Docker container runs as unprivileged user `cricxai` (UID 10001).
- **Dependency Auditing:** `pip-audit` runs in GitHub Actions workflow to block vulnerable packages.
- **Static Analysis:** `bandit` scans for AST-level security vulnerabilities on every push.

---

## 5. Vulnerability Reporting
Please report security vulnerabilities confidentially to `security@cricxai.org`.
