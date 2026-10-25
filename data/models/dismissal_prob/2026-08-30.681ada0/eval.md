# dismissal_prob — 2026-08-30.681ada0

- kind: `classifier`
- git: `681ada0`  data: `14f44f90d2749726`  source: `mixed/real`
- created: 2026-08-30T11:45:13.424119+00:00

## Metrics (grouped CV by match_id)

```json
{
  "n_rows": 1362629,
  "base_rate": 0.027306772423014627,
  "brier": 0.026001101108606865,
  "brier_baseline": 0.026561112602852315,
  "log_loss": 0.11657160916783192,
  "roc_auc": 0.748854357195053,
  "brier_improvement_pct": 2.11,
  "reliability": [
    {
      "bin": "0.0-0.1",
      "n": 1347404,
      "mean_pred": 0.02678503406295646,
      "observed": 0.02601075846590926
    },
    {
      "bin": "0.1-0.2",
      "n": 15021,
      "mean_pred": 0.12680436099394993,
      "observed": 0.14007056787164637
    },
    {
      "bin": "0.2-0.3",
      "n": 197,
      "mean_pred": 0.21497473994718339,
      "observed": 0.29441624365482233
    },
    {
      "bin": "0.3-0.4",
      "n": 7,
      "mean_pred": 0.324011716530722,
      "observed": 0.0
    }
  ]
}
```