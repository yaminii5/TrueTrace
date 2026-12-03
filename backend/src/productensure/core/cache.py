"""Swappable cache & rate-limit counter backend (InMemory for local dev, Redis for Phase 9+)."""

import time
from threading import RLock
from typing import Protocol

from redis import Redis

from productensure.core.config import get_settings


class CacheBackend(Protocol):
    """Minimal cache and TTL-window counter interface."""

    def get(self, key: str) -> str | None:
        """Fetch cached string value if present and unexpired."""
        ...

    def set(self, key: str, value: str, *, ttl_seconds: int) -> None:
        """Store string value with TTL in seconds."""
        ...

    def delete(self, key: str) -> None:
        """Delete a cached key if present."""
        ...

    def incr_with_ttl(self, key: str, *, ttl_seconds: int) -> tuple[int, int]:
        """Increment integer counter atomically, initializing TTL on first hit.

        Returns (current_count, remaining_ttl_seconds).
        """
        ...

    def ping(self) -> bool:
        """Health-check connectivity to the backing store."""
        ...


class InMemoryCacheBackend:
    """Thread-safe single-process TTL cache & counter store for native local dev/testing."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._store: dict[str, tuple[str, float]] = {}

    def _evict_if_expired(self, key: str, now: float) -> tuple[str, float] | None:
        entry = self._store.get(key)
        if entry is None:
            return None
        if entry[1] <= now:
            del self._store[key]
            return None
        return entry

    def get(self, key: str) -> str | None:
        with self._lock:
            entry = self._evict_if_expired(key, time.monotonic())
            return None if entry is None else entry[0]

    def set(self, key: str, value: str, *, ttl_seconds: int) -> None:
        with self._lock:
            expires_at = time.monotonic() + max(1, ttl_seconds)
            self._store[key] = (value, expires_at)

    def delete(self, key: str) -> None:
        with self._lock:
            self._store.pop(key, None)

    def incr_with_ttl(self, key: str, *, ttl_seconds: int) -> tuple[int, int]:
        with self._lock:
            now = time.monotonic()
            entry = self._evict_if_expired(key, now)
            if entry is None:
                expires_at = now + max(1, ttl_seconds)
                self._store[key] = ("1", expires_at)
                return (1, max(1, ttl_seconds))
            count = int(entry[0]) + 1
            self._store[key] = (str(count), entry[1])
            remaining = max(1, int(entry[1] - now))
            return (count, remaining)

    def ping(self) -> bool:
        return True

    def clear(self) -> None:
        """Clear all keys (intended for unit/integration test isolation)."""
        with self._lock:
            self._store.clear()


class RedisCacheBackend:
    """Redis-backed CacheBackend used when CACHE_BACKEND=redis (Phase 9 / prod)."""

    def __init__(self, redis_url: str) -> None:
        self._client: Redis = Redis.from_url(redis_url, decode_responses=True)

    def get(self, key: str) -> str | None:
        val = self._client.get(key)
        return str(val) if val is not None else None

    def set(self, key: str, value: str, *, ttl_seconds: int) -> None:
        self._client.setex(key, max(1, ttl_seconds), value)

    def delete(self, key: str) -> None:
        self._client.delete(key)

    def incr_with_ttl(self, key: str, *, ttl_seconds: int) -> tuple[int, int]:
        pipe = self._client.pipeline()
        pipe.incr(key)
        pipe.ttl(key)
        count_raw, ttl_raw = pipe.execute()
        count = int(count_raw)
        ttl_val = int(ttl_raw)
        if ttl_val < 0:
            self._client.expire(key, max(1, ttl_seconds))
            ttl_val = max(1, ttl_seconds)
        return (count, max(1, ttl_val))

    def ping(self) -> bool:
        return bool(self._client.ping())


_cache_instance: CacheBackend | None = None


def get_cache_backend() -> CacheBackend:
    """Return singleton CacheBackend selected via CACHE_BACKEND setting."""
    global _cache_instance
    if _cache_instance is None:
        settings = get_settings()
        if settings.cache_backend == "redis":
            _cache_instance = RedisCacheBackend(settings.redis_url)
        else:
            _cache_instance = InMemoryCacheBackend()
    return _cache_instance


def reset_cache_backend() -> None:
    """Reset singleton cache instance (used in tests)."""
    global _cache_instance
    _cache_instance = None
