# dismissal_prob — 2026-12-23.1540154

- kind: `classifier`
- git: `1540154`  data: `fea45410c1a22067`  source: `mixed/real`
- created: 2026-12-23T10:18:27.669100+00:00

## Metrics (grouped CV by match_id)

```json
{
  "n_rows": 1362629,
  "base_rate": 0.027306772423014627,
  "brier": 0.02632433958974816,
  "brier_baseline": 0.026561112602852315,
  "log_loss": 0.12197422376591113,
  "roc_auc": 0.6219064133072338,
  "brier_improvement_pct": 0.89,
  "reliability": [
    {
      "bin": "0.0-0.1",
      "n": 1347652,
      "mean_pred": 0.026795659636378085,
      "observed": 0.026295364085090218
    },
    {
      "bin": "0.1-0.2",
      "n": 14784,
      "mean_pred": 0.12688625500484835,
      "observed": 0.11843885281385282
    },
    {
      "bin": "0.2-0.3",
      "n": 193,
      "mean_pred": 0.2166829777761783,
      "observed": 0.10880829015544041
    }
  ],
  "future_matches": {
    "test_from": "2022-06-13",
    "test_matches": 541,
    "test_rows": 281649,
    "roc_auc": 0.6112911894503892,
    "roc_auc_ci95": [
      0.6054,
      0.6183
    ],
    "roc_auc_logistic": 0.5959102447242303,
    "auc_gain_over_logistic_ci95": [
      0.0117,
      0.0193
    ],
    "brier": 0.027833768889619588,
    "brier_baseline": 0.02808343331300304
  }
}
```