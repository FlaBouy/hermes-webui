"""Shared memo for read-only RAG status snapshots (2026-11-24).

The ARGUS RAG pane inspects each flagged Library file on every refresh, from every open GUI, and each
inspection rebuilt two global snapshots from generations.sqlite3 (about 6.5 s of work per call). The snapshots
depend only on a few files, so they are computed once and reused until any of those files changes
(size, mtime or inode), with a hard 30 s ceiling. Concurrent callers wait for the one computation.
Callers get a deep copy, so nothing can mutate the shared result.
"""
from __future__ import annotations

import copy
import os
import threading
import time

MAX_AGE = 30.0
_cache: dict = {}
_locks: dict = {}
_guard = threading.Lock()


def _stamp(paths):
    out = []
    for p in paths:
        try:
            st = os.stat(p)
            out.append((str(p), st.st_size, st.st_mtime_ns, st.st_ino))
        except OSError:
            out.append((str(p), None))
    return tuple(out)


def memo(name, key, paths, compute, keep=lambda v: True):
    """Return compute() for (name, key), reused while every file in `paths` is unchanged.
    Results for which keep(value) is false (e.g. 'registry unavailable') are returned but never reused."""
    ck = (name, key)
    with _guard:
        lock = _locks.setdefault(ck, threading.Lock())
    stamp = _stamp(paths)
    hit = _cache.get(ck)
    if hit and hit[0] == stamp and time.monotonic() - hit[1] < MAX_AGE:
        return copy.deepcopy(hit[2])
    with lock:
        stamp = _stamp(paths)
        hit = _cache.get(ck)
        if hit and hit[0] == stamp and time.monotonic() - hit[1] < MAX_AGE:
            return copy.deepcopy(hit[2])
        value = compute()
        if keep(value) and _stamp(paths) == stamp:          # inputs did not move while computing
            _cache[ck] = (stamp, time.monotonic(), value)
        return copy.deepcopy(value)


def clear():
    _cache.clear()
