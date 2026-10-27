"""Shared results/ layout writer (manifest, metrics, items, report, index, latest).

Layout (same in every project)::

    results/
      runs/<YYYYMMDD-HHMMSS>-<run-name>/
        manifest.json   run_id, project, started_at, finished_at, git_sha, git_dirty,
                        config_hash, dataset_hash, seed, language + library versions, command
        metrics.json    {name: {value, ci_low, ci_high, n}}
        items.jsonl     per-case outputs (git-ignored)
        report.md       human-readable summary
      index.sqlite      runs + metrics tables (rebuilt from runs/ on every write)
      latest.json       pointer to the newest run of each kind
"""

from __future__ import annotations

import hashlib
import json
import platform
import sqlite3
import subprocess  # nosec B404 - fixed git argv, no shell
import sys
from datetime import UTC, datetime
from importlib import metadata
from pathlib import Path

RESULTS_DIR = Path("results")
PROJECT = "CricXAI"
KEY_LIBRARIES = ("numpy", "pandas", "scikit-learn", "lightgbm", "shap", "fastapi", "mlflow")


def _git(*args: str) -> str:
    try:
        return subprocess.check_output(["git", *args], text=True).strip()  # nosec B603 B607
    except Exception:  # noqa: BLE001 - best effort outside a checkout
        return "unknown"


def git_sha() -> str:
    return _git("rev-parse", "HEAD")


def git_dirty() -> bool:
    return bool(_git("status", "--porcelain", "--untracked-files=no"))


def library_versions() -> dict[str, str]:
    out = {"python": platform.python_version()}
    for lib in KEY_LIBRARIES:
        try:
            out[lib] = metadata.version(lib)
        except metadata.PackageNotFoundError:
            out[lib] = "not-installed"
    return out


def config_hash(config: dict) -> str:
    return hashlib.sha256(json.dumps(config, sort_keys=True, default=str).encode()).hexdigest()[:16]


def file_hash(*paths: Path) -> str:
    h = hashlib.sha256()
    for p in paths:
        with Path(p).open("rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
    return h.hexdigest()[:16]


def new_run_dir(run_name: str, root: Path = RESULTS_DIR) -> tuple[str, Path]:
    run_id = f"{datetime.now(UTC):%Y%m%d-%H%M%S}-{run_name}"
    run_dir = root / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_id, run_dir


def metric(value: float, ci_low: float | None, ci_high: float | None, n: int) -> dict:
    return {
        "value": float(value),
        "ci_low": None if ci_low is None else float(ci_low),
        "ci_high": None if ci_high is None else float(ci_high),
        "n": int(n),
    }


def write_run(
    run_id: str,
    run_dir: Path,
    *,
    kind: str,
    started_at: str,
    config: dict,
    dataset_hash: str,
    seed: int,
    command: str,
    metrics: dict[str, dict],
    report_md: str,
    items: list[dict] | None = None,
    extra_manifest: dict | None = None,
    root: Path = RESULTS_DIR,
) -> Path:
    manifest = {
        "run_id": run_id,
        "project": PROJECT,
        "kind": kind,
        "started_at": started_at,
        "finished_at": datetime.now(UTC).isoformat(),
        "git_sha": git_sha(),
        "git_dirty": git_dirty(),
        "config_hash": config_hash(config),
        "config": config,
        "dataset_hash": dataset_hash,
        "seed": seed,
        "language": f"Python {platform.python_version()}",
        "libraries": library_versions(),
        "platform": f"{platform.system()} {platform.release()} ({sys.platform})",
        "command": command,
        **(extra_manifest or {}),
    }
    (run_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    (run_dir / "metrics.json").write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    (run_dir / "report.md").write_text(report_md, encoding="utf-8")
    if items is not None:
        with (run_dir / "items.jsonl").open("w", encoding="utf-8") as fh:
            for it in items:
                fh.write(json.dumps(it, default=str) + "\n")
    rebuild_index(root)
    latest_path = root / "latest.json"
    latest = {}
    if latest_path.exists():
        try:
            latest = json.loads(latest_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            latest = {}
    latest = {k: v for k, v in latest.items() if isinstance(v, dict)}
    latest[kind] = {"run_id": run_id, "path": run_dir.as_posix()}
    latest_path.write_text(json.dumps(latest, indent=2), encoding="utf-8")
    return run_dir


def rebuild_index(root: Path = RESULTS_DIR) -> Path:
    """Rebuild index.sqlite from every run dir that has a valid manifest + metrics."""
    db = root / "index.sqlite"
    root.mkdir(parents=True, exist_ok=True)
    if db.exists():
        db.unlink()
    con = sqlite3.connect(db)
    try:
        con.execute(
            "CREATE TABLE runs (run_id TEXT PRIMARY KEY, project TEXT, kind TEXT, started_at TEXT,"
            " finished_at TEXT, git_sha TEXT, git_dirty INTEGER, config_hash TEXT,"
            " dataset_hash TEXT, seed INTEGER, command TEXT)"
        )
        con.execute(
            "CREATE TABLE metrics (run_id TEXT, name TEXT, value REAL, ci_low REAL,"
            " ci_high REAL, n INTEGER, PRIMARY KEY (run_id, name))"
        )
        for run_dir in sorted((root / "runs").glob("*")):
            mf, mt = run_dir / "manifest.json", run_dir / "metrics.json"
            if not (mf.exists() and mt.exists()):
                continue
            m = json.loads(mf.read_text(encoding="utf-8"))
            if m.get("invalid"):
                continue
            con.execute(
                "INSERT INTO runs VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (m["run_id"], m.get("project"), m.get("kind"), m.get("started_at"),
                 m.get("finished_at"), m.get("git_sha"), int(bool(m.get("git_dirty"))),
                 m.get("config_hash"), m.get("dataset_hash"), m.get("seed"), m.get("command")),
            )
            for name, v in json.loads(mt.read_text(encoding="utf-8")).items():
                if not isinstance(v, dict) or "value" not in v:
                    continue
                con.execute(
                    "INSERT INTO metrics VALUES (?,?,?,?,?,?)",
                    (m["run_id"], name, v["value"], v.get("ci_low"), v.get("ci_high"), v.get("n")),
                )
        con.commit()
    finally:
        con.close()
    return db
