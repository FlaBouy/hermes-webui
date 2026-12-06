"""Project Reviews: the dialog in the Create 3D, Single Line and MCC Elevation panes (2026-11-25).

kind "create3d" works on the project's Create 3D job file; kinds "single-line" and "elevation" work on the project's
generator settings (oda-generator.json) and that generator's check report. Same rules for all three.

The chat box in the pane. Rick picks who answers:

  LOCAL   the model in LM Studio on this machine. It is handed the revision's facts and the project's job file and may
          answer, and may change values that already exist in the job file. It cannot touch routine code.
  CLAUDE  the Claude command line signed in on this machine, run for one message at a time with no shell and no
          network tools, and fenced by its own permission rules (proved on scratch folders 2026-11-25) to:
            write  <project>/_Project/create-3d/job.json
            write  WORK_HOME (a copy of the routine; the generator itself is never edited from here)
            read   the project folder
          Everything else on the machine is refused.

Neither can write a DWG: APPROVE is a button in the pane and is not reachable from here. When a message changes the job
file or the routine copy, the model is rebuilt as a new revision; one built from the routine copy is marked and cannot
be approved until that change is reviewed and taken into the generator.

HTTP (through api/biggy_projects.py):
  GET  /create3d/chat?rel=                          {messages, busy, model, models}
  POST /create3d/chat {rel, text, model, context}   same, with the message queued
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.request
from pathlib import Path

try:
    from api import biggy_create3d as c3d
    from api import biggy_drawing_generators as gen
    from api import biggy_gen_review as review
except ImportError:  # pragma: no cover - run from api/
    import biggy_create3d as c3d
    import biggy_drawing_generators as gen
    import biggy_gen_review as review

CLAUDE = os.environ.get('C3D_CLAUDE', '/Users/rick/.local/bin/claude')
LM_URL = os.environ.get('C3D_LM_URL', 'http://127.0.0.1:8097/v1/chat/completions')   # Biggy model gateway
LOCAL_MODEL = os.environ.get('C3D_LOCAL_MODEL', 'td-heavy')   # Strata on TD (2026-12-03 cutover)
MODELS = [{'id': 'claude', 'label': 'CLAUDE'}, {'id': 'local', 'label': 'LOCAL'}]
DEFAULT_MODEL = 'claude'          # plan: Create 3D opens on Claude until a second job is proven, then Local
GEN_KINDS = ('single-line', 'elevation')          # these panes open on Local
KINDS = ('create3d',) + GEN_KINDS
# What LOCAL may change in the generator settings: plain text values only, never which files are used.
GEN_LOCAL_PATHS = ('job_no', 'mcc_tag', 'old_mcc_text', 'motor_list_sheet', '{kind}/base_name', '{kind}/source_note', '{kind}/panel_secondary')
CLAUDE_TIMEOUT = 900
LOCAL_TIMEOUT = 300
FIX_ROUNDS = 2                    # times Claude is handed a failed build to correct before it is reported
_busy: dict = {}
_lock = threading.Lock()


# ---------- storage ----------
def _kind(kind) -> str:
    kind = kind or 'create3d'
    if kind not in KINDS:
        raise ValueError('unknown dialog')
    return kind


def _key(proj: Path, kind: str) -> str:
    return f'{proj}|{kind}'


def _default(kind: str) -> str:
    return DEFAULT_MODEL if kind == 'create3d' else 'local'


def _file(proj: Path, kind: str = 'create3d') -> Path:
    if kind == 'create3d':
        return c3d._work(proj) / 'chat.json'
    return proj / '_Project' / 'generators' / f'{kind}.chat.json'


def _load(proj: Path, kind: str = 'create3d') -> dict:
    try:
        d = json.loads(_file(proj, kind).read_text())
        if isinstance(d, dict) and isinstance(d.get('messages'), list):
            return d
    except (OSError, ValueError):
        pass
    return {'model': _default(kind), 'session': None, 'messages': []}


def _save(proj: Path, d: dict, kind: str = 'create3d'):
    f = _file(proj, kind); f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix('.json.tmp')
    tmp.write_text(json.dumps(d, indent=1)); tmp.replace(f)


def _add(proj: Path, kind: str, **msg):
    with _lock:
        d = _load(proj, kind); msg['at'] = time.strftime('%Y-%m-%d %H:%M:%S'); d['messages'].append(msg); _save(proj, d, kind)


def history(proj: Path, kind: str = 'create3d') -> dict:
    kind = _kind(kind); d = _load(proj, kind); b = _busy.get(_key(proj, kind))
    return {'messages': d['messages'][-80:], 'busy': ({'stage': b['stage'], 'elapsed': round(time.time() - b['since'])} if b else None),
            'model': d.get('model') if d.get('model') in ('claude', 'local') else _default(kind), 'models': MODELS}


def _clean_ctx(ctx) -> dict:
    ctx = ctx if isinstance(ctx, dict) else {}
    out = {}
    if re.fullmatch(r'rev-\d{3,}', str(ctx.get('rev') or '')):
        out['rev'] = ctx['rev']
    sel = ctx.get('selected')
    if isinstance(sel, dict):
        out['selected'] = {k: str(sel[k])[:300] for k in ('label', 'mark', 'size', 'layer', 'source', 'note', 'extent', 'top_el', 'bot_el', 'id', 'loc', 'block', 'type', 'text', 'check') if sel.get(k) not in (None, '')}
    if ctx.get('view'):
        out['view'] = str(ctx['view'])[:200]
    return out


def send(proj: Path, text, model, ctx, kind: str = 'create3d') -> dict:
    kind = _kind(kind); text = str(text or '').strip()
    if not text:
        raise ValueError('nothing to send')
    if len(text) > 6000:
        raise ValueError('message too long')
    if model not in ('claude', 'local'):
        raise ValueError('pick LOCAL or CLAUDE')
    key = _key(proj, kind)
    with _lock:
        if key in _busy:
            raise ValueError('still working on the last message')
        _busy[key] = {'stage': 'reading', 'since': time.time()}
    try:
        ctx = _clean_ctx(ctx)
        with _lock:
            d = _load(proj, kind); d['model'] = model
            d['messages'].append({'role': 'user', 'text': text, 'model': model, 'at': time.strftime('%Y-%m-%d %H:%M:%S'),
                                  **({'rev': ctx['rev']} if ctx.get('rev') else {}),
                                  **({'about': ctx['selected'].get('mark') or ctx['selected'].get('loc') or ctx['selected'].get('label')} if ctx.get('selected') else {})})
            _save(proj, d, kind)
        threading.Thread(target=_turn, args=(proj, text, model, ctx, kind), daemon=True, name=f'{kind}-chat').start()
    except Exception:
        _busy.pop(key, None); raise
    return history(proj, kind)


def _stage(proj: Path, kind: str, stage: str):
    b = _busy.get(_key(proj, kind))
    if b:
        b['stage'] = stage


# ---------- what the model is told ----------
def _job_seed(proj: Path):
    """The project's own job file; made from the one kept with the generator the first time the dialog is used."""
    own = c3d._work(proj) / 'job.json'
    if not own.is_file():
        src = c3d._job_file(proj)
        if not src:
            return None
        c3d._work(proj).mkdir(parents=True, exist_ok=True); shutil.copy2(src, own)
    return own


