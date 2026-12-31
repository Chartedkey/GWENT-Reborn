"""Scope reproducible draws to offline events. Regular W4 still uses SystemRandom."""
from contextvars import ContextVar
from contextlib import contextmanager
from random import Random, SystemRandom
from uuid import UUID, uuid4

_active = ContextVar('solo_draws', default=None)

@contextmanager
def sequence(label):
    token = _active.set(Random(label))
    try:
        yield
    finally:
        _active.reset(token)

def drawing():
    return _active.get() or SystemRandom()

def quest_id():
    rng = _active.get()
    return uuid4() if rng is None else UUID(int=rng.getrandbits(128),version=4)
