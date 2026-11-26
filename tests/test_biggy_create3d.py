import json
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api import biggy_create3d as c3d  # noqa: E402


def _project(tmp_path):
    p = tmp_path / '26XX-001'
    (p / 'Eng Dwgs' / 'EGS Drawings' / 'Structural').mkdir(parents=True)
    (p / 'Eng Dwgs' / 'EGS Drawings' / 'E&I').mkdir(parents=True)
    (p / 'Eng Dwgs' / 'EGS Drawings' / 'Structural' / '26XX-001-S01.dwg').write_text('x')
    (p / 'Eng Dwgs' / 'EGS Drawings' / 'E&I' / '26XX-001-E01.dwg').write_text('x')
    (p / 'Eng Dwgs' / 'EGS Drawings' / 'E&I' / '26XX-001-S 3D MODEL APPROVED-1.dwg').write_text('x')
    return p


def test_info_suggests_sheet_and_output(tmp_path):
    i = c3d.info(_project(tmp_path))
    assert i['config']['sheet_drawing'].endswith('Structural/26XX-001-S01.dwg')
    assert i['config']['output_dir'].endswith('E&I')
    assert i['saved'] is False and i['revisions'] == [] and i['running'] is None
    assert not any('APPROVED' in d for d in i['dwgs'])


def test_save_config_checks_the_sheet_and_folder(tmp_path):
    p = _project(tmp_path)
    with pytest.raises(ValueError):
        c3d.save_config(p, {'sheet_drawing': 'missing.dwg'})
    with pytest.raises(ValueError):
        c3d.save_config(p, {'output_dir': '../elsewhere'})
    i = c3d.save_config(p, {'sheet_drawing': 'Eng Dwgs/EGS Drawings/Structural/26XX-001-S01.dwg'})
    assert i['saved'] is True
    assert (p / '_Project' / 'create-3d' / 'settings.json').is_file()


def test_start_needs_a_job_file(tmp_path, monkeypatch):
    p = _project(tmp_path)
    monkeypatch.setattr(c3d, 'JOBS_DIR', tmp_path / 'nojobs')
    with pytest.raises(ValueError, match='job file'):
        c3d.start(p)


def test_build_and_approve_never_overwrite(tmp_path, monkeypatch):
    p = _project(tmp_path)
    (p / '_Project' / 'create-3d').mkdir(parents=True)
    (p / '_Project' / 'create-3d' / 'job.json').write_text('{}')
    fake = tmp_path / 'fakepy'
    fake.write_text('''#!/bin/sh
cmd="$3"
if [ "$cmd" = build ]; then
  out="$9"; mkdir -p "$out"; echo '{}' > "$out/model.viewer.json"
  echo '{"ok": true, "solids": 3, "bad": 0, "members": 2, "to_check": 1, "built": "now"}' > "$out/summary.json"
  echo '{"ok": true, "solids": 3, "bad": 0}'
else
  dest="$7"; echo dwg > "$dest"; echo "{\\"ok\\": true, \\"dwg\\": \\"$dest\\", \\"solids_read_back\\": 3, \\"solids\\": 3}"
fi
''')
    fake.chmod(0o755)
    monkeypatch.setattr(c3d, 'GEN_PY', fake)
    monkeypatch.setattr(c3d, 'GEN_HOME', tmp_path)
    r = c3d.start(p)
    for _ in range(50):
        s = c3d.status(r['job'])
        if s['state'] != 'running':
            break
        time.sleep(0.1)
    assert s['state'] == 'done' and s['rev'] == 'rev-001'
    assert c3d.viewer_path(p, 'rev-001').is_file()
    a = c3d.approve(p, 'rev-001')
    assert a['dwg'].endswith('26XX-001-S 3D MODEL APPROVED-2.dwg')          # APPROVED-1 already existed
    assert (p / 'Eng Dwgs' / 'EGS Drawings' / 'E&I' / '26XX-001-S 3D MODEL APPROVED-1.dwg').read_text() == 'x'
    assert c3d.info(p)['revisions'][0]['approved']['dwg'] == a['dwg']