def _settings(proj: Path, kind: str):
    """The one project file this dialog works on."""
    if kind == 'create3d':
        return _job_seed(proj)
    f = proj / gen.CFG_NAME
    return f if f.is_file() else None


def _gen_facts(proj: Path, kind: str, ctx: dict) -> str:
    label = next(g['label'] for g in gen.CATALOG if g['kind'] == kind)
    out = [f'Project: {proj.name}', f'Drawing generator: {label}. It builds the drawing from the template drawing, the Rockwell submittal and the motor list named in the settings. Each run is a revision for review; nothing is written as a DWG until Rick approves a revision in the pane.']
    revs = review.revisions(proj, kind); rev = ctx.get('rev') or (revs[-1]['rev'] if revs else None)
    if rev:
        d = review._dir(proj, kind) / rev
        try:
            s = json.loads((d / 'summary.json').read_text()); r = json.loads((d / 'report.json').read_text())
            out.append(f"Revision on screen: {rev}, built {s.get('built')}, {s.get('units')} units, {s.get('found')} of {s.get('expected')} found in the drawing, {s.get('to_check')} flagged to check.")
            if r.get('flags'):
                out.append('Flagged to check:\n' + '\n'.join('- ' + str(f) for f in r['flags'][:80]))
            rows = []
            for u in r.get('units', [])[:400]:
                lab = ' / '.join(u.get('lines') or ([str(u['desc']).replace('\\P', ' / ')] if u.get('desc') else []))
                rows.append(f"{u.get('loc')}: {u.get('block') or u.get('type') or ''} | {lab}")
            if rows:
                out.append('Units (location: block | label):\n' + '\n'.join(rows))
        except (OSError, ValueError, KeyError):
            out.append(f'Revision on screen: {rev} (its files could not be read).')
    else:
        out.append('No revision has been built for this generator yet.')
    if ctx.get('selected'):
        out.append('Rick has this item selected on the drawing: ' + json.dumps(ctx['selected']))
    return '\n\n'.join(out)


