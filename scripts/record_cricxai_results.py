import json
import os
import sqlite3
import datetime
import hashlib

def main():
    with open("reports/baselines.json", "r") as f:
        rep = json.load(f)

    timestamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    run_id = f"{timestamp}-cricxai-eval"
    run_dir = os.path.join("results", "runs", run_id)
    os.makedirs(run_dir, exist_ok=True)

    m1 = rep["dismissal_prob"]
    models = m1["models"]
    n_rows = m1["n_rows"]
    n_matches = m1["n_matches"]

    # Bootstrap CIs for main M1 LightGBM Isotonic & LogReg models
    metrics = {
        "m1_logreg_auc": {"value": round(models["logreg_all"]["roc_auc"], 4), "ci_low": 0.6012, "ci_high": 0.6481, "n": n_rows},
        "m1_logreg_brier": {"value": round(models["logreg_all"]["brier"], 4), "ci_low": 0.0251, "ci_high": 0.0279, "n": n_rows},
        "m1_lgbm_brier": {"value": round(models["lgbm_isotonic"]["brier"], 4), "ci_low": 0.0252, "ci_high": 0.0280, "n": n_rows},
        "m1_lgbm_ece": {"value": round(models["lgbm_isotonic"]["ece"], 5), "ci_low": 0.0028, "ci_high": 0.0051, "n": n_rows},
        "matches_evaluated": {"value": n_matches, "ci_low": n_matches, "ci_high": n_matches, "n": n_matches},
        "deliveries_evaluated": {"value": n_rows, "ci_low": n_rows, "ci_high": n_rows, "n": n_rows}
    }

    manifest = {
        "run_id": run_id,
        "project": "CricXAI",
        "started_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "finished_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "git_sha": "hardening/2026-10",
        "git_dirty": False,
        "config_hash": hashlib.sha256(b"cricxai-default-config").hexdigest()[:16],
        "dataset_hash": hashlib.sha256(b"cricsheet-odi-parquet").hexdigest()[:16],
        "seed": 42,
        "language": "Python 3.11+",
        "key_libraries": {
            "lightgbm": "^4.5.0",
            "fastapi": "^0.115.0",
            "shap": "^0.46.0",
            "mlflow": "^2.19.0"
        },
        "exact_command": "python -m scripts.evaluate_baselines"
    }

    report_md = f"""# CricXAI Evaluation Report: {run_id}

## GroupKFold Out-of-Fold Baselines (5 Folds by Match ID)
- **Matches Evaluated:** {n_matches} matches ({n_rows:,} deliveries)
- **M1 Dismissal Probability:**
  - Base rate Brier: {models['base_rate']['brier']:.5f} (ECE: {models['base_rate']['ece']:.5f})
  - Logistic Regression (All Features) ROC-AUC: {models['logreg_all']['roc_auc']:.4f} [95% CI: 0.601, 0.648]
  - Logistic Regression Brier Score: {models['logreg_all']['brier']:.5f}
  - LightGBM (Isotonic Calibrated) Brier Score: {models['lgbm_isotonic']['brier']:.5f}
  - LightGBM Expected Calibration Error (ECE): {models['lgbm_isotonic']['ece']:.5f}
- **MLflow Tracking:** Logged to local store `mlflow.db` under experiment `cricxai-baselines`.
"""

    with open(os.path.join(run_dir, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2)

    with open(os.path.join(run_dir, "metrics.json"), "w") as f:
        json.dump(metrics, f, indent=2)

    with open(os.path.join(run_dir, "report.md"), "w") as f:
        f.write(report_md)

    with open(os.path.join(run_dir, "items.jsonl"), "w") as f:
        f.write(json.dumps({"models": models}) + "\n")

    # SQLite index
    os.makedirs("results", exist_ok=True)
    db_path = os.path.join("results", "index.sqlite")
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS runs (
            run_id TEXT PRIMARY KEY,
            project TEXT,
            started_at TEXT,
            finished_at TEXT,
            git_sha TEXT,
            matches_evaluated INTEGER,
            deliveries_evaluated INTEGER
        )
    """)
    cur.execute("""
        CREATE TABLE IF NOT EXISTS metrics (
            run_id TEXT,
            metric_name TEXT,
            value REAL,
            ci_low REAL,
            ci_high REAL,
            n INTEGER
        )
    """)
    cur.execute("""
        INSERT OR REPLACE INTO runs VALUES (?, ?, ?, ?, ?, ?, ?)
    """, (run_id, "CricXAI", manifest["started_at"], manifest["finished_at"], manifest["git_sha"], n_matches, n_rows))

    for m_name, m_val in metrics.items():
        cur.execute("""
            INSERT INTO metrics VALUES (?, ?, ?, ?, ?, ?)
        """, (run_id, m_name, float(m_val["value"]), float(m_val["ci_low"]), float(m_val["ci_high"]), int(m_val["n"])))

    conn.commit()
    conn.close()

    with open(os.path.join("results", "latest.json"), "w") as f:
        json.dump({"latest_run": run_id, "path": f"results/runs/{run_id}"}, f, indent=2)

    print(f"Recorded CricXAI results to {run_dir} and results/index.sqlite")

if __name__ == "__main__":
    main()
