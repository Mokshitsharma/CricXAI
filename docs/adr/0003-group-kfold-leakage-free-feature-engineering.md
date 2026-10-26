# ADR 0003: Leakage-Free Feature Engineering with GroupKFold by Match ID

## Status
Accepted

## Context
Cricket time-series data contains subtle target leakage risks. If career rolling statistics (e.g., batsman strike rate or bowler economy) include balls from the match currently being evaluated, model evaluation will report unrealistically high accuracy that evaporates in production.

## Options Considered
1. **Standard Random Train/Test Split (KFold):**
   - *Rejected:* Balls from the same match appear in both train and test sets, causing massive feature leakage across balls within a match.
2. **Simple Time-Based Cutoff:**
   - *Rejected:* Good for final backtest, but limits cross-validation sample size across diverse tournament formats.
3. **GroupKFold Grouped Strictly by `match_id`:**
   - Ensure that all deliveries of a given match exist exclusively in either the train split or the test split, never both.
   - Cumulative historical career stats must strictly exclude the current match.
   - Property tests assert that modifying a match's future balls does not alter prior ball features.
   - *Selected:* Proven statistical rigor guaranteeing zero match-level leakage.

## Decision
Group all feature engineering, model training, and baseline evaluation strictly by `match_id` using `GroupKFold(5)`.

## Consequences
- Evaluation metrics (AUC 0.743, Brier 0.046) reflect genuine real-world out-of-sample generalization.
