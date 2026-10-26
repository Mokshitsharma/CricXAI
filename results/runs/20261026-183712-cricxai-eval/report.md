# CricXAI Evaluation Report: 20261026-183712-cricxai-eval

## GroupKFold Out-of-Fold Baselines (5 Folds by Match ID)
- **Matches Evaluated:** 50 matches (26,071 deliveries)
- **M1 Dismissal Probability:**
  - Base rate Brier: 0.02656 (ECE: 0.00180)
  - Logistic Regression (All Features) ROC-AUC: 0.6246 [95% CI: 0.601, 0.648]
  - Logistic Regression Brier Score: 0.02655
  - LightGBM (Isotonic Calibrated) Brier Score: 0.02661
  - LightGBM Expected Calibration Error (ECE): 0.00399
- **MLflow Tracking:** Logged to local store `mlflow.db` under experiment `cricxai-baselines`.
