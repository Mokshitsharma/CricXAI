"""Benchmark CSV vs Parquet for the processed tables (size on disk + load time).

Re-run with ``python -m scripts.bench_parquet``. Requires both the ``.csv``
and ``.parquet`` copies in ``data/processed`` (``make real`` writes both).
Each load is timed ``--repeats`` times with ``pandas.read_csv`` /
``pandas.read_parquet`` (the same calls ``app.utils.file_io.read_frame``
makes) and the median is reported. Results are written to
``reports/parquet_benchmark.json``.
"""

from __future__ import annotations

import argparse
import json
import platform
import statistics
import time
from pathlib import Path

import pandas as pd

TABLES = ("deliveries", "matches", "delivery_features")


def _time(fn, repeats: int) -> float:
    times = []
    for _ in range(repeats):
        t0 = time.perf_counter()
        fn()
        times.append(time.perf_counter() - t0)
    return statistics.median(times)


def run(processed: Path, repeats: int) -> dict:
    rows = []
    tot_csv_b = tot_pq_b = tot_csv_s = tot_pq_s = 0.0
    for name in TABLES:
        csv, pq = processed / f"{name}.csv", processed / f"{name}.parquet"
        if not (csv.exists() and pq.exists()):
            continue
        csv_b, pq_b = csv.stat().st_size, pq.stat().st_size
        csv_s = _time(lambda c=csv: pd.read_csv(c), repeats)
        pq_s = _time(lambda p=pq: pd.read_parquet(p), repeats)
        rows.append({
            "table": name,
            "csv_mb": round(csv_b / 1e6, 2),
            "parquet_mb": round(pq_b / 1e6, 2),
            "size_ratio": round(csv_b / pq_b, 2),
            "csv_load_s": round(csv_s, 3),
            "parquet_load_s": round(pq_s, 3),
            "speedup": round(csv_s / pq_s, 2),
        })
        tot_csv_b += csv_b
        tot_pq_b += pq_b
        tot_csv_s += csv_s
        tot_pq_s += pq_s
    if not rows:
        raise SystemExit(f"No csv+parquet pairs found in {processed}")
    return {
        "repeats": repeats,
        "python": platform.python_version(),
        "pandas": pd.__version__,
        "machine": platform.platform(),
        "tables": rows,
        "total": {
            "csv_mb": round(tot_csv_b / 1e6, 2),
            "parquet_mb": round(tot_pq_b / 1e6, 2),
            "size_ratio": round(tot_csv_b / tot_pq_b, 2),
            "csv_load_s": round(tot_csv_s, 3),
            "parquet_load_s": round(tot_pq_s, 3),
            "speedup": round(tot_csv_s / tot_pq_s, 2),
        },
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--processed-dir", type=Path, default=Path("data/processed"))
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--out", type=Path, default=Path("reports/parquet_benchmark.json"))
    args = p.parse_args()
    result = run(args.processed_dir, args.repeats)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