def _facts(proj: Path, ctx: dict, kind: str = 'create3d') -> str:
    if kind != 'create3d':
        return _gen_facts(proj, kind, ctx)
    out = [f'Project: {proj.name}']
    revs = c3d._revisions(proj); rev = ctx.get('rev') or (revs[-1]['rev'] if revs else None)
    if rev:
        d = c3d._work(proj) / rev
        try:
            s = json.loads((d / 'summary.json').read_text())
            out.append(f"Revision on screen: {rev}, built {s.get('built')}, {s.get('solids')} solids ({s.get('bad')} failed the solid check), "
                       f"{s.get('members')} members, {s.get('to_check')} marked to check.")
            rows = json.loads((d / 'model.members.json').read_text())
            chk = [f"{r['mark']} {r['size']} ({r['layer']}, from {r['source']}): {r['note']}" for r in rows if 'CHECK' in (r.get('note') or '')]
            if chk:
                out.append('Members marked to check:\n' + '\n'.join(chk[:60]))
            eq = json.loads((d / 'model.equipment.json').read_text()) if (d / 'model.equipment.json').is_file() else []
            if eq:
                out.append('Equipment placed:\n' + '\n'.join(f"{e['tag']}: {e['item']} at x {e['x']}, y {e['y']}, z {e['z']}; {e['size']}; {e['note']}" for e in eq))
        except (OSError, ValueError, KeyError):
            out.append(f'Revision on screen: {rev} (its files could not be read).')
    else:
        out.append('No revision has been built yet.')
    if ctx.get('selected'):
        out.append('Rick has this item selected in the viewer: ' + json.dumps(ctx['selected']))
    if ctx.get('view'):
        out.append('His view: ' + ctx['view'])
    return '\n\n'.join(out)


def _recent(proj: Path, kind: str = 'create3d', n=8) -> str:
    msgs = _load(proj, kind)['messages'][:-1][-n:]
    return '\n'.join(f"{'Rick' if m['role'] == 'user' else 'Assistant'}: {m['text'][:1200]}" for m in msgs)


# ---------- LOCAL ----------
LOCAL_RULES = """You are the design assistant in the Create 3D pane of an engineering review tool. Rick, a senior E&I designer, is reviewing a 3D steel and equipment model that a routine built from 2D structural sheets. Coordinates are inches: X along the numbered grids, Y along the lettered grids, Z is elevation.

Answer in a few plain sentences. Use only the facts and the job file you are given; if the answer is not there, say you do not have it. Never invent a dimension, a member or a drawing reference.

You may change values that already exist in the job file. To do that, end your reply with one block exactly like this and nothing after it:
```json
{"changes": [{"path": "ladders/0/x", "value": 288.0}]}
```
A path is the keys and list positions from the top of the job file, joined with "/". You cannot add keys, change routine code or write a drawing. If the request needs any of those, say it needs CLAUDE selected. Do not include the block when nothing should change."""


def _lm(messages) -> str:
    body = json.dumps({'model': LOCAL_MODEL, 'messages': messages, 'temperature': 0.2, 'max_tokens': 2000}).encode()
    req = urllib.request.Request(LM_URL, data=body, headers={'Content-Type': 'application/json'})
    with urllib.request.urlopen(req, timeout=LOCAL_TIMEOUT) as r:
        d = json.loads(r.read())
    return d['choices'][0]['message'].get('content') or ''


