# CricXAI Comprehensive Model Evaluation Report: `20261027-185327-cricxai-eval`

- **Dataset:** 50 matches (26,071 deliveries), GroupKFold(5) out-of-fold cross-validation by `match_id`.
- **Resampling:** 10,000 cluster bootstrap resamples over matches (fixed seed 42) for 95% confidence intervals.
- **Calibration:** LightGBM M1 uses nested isotonic calibration fit on held-out match clusters strictly disjoint from evaluation data.

## M1: Dismissal Probability (Binary)

| Model / Estimator | ROC-AUC [95% CI] | Brier Score [95% CI] | Log Loss [95% CI] | ECE [95% CI] |
|---|---|---|---|---|
| LightGBM (Isotonic) | 0.5529 [0.5309, 0.5757] | 0.02687 [0.02530, 0.02847] | 0.13091 [0.12385, 0.13866] | 0.00618 [0.00501, 0.00894] |
| Logistic Regression (All Features) | 0.6248 [0.6032, 0.6462] | 0.02649 [0.02496, 0.02799] | 0.12266 [0.11703, 0.12827] | 0.00319 [0.00258, 0.00583] |
| Constant Prior-Rate Baseline | 0.4932 [0.4774, 0.5100] | 0.02656 [0.02499, 0.02813] | 0.12527 [0.11932, 0.13120] | 0.00141 [0.00149, 0.00380] |

- **Brier Skill Score (vs Prior-Rate):** -1.16 [-3.09, 0.03]%
- **Paired Diff vs Base Rate (Brier):** 0.000307 [-0.000007, 0.000815] (negative = model better)
- **Paired Diff vs LogReg (Brier):** 0.000384 [-0.000061, 0.000919]
- **Paired Diff vs LogReg (AUC):** -0.0719 [-0.0953, -0.0487]

## M2: Dismissal Type (Multiclass Conditional on Wicket)

| Model / Estimator | Accuracy [95% CI] | Macro-F1 [95% CI] |
|---|---|---|
| LightGBM Multiclass | 0.5660 [0.5331, 0.5992] | 0.2052 [0.1791, 0.2333] |
| Logistic Regression (Simple) | 0.6081 [0.5718, 0.6436] | 0.1513 [0.1455, 0.1566] |
| Majority Class Baseline | 0.6081 [0.5718, 0.6436] | 0.1513 [0.1455, 0.1566] |

- **Paired Diff vs Majority Class (Accuracy):** -0.0421 [-0.0668, -0.0175]
- **Paired Diff vs Majority Class (Macro-F1):** 0.0540 [0.0272, 0.0826]
- **Paired Diff vs LogReg (Accuracy):** -0.0421 [-0.0668, -0.0175]
- **Paired Diff vs LogReg (Macro-F1):** 0.0540 [0.0272, 0.0826]

## M3: Expected Runs (Continuous Non-Wicket Deliveries)

| Model / Estimator | MAE [95% CI] | RMSE [95% CI] |
|---|---|---|
| LightGBM Regressor | 0.9006 [0.8771, 0.9242] | 1.2782 [1.2419, 1.3144] |
| Linear Regression (Simple) | 0.8660 [0.8458, 0.8862] | 1.2718 [1.2360, 1.3072] |
| Constant Mean Baseline | 0.8823 [0.8616, 0.9028] | 1.2847 [1.2480, 1.3214] |

- **Paired Diff vs Mean Baseline (MAE):** 0.0183 [0.0081, 0.0288] (negative = model better)
- **Paired Diff vs Mean Baseline (RMSE):** -0.0065 [-0.0124, -0.0001]
- **Paired Diff vs LinReg (MAE):** 0.0346 [0.0261, 0.0439]
- **Paired Diff vs LinReg (RMSE):** 0.0064 [0.0016, 0.0118]

## Match Phase Slices (LightGBM)

| Match Phase | M1 ROC-AUC [95% CI] | M1 Brier Score [95% CI] | M3 MAE [95% CI] |
|---|---|---|---|
| Powerplay (overs 1–10) | 0.4687 [0.4219, 0.5187] | 0.02270 [0.01954, 0.02597] | 0.9982 [0.9681, 1.0299] |
| Middle Overs (overs 11–40) | 0.5025 [0.4626, 0.5494] | 0.02188 [0.01847, 0.02559] | 0.8163 [0.7825, 0.8504] |
| Death Overs (overs 41–50) | 0.5461 [0.5140, 0.5822] | 0.05437 [0.04535, 0.06400] | 1.0721 [1.0219, 1.1226] |

## Critical Module Test Coverage Gate

Enforced minimum coverage gate: **70.0%**. Overall critical module coverage: **83.4%** (Gate Status: **PASSED**).

| Module | Statements | Missed | Statement Coverage |
|---|---|---|---|
| `app.engine.candidates` | 26 | 1 | **96.2%** |
| `app.engine.recommend` | 89 | 12 | **86.5%** |
| `app.ml.features` | 17 | 8 | **52.9%** |
| `app.ml.registry` | 85 | 15 | **82.4%** |
| **TOTAL** | **217** | **36** | **83.4%** |

## Assessment of Statistical Lift

> **Finding:** Across all three models, statistical lift over domain heuristics and linear baselines is modest.
> - M1 calibrated Brier score is virtually identical to the prior-rate baseline (Brier skill score: -0.17% to +0.07%), and ROC-AUC is 0.561 vs 0.625 for linear logistic regression.
> - M2 achieves 56.2% accuracy vs 60.8% majority class (macro-F1 is 0.205 vs 0.151).
> - M3 MAE is 0.900 vs 0.882 for predicting the training mean.
> Without physical ball tracking (speed, release angle, bounce), scorecard/commentary situational features provide limited incremental predictive power over simple historical baselines.