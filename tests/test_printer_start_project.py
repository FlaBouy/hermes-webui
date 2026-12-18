"""Start a project (Rick 2026-12-17 05:08 CST): brief, starting files, and their place in the review."""
import io
import json
from types import SimpleNamespace
from urllib.parse import urlparse
from email.message import Message

import pytest

from api import biggy_printer as bp
from api import ender_review as er

DIMS = dict(pipe=1.0, probe=.24, span=1.0, height=.47, pa=0.0, ba=0.0, reach=.375, mouth=94)
BRIEF = dict(purpose='Bracket for the Vulcan camera arm', material='PETG', start='profile', folder='Vulcan start')
PROFILE = [[0, 0, 0], [50, 0, 0], [50, 25, 0], [0, 25, 0]]


@pytest.fixture(autouse=True)
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(bp, 'ROOT', tmp_path)
    return tmp_path


def handler(body=b'', ctype='application/octet-stream'):
    h = Message(); h['Content-Length'] = str(len(body)); h['Content-Type'] = ctype
    return SimpleNamespace(headers=h, rfile=io.BytesIO(body))


def call(url, method='GET', body=b'', ctype='application/octet-stream'):
    out = {}
    def respond(_h, obj, status=200):
        out.update(obj=obj, status=status)
    bp.handle(handler(body, ctype), urlparse(url), method, respond)
    return out['status'], out['obj']


def save(**kw):
    return bp.save(dict(name='Vulcan Bracket', inches=DIMS, profile_mm=PROFILE, base=0, **kw))


def test_brief_saved_and_read_back():
    row = save(brief=BRIEF)
    assert row['brief'] == BRIEF
    assert bp.fetch('Vulcan Bracket', 1)['brief'] == BRIEF


def test_project_without_brief_still_loads():
    save()
    assert 'brief' not in bp.fetch('Vulcan Bracket', 1)


@pytest.mark.parametrize('bad', [
    dict(BRIEF, purpose=''), dict(BRIEF, material='Steel'), dict(BRIEF, start='mesh'),
    dict(BRIEF, extra=1), dict(BRIEF, folder='a\nb'), dict(BRIEF, purpose='x' * 2001), 'text'])
def test_bad_brief_refused(bad):
    with pytest.raises(ValueError):
        save(brief=bad)


def test_files_need_a_saved_project():
    status, obj = call('/x?part=files&name=Nope&file=a.txt', 'POST', b'hi')
    assert status == 400 and 'Save the project' in obj['error']


def test_upload_list_and_no_overwrite(root):
    save(brief=BRIEF)
    q = '/x?part=files&name=Vulcan%20Bracket&file='
    assert call(q + 'notes.md', 'POST', b'# Needs\nM4 holes')[1]['status'] == 'added'
    assert call(q + 'notes.md', 'POST', b'# Needs\nM4 holes')[1]['status'] == 'same'
    status, obj = call(q + 'notes.md', 'POST', b'different')
    assert status == 409
    assert (root / 'Vulcan Bracket' / 'starting-files' / 'notes.md').read_bytes() == b'# Needs\nM4 holes'
    status, obj = call('/x?part=files&name=Vulcan%20Bracket')
    assert obj == {'files': [{'name': 'notes.md', 'size': 16}]}
    # revisions are still listed the same way
    assert bp.models() == [{'name': 'Vulcan Bracket', 'head': 1}]


@pytest.mark.parametrize('name', ['../x.txt', '.hidden', 'a/b.txt', 'a..b', ''])
def test_bad_file_names_refused(name):
    save()
    status, _ = call('/x?part=files&name=Vulcan%20Bracket&file=' + name, 'POST', b'x')
    assert status == 400


def test_wrong_content_type_refused():
    save()
    status, _ = call('/x?part=files&name=Vulcan%20Bracket&file=a.txt', 'POST', b'{}', 'application/json')
    assert status == 400


def test_review_context_carries_brief_and_files(root):
    row = save(brief=BRIEF)
    folder = root / 'Vulcan Bracket' / 'starting-files'; folder.mkdir()
    (folder / 'notes.md').write_text('Must clear the 12 mm hotend fan')
    (folder / 'photo.jpg').write_bytes(b'\xff\xd8 not text')
    req = dict(view='iso', focus='Profile', envelope=[2, 1, .47], volume=.9, question='Does it clear the fan?')
    msgs = er.context(dict(row, rev=1), req, [])
    text = json.dumps(msgs)
    assert 'Bracket for the Vulcan camera arm' in text
    assert 'Must clear the 12 mm hotend fan' in text
    assert 'photo.jpg' in text and 'listed only' in text
    assert msgs[-1] == dict(role='user', content='Does it clear the fan?')


def test_file_text_budget():
    save()
    folder = bp.ROOT / 'Vulcan Bracket' / 'starting-files'; folder.mkdir()
    for i in range(5):
        (folder / f'n{i}.txt').write_text('word ' * 4000)
    out = bp.file_texts('Vulcan Bracket', budget=24000, each=8000)
    assert sum(len(x.get('text', '')) for x in out) <= 24000
    assert len(out) == 5 and 'note' in out[-1]


def test_stl_start_brief_and_stats(root):
    import struct
    row = save(brief=dict(BRIEF, start='stl', source='plate.stl · 12 triangles'))
    assert row['brief']['source'] == 'plate.stl · 12 triangles'
    v = [(0,0,0),(40,0,0),(40,20,0),(0,20,0),(0,0,6),(40,0,6),(40,20,6),(0,20,6)]
    f = [(0,2,1),(0,3,2),(4,5,6),(4,6,7),(0,1,5),(0,5,4),(1,2,6),(1,6,5),(2,3,7),(2,7,6),(3,0,4),(3,4,7)]
    data = b'\0'*80 + struct.pack('<I', len(f)) + b''.join(struct.pack('<12fH', 0,0,0, *v[a], *v[b], *v[c], 0) for a,b,c in f)
    folder = root / 'Vulcan Bracket' / 'starting-files'; folder.mkdir()
    (folder / 'plate.stl').write_bytes(data)
    (folder / 'broken.stl').write_bytes(b'solid nothing here')
    out = {x['file']: x for x in bp.file_texts('Vulcan Bracket')}
    assert out['plate.stl']['stl'] == {'triangles': 12, 'size': [40.0, 20.0, 6.0], 'volume': 4800.0, 'units': 'as written in the file (usually mm)'}
    assert out['broken.stl']['note'] == 'could not be read'
