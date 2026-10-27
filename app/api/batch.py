"""Asynchronous batch scoring: submit many recommendation requests, poll for results.

``POST /v1/batch/recommendation`` validates up to ``MAX_ITEMS`` requests,
enqueues one job and returns ``202`` with a ``job_id``; ``GET
/v1/batch/{job_id}`` returns status and, when done, one result per item
(``ok`` + body, or ``error`` - failed items are kept in the job's
``failed`` list, the dead-letter record for that batch).

- Bounded: at most ``CRICXAI_BATCH_MAX_PENDING`` queued/running jobs; beyond
  that the submit returns 503 + Retry-After instead of growing a queue.
- Idempotent: an ``Idempotency-Key`` header maps to the same job on retry.
- Workers: ``CRICXAI_BATCH_WORKERS`` threads (default 1) so batch work never
  starves the interactive endpoints of CPU.
- Jobs live in process memory and expire after ``JOB_TTL_SECONDS``. This is
  the one piece of per-instance state; docs/adr/0005 records why (and the SQS
  + S3 path if batch volume ever needs it).
"""

from __future__ import annotations

import os
import threading
import time
import uuid
from collections import OrderedDict
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

MAX_ITEMS = 100
JOB_TTL_SECONDS = 3600
MAX_JOBS_KEPT = 1000


class QueueFullError(RuntimeError):
    pass


class BatchJobs:
    def __init__(self, workers: int | None = None, max_pending: int | None = None,
                 clock: Callable[[], float] = time.time):
        self.workers = int(workers or os.environ.get("CRICXAI_BATCH_WORKERS", 1))
        self.max_pending = int(max_pending or os.environ.get("CRICXAI_BATCH_MAX_PENDING", 8))
        self._pool = ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix="batch")
        self._jobs: OrderedDict[str, dict] = OrderedDict()
        self._idem: dict[str, str] = {}
        self._lock = threading.Lock()
        self._clock = clock

    def _pending_locked(self) -> int:
        return sum(1 for j in self._jobs.values() if j["status"] in ("queued", "running"))

    def _gc_locked(self) -> None:
        now = self._clock()
        for jid in [j for j, v in self._jobs.items()
                    if v["status"] in ("done", "failed") and now - v["created_at"] > JOB_TTL_SECONDS]:
            self._drop_locked(jid)
        while len(self._jobs) > MAX_JOBS_KEPT:
            oldest = next(iter(self._jobs))
            if self._jobs[oldest]["status"] in ("queued", "running"):
                break
            self._drop_locked(oldest)

    def _drop_locked(self, jid: str) -> None:
        job = self._jobs.pop(jid, None)
        if job and job.get("idempotency_key"):
            self._idem.pop(job["idempotency_key"], None)

    def submit(self, items: list[Any], score: Callable[[Any], dict],
               idempotency_key: str | None = None) -> tuple[dict, bool]:
        """Return ``(job_public_view, created)``. Raises :class:`QueueFullError`."""
        with self._lock:
            self._gc_locked()
            if idempotency_key and idempotency_key in self._idem:
                return self._view(self._jobs[self._idem[idempotency_key]]), False
            if self._pending_locked() >= self.max_pending:
                raise QueueFullError("batch queue is full")
            jid = uuid.uuid4().hex
            job = {"job_id": jid, "status": "queued", "created_at": self._clock(),
                   "finished_at": None, "n_items": len(items), "results": None,
                   "failed": [], "idempotency_key": idempotency_key}
            self._jobs[jid] = job
            if idempotency_key:
                self._idem[idempotency_key] = jid
        self._pool.submit(self._run, jid, items, score)
        return self._view(job), True

    def _run(self, jid: str, items: list[Any], score: Callable[[Any], dict]) -> None:
        with self._lock:
            self._jobs[jid]["status"] = "running"
        results, failed = [], []
        for i, item in enumerate(items):
            try:
                results.append({"index": i, "status": "ok", "result": score(item)})
            except Exception as exc:  # noqa: BLE001 - one bad item must not fail the batch
                err = {"index": i, "status": "error", "error": type(exc).__name__,
                       "message": str(exc)[:200]}
                results.append(err)
                failed.append(err)
        with self._lock:
            job = self._jobs.get(jid)
            if job is not None:
                job.update(status="done", results=results, failed=failed,
                           finished_at=self._clock())

    def get(self, jid: str) -> dict | None:
        with self._lock:
            job = self._jobs.get(jid)
            return None if job is None else self._view(job, full=True)

    @staticmethod
    def _view(job: dict, full: bool = False) -> dict:
        out = {k: job[k] for k in ("job_id", "status", "n_items", "created_at", "finished_at")}
        if full and job["status"] == "done":
            out["n_failed"] = len(job["failed"])
            out["results"] = job["results"]
        return out

    def stats(self) -> dict:
        with self._lock:
            return {"jobs": len(self._jobs), "pending": self._pending_locked(),
                    "max_pending": self.max_pending, "workers": self.workers}

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)
