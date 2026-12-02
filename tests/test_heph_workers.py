"""Send to Worker: Claude or GPT on HEPHAESTUS through the same A2A lane Biggy uses (Rick 2026-12-01, Option 2)."""
import json
import pathlib
from types import SimpleNamespace

import pytest

from api import heph_workers

ROOT = pathlib.Path(__file__).resolve().parents[1]


def runner(state='working', task='t-1'):
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        return SimpleNamespace(stdout=json.dumps({'task_id': task, 'state': state, 'note': ''}), stderr='', returncode=0)
    return run, calls


def test_send_uses_the_hephaestus_seat_lane():
    run, calls = runner()
    out = heph_workers.send('GPT', '  add a rung comment  ', run=run)
    assert out == {'ok': True, 'task_id': 't-1', 'seat': 'gpt', 'state': 'working'}
    assert calls[0] == [heph_workers.CLI, 'call', 'hephaestus', 'add a rung comment', '--skill', 'seat.gpt']


@pytest.mark.parametrize('seat,text', [('atlas', 'x'), ('claude', ''), ('claude', 'x' * 5000)])
def test_bad_requests_are_refused_before_anything_is_sent(seat, text):
    run, calls = runner()
    with pytest.raises(ValueError):
        heph_workers.send(seat, text, run=run)
    assert calls == []


def test_not_delivered_is_an_error_not_a_receipt():
    run, _ = runner(state='rejected', task='')
    with pytest.raises(RuntimeError, match='not delivered'):
        heph_workers.send('claude', 'x', run=run)


def test_jobs_pair_started_and_finished(tmp_path):
    log = tmp_path / 'jobs.jsonl'
    log.write_text('\n'.join(json.dumps(e) for e in [
        {'event': 'started', 'task_id': 'a', 'seat': 'claude', 'text': 'first', 'at': 1},
        {'event': 'finished', 'task_id': 'a', 'seat': 'claude', 'reply': 'Claude on HEPHAESTUS: done', 'at': 2},
        {'event': 'started', 'task_id': 'b', 'seat': 'gpt', 'text': 'second', 'at': 3},
        'not json']) + '\n')
    rows = heph_workers.jobs(path=log)['jobs']
    assert [(r['task_id'], r['state']) for r in rows] == [('a', 'done'), ('b', 'working')]
    assert rows[0]['reply'].endswith('done') and rows[1]['text'] == 'second'


def test_pane_wires_send_to_worker_and_codex_leftovers_are_gone():
    pane = (ROOT / 'static/biggy-dialogue-pane.js').read_text()
    assert '/api/biggy/heph-worker/send' in pane and '/api/biggy/heph-worker/jobs' in pane
    for gone in ('worker-dialogue', 'createDraftTarget', 'createViewerRestore', 'prepareTraining', 'voiceProbe'):
        assert gone not in pane
    routes = (ROOT / 'api/routes.py').read_text()
    assert 'worker_dialogue' not in routes and '/api/biggy/heph-worker/send' in routes
    assert not (ROOT / 'api/worker_dialogue.py').exists() and not (ROOT / 'api/attended_voice.py').exists()


def test_worker_spoken_text_is_plain():
    from api.heph_workers import spoken
    out = spoken('Claude on HEPHAESTUS: 1. **Done.** Saved `C:\\x.PRJ`.\n- item one\n[link](https://a.b) see https://c.d')
    assert out.startswith('1. Done.') and '**' not in out and '`' not in out and 'https' not in out and '- item' not in out


def test_worker_voice_speaks_only_finished_reports(tmp_path):
    import json, pytest
    from api.heph_workers import speak
    p = tmp_path / 'jobs.jsonl'
    p.write_text('\n'.join(json.dumps(e) for e in [
        {'event': 'started', 'task_id': 'g1', 'seat': 'gpt', 'text': 'x', 'at': 1},
        {'event': 'finished', 'task_id': 'g1', 'seat': 'gpt', 'reply': 'GPT on HEPHAESTUS: done', 'at': 2},
        {'event': 'started', 'task_id': 'c1', 'seat': 'claude', 'text': 'x', 'at': 3}]))
    with pytest.raises(ValueError):
        speak('c1', path=p, opener=None)   # still working: nothing to speak
    with pytest.raises(ValueError):
        speak('nope', path=p, opener=None)


# Rick 2026-12-02 06:40: the worker's editor live beside the dialogue pane, view only, no HEPHAESTUS login.
class _Shot:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n=-1):
        return self.body


def _fresh(monkeypatch, tmp_path):
    token = tmp_path / 'token'
    token.write_text('t0k\n')
    monkeypatch.setattr(heph_workers, 'HANDS_TOKEN', token)
    monkeypatch.setattr(heph_workers, '_screen', {'at': -1e9, 'png': b'', 'error': ''})


