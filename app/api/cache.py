"""In-process TTL cache for predictions + SHAP explanations, keyed by input hash.

- **What**: the full JSON body of ``/v1/recommendation`` (includes SHAP reasons),
  ``/v1/grid`` and ``/v1/predict/dismissal``.
- **Key**: SHA-256 of ``route + model version + canonical JSON of the validated
  request``. The model version is part of the key, so a rollback or reload can
  never serve a prediction from another model. There is no per-user data in a
  request or response (public cricket data, no auth), so no tenant scoping.
- **Where**: process memory; one cache per instance (see docs/adr/0002).
- **TTL**: ``CRICXAI_CACHE_TTL_SECONDS`` (default 300 s); size bound
  ``CRICXAI_CACHE_MAX_ENTRIES`` (default 4096, LRU eviction).
- **Invalidation**: TTL, LRU, and :meth:`clear` on model reload.
- **Stampede**: single-flight per key - concurrent misses on one key wait for
  the first computation instead of all running SHAP.
- **Metric**: hits / misses / hit ratio at ``/v1/monitoring/cache`` and ``/metrics``.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from typing import Any


def input_hash(route: str, model_version: str, payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(f"{route}|{model_version}|{canonical}".encode()).hexdigest()


class TTLCache:
    def __init__(self, ttl_seconds: float | None = None, max_entries: int | None = None,
                 clock: Callable[[], float] = time.monotonic):
        self.ttl = float(ttl_seconds if ttl_seconds is not None
                         else os.environ.get("CRICXAI_CACHE_TTL_SECONDS", 300))
        self.max_entries = int(max_entries if max_entries is not None
                               else os.environ.get("CRICXAI_CACHE_MAX_ENTRIES", 4096))
        self._clock = clock
        self._data: OrderedDict[str, tuple[float, Any]] = OrderedDict()
        self._lock = threading.Lock()
        self._inflight: dict[str, threading.Event] = {}
        self.hits = 0
        self.misses = 0
        self.evictions = 0

    def _get_locked(self, key: str):
        item = self._data.get(key)
        if item is None:
            return None
        expires, value = item
        if expires <= self._clock():
            del self._data[key]
            return None
        self._data.move_to_end(key)
        return item

    def get(self, key: str):
        with self._lock:
            item = self._get_locked(key)
            if item is None:
                self.misses += 1
                return None
            self.hits += 1
            return item[1]

    def set(self, key: str, value: Any) -> None:
        if self.ttl <= 0 or self.max_entries <= 0:
            return
        with self._lock:
            self._data[key] = (self._clock() + self.ttl, value)
            self._data.move_to_end(key)
            while len(self._data) > self.max_entries:
                self._data.popitem(last=False)
                self.evictions += 1

    def get_or_compute(self, key: str, compute: Callable[[], Any]) -> tuple[Any, bool]:
        """Return ``(value, cache_hit)``. Exceptions are not cached."""
        while True:
            with self._lock:
                item = self._get_locked(key)
                if item is not None:
                    self.hits += 1
                    return item[1], True
                waiter = self._inflight.get(key)
                if waiter is None:
                    self.misses += 1
                    event = threading.Event()
                    self._inflight[key] = event
                    break
            waiter.wait(timeout=30)
        try:
            value = compute()
            self.set(key, value)
            return value, False
        finally:
            with self._lock:
                self._inflight.pop(key, None)
            event.set()

    def clear(self) -> None:
        with self._lock:
            self._data.clear()

    def stats(self) -> dict:
        with self._lock:
            total = self.hits + self.misses
            return {
                "entries": len(self._data),
                "max_entries": self.max_entries,
                "ttl_seconds": self.ttl,
                "hits": self.hits,
                "misses": self.misses,
                "evictions": self.evictions,
                "hit_ratio": round(self.hits / total, 4) if total else None,
            }
