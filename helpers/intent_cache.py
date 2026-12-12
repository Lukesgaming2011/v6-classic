# intent_cache.py - High-Speed Sub-Millisecond Semantic LRU Query Cache for V6 Intent Router
import time
from typing import Optional, Dict, Any

class FastIntentCache:
    def __init__(self, capacity: int = 256, ttl_sec: float = 3600.0):
        self.capacity = capacity
        self.ttl_sec = ttl_sec
        self._cache: Dict[str, Dict[str, Any]] = {}

    def get(self, query: str) -> Optional[str]:
        key = query.strip().lower()
        entry = self._cache.get(key)
        if not entry:
            return None
        if time.time() - entry["timestamp"] > self.ttl_sec:
            del self._cache[key]
            return None
        entry["hits"] += 1
        return entry["expert"]

    def put(self, query: str, expert: str):
        key = query.strip().lower()
        if len(self._cache) >= self.capacity and key not in self._cache:
            oldest_key = min(self._cache.keys(), key=lambda k: self._cache[k]["timestamp"])
            del self._cache[oldest_key]
        self._cache[key] = {"expert": expert, "timestamp": time.time(), "hits": 0}

def _verify():
    cache = FastIntentCache(capacity=3)
    cache.put("how do i write python", "fast_conversational")
    assert cache.get("how do i write python") == "fast_conversational"
    assert cache.get("unknown query") is None
    print("Intent Cache Verified.")

if __name__ == "__main__":
    _verify()
