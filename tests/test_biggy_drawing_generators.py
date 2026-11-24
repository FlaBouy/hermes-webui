import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api import biggy_drawing_generators as gen  # noqa: E402


def test_available_reads_project_config(tmp_path):
    assert gen.available(tmp_path) == []
    (tmp_path / 'oda-generator.json').write_text(json.dumps({'single-line': {}, 'elevation': {'template': 'x'}, 'other': {}}))
    assert gen.available(tmp_path) == [{'kind': 'single-line', 'label': 'Single line'}, {'kind': 'elevation', 'label': 'MCC elevation'}]


def test_bad_config_is_ignored(tmp_path):
    (tmp_path / 'oda-generator.json').write_text('{not json')
    assert gen.available(tmp_path) == []


def test_start_rejects_kind_not_set_up(tmp_path):
    (tmp_path / 'oda-generator.json').write_text(json.dumps({'elevation': {}}))
    with pytest.raises(ValueError):
        gen.start(tmp_path, 'single-line')


def test_run_reports_generator_json(tmp_path, monkeypatch):
    (tmp_path / 'oda-generator.json').write_text(json.dumps({'elevation': {}}))
    fake = tmp_path / 'fakegen'
    (fake / '.venv' / 'bin').mkdir(parents=True)
    py = fake / '.venv' / 'bin' / 'python'
    py.write_text('#!/bin/sh\necho log line\necho \'{"ok": true, "dwg": "/x/E02 GENERATED-3.dwg", "report": "/x/r.md", "verify": {"expected": 2, "found": 2}}\'\n')
    py.chmod(0o755)
    monkeypatch.setattr(gen, 'GEN_HOME', fake)
    monkeypatch.setattr(gen, 'GEN_PY', py)
    job = gen.start(tmp_path, 'elevation')
    for _ in range(50):
        s = gen.status(job['job'])
        if s['state'] != 'running':
            break
        time.sleep(0.1)
    assert s['state'] == 'done'
    assert s['result']['dwg'].endswith('GENERATED-3.dwg')


def test_unknown_job():
    with pytest.raises(FileNotFoundError):
        gen.status('nope')
