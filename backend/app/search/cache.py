from collections import OrderedDict
import hashlib
import json
import threading
import time
from typing import Any

from app.config import get_settings


class RetrievalCache:
    """Bounded LRU + TTL cache keyed strictly by tenant, workspace, normalized query, and index_version."""

    def __init__(self, max_entries: int = 256, ttl_seconds: int = 300):
        self.max_entries = max_entries
        self.ttl_seconds = ttl_seconds
        self._lock = threading.Lock()
        self._store: OrderedDict[str, tuple[float, Any]] = OrderedDict()

    @staticmethod
    def build_key(
        *,
        firm_id: str,
        client_workspace_id: str,
        query: str,
        filters: dict | None,
        index_version: int,
        retrieval_version: str,
        embedding_version: str,
        llm_model: str,
    ) -> str:
        normalized_query = " ".join(query.strip().lower().split())
        payload = {
            "firm_id": firm_id,
            "client_workspace_id": client_workspace_id,
            "query": normalized_query,
            "filters": filters or {},
            "index_version": index_version,
            "retrieval_version": retrieval_version,
            "embedding_version": embedding_version,
            "llm_model": llm_model,
        }
        raw = json.dumps(payload, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    def get(self, key: str) -> tuple[Any | None, str]:
        now = time.monotonic()
        with self._lock:
            entry = self._store.get(key)
            if entry is None:
                return None, "MISS"
            expires_at, value = entry
            if now >= expires_at:
                del self._store[key]
                return None, "MISS"
            self._store.move_to_end(key)
            return value, "HIT"

    def set(self, key: str, value: Any) -> None:
        expires_at = time.monotonic() + self.ttl_seconds
        with self._lock:
            self._store[key] = (expires_at, value)
            self._store.move_to_end(key)
            while len(self._store) > self.max_entries:
                self._store.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._store.clear()


_global_cache: RetrievalCache | None = None


def get_retrieval_cache() -> RetrievalCache:
    global _global_cache
    if _global_cache is None:
        settings = get_settings()
        _global_cache = RetrievalCache(
            max_entries=settings.CACHE_MAX_ENTRIES,
            ttl_seconds=settings.CACHE_TTL_SECONDS,
        )
    return _global_cache
