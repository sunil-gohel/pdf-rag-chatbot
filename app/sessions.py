"""Per-browser sessions, each with its own documents and its own index.

Everything lives in this process's memory, which is why the server must run
with a single uvicorn worker. Idle sessions expire after a TTL.
"""

from __future__ import annotations

import threading
import time
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Callable

from .vector_store import VectorStore


@dataclass(frozen=True)
class DocumentInfo:
    id: str
    name: str
    pages: int
    chunks: int
    is_sample: bool = False  # the bundled demo PDF; the browser can fetch it again for previews


@dataclass
class Session:
    id: str
    store: VectorStore
    documents: list[DocumentInfo] = field(default_factory=list)
    last_seen: float = 0.0
    lock: threading.Lock = field(default_factory=threading.Lock)


def new_session_id() -> str:
    return str(uuid.uuid4())


def is_valid_session_id(value: str | None) -> bool:
    if not value:
        return False
    try:
        return str(uuid.UUID(value, version=4)) == value
    except ValueError:
        return False


class SessionManager:
    def __init__(
        self,
        dim: int,
        ttl_seconds: float,
        max_sessions: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._dim = dim
        self._ttl = ttl_seconds
        self._max = max_sessions
        self._clock = clock
        self._sessions: OrderedDict[str, Session] = OrderedDict()
        self._lock = threading.Lock()

    def __len__(self) -> int:
        return len(self._sessions)

    def get(self, session_id: str) -> Session | None:
        """Return the live session, refreshing its idle timer, or None."""
        with self._lock:
            self._expire_locked()
            session = self._sessions.get(session_id)
            if session is not None:
                session.last_seen = self._clock()
                self._sessions.move_to_end(session_id)
            return session

    def get_or_create(self, session_id: str) -> Session:
        with self._lock:
            self._expire_locked()
            session = self._sessions.get(session_id)
            if session is None:
                session = Session(id=session_id, store=VectorStore(self._dim))
                self._sessions[session_id] = session
                # Too many sessions: drop the least recently used ones.
                while len(self._sessions) > self._max:
                    self._sessions.popitem(last=False)
            session.last_seen = self._clock()
            self._sessions.move_to_end(session_id)
            return session

    def clear(self, session_id: str) -> bool:
        """Delete one session's documents and index. Other sessions are untouched."""
        with self._lock:
            return self._sessions.pop(session_id, None) is not None

    def cleanup_expired(self) -> int:
        with self._lock:
            return self._expire_locked()

    def _expire_locked(self) -> int:
        cutoff = self._clock() - self._ttl
        expired = [sid for sid, s in self._sessions.items() if s.last_seen < cutoff]
        for sid in expired:
            del self._sessions[sid]
        return len(expired)