def test_revision_name_is_checked(tmp_path):
    p = _project(tmp_path)
    for bad in ('', '../x', 'rev-1', 'rev-001/..'):
        with pytest.raises((ValueError, FileNotFoundError)):
            c3d.viewer_path(p, bad)


# ---------- dialog (api/biggy_create3d_chat.py) ----------
from api import biggy_create3d_chat as chat  # noqa: E402


def _wait(proj, n=200):
    for _ in range(n):
        if not chat.history(proj)['busy']:
            return chat.history(proj)
        time.sleep(0.05)
    raise AssertionError('dialog never finished')


def _with_job(tmp_path, monkeypatch):
    p = _project(tmp_path); w = p / '_Project' / 'create-3d'; w.mkdir(parents=True)
    (w / 'job.json').write_text(json.dumps({'ladders': [{'x': 280.0, 'caged': True}], 'levels': {'TOS': 1313}, 'title': 't'}))
    monkeypatch.setattr(chat.c3d, 'WORK_HOME', tmp_path / 'work'); monkeypatch.setattr(chat.c3d, 'GEN_HOME', tmp_path / 'gen')
    return p, w


def test_apply_sets_only_existing_values_of_the_same_kind():
    job = {'ladders': [{'x': 280.0, 'caged': True}], 'levels': {'TOS': 1313}}
    done, refused = chat._apply(job, [{'path': 'ladders/0/x', 'value': 288}, {'path': 'ladders/0/y', 'value': 1}, {'path': 'ladders/3/x', 'value': 1},
                                      {'path': 'levels/TOS', 'value': 'high'}, {'path': 'levels', 'value': {}}, {'path': 'ladders/0/caged', 'value': 1}])
    assert job == {'ladders': [{'x': 288, 'caged': True}], 'levels': {'TOS': 1313}}
    assert len(done) == 1 and len(refused) == 5


def test_local_message_changes_the_job_file_and_rebuilds(tmp_path, monkeypatch):
    p, w = _with_job(tmp_path, monkeypatch); built = []
    monkeypatch.setattr(chat, '_lm', lambda m: 'Moved it.\n```json\n{"changes": [{"path": "ladders/0/x", "value": 288.0}, {"path": "nope", "value": 1}]}\n```')
    monkeypatch.setattr(chat, '_build', lambda proj, work, *a: built.append(work) or {'ok': True, 'rev': 'rev-003', 'solids': 9, 'bad': 0, 'to_check': 1})
    h = chat.send(p, 'move the ladder', 'local', {'rev': 'rev-002', 'selected': {'mark': 'M215', 'junk': 'x'}, 'view': 'top'})
    assert h['messages'][0]['about'] == 'M215' and h['messages'][0]['rev'] == 'rev-002'
    with pytest.raises(ValueError):
        chat.send(p, 'again', 'local', {}) if chat.history(p)['busy'] else (_ for _ in ()).throw(ValueError())
    h = _wait(p); a = h['messages'][-1]
    assert a['role'] == 'assistant' and a['text'] == 'Moved it.' and a['rev'] == 'rev-003' and len(a['changed']) == 1 and len(a['refused']) == 1
    assert json.loads((w / 'job.json').read_text())['ladders'][0]['x'] == 288.0 and (w / 'job.bak').exists() is False and (w / 'job.json.bak').exists()
    assert built == [False] and h['model'] == 'local'


def test_local_answer_without_a_change_does_not_rebuild(tmp_path, monkeypatch):
    p, w = _with_job(tmp_path, monkeypatch)
    monkeypatch.setattr(chat, '_lm', lambda m: '<think>hm</think>It is a W10X49.')
    monkeypatch.setattr(chat, '_build', lambda proj, work, *a: (_ for _ in ()).throw(AssertionError('must not build')))
    chat.send(p, 'what is it', 'local', None); a = _wait(p)['messages'][-1]
    assert a['text'] == 'It is a W10X49.' and 'rev' not in a and 'error' not in a


