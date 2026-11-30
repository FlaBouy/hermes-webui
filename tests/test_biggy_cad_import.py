import json
import os
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api import biggy_cad_import as cad  # noqa: E402
from api import biggy_create3d as c3d  # noqa: E402


def _project(tmp_path):
    p = tmp_path / '26XX-001'
    (p / 'Eng Dwgs' / 'E&I').mkdir(parents=True)
    (p / '_Project').mkdir()
    (p / 'Eng Dwgs' / 'E&I' / 'plan.dwg').write_text('x')
    (p / 'Eng Dwgs' / 'E&I' / 'detail.DXF').write_text('x')
    (p / 'Eng Dwgs' / 'E&I' / 'notes.pdf').write_text('x')
    (p / '_Project' / 'hidden.dwg').write_text('x')
    (tmp_path / 'outside.dwg').write_text('x')
    return p


def _fake_reader(tmp_path, monkeypatch, ok=True):
    """Stand in for the reader: same arguments, writes the line work, prints the one-line result."""
    fake = tmp_path / 'fakepy'
    calls = tmp_path / 'calls.txt'
    if ok:
        body = ('echo x >> "%s"\n' % calls +
                'echo \'{"prims": [[0, 0, [0, 0, 1, 1]]]}\' > "$6"\n'
                'echo "{\\"ok\\": true, \\"space\\": \\"$8\\", \\"spaces\\": [\\"Model\\", \\"30x42\\"], \\"units\\": {\\"code\\": 1, \\"name\\": \\"in\\", \\"to_m\\": 0.0254},'
                ' \\"box\\": [0, 0, 1, 1], \\"focus\\": [0, 0, 1, 1], \\"prims\\": 1, \\"layers\\": 1, \\"text\\": \\"full\\", \\"hatch\\": \\"full\\", \\"truncated\\": false}"\n')
    else:
        body = 'echo \'{"ok": false, "error": "the drawing has no space named NOPE"}\'\nexit 1\n'
    fake.write_text('#!/bin/sh\n' + body)
    fake.chmod(0o755)
    monkeypatch.setattr(c3d, 'GEN_PY', fake)
    monkeypatch.setattr(c3d, 'GEN_HOME', tmp_path)
    return calls


def _wait(jid):
    for _ in range(200):
        s = cad.status(jid)
        if s['state'] != 'running':
            return s
        time.sleep(0.02)
    raise AssertionError('the read never finished')


def test_drawings_lists_only_project_drawings(tmp_path):
    names = [d['name'] for d in cad.drawings(_project(tmp_path))['drawings']]
    assert names == [os.path.join('Eng Dwgs', 'E&I', 'detail.DXF'), os.path.join('Eng Dwgs', 'E&I', 'plan.dwg')]


@pytest.mark.parametrize('name', ['', '../outside.dwg', '/etc/hosts', 'Eng Dwgs/E&I/notes.pdf', 'Eng Dwgs/E&I/missing.dwg'])
def test_start_refuses_anything_but_a_drawing_in_the_project(tmp_path, monkeypatch, name):
    p = _project(tmp_path); calls = _fake_reader(tmp_path, monkeypatch)
    with pytest.raises((ValueError, FileNotFoundError)):
        cad.start(p, name)
    assert not calls.exists()


def test_read_is_kept_and_reused_until_the_drawing_changes(tmp_path, monkeypatch):
    p = _project(tmp_path); calls = _fake_reader(tmp_path, monkeypatch); name = 'Eng Dwgs/E&I/plan.dwg'
    first = cad.start(p, name)
    assert first['state'] == 'running'
    done = _wait(first['job'])
    assert done['state'] == 'done' and done['meta']['units']['to_m'] == 0.0254 and done['meta']['space'] == 'Model'
    path = cad.linework_path(p, done['key'])
    assert json.loads(path.read_text())['prims'] and path.parent == p / '_Project' / 'cad-import'
    again = cad.start(p, name)                     # same drawing, unchanged: no second read
    assert again == {'state': 'done', 'key': done['key'], 'meta': done['meta']}
    assert calls.read_text().count('x') == 1
    sheet = cad.start(p, name, '30x42')            # another space of the same drawing is its own reading
    assert sheet['state'] == 'running' and _wait(sheet['job'])['key'] != done['key']
    dwg = p / name
    dwg.write_text('changed'); os.utime(dwg, (time.time() + 5, time.time() + 5))
    third = cad.start(p, name)                     # the drawing changed: read again under a new key
    assert third['state'] == 'running'
    assert _wait(third['job'])['key'] != done['key']
    assert calls.read_text().count('x') == 3
    assert (p / name).read_text() == 'changed'     # the drawing itself is never written by the import


def test_failed_read_reports_the_reason_and_leaves_nothing_usable(tmp_path, monkeypatch):
    p = _project(tmp_path); _fake_reader(tmp_path, monkeypatch, ok=False)
    s = _wait(cad.start(p, 'Eng Dwgs/E&I/plan.dwg', 'NOPE')['job'])
    assert s['state'] == 'failed' and 'NOPE' in s['error'] and 'key' not in s
    assert not list((p / '_Project' / 'cad-import').glob('*.meta.json'))


@pytest.mark.parametrize('key', ['', '../x', 'zz', '0' * 24])
def test_linework_needs_a_known_key(tmp_path, key):
    with pytest.raises((ValueError, FileNotFoundError)):
        cad.linework_path(_project(tmp_path), key)


def test_status_of_an_unknown_job(tmp_path):
    with pytest.raises(FileNotFoundError):
        cad.status('nope')