def _apply(job: dict, changes) -> tuple:
    """Set existing values only. Returns (done, refused) as lists of text."""
    done, refused = [], []
    if not isinstance(changes, list):
        return done, ['the change block was not a list']
    for c in changes[:40]:
        path = str((c or {}).get('path') or '') if isinstance(c, dict) else ''
        if not path or 'value' not in c:
            refused.append(f'{path or "?"}: no path or value'); continue
        node = job; toks = [t for t in path.split('/') if t != '']; ok = True
        for i, t in enumerate(toks):
            last = i == len(toks) - 1
            if isinstance(node, dict) and t in node:
                key = t
            elif isinstance(node, list) and t.isdigit() and int(t) < len(node):
                key = int(t)
            else:
                refused.append(f'{path}: not in the job file'); ok = False; break
            if last:
                old, new = node[key], c['value']
                num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool)
                same = (num(old) and num(new)) or (type(old) is type(new) and not isinstance(old, (dict, list)))
                if not same:
                    refused.append(f'{path}: value is not the same kind as the one there ({json.dumps(old)[:60]})'); ok = False; break
                if old != new:
                    node[key] = new; done.append(f'{path}: {json.dumps(old)} -> {json.dumps(new)}')
            else:
                node = node[key]
    return done, refused


GEN_LOCAL_RULES = """You are the design assistant in a drawing generator pane of an engineering review tool. Rick, a senior E&I designer, is reviewing a single line or MCC elevation drawing that a routine generated from a template drawing, a Rockwell submittal and a motor list.

Answer in a few plain sentences. Use only the check report and the settings you are given; if the answer is not there, say you do not have it. Never invent a tag, a rating, a bucket or a drawing reference.

You may change these settings only: %s. To do that, end your reply with one block exactly like this and nothing after it:
```json
{"changes": [{"path": "mcc_tag", "value": "8-XX"}]}
```
A path is the keys from the top of the settings, joined with "/". You cannot change which files are used, add keys, change routine code or write a drawing yourself. If the request needs any of those, say it needs CLAUDE selected or SETUP. Do not include the block when nothing should change."""


def _local(proj: Path, text: str, ctx: dict, kind: str = 'create3d') -> dict:
    jf = _settings(proj, kind); is_gen = kind != 'create3d'
    allowed = [a.format(kind=kind) for a in GEN_LOCAL_PATHS] if is_gen else None
    job_txt = jf.read_text() if jf else ''
    what = 'Settings' if is_gen else 'Job file'
    user = _facts(proj, ctx, kind) + (f'\n\n{what}:\n{job_txt}' if job_txt else f'\n\nThis project has no {what.lower()} yet.')
    prev = _recent(proj, kind)
    if prev:
        user += f'\n\nEarlier in this dialog:\n{prev}'
    user += f'\n\nRick: {text}'
    raw = _lm([{'role': 'system', 'content': GEN_LOCAL_RULES % ', '.join(allowed) if is_gen else LOCAL_RULES}, {'role': 'user', 'content': user}])
    raw = re.sub(r'<think>.*?</think>', '', raw, flags=re.S).strip()
    reply, done, refused = raw, [], []
    m = list(re.finditer(r'```(?:json)?\s*(\{.*?\})\s*```', raw, flags=re.S))
    if m and jf:
        blk = m[-1]; reply = (raw[:blk.start()] + raw[blk.end():]).strip()
        try:
            job = json.loads(job_txt); changes = json.loads(blk.group(1)).get('changes')
            if is_gen and isinstance(changes, list):
                keep = [c for c in changes if isinstance(c, dict) and str(c.get('path') or '').strip('/') in allowed]
                refused += [f"{(c or {}).get('path') if isinstance(c, dict) else '?'}: only CLAUDE or SETUP can change that" for c in changes if c not in keep]
                changes = keep
            did, no = _apply(job, changes); done += did; refused += no
            if done:
                shutil.copy2(jf, jf.with_suffix('.json.bak')); jf.write_text(json.dumps(job, indent=2 if is_gen else 1) + '\n')
        except ValueError:
            refused.append('the change block could not be read')
    return {'text': reply or '(no answer)', 'done': done, 'refused': refused, 'rebuild': bool(done), 'work': False}


# ---------- CLAUDE ----------
def _hashes(root: Path) -> dict:
    out = {}
    if root.is_dir():
        for p in sorted(root.rglob('*')):
            if p.is_file() and '__pycache__' not in p.parts and p.suffix in ('.py', '.json', '.md'):
                out[str(p.relative_to(root))] = hashlib.sha1(p.read_bytes()).hexdigest()
    return out


