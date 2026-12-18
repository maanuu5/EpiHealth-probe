"""Thread-safe in-memory TTL cache with deterministic clock support for testing."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Callable, Generic, Hashable, TypeVar

K = TypeVar("K", bound=Hashable)
V = TypeVar("V")


@dataclass(frozen=True)
class CacheEntry(Generic[V]):
    value: V
    cached_at_utc: datetime
    expires_at_monotonic: float
    ttl_seconds: int


class TTLCache(Generic[K, V]):
    """Simple thread-safe in-memory TTL cache."""

    def __init__(
        self,
        default_ttl_seconds: int = 900,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.default_ttl_seconds = default_ttl_seconds
        self._clock = clock
        self._lock = threading.RLock()
        self._store: dict[K, CacheEntry[V]] = {}
        self._hits = 0
        self._misses = 0

    def get_entry(self, key: K) -> CacheEntry[V] | None:
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                self._misses += 1
                return None
            if self._clock() >= entry.expires_at_monotonic:
                del self._store[key]
                self._misses += 1
                return None
            self._hits += 1
            return entry

    def get(self, key: K) -> V | None:
        entry = self.get_entry(key)
        return entry.value if entry is not None else None

    def set(self, key: K, value: V, ttl_seconds: int | None = None) -> CacheEntry[V]:
        ttl = self.default_ttl_seconds if ttl_seconds is None else ttl_seconds
        now_mono = self._clock()
        entry = CacheEntry(
            value=value,
            cached_at_utc=datetime.now(timezone.utc),
            expires_at_monotonic=now_mono + max(0, ttl),
            ttl_seconds=ttl,
        )
        with self._lock:
            self._store[key] = entry
        return entry

    def clear(self) -> None:
        with self._lock:
            self._store.clear()
            self._hits = 0
            self._misses = 0

    def stats(self) -> dict[str, int]:
        with self._lock:
            now_mono = self._clock()
            expired = [k for k, v in self._store.items() if now_mono >= v.expires_at_monotonic]
            for k in expired:
                del self._store[k]
            return {
                "entries": len(self._store),
                "hits": self._hits,
                "misses": self._misses,
                "default_ttl_seconds": self.default_ttl_seconds,
            }
