import threading
import time
import uuid
from collections import defaultdict, deque

from fastapi import Header

from .errors import AppError, session_required


def require_session(x_session_id: str | None = Header(default=None)) -> uuid.UUID:
    """Every /v1 route depends on this. Isolation is by session id; there are no accounts."""
    try:
        sid = uuid.UUID(x_session_id or "")
    except ValueError:
        raise session_required()
    if sid.version != 4:
        raise session_required()
    return sid


class RateLimiter:
    """Sliding window per session.

    shortcut: in-process memory, so limits are per API instance; move to Redis/Postgres
    if the API runs on more than one instance.
    """

    def __init__(self, limit: int, window_s: float = 60.0):
        self.limit = limit
        self.window_s = window_s
        self._hits: dict[uuid.UUID, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, sid: uuid.UUID) -> None:
        now = time.monotonic()
        with self._lock:
            hits = self._hits[sid]
            while hits and now - hits[0] > self.window_s:
                hits.popleft()
            if len(hits) >= self.limit:
                raise AppError(429, "RATE_LIMITED", f"Limit is {self.limit} reports per minute per session.")
            hits.append(now)


class OutageFlags:
    """Simulated LLM outage per session (demo switch).

    shortcut: in-process memory, resets on restart and is per instance; persist in a
    session table if the API is scaled out.
    """

    def __init__(self) -> None:
        self._on: set[uuid.UUID] = set()
        self._lock = threading.Lock()

    def is_on(self, sid: uuid.UUID) -> bool:
        return sid in self._on

    def toggle(self, sid: uuid.UUID) -> bool:
        with self._lock:
            if sid in self._on:
                self._on.discard(sid)
                return False
            self._on.add(sid)
            return True

    def clear(self, sid: uuid.UUID) -> None:
        with self._lock:
            self._on.discard(sid)


outage = OutageFlags()