def test_send_refuses_bad_input_and_reports_a_failed_model(tmp_path, monkeypatch):
    p, w = _with_job(tmp_path, monkeypatch)
    for text, model in (('', 'local'), ('hi', 'gpt'), ('x' * 7000, 'local')):
        with pytest.raises(ValueError):
            chat.send(p, text, model, {})
    monkeypatch.setattr(chat, '_lm', lambda m: (_ for _ in ()).throw(OSError('connection refused')))
    chat.send(p, 'hi', 'local', {}); a = _wait(p)['messages'][-1]
    assert 'connection refused' in a['error'] and chat.history(p)['busy'] is None


def test_claude_route_is_fenced_and_marks_routine_changes(tmp_path, monkeypatch):
    p, w = _with_job(tmp_path, monkeypatch)
    (tmp_path / 'gen' / 'oda_generator' / 'steel3d').mkdir(parents=True); (tmp_path / 'gen' / 'oda_generator' / 'steel3d' / 'gen.py').write_text('a = 1\n')
    fake = tmp_path / 'claude'; fake.write_text('#!/bin/sh\ncat > /dev/null\nexit 0\n'); fake.chmod(0o755); monkeypatch.setattr(chat, 'CLAUDE', str(fake))
    cmd = chat._claude_cmd(p, 'sid-1'); s = json.loads(cmd[cmd.index('--settings') + 1])['permissions']
    assert cmd[cmd.index('--tools') + 1] == 'Read,Glob,Grep,Edit,Write' and 'Bash' not in ' '.join(cmd[:cmd.index('--append-system-prompt')])
    assert cmd[cmd.index('--permission-mode') + 1] == 'dontAsk' and '--strict-mcp-config' in cmd and cmd[-2:] == ['--resume', 'sid-1']
    assert [a for a in s['allow'] if a.startswith('Edit')] == [f'Edit(/{w}/job.json)', f"Edit(/{tmp_path / 'work'}/oda_generator/**)"]
    assert not any(a in ('Read', 'Edit', 'Write') for a in s['allow'])

    def run(proj, prompt, session, *a):                                 # what Claude would have done inside its fence
        (tmp_path / 'work' / 'oda_generator' / 'steel3d' / 'gen.py').write_text('a = 2\n'); return 'Fixed the routine.', 'sid-2'
    built = []
    monkeypatch.setattr(chat, '_claude_run', run)
    monkeypatch.setattr(chat, '_build', lambda proj, work, *a: built.append(work) or {'ok': True, 'rev': 'rev-004', 'solids': 9, 'bad': 0, 'to_check': 0})
    chat.send(p, 'fix it', 'claude', {}); a = _wait(p)['messages'][-1]
    assert a['changed'] == ['routine copy: steel3d/gen.py'] and a['routine'] == 'work copy' and built == [True]
    assert (tmp_path / 'gen' / 'oda_generator' / 'steel3d' / 'gen.py').read_text() == 'a = 1\n'      # the generator itself is untouched
    assert json.loads((w / 'chat.json').read_text())['session'] == 'sid-2'


def test_work_copy_revision_cannot_be_approved(tmp_path):
    p = _project(tmp_path); d = p / '_Project' / 'create-3d' / 'rev-001'; d.mkdir(parents=True)
    (d / 'summary.json').write_text(json.dumps({'solids': 1, 'bad': 0, 'routine': 'work copy'}))
    with pytest.raises(ValueError, match='not accepted'):
        c3d.approve(p, 'rev-001')
    assert c3d.info(p)['revisions'][0]['routine'] == 'work copy'


