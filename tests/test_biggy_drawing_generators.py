import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api import biggy_drawing_generators as gen  # noqa: E402

COMMON = {'job_no': '26BR-095', 'mcc_tag': '8-XX', 'rockwell_submittal': 'rw.docx', 'motor_list': 'ml.xlsx',
          'badge_source': 's01.dwg', 'output_dir': 'out'}


def _project(tmp_path, **kinds):
    for f in ('rw.docx', 'ml.xlsx', 's01.dwg', 'e01.dwg', 'e02.dwg'):
        (tmp_path / f).write_text('x')
    (tmp_path / 'oda-generator.json').write_text(json.dumps({**COMMON, **kinds}))
    return tmp_path


def test_every_generator_always_listed(tmp_path):
    kinds = [g['kind'] for g in gen.available(tmp_path)]
    assert kinds == ['single-line', 'elevation']
    assert not any(g['configured'] for g in gen.available(tmp_path))


def test_configured_flag(tmp_path):
    _project(tmp_path, elevation={'template': 'e02.dwg', 'base_name': 'E02'})
    got = {g['kind']: g['configured'] for g in gen.available(tmp_path)}
    assert got == {'single-line': False, 'elevation': True}


def test_config_suggests_files(tmp_path):
    (tmp_path / 'Electrical' / 'Rockwell').mkdir(parents=True)
    (tmp_path / 'Electrical' / 'Rockwell' / 'Lineup_5384878_1.docx').write_text('x')
    (tmp_path / 'Lists').mkdir()
    (tmp_path / 'Lists' / 'P Motor List Rev A.xlsx').write_text('x')
    c = gen.config(tmp_path)
    assert c['config']['rockwell_submittal'].endswith('5384878_1.docx')
    assert c['config']['motor_list'] == 'Lists/P Motor List Rev A.xlsx'
    assert c['saved'] is False


def test_save_config_checks_files(tmp_path):
    with pytest.raises(ValueError):
        gen.save_config(tmp_path, {'motor_list': 'missing.xlsx'})
    _project(tmp_path)
    r = gen.save_config(tmp_path, {'single-line': {'template': 'e01.dwg', 'base_name': 'E01', 'source_note': 'X'}})
    assert {g['kind']: g['configured'] for g in r['generators']}['single-line'] is True


def test_start_requires_setup(tmp_path):
    with pytest.raises(ValueError):
        gen.start(tmp_path, 'single-line')


def test_run_reports_generator_json(tmp_path, monkeypatch):
    _project(tmp_path, elevation={'template': 'e02.dwg', 'base_name': 'E02'})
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
