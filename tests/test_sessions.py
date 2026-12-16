import numpy as np

from app.chunker import Chunk
from app.rate_limit import RateLimiter
from app.sessions import SessionManager, is_valid_session_id, new_session_id


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _add(session, text: str) -> None:
    vec = np.zeros((1, 4), dtype=np.float32)
    vec[0, 0] = 1.0
    session.store.add([Chunk("d", "f.pdf", 1, text)], vec)


def test_each_session_has_its_own_index():
    manager = SessionManager(dim=4, ttl_seconds=60, max_sessions=10)
    a, b = manager.get_or_create("a"), manager.get_or_create("b")
    _add(a, "secret of A")
    assert len(a.store) == 1
    assert len(b.store) == 0
    query = np.array([1, 0, 0, 0], dtype=np.float32)
    assert b.store.search(query, 5) == []


def test_clear_only_removes_that_session():
    manager = SessionManager(dim=4, ttl_seconds=60, max_sessions=10)
    _add(manager.get_or_create("a"), "A")
    _add(manager.get_or_create("b"), "B")
    assert manager.clear("a") is True
    assert manager.get("a") is None
    assert len(manager.get("b").store) == 1


def test_idle_sessions_expire():
    clock = Clock()
    manager = SessionManager(dim=4, ttl_seconds=60, max_sessions=10, clock=clock)
    manager.get_or_create("old")
    clock.now += 30
    manager.get_or_create("fresh")
    clock.now += 40  # "old" idle 70 s, "fresh" idle 40 s
    assert manager.cleanup_expired() == 1
    assert manager.get("old") is None
    assert manager.get("fresh") is not None


def test_activity_keeps_a_session_alive():
    clock = Clock()
    manager = SessionManager(dim=4, ttl_seconds=60, max_sessions=10, clock=clock)
    manager.get_or_create("s")
    for _ in range(5):
        clock.now += 50
        assert manager.get("s") is not None


def test_least_recently_used_session_is_dropped_when_full():
    manager = SessionManager(dim=4, ttl_seconds=600, max_sessions=2)
    manager.get_or_create("one")
    manager.get_or_create("two")
    manager.get("one")  # touch
    manager.get_or_create("three")
    assert manager.get("two") is None
    assert manager.get("one") is not None


def test_session_ids_are_uuid4():
    assert is_valid_session_id(new_session_id())
    for bad in [None, "", "abc", "../../etc", "00000000-0000-0000-0000-000000000000"]:
        assert not is_valid_session_id(bad)


def test_rate_limiter_window():
    clock = Clock()
    limiter = RateLimiter(max_requests=2, window_seconds=60, clock=clock)
    assert limiter.check("ip") == 0
    assert limiter.check("ip") == 0
    assert limiter.check("ip") > 0
    assert limiter.check("other-ip") == 0
    clock.now += 61
    assert limiter.check("ip") == 0
