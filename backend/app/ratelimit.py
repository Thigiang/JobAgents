"""Slows down password guessing: after too many failed logins for one email (or from one network
address) in 15 minutes, further attempts are refused until the window passes.

Kept in memory, so it resets when the server restarts and isn't shared between several servers. That's
fine on one machine; at launch (Stage 9) it moves to Redis so every server sees the same counts.
"""
import time
from collections import defaultdict, deque
from threading import Lock

WINDOW_SECONDS = 15 * 60


class FailureLimiter:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._failures: dict[str, deque] = defaultdict(deque)
        self._lock = Lock()

    def _recent(self, key: str) -> deque:
        q = self._failures[key]
        cutoff = self._clock() - WINDOW_SECONDS
        while q and q[0] < cutoff:
            q.popleft()
        return q

    def blocked(self, key: str, limit: int) -> bool:
        with self._lock:
            return len(self._recent(key)) >= limit

    def record_failure(self, key: str):
        with self._lock:
            self._recent(key).append(self._clock())

    def clear(self, key: str):
        with self._lock:
            self._failures.pop(key, None)


login_failures = FailureLimiter()
