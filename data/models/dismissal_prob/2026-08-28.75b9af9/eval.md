# dismissal_prob — 2026-08-28.75b9af9

- kind: `classifier`
- git: `75b9af9`  data: `9b8979648a932aaa`  source: `mock`
- created: 2026-08-28T05:06:00.623434+00:00

## Metrics (grouped CV by match_id)

```json
{
  "n_rows": 35854,
  "base_rate": 0.04959000390472472,
  "brier": 0.04582919915978297,
  "brier_baseline": 0.0471308354174541,
  "log_loss": 0.18169158935317586,
  "roc_auc": 0.7494030580224895,
  "brier_improvement_pct": 2.76,
  "reliability": [
    {
      "bin": "0.0-0.1",
      "n": 30217,
      "mean_pred": 0.04500168272474735,
      "observed": 0.03491412119005858
    },
    {
      "bin": "0.1-0.2",
      "n": 4661,
      "mean_pred": 0.13436640871388494,
      "observed": 0.12293499249088179
    },
    {
      "bin": "0.2-0.3",
      "n": 775,
      "mean_pred": 0.23765632972768264,
      "observed": 0.15741935483870967
    },
    {
      "bin": "0.3-0.4",
      "n": 159,
      "mean_pred": 0.33896846038047046,
      "observed": 0.12578616352201258
    },
    {
      "bin": "0.4-0.5",
      "n": 37,
      "mean_pred": 0.4393520144315394,
      "observed": 0.16216216216216217
    },
    {
      "bin": "0.5-0.6",
      "n": 5,
      "mean_pred": 0.5326335315461586,
      "observed": 0.4
    }
  ]
}
```