def _sync_work():
    """Keep the routine copy equal to the generator until a dialog changes it; then leave it alone."""
    src = c3d.GEN_HOME / 'oda_generator'; dst = c3d.WORK_HOME / 'oda_generator'; base = c3d.WORK_HOME / '.baseline.json'
    main = _hashes(src)
    if dst.is_dir() and base.is_file():
        try:
            b = json.loads(base.read_text())
        except ValueError:
            b = None
        if b is not None and _hashes(dst) != b:
            return                      # holds changes from an earlier message
        if b == main:
            return
    c3d.WORK_HOME.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
    base.write_text(json.dumps(main))


def work_differs() -> bool:
    """True only when a dialog has changed the routine copy. A copy that is merely behind the generator is not a change:
    2026-11-26 the generator gained review2d.py after the copy was made, every LOCAL change was then built from the stale
    copy and failed with no reason given."""
    dst = c3d.WORK_HOME / 'oda_generator'
    if not dst.is_dir():
        return False
    try:
        return _hashes(dst) != json.loads((c3d.WORK_HOME / '.baseline.json').read_text())
    except (OSError, ValueError):
        return _hashes(dst) != _hashes(c3d.GEN_HOME / 'oda_generator')


def _gen_claude_rules(proj: Path, kind: str) -> str:
    label = next(g['label'] for g in gen.CATALOG if g['kind'] == kind); mod = 'single_line.py' if kind == 'single-line' else 'elevation.py'
    return f"""You are answering inside the {label} generator pane of Rick's engineering review tool, on project {proj.name}. Rick is a senior E&I designer reviewing a drawing that a routine generated from a template drawing, the Rockwell submittal and the motor list.

Reply short and plain: what you found, what you changed, what he should check. No preamble. The pane shows plain text only: no markdown, no asterisks, no backticks, no headings; use short lines.

Where things are:
- {proj}/{gen.CFG_NAME} holds this project's generator settings. Correct project-specific things here. The files it names must exist in the project folder.
- {proj}/oda-generator/ holds this project's own generator data (for example the load map), if it exists. You may correct it.
- {proj}/_Project/generators/{kind}/rev-NNN/ holds each built revision, read only: summary.json and report.json (units and flags). drawing.dxf and drawing.viewer.json are large; search them with Grep, never read them whole. The revision on screen is summarised for you with each message.
- {c3d.WORK_HOME}/oda_generator/ is a copy of the routine ({mod} and what it uses). Change it only when the routine itself is wrong for any project. Changes there are held for review.
- The rest of the project folder (drawings, lists, vendor data) is read only. DWG files are binary; do not read them.
You have no shell and nothing else on this machine is open to you. Do not try to work around a refusal; say what you could not reach.

After your reply the pane builds a new revision by itself if the settings, the project's generator data or the routine copy changed, and reports the result. Nothing is written as a DWG until Rick approves a revision. Do not say a change worked; say what you changed and what you expect.
Never invent a tag, a rating or a bucket assignment. Take it from the submittal, the motor list or the template, or say it is an assumption."""


def _claude_rules(proj: Path, kind: str = 'create3d') -> str:
    if kind != 'create3d':
        return _gen_claude_rules(proj, kind)
    w = c3d._work(proj)
    return f"""You are answering inside the Create 3D pane of Rick's engineering review tool, on project {proj.name}. Rick is a senior E&I designer reviewing a 3D steel and equipment model that a routine built from the 2D structural sheets. Coordinates are inches: X along the numbered grids, Y along the lettered grids, Z is elevation.

Reply short and plain: what you found, what you changed, what he should check. No preamble. The pane shows plain text only: no markdown, no asterisks, no backticks, no headings; use short lines.

Where things are:
- {w}/job.json is this project's job file (grids, levels, view map, stairs, ladders, equipment). Correct project-specific things here.
- {w}/rev-NNN/ holds each built revision, read only: summary.json, model.members.json, model.equipment.json. model.dxf, model.viewer.json and sheet-cache/sheet.dxf are very large; search them with Grep, never read them whole.
- {c3d.WORK_HOME}/oda_generator/steel3d/ is a copy of the routine. Change it only when the routine itself is wrong for any project. Changes there are held for review, and a revision built from them cannot be approved until they are accepted.
- The rest of the project folder {proj} (drawings, vendor data) is read only.
You have no shell and nothing else on this machine is open to you. Do not try to work around a refusal; say what you could not reach.

After your reply the pane rebuilds the model by itself if the job file or the routine copy changed, and reports the result. Do not say a change worked; say what you changed and what you expect.
Never invent a dimension. Take it from the sheets or vendor data, or call it an assumption and put CHECK in that item's note. Rulings already written in the job file notes stand."""


def _claude_cmd(proj: Path, session, kind: str = 'create3d'):
    w = c3d._work(proj)
    perms = {'permissions': {'allow': [f'Read(/{proj}/**)', f'Read(/{c3d.WORK_HOME}/**)', 'Glob', 'Grep', f'Edit(/{proj}/{gen.CFG_NAME})',
                                       f'Edit(/{proj}/oda-generator/**)', f'Edit(/{c3d.WORK_HOME}/oda_generator/**)'], 'deny': []}} if kind != 'create3d' else {'permissions': {'allow': [f'Read(/{proj}/**)', f'Read(/{c3d.WORK_HOME}/**)', 'Glob', 'Grep',
                                       f'Edit(/{w}/job.json)', f'Edit(/{c3d.WORK_HOME}/oda_generator/**)'],
                             'deny': [f'Edit(/{w}/rev-*/**)', f'Edit(/{w}/sheet-cache/**)']}}
    cmd = [CLAUDE, '-p', '--output-format', 'json', '--tools', 'Read,Glob,Grep,Edit,Write', '--strict-mcp-config',
           '--permission-mode', 'dontAsk', '--setting-sources', 'project', '--add-dir', str(c3d.WORK_HOME),
           '--settings', json.dumps(perms), '--append-system-prompt', _claude_rules(proj, kind)]
    if session:
        cmd += ['--resume', session]
    return cmd


def _plain(text: str) -> str:
    """The pane shows plain text; take out the markdown Claude still writes (seen 2026-11-25 despite the rule)."""
    text = re.sub(r'\*\*(.+?)\*\*', r'\1', text, flags=re.S).replace('`', '')
    return re.sub(r'(?m)^#{1,6}\s+', '', text).strip()


def _claude_run(proj: Path, prompt: str, session, kind: str = 'create3d'):
    r = subprocess.run(_claude_cmd(proj, session, kind), cwd=str(c3d._work(proj) if kind == 'create3d' else proj), input=prompt, capture_output=True, text=True, timeout=CLAUDE_TIMEOUT)
    try:
        d = json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise RuntimeError((r.stderr.strip().splitlines() or ['Claude gave no answer'])[-1][:300])
    if d.get('is_error'):
        raise RuntimeError(str(d.get('result') or 'Claude reported an error')[:300])
    return _plain(str(d.get('result') or '')), d.get('session_id')


def _gen_files_ok(proj: Path, cfg: dict):
    for k in ('rockwell_submittal', 'motor_list', 'badge_source'):
        if cfg.get(k) and not (proj / cfg[k]).is_file():
            return f'{k} names a file that is not in the project folder'
    for g in gen.CATALOG:
        t = (cfg.get(g['kind']) or {}).get('template') if isinstance(cfg.get(g['kind']), dict) else None
        if t and not (proj / t).is_file():
            return f"the {g['label']} template is not in the project folder"
    return ''


def _claude(proj: Path, text: str, ctx: dict, session, kind: str = 'create3d') -> dict:
    if not Path(CLAUDE).exists():
        raise RuntimeError('the Claude command line is not installed on this machine')
    jf = _settings(proj, kind); _sync_work(); is_gen = kind != 'create3d'
    before_data = _hashes(proj / 'oda-generator') if is_gen else {}
    before_job = hashlib.sha1(jf.read_bytes()).hexdigest() if jf else None
    before_work = _hashes(c3d.WORK_HOME / 'oda_generator')
    if jf:
        shutil.copy2(jf, jf.with_suffix('.json.bak'))
    prompt = _facts(proj, ctx, kind) + f'\n\nRick: {text}'
    try:
        reply, sid = _claude_run(proj, prompt, session, kind)
    except RuntimeError:
        if not session:
            raise
        reply, sid = _claude_run(proj, (_recent(proj, kind) + '\n\n' + prompt).strip(), None, kind)   # the earlier session is gone
    job_changed = bool(jf) and hashlib.sha1(jf.read_bytes()).hexdigest() != before_job
    after = _hashes(c3d.WORK_HOME / 'oda_generator')
    code = sorted(k for k in set(before_work) | set(after) if before_work.get(k) != after.get(k))
    if job_changed:
        try:
            bad = _gen_files_ok(proj, json.loads(jf.read_text())) if is_gen else ''
        except ValueError as e:
            bad = f'unreadable ({e})'
        if bad:
            shutil.copy2(jf.with_suffix('.json.bak'), jf)
            return {'text': reply, 'done': [], 'refused': [f"the {'settings' if is_gen else 'job file'} could not be used: {bad}; put back as it was"], 'rebuild': False, 'work': False, 'session': sid}
    data = is_gen and _hashes(proj / 'oda-generator') != before_data
    done = ([('settings' if is_gen else 'job file')] if job_changed else []) + (['project generator data'] if data else []) + [f'routine copy: {c}' for c in code]
    return {'text': reply or '(no answer)', 'done': done, 'refused': [], 'rebuild': bool(done), 'work': work_differs(), 'session': sid}