# ---- Single Line / MCC Elevation dialog
def _gen_project(tmp_path, monkeypatch):
    p = _project(tmp_path); e = p / 'Eng Dwgs' / 'EGS Drawings' / 'E&I'
    (p / 'm.xlsx').write_text('x'); (p / 'r.docx').write_text('x')
    (p / 'oda-generator.json').write_text(json.dumps({'job_no': '26XX-001', 'mcc_tag': '8-9B', 'rockwell_submittal': 'r.docx', 'motor_list': 'm.xlsx',
        'badge_source': 'Eng Dwgs/EGS Drawings/Structural/26XX-001-S01.dwg', 'output_dir': 'Eng Dwgs/EGS Drawings/E&I',
        'single-line': {'template': 'Eng Dwgs/EGS Drawings/E&I/26XX-001-E01.dwg', 'base_name': '26XX-001-E01', 'source_note': 'old'}}, indent=2))
    (e / 'Generator Reports').mkdir(); (e / 'Generator Reports' / '26XX-001-E01 GENERATED-2 - check report.md').write_text('# report\nbucket 3 not found')
    monkeypatch.setattr(chat.c3d, 'WORK_HOME', tmp_path / 'work'); monkeypatch.setattr(chat.c3d, 'GEN_HOME', tmp_path / 'gen')
    return p


def _rev(p, kind='single-line', n=2, **extra):
    d = p / '_Project' / 'generators' / kind / f'rev-{n:03d}'; d.mkdir(parents=True)
    (d / 'summary.json').write_text(json.dumps({'ok': True, 'kind': kind, 'base_name': '26XX-001-E01', 'units': 3, 'expected': 2, 'found': 2, 'missing': [], 'to_check': 1, 'built': 'now', **extra}))
    (d / 'report.json').write_text(json.dumps({'units': [{'loc': '01A', 'block': 'FVNR', 'desc': 'PUMP\\P5 HP'}], 'flags': ['01A: bucket 3 not found']}))
    (d / 'drawing.viewer.json').write_text('{}'); (d / 'drawing.dxf').write_text('x')
    return d


def test_generator_dialog_opens_on_local_and_is_kept_apart(tmp_path, monkeypatch):
    p = _gen_project(tmp_path, monkeypatch); _rev(p)
    assert chat.history(p, 'single-line')['model'] == 'local' and chat.history(p, 'elevation')['model'] == 'local' and chat.history(p)['model'] == 'claude'
    with pytest.raises(ValueError):
        chat.history(p, 'wiring')
    f = chat._facts(p, {'selected': {'loc': '01A'}}, 'single-line')
    assert 'bucket 3 not found' in f and '01A: FVNR | PUMP / 5 HP' in f and 'rev-002' in f and '"loc": "01A"' in f
    assert 'No revision has been built' in chat._facts(p, {}, 'elevation')


def test_generator_local_changes_only_plain_settings(tmp_path, monkeypatch):
    p = _gen_project(tmp_path, monkeypatch); built = []
    monkeypatch.setattr(chat, '_lm', lambda m: 'Done.\n```json\n{"changes": [{"path": "single-line/source_note", "value": "8-XX 1000 KVA"}, {"path": "motor_list", "value": "other.xlsx"}, {"path": "elevation/base_name", "value": "x"}]}\n```')
    monkeypatch.setattr(chat, '_build', lambda proj, work, kind: built.append((work, kind)) or {'ok': True, 'rev': 'rev-003', 'line': '46 units, 41 of 41 found in the drawing, 2 to check'})
    chat.send(p, 'fix the source note', 'local', {'selected': {'loc': '01F', 'junk': 1}}, 'single-line')
    for _ in range(200):
        if not chat.history(p, 'single-line')['busy']:
            break
        time.sleep(0.05)
    h = chat.history(p, 'single-line'); a = h['messages'][-1]; cfg = json.loads((p / 'oda-generator.json').read_text())
    assert cfg['single-line']['source_note'] == '8-XX 1000 KVA' and cfg['motor_list'] == 'm.xlsx' and 'elevation' not in cfg
    assert a['rev'] == 'rev-003' and 'dwg' not in a and len(a['changed']) == 1 and len(a['refused']) == 2 and built == [(False, 'single-line')]
    assert h['messages'][0]['about'] == '01F' and chat.history(p)['messages'] == [] and (p / '_Project' / 'generators' / 'single-line.chat.json').is_file()