def test_live_screen_is_one_shared_view_only_fetch(monkeypatch, tmp_path):
    _fresh(monkeypatch, tmp_path)
    seen = []

    def opener(request, timeout=None):
        seen.append((request.full_url, request.get_method(), request.get_header('X-heph-token')))
        return _Shot(b'\x89PNG-frame')
    clock = [100.0]
    png, err = heph_workers.screen(opener, now=lambda: clock[0])
    assert png == b'\x89PNG-frame' and not err
    assert seen == [('http://192.168.0.160:9910/screenshot?scale=0.8', 'GET', 't0k')]   # a picture, never a click
    clock[0] += 0.4
    heph_workers.screen(opener, now=lambda: clock[0])
    assert len(seen) == 1                                   # viewers inside a second share one fetch
    clock[0] += 1.0
    heph_workers.screen(opener, now=lambda: clock[0])
    assert len(seen) == 2


def test_live_screen_keeps_last_picture_when_hephaestus_drops(monkeypatch, tmp_path):
    _fresh(monkeypatch, tmp_path)
    clock = [0.0]
    heph_workers.screen(lambda r, timeout=None: _Shot(b'\x89PNG-ok'), now=lambda: clock[0])
    clock[0] += 2

    def down(request, timeout=None):
        raise OSError('unreachable')
    png, err = heph_workers.screen(down, now=lambda: clock[0])
    assert png == b'\x89PNG-ok' and 'unavailable' in err
    clock[0] += 2
    png, err = heph_workers.screen(lambda r, timeout=None: _Shot(b'<html>'), now=lambda: clock[0])
    assert png == b'\x89PNG-ok' and 'no picture' in err


def test_live_pane_opens_beside_dialogue_on_a_running_job():
    pane = (ROOT / 'static/biggy-dialogue-pane.js').read_text()
    css = (ROOT / 'static/biggy-dialogue-pane.css').read_text()
    assert '/api/biggy/heph-worker/screen' in pane and 'biggyHephLive' in pane
    assert "liveOpen(run[run.length-1].task_id)" in pane          # opens by itself when a job is running
    assert "void workerRefresh();}" in pane                       # checked right after Biggy hands a job over
    assert '#biggyHephLive{' in css and 'left:var(--biggy-dialogue-centre-left' in css   # right of the dialogue pane
    routes = (ROOT / 'api/routes.py').read_text()
    assert "'/api/biggy/heph-worker/screen'" in routes


def test_each_worker_speaks_in_its_own_voice(tmp_path):
    """Rick 2026-12-02 06:53: Claude is Cornelius, GPT is Jacob (ElevenLabs)."""
    p = tmp_path / 'jobs.jsonl'
    p.write_text('\n'.join(json.dumps(e) for e in [
        {'event': 'finished', 'task_id': 'g1', 'seat': 'gpt', 'reply': 'GPT on HEPHAESTUS: **done**', 'at': 2},
        {'event': 'finished', 'task_id': 'c1', 'seat': 'claude', 'reply': 'Claude on HEPHAESTUS: done', 'at': 3}]))
    key = tmp_path / 'k'
    key.write_text('xi\n')
    sent = []

    def opener(request, timeout=None):
        sent.append((request.full_url, request.get_header('Xi-api-key'), json.loads(request.data)['text']))
        return _Shot(b'MP3')
    assert heph_workers.speak('c1', path=p, opener=opener, key_file=key)['voice'] == 'Cornelius'
    assert heph_workers.speak('g1', path=p, opener=opener, key_file=key)['voice'] == 'Jacob'
    assert sent[0][0].endswith('/6sFKzaJr574YWVu4UuJF') and sent[1][0].endswith('/ClJgKDmNG7k80szipMzi')
    assert sent[1][1] == 'xi' and sent[1][2] == 'done'          # plain words, no seat prefix or markdown


def test_message_to_a_busy_worker_goes_to_the_job_in_hand(tmp_path):
    """Rick 2026-12-02 07:01: Send to Worker during a job reaches that job, not the queue behind it."""
    p = tmp_path / 'jobs.jsonl'
    p.write_text(json.dumps({'event': 'started', 'task_id': 'g1', 'seat': 'gpt', 'text': 'DS4', 'at': 1}) + '\n')
    run, calls = runner()
    r = heph_workers.send('gpt', 'stop the test', run=run, path=p)
    assert r['state'] == 'note' and r['task_id'] == 'g1' and calls == []      # nothing queued as a new job
    row = heph_workers.jobs(path=p)['jobs'][-1]
    assert row['notes'][0]['text'] == 'stop the test' and row['notes'][0]['read'] is False
    with open(p, 'a') as h:
        h.write(json.dumps({'event': 'note_read', 'task_id': 'g1', 'note_id': r['note_id'], 'at': 3}) + '\n')
    assert heph_workers.jobs(path=p)['jobs'][-1]['notes'][0]['read'] is True
    run2, calls2 = runner()
    heph_workers.send('claude', 'new job', run=run2, path=p)                     # the other seat is not busy
    assert calls2 and calls2[0][2] == 'hephaestus'