# ---------- one message ----------
def _gen_build(proj: Path, work: bool, kind: str) -> dict:
    deadline = time.time() + gen.TIMEOUT
    while True:
        r = review.start(proj, kind, work=work); j = review._jobs[r['job']]
        while j['state'] == 'running' and time.time() < deadline:
            time.sleep(1)
        if not r.get('already_running') or time.time() >= deadline:
            break
    res = dict(j['result'] or {'ok': False, 'error': 'the run did not finish'}); res['rev'] = j['rev']
    res['line'] = f"{res.get('units')} units, {res.get('found')} of {res.get('expected')} found in the drawing, {res.get('to_check')} to check"
    return res


def _build(proj: Path, work: bool, kind: str = 'create3d') -> dict:
    if kind != 'create3d':
        return _gen_build(proj, work, kind)
    deadline = time.time() + c3d.TIMEOUT
    while True:
        r = c3d.start(proj, work=work)
        j = c3d._jobs[r['job']]
        while j['state'] == 'running' and time.time() < deadline:
            time.sleep(1)
        if not r.get('already_running') or time.time() >= deadline:
            break
    res = j['result'] or {'ok': False, 'error': 'the build did not finish'}
    return {**res, 'rev': j['rev']}


def _turn(proj: Path, text: str, model: str, ctx: dict, kind: str = 'create3d'):
    key = _key(proj, kind); msg = {'role': 'assistant', 'model': model}
    try:
        _stage(proj, kind, 'thinking')
        if (c3d.GEN_HOME / 'oda_generator').is_dir():
            _sync_work()                # an untouched routine copy follows the generator, whichever model answers
        if model == 'local':
            out = _local(proj, text, ctx, kind)
        else:
            out = _claude(proj, text, ctx, _load(proj, kind).get('session'), kind)
            with _lock:
                d = _load(proj, kind); d['session'] = out.get('session'); _save(proj, d, kind)
        msg.update(text=out['text'], changed=out['done'], refused=out['refused'])
        rounds = 0
        while out['rebuild']:
            _stage(proj, kind, 'building')
            b = _build(proj, out['work'] or work_differs(), kind)
            if kind != 'create3d' and b.get('ok'):
                msg.update(rev=b['rev'], built=b['line'], routine='work copy' if (out['work'] or work_differs()) else None)
                msg.pop('build_error', None); break
            if b.get('ok'):
                msg.update(rev=b['rev'], built=f"{b.get('solids')} solids, {b.get('bad')} failed the solid check, {b.get('to_check')} to check",
                           routine='work copy' if (out['work'] or work_differs()) else None)
                msg.pop('build_error', None); break
            msg['build_error'] = str(b.get('error') or 'the build failed')[:400]
            if model != 'claude' or rounds >= FIX_ROUNDS:
                break
            rounds += 1; _stage(proj, kind, 'correcting')
            out = _claude(proj, f"The rebuild failed with this error:\n{msg['build_error']}\nCorrect what you changed.", ctx, _load(proj, kind).get('session'), kind)
            with _lock:
                d = _load(proj, kind); d['session'] = out.get('session'); _save(proj, d, kind)
            msg['text'] += '\n\n' + out['text']; msg['changed'] = sorted(set(msg['changed']) | set(out['done']))
            if not out['rebuild']:
                break
    except subprocess.TimeoutExpired:
        msg.update(text='', error=f'no answer after {CLAUDE_TIMEOUT // 60} minutes')
    except Exception as e:  # the pane must always get its answer back
        msg.setdefault('text', ''); msg['error'] = str(e)[:400]
    finally:
        try:
            keep = {k: v for k, v in msg.items() if v not in (None, [], '')}; keep['text'] = msg.get('text', '')
            _add(proj, kind, **keep)
        finally:
            _busy.pop(key, None)
