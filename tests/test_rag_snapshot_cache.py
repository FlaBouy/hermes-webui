import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api import rag_snapshot_cache as c  # noqa: E402


def test_reuses_until_file_changes(tmp_path):
    c.clear()
    f = tmp_path / 'db'
    f.write_text('a')
    calls = []
    def compute():
        calls.append(1)
        return {'n': len(calls), 'rows': {'x': [1]}}
    assert c.memo('t', 1, [f], compute)['n'] == 1
    v = c.memo('t', 1, [f], compute)
    assert v['n'] == 1 and len(calls) == 1
    v['rows']['x'].append(2)                                  # caller mutation does not leak
    assert c.memo('t', 1, [f], compute)['rows']['x'] == [1]
    time.sleep(0.01); f.write_text('bb'); os.utime(f)
    assert c.memo('t', 1, [f], compute)['n'] == 2


def test_unkept_results_are_not_reused(tmp_path):
    c.clear()
    f = tmp_path / 'db'
    f.write_text('a')
    n = []
    def compute():
        n.append(1)
        return {'available': len(n) > 1}
    assert c.memo('u', 1, [f], compute, keep=lambda v: v['available'])['available'] is False
    assert c.memo('u', 1, [f], compute, keep=lambda v: v['available'])['available'] is True
    assert c.memo('u', 1, [f], compute, keep=lambda v: v['available'])['available'] is True
    assert len(n) == 2


def test_max_age(tmp_path, monkeypatch):
    c.clear()
    f = tmp_path / 'db'
    f.write_text('a')
    n = []
    def compute():
        n.append(1)
        return len(n)
    c.memo('m', 1, [f], compute)
    monkeypatch.setattr(c, 'MAX_AGE', 0.0)
    assert c.memo('m', 1, [f], compute) == 2