def test_generator_claude_fence_and_bad_settings_are_put_back(tmp_path, monkeypatch):
    p = _gen_project(tmp_path, monkeypatch); (tmp_path / 'gen' / 'oda_generator').mkdir(parents=True); (tmp_path / 'gen' / 'oda_generator' / 'single_line.py').write_text('a = 1\n')
    fake = tmp_path / 'claude'; fake.write_text('x'); monkeypatch.setattr(chat, 'CLAUDE', str(fake))
    cmd = chat._claude_cmd(p, None, 'single-line'); s = json.loads(cmd[cmd.index('--settings') + 1])['permissions']
    assert [a for a in s['allow'] if a.startswith('Edit')] == [f'Edit(/{p}/oda-generator.json)', f'Edit(/{p}/oda-generator/**)', f"Edit(/{tmp_path / 'work'}/oda_generator/**)"]
    assert cmd[cmd.index('--tools') + 1] == 'Read,Glob,Grep,Edit,Write' and cmd[cmd.index('--permission-mode') + 1] == 'dontAsk'

    def run(proj, prompt, session, kind):
        c = json.loads((p / 'oda-generator.json').read_text()); c['motor_list'] = 'missing.xlsx'; (p / 'oda-generator.json').write_text(json.dumps(c)); return 'Changed it.', 'sid'
    monkeypatch.setattr(chat, '_claude_run', run)
    monkeypatch.setattr(chat, '_build', lambda *a: (_ for _ in ()).throw(AssertionError('must not run')))
    chat.send(p, 'use the other list', 'claude', {}, 'single-line')
    for _ in range(200):
        if not chat.history(p, 'single-line')['busy']:
            break
        time.sleep(0.05)
    a = chat.history(p, 'single-line')['messages'][-1]
    assert 'put back' in a['refused'][0] and json.loads((p / 'oda-generator.json').read_text())['motor_list'] == 'm.xlsx'


# ---- line-work review revisions (api/biggy_gen_review.py)
from api import biggy_gen_review as review  # noqa: E402


def test_review_revisions_are_listed_and_only_a_clean_one_is_approved(tmp_path, monkeypatch):
    p = _gen_project(tmp_path, monkeypatch); _rev(p, n=1, routine='work copy'); _rev(p, n=2, missing=['04C']); d3 = _rev(p, n=3)
    i = review.info(p, 'single-line')
    assert [r['rev'] for r in i['revisions']] == ['rev-001', 'rev-002', 'rev-003'] and i['running'] is None and i['label'] == 'Single line'
    assert review.info(p, 'elevation')['revisions'] == [] and review.viewer_path(p, 'single-line', 'rev-003').name == 'drawing.viewer.json'
    for bad in ('../x', 'rev-1', ''):
        with pytest.raises(ValueError):
            review.viewer_path(p, 'single-line', bad)
    with pytest.raises(ValueError):
        review.info(p, 'wiring')
    with pytest.raises(ValueError, match='not accepted'):
        review.approve(p, 'single-line', 'rev-001')
    with pytest.raises(ValueError, match='missing'):
        review.approve(p, 'single-line', 'rev-002')
    e = p / 'Eng Dwgs' / 'EGS Drawings' / 'E&I'; (e / '26XX-001-E01 APPROVED-1.dwg').write_text('x'); calls = []
    monkeypatch.setattr(review.c3d, '_call', lambda cmd, cwd=None: calls.append(cmd) or {'ok': True, 'dwg': cmd[-1], 'report': 'r.md', 'found': 2, 'expected': 2})
    r = review.approve(p, 'single-line', 'rev-003')
    assert calls[0][-1].endswith('26XX-001-E01 APPROVED-2.dwg') and 'approve' in calls[0] and r['revisions'][-1]['approved']['dwg'].endswith('APPROVED-2.dwg')
    assert json.loads((d3 / 'summary.json').read_text())['approved']['report'] == 'r.md'


def test_review_start_refuses_an_unconfigured_generator(tmp_path, monkeypatch):
    p = _gen_project(tmp_path, monkeypatch)
    with pytest.raises(ValueError, match='set up'):
        review.start(p, 'elevation')


def test_claude_is_handed_a_failed_build_and_its_markdown_is_removed(tmp_path, monkeypatch):
    p, w = _with_job(tmp_path, monkeypatch)
    (tmp_path / 'gen' / 'oda_generator').mkdir(parents=True); (tmp_path / 'gen' / 'oda_generator' / 'a.py').write_text('a = 1\n')
    fake = tmp_path / 'claude'; fake.write_text('x'); monkeypatch.setattr(chat, 'CLAUDE', str(fake))
    assert chat._plain('## Found\n**Where:** `job.json:3`') == 'Found\nWhere: job.json:3'
    asked, builds = [], []

    def run(proj, prompt, session, kind):
        asked.append(prompt); j = json.loads((w / 'job.json').read_text()); j['levels']['TOS'] = 1 if len(asked) == 1 else 1313
        (w / 'job.json').write_text(json.dumps(j)); return ('Set it.' if len(asked) == 1 else 'Put it right.'), 'sid'

    def build(proj, work, kind):
        builds.append(1); return {'ok': False, 'rev': 'rev-001', 'error': 'KeyError: level'} if len(builds) == 1 else {'ok': True, 'rev': 'rev-002', 'solids': 9, 'bad': 0, 'to_check': 0}
    monkeypatch.setattr(chat, '_claude_run', run); monkeypatch.setattr(chat, '_build', build)
    chat.send(p, 'change the level', 'claude', {}); a = _wait(p)['messages'][-1]
    assert len(asked) == 2 and 'KeyError: level' in asked[1] and len(builds) == 2
    assert a['rev'] == 'rev-002' and 'build_error' not in a and a['text'] == 'Set it.\n\nPut it right.'


def test_routine_copy_that_is_only_behind_is_not_a_change(tmp_path, monkeypatch):
    p, w = _with_job(tmp_path, monkeypatch); built = []
    g = tmp_path / 'gen' / 'oda_generator'; g.mkdir(parents=True); (g / 'a.py').write_text('1')
    chat._sync_work(); wk = tmp_path / 'work' / 'oda_generator'
    assert not chat.work_differs()
    (g / 'review2d.py').write_text('new')                       # the generator moves on after the copy was made
    assert not chat.work_differs()                              # behind is not changed
    monkeypatch.setattr(chat, '_lm', lambda m: 'Moved it.\n```json\n{"changes": [{"path": "ladders/0/x", "value": 288.0}]}\n```')
    monkeypatch.setattr(chat, '_build', lambda proj, work, *a: built.append(work) or {'ok': True, 'rev': 'rev-003', 'solids': 9, 'bad': 0, 'to_check': 1})
    chat.send(p, 'move the ladder', 'local', {}); a = _wait(p)['messages'][-1]
    assert built == [False] and 'routine' not in a and (wk / 'review2d.py').read_text() == 'new'      # LOCAL turn brought the copy up to date
    (wk / 'a.py').write_text('2')                               # a dialog changes the routine copy
    assert chat.work_differs()
    (g / 'b.py').write_text('x'); chat._sync_work()
    assert (wk / 'a.py').read_text() == '2' and not (wk / 'b.py').exists()                             # held for review, left alone


def test_a_run_with_no_result_line_says_why(tmp_path):
    import sys as _sys
    from api import biggy_create3d as c3d
    bad = tmp_path / 'bad.py'; bad.write_text("import sys\nsys.stderr.write('No module named oda_generator.review2d\\n')\nsys.exit(1)\n")
    good = tmp_path / 'good.py'; good.write_text("import json\nprint(json.dumps({'ok': True, 'units': 3}))\n")
    assert c3d._call([_sys.executable, str(bad)], tmp_path) == {'ok': False, 'error': 'No module named oda_generator.review2d'}
    assert c3d._call([_sys.executable, str(good)], tmp_path) == {'ok': True, 'units': 3}
