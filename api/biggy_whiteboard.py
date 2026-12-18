"""Biggy GUI Whiteboard — local board store (Workspace → Whiteboard), 2026-12-03.

Boards are local to the fleet (not Whimsical). Each board is kept as:
  <ROOT>/<id>.json                     the board (open JSON format, version 1)
  <ROOT>/<id>.md                       plain-text summary that local models can read
  <ROOT>/revisions/<id>/<stamp>.json   dated snapshots (at most one per 10 minutes)

ROOT defaults to Build Docs/Whiteboard/boards on the Z share; BIGGY_WHITEBOARD_ROOT
overrides it (tests). Files are written with the normal umask: nothing here may
restrict Rick's access.

HTTP (routes.py hooks, prefix /api/biggy/whiteboard):
  GET  /boards              list boards {id, title, updated, rev}
  GET  /board?id=           {board, rev}
  POST /save  {id?, board, rev}   create (no id) or save; 409 when rev is stale
  GET  /doc?path=           a linked Build Docs .md {path, text, updated}
  GET  /docs?q=             Build Docs .md paths matching q (link picker)
  POST /review {id, item_id, status, note?}   set an item's review status

Links and review (Rick 2026-12-04): an item may carry `link` (a .md path relative to
Build Docs) and `review` {status, by, at, note}. Statuses: draft, in_review, approved,
changes_requested. Approved and Changes requested are Rick's alone (signed-in owner
session, Biggy profile). Review is changed only through /review: /save keeps whatever
review the stored board already has, so a save can never set or wipe an approval.
Every review change is stamped at the top of the linked document, so the document
says the same thing as the board; approving the item approves the linked document.

Disputes (Governance G3, design approved by Rick 2026-12-05): when the builder and a verifier
disagree, the item becomes `disputed` and carries a `dissent` record with each side's position
and evidence. A disputed item cannot be moved by /review. Only Rick's ruling moves it:
  POST /dispute {id, item_id, work, positions:[{side, identity, verdict?, position, evidence?}],
                 ledger_item?, round?}        raise a dispute (any caller; needs both sides)
  POST /ruling  {id, item_id, ruling, note?}  Rick only: uphold_builder | uphold_verifier |
                                              changes_requested | stop
A ruling is recorded on the governance ledger first when the dispute names a ledger item, then
stamped in the linked document, kept on the item beside the dissent, and added to
Build Docs/Governance/PRECEDENTS.md. /save keeps `dissent` the same way it keeps `review`, and refuses (423) a save that drops an
item which is still disputed.
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs

PREFIX = '/api/biggy/whiteboard'
DEFAULT_ROOT = '/Users/rick/Mounts/Z/DATA/Build Docs/Whiteboard/boards'
DEFAULT_DOCS_ROOT = '/Users/rick/Mounts/Z/DATA/Build Docs'
REVIEW_STATUSES = {'draft': 'Draft', 'in_review': 'In review', 'approved': 'Approved',
                   'changes_requested': 'Changes requested', 'disputed': 'Disputed', 'stopped': 'Stopped'}
OWNER_STATUSES = {'approved', 'changes_requested'}
# Set only by /dispute and /ruling, never by /review.
DISPUTE_STATUSES = {'disputed', 'stopped'}
# ruling -> (label, the item's status after it). The same moves the governance ledger allows from disputed.
RULINGS = {'uphold_builder': ('Uphold builder', 'approved'),
           'uphold_verifier': ('Uphold verifier', 'changes_requested'),
           'changes_requested': ('Changes requested', 'changes_requested'),
           'stop': ('Stop', 'stopped')}
SIDES = ('builder', 'verifier')
PRECEDENTS_REL = 'Governance/PRECEDENTS.md'
DEFAULT_GOV_CLI = '/Users/rick/Projects/biggy-governance/bin/biggy-gov'
LEDGER_ITEM_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$')
OWNER_NAME = 'Rick'
MAX_DOC_BYTES = 2 * 1024 * 1024
STAMP_PREFIX = '> **Whiteboard review:**'
RULING_PREFIX = '> **Whiteboard ruling:**'   # Rick's rulings: kept when the review line is replaced
ID_RE = re.compile(r'^[a-z0-9][a-z0-9-]{0,63}$')
MAX_ITEMS = 5000
MAX_BYTES = 8 * 1024 * 1024
SNAPSHOT_EVERY_S = 600

ITEM_TYPES = {'rect', 'pill', 'cylinder', 'diamond', 'sticky', 'text', 'section', 'table'}
LEGEND = {
    'mint': 'verified in current inspection',
    'blue': 'established role / module',
    'orange': 'migration or unresolved state',
    'purple': 'requested target, not deployed',
}


class WhiteboardError(ValueError):
    def __init__(self, message, status=400, extra=None):
        super().__init__(message)
        self.status = status
        self.extra = extra or {}


def root() -> Path:
    return Path(os.environ.get('BIGGY_WHITEBOARD_ROOT') or DEFAULT_ROOT)


def _store() -> Path:
    base = root()
    if not base.parent.exists():
        raise WhiteboardError('Whiteboard folder is not reachable: ' + str(base.parent), status=503)
    base.mkdir(parents=True, exist_ok=True)
    return base


def _check_id(board_id) -> str:
    if not isinstance(board_id, str) or not ID_RE.match(board_id):
        raise WhiteboardError('Invalid board id')
    return board_id


def _now() -> str:
    return _dt.datetime.now().astimezone().isoformat(timespec='seconds')


def _slug(title: str) -> str:
    s = re.sub(r'[^a-z0-9]+', '-', (title or 'board').lower()).strip('-')[:40] or 'board'
    return f'{s}-{secrets.token_hex(3)}'


def _validate(board) -> dict:
    if not isinstance(board, dict):
        raise WhiteboardError('Board must be an object')
    items = board.get('items')
    conns = board.get('connectors')
    if not isinstance(items, list) or not isinstance(conns, list):
        raise WhiteboardError('Board needs items and connectors lists')
    if len(items) > MAX_ITEMS or len(conns) > MAX_ITEMS:
        raise WhiteboardError('Board is too large')
    ids = set()
    for it in items:
        if not isinstance(it, dict) or it.get('type') not in ITEM_TYPES or not isinstance(it.get('id'), str):
            raise WhiteboardError('Invalid board item')
        for k in ('x', 'y', 'w', 'h'):
            if not isinstance(it.get(k), (int, float)):
                raise WhiteboardError('Invalid item geometry')
        if it.get('link') not in (None, ''):
            it['link'] = _doc_rel(it['link'])
        ids.add(it['id'])
    for c in conns:
        if not isinstance(c, dict) or not isinstance(c.get('from'), dict) or not isinstance(c.get('to'), dict):
            raise WhiteboardError('Invalid connector')
        if c['from'].get('id') not in ids or c['to'].get('id') not in ids:
            raise WhiteboardError('Connector points at a missing item')
    title = board.get('title')
    if not isinstance(title, str) or not title.strip() or len(title) > 200:
        raise WhiteboardError('Board needs a title')
    return board


def _atomic_write(path: Path, data: str) -> None:
    tmp = path.with_name('.' + path.name + '.tmp')
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(data)
    os.replace(tmp, path)


def _plain(text) -> str:
    return re.sub(r'\s+', ' ', str(text or '')).strip()


def _extras(it: dict) -> str:
    out = ''
    if it.get('link'):
        out += f" · doc: Build Docs/{it['link']}"
    rv = it.get('review') or {}
    if rv.get('status'):
        out += ' · review: ' + _review_line(rv)[len(STAMP_PREFIX) + 1:]
    ds = it.get('dissent') or {}
    if ds.get('positions'):
        sides = '; '.join(f"{p.get('side')} {p.get('identity')}: {_plain(p.get('position'))[:160]}" for p in ds['positions'])
        out += f" · dispute over {_plain(ds.get('work'))}: {sides}"
        if (ds.get('ruling') or {}).get('label'):
            out += f" · ruling: {ds['ruling']['label']}"
    return out


def summary_markdown(board: dict) -> str:
    """Readable text form of a board: sections, items with legend state, connections."""
    items = board.get('items') or []
    by_id = {it['id']: it for it in items}
    sections = sorted([it for it in items if it['type'] == 'section'], key=lambda s: (s['y'], s['x']))
    groups: dict = {}
    order = []
    for it in sorted(items, key=lambda i: (i['y'], i['x'])):
        if it['type'] == 'section':
            continue
        # A header owns what sits below it and starts at or right of its left edge;
        # the closest such header above wins (boards have side-by-side columns).
        owner = None
        for s in sections:
            if s['y'] <= it['y'] + 1 and it['x'] >= s['x'] - 80:
                if owner is None or s['y'] > owner['y'] or (s['y'] == owner['y'] and s['x'] > owner['x']):
                    owner = s
        key = owner['id'] if owner else ''
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(it)
    lines = [f"# {_plain(board.get('title'))}", '',
             f"Updated: {board.get('updated', '')} · rev {board.get('rev', 0)} · board file {board.get('id', '')}.json", '',
             'Legend: ' + '; '.join(f'{k} = {v}' for k, v in LEGEND.items()) + '; dashed = target / not built', '']
    keyed = {s['id']: s for s in sections}
    for s in sections:
        if s['id'] not in groups:
            order.append(s['id'])
            groups[s['id']] = []
    order.sort(key=lambda k: (keyed[k]['y'], keyed[k]['x']) if k in keyed else (-1e12, 0))
    for key in order:
        head = _plain(keyed[key]['text']) if key in keyed else 'Unsectioned'
        lines += [f'## {head}', '']
        for it in groups[key]:
            color = it.get('color') or ''
            state = LEGEND.get(color, color)
            tag = f"[{color}{' · ' + state if state and state != color else ''}{' · dashed' if it.get('dash') else ''}]" if color else ''
            if it['type'] == 'table':
                rows = it.get('rows') or []
                lines.append(f'Table {tag}{_extras(it)}'.strip())
                for i, row in enumerate(rows):
                    lines.append('| ' + ' | '.join(_plain(c) for c in row) + ' |')
                    if i == 0:
                        lines.append('|' + '---|' * len(row))
                lines.append('')
            else:
                lines.append(f"- {tag} {_plain(it.get('text'))} ({it['type']}){_extras(it)}".replace('-  ', '- '))
        lines.append('')
    conns = board.get('connectors') or []
    if conns:
        lines += ['## Connections', '']
        for c in conns:
            a = _plain(by_id.get(c['from']['id'], {}).get('text')) or c['from']['id']
            b = _plain(by_id.get(c['to']['id'], {}).get('text')) or c['to']['id']
            label = _plain(c.get('label'))
            lines.append(f"- {a} → {b}{' — ' + label if label else ''}{' (dashed)' if c.get('dash') else ''}")
        lines.append('')
    return '\n'.join(lines)


def docs_root() -> Path:
    return Path(os.environ.get('BIGGY_WHITEBOARD_DOCS_ROOT') or DEFAULT_DOCS_ROOT)


def _doc_rel(rel) -> str:
    """Normalise a link to a .md path inside Build Docs (no escapes, no other types)."""
    if not isinstance(rel, str) or not rel.strip() or len(rel) > 400:
        raise WhiteboardError('Invalid document link')
    rel = rel.strip().replace('\\', '/').lstrip('/')
    prefix = DEFAULT_DOCS_ROOT.rstrip('/') + '/'
    if rel.startswith(prefix.lstrip('/')):
        rel = rel[len(prefix) - 1:]
    parts = [x for x in rel.split('/') if x not in ('', '.')]
    if not parts or any(x == '..' for x in parts) or not parts[-1].lower().endswith('.md'):
        raise WhiteboardError('Links must point to a .md file in Build Docs')
    return '/'.join(parts)


def _doc_path(rel) -> Path:
    base = docs_root().resolve()
    p = (base / _doc_rel(rel)).resolve()
    if base not in p.parents:
        raise WhiteboardError('Links must point to a .md file in Build Docs')
    return p


def get_doc(rel) -> dict:
    p = _doc_path(rel)
    if not p.is_file():
        raise WhiteboardError('Document not found: ' + _doc_rel(rel), status=404)
    if p.stat().st_size > MAX_DOC_BYTES:
        raise WhiteboardError('Document is too large to show here', status=413)
    text = p.read_text(encoding='utf-8', errors='replace')
    updated = _dt.datetime.fromtimestamp(p.stat().st_mtime).astimezone().isoformat(timespec='seconds')
    return {'path': _doc_rel(rel), 'text': text, 'updated': updated}


_DOCS_CACHE = {'at': 0.0, 'root': None, 'files': [], 'building': False}
_DOCS_LOCK = threading.Lock()
DOCS_TTL_S = 300


def _scan_docs(base: Path) -> list:
    out = []
    if base.exists():
        for p in base.rglob('*.md'):
            rel = p.relative_to(base).as_posix()
            if '/revisions/' in rel or '/.' in '/' + rel:
                continue
            try:
                out.append((p.stat().st_mtime, rel))
            except OSError:
                continue
    out.sort(reverse=True)
    return out


def _refresh_docs(base: Path) -> None:
    try:
        files = _scan_docs(base)
        with _DOCS_LOCK:
            _DOCS_CACHE.update(at=time.time(), root=str(base), files=files)
    finally:
        with _DOCS_LOCK:
            _DOCS_CACHE['building'] = False


def _doc_list() -> list:
    """Build Docs .md list. The share walk takes seconds, so it is cached and refreshed
    in the background; only the very first call waits for it."""
    base = docs_root()
    with _DOCS_LOCK:
        fresh = _DOCS_CACHE['root'] == str(base)
        stale = not fresh or time.time() - _DOCS_CACHE['at'] > DOCS_TTL_S
        start = stale and not _DOCS_CACHE['building']
        if start:
            _DOCS_CACHE['building'] = True
    if start and not fresh:
        _refresh_docs(base)
    elif start:
        threading.Thread(target=_refresh_docs, args=(base,), daemon=True, name='wb-docs-scan').start()
    with _DOCS_LOCK:
        return list(_DOCS_CACHE['files']) if _DOCS_CACHE['root'] == str(base) else []


def find_docs(q) -> dict:
    words = [w for w in str(q or '').lower().split() if w]
    hits = [rel for _, rel in _doc_list() if all(w in rel.lower() for w in words)]
    return {'docs': hits[:40]}


def _review_line(review: dict) -> str:
    label = REVIEW_STATUSES.get(review.get('status'), review.get('status'))
    when = str(review.get('at') or '').replace('T', ' ')[:16]
    who = review.get('by') or ''
    line = f'{STAMP_PREFIX} {label}' + (f' by {who}' if who else '') + (f' · {when}' if when else '')
    note = _plain(review.get('note'))
    return line + (f' · Note: {note}' if note else '')


def _ruling_line(ruling: dict, work: str) -> str:
    when = str(ruling.get('at') or '').replace('T', ' ')[:16]
    line = f"{RULING_PREFIX} {ruling.get('label')} by {ruling.get('by')} · {when} · Work: {_plain(work).replace('|', '/')}"
    note = _plain(ruling.get('note'))
    return line + (f' · Note: {note}' if note else '')


def stamp_doc(rel, review: dict, ruling_line: str = '') -> None:
    """Put (or replace) the one review line at the top of the linked document.

    Ruling lines are Rick's record: a later review stamp never removes them, a new ruling adds one.
    """
    p = _doc_path(rel)
    if not p.is_file():
        raise WhiteboardError('Linked document not found: ' + _doc_rel(rel), status=404)
    lines = p.read_text(encoding='utf-8').split('\n')
    rulings = [ln for ln in lines if ln.startswith(RULING_PREFIX)]
    if ruling_line:
        rulings.append(ruling_line)
    lines = [ln for ln in lines if not ln.startswith((STAMP_PREFIX, RULING_PREFIX))]
    at = 1 if lines and lines[0].startswith('# ') else 0
    while len(lines) > at and lines[at].strip() == '':     # the block brings its own blank lines: none pile up
        lines[at:at + 1] = []
    block = ([''] if at else []) + [_review_line(review)] + rulings + ['']
    lines[at:at] = block
    _atomic_write(p, '\n'.join(lines))


def list_boards() -> dict:
    base = _store()
    out = []
    for p in sorted(base.glob('*.json')):
        try:
            b = json.loads(p.read_text(encoding='utf-8'))
            out.append({'id': p.stem, 'title': b.get('title') or p.stem,
                        'updated': b.get('updated', ''), 'rev': b.get('rev', 0)})
        except (OSError, ValueError):
            continue
    out.sort(key=lambda b: b['updated'], reverse=True)
    return {'boards': out}


def get_board(board_id) -> dict:
    p = _store() / (_check_id(board_id) + '.json')
    if not p.exists():
        raise WhiteboardError('Board not found', status=404)
    b = json.loads(p.read_text(encoding='utf-8'))
    return {'board': b, 'rev': b.get('rev', 0)}


def _snapshot(base: Path, board_id: str, text: str) -> None:
    d = base / 'revisions' / board_id
    d.mkdir(parents=True, exist_ok=True)
    snaps = sorted(d.glob('*.json'))
    if snaps:
        age = _dt.datetime.now().timestamp() - snaps[-1].stat().st_mtime
        if age < SNAPSHOT_EVERY_S:
            return
    stamp = _dt.datetime.now().strftime('%Y-%m-%d_%H%M%S')
    _atomic_write(d / f'{stamp}.json', text)


def save_board(payload) -> dict:
    if not isinstance(payload, dict):
        raise WhiteboardError('Invalid request')
    board = _validate(payload.get('board'))
    base = _store()
    board_id = payload.get('id')
    stored = {}
    if board_id:
        _check_id(board_id)
        p = base / (board_id + '.json')
        current = json.loads(p.read_text(encoding='utf-8')) if p.exists() else None
        if current is None:
            # Never resurrect a board that was removed from the folder.
            raise WhiteboardError('Board no longer exists', status=410)
        cur_rev = current.get('rev', 0)
        if payload.get('rev') != cur_rev:
            raise WhiteboardError('Board changed elsewhere', status=409, extra={'rev': cur_rev, 'board': current})
        stored = {i.get('id'): i.get('review') for i in current.get('items') or [] if isinstance(i, dict)}
        stored_dissent = {i.get('id'): i.get('dissent') for i in current.get('items') or [] if isinstance(i, dict)}
        # A disputed item waits for Rick's ruling: a save may move or reword it, but may not drop it.
        kept = {it['id'] for it in board['items']}
        gone = [i for i, rv in stored.items() if isinstance(rv, dict) and rv.get('status') == 'disputed' and i not in kept]
        if gone:
            raise WhiteboardError('A disputed item cannot be removed until Rick rules on it', status=423, extra={'disputed': gone})
    else:
        board_id = _slug(board.get('title'))
        while (base / (board_id + '.json')).exists():
            board_id = _slug(board.get('title'))
        cur_rev = 0
        stored_dissent = {}
    # Review changes only through /review, /dispute and /ruling: keep what is stored, ignore what the client sent.
    for it in board['items']:
        it.pop('review', None)
        it.pop('dissent', None)
        if stored.get(it['id']):
            it['review'] = stored[it['id']]
        if stored_dissent.get(it['id']):
            it['dissent'] = stored_dissent[it['id']]
    return _write_board(base, board_id, board, cur_rev)


def _write_board(base: Path, board_id: str, board: dict, cur_rev: int) -> dict:
    board = dict(board, id=board_id, version=1, rev=cur_rev + 1, updated=_now())
    text = json.dumps(board, ensure_ascii=False, indent=1)
    if len(text.encode('utf-8')) > MAX_BYTES:
        raise WhiteboardError('Board is too large')
    _atomic_write(base / (board_id + '.json'), text)
    _atomic_write(base / (board_id + '.md'), summary_markdown(board))
    _snapshot(base, board_id, text)
    return {'id': board_id, 'rev': board['rev'], 'updated': board['updated']}


def set_review(payload, *, owner: bool) -> dict:
    """Set one item's review status. Approved / Changes requested need Rick's owner session."""
    if not isinstance(payload, dict):
        raise WhiteboardError('Invalid request')
    board_id = _check_id(payload.get('id'))
    status = payload.get('status')
    if status not in REVIEW_STATUSES:
        raise WhiteboardError('Unknown review status')
    if status in DISPUTE_STATUSES:
        raise WhiteboardError('Disputed and Stopped are set by a dispute and by Rick\'s ruling, not here')
    if status in OWNER_STATUSES and not owner:
        raise WhiteboardError('Only Rick can approve or request changes', status=403)
    note = _plain(payload.get('note'))[:500]
    if status == 'changes_requested' and not note:
        raise WhiteboardError('Say what needs to change')
    base = _store()
    p = base / (board_id + '.json')
    if not p.exists():
        raise WhiteboardError('Board not found', status=404)
    board = json.loads(p.read_text(encoding='utf-8'))
    item = next((i for i in board.get('items') or [] if i.get('id') == payload.get('item_id')), None)
    if item is None:
        raise WhiteboardError('Item not found', status=404)
    if (item.get('review') or {}).get('status') == 'disputed':
        raise WhiteboardError('This item is disputed: it waits for Rick\'s ruling', status=409)
    if (item.get('review') or {}).get('status') == 'stopped' and not owner:
        raise WhiteboardError('Rick stopped this item: only Rick can reopen it', status=403)
    review = {'status': status, 'by': OWNER_NAME if owner else 'Biggy GUI', 'at': _now()}
    if note:
        review['note'] = note
    if item.get('link'):
        stamp_doc(item['link'], review)   # document first: a failed stamp leaves the board unchanged
    item['review'] = review
    out = _write_board(base, board_id, board, board.get('rev', 0))
    return dict(out, item_id=item['id'], review=review)


def _load_item(payload):
    if not isinstance(payload, dict):
        raise WhiteboardError('Invalid request')
    board_id = _check_id(payload.get('id'))
    base = _store()
    p = base / (board_id + '.json')
    if not p.exists():
        raise WhiteboardError('Board not found', status=404)
    board = json.loads(p.read_text(encoding='utf-8'))
    item = next((i for i in board.get('items') or [] if i.get('id') == payload.get('item_id')), None)
    if item is None:
        raise WhiteboardError('Item not found', status=404)
    return base, board_id, board, item


def _positions(raw) -> list:
    if not isinstance(raw, list) or not 2 <= len(raw) <= 8:
        raise WhiteboardError('A dispute needs the positions of both sides')
    out = []
    for p in raw:
        if not isinstance(p, dict) or p.get('side') not in SIDES:
            raise WhiteboardError('Each position names its side: builder or verifier')
        identity, position = _plain(p.get('identity'))[:80], str(p.get('position') or '').strip()[:4000]
        if not identity or not position:
            raise WhiteboardError('Each position needs who holds it and what it says')
        one = {'side': p['side'], 'identity': identity, 'position': position}
        if _plain(p.get('verdict')):
            one['verdict'] = _plain(p.get('verdict'))[:40]
        evidence = str(p.get('evidence') or '').strip()[:1000]
        if evidence:
            one['evidence'] = evidence
        out.append(one)
    if {p['side'] for p in out} != set(SIDES):
        raise WhiteboardError('A dispute needs the positions of both sides')
    return out


def raise_dispute(payload) -> dict:
    """Mark one item Disputed and attach both sides' positions. It then waits for Rick's ruling."""
    base, board_id, board, item = _load_item(payload)
    if (item.get('review') or {}).get('status') == 'disputed':
        raise WhiteboardError('This item is already disputed', status=409)
    work = _plain(payload.get('work'))[:200]
    if not work:
        raise WhiteboardError('Say what work is disputed')
    dissent = {'work': work, 'raised_at': _now(), 'positions': _positions(payload.get('positions'))}
    ledger_item = payload.get('ledger_item')
    if ledger_item not in (None, ''):
        if not isinstance(ledger_item, str) or not LEDGER_ITEM_RE.match(ledger_item):
            raise WhiteboardError('Invalid ledger item')
        dissent['ledger_item'] = ledger_item
    if _plain(payload.get('round')):
        dissent['round'] = _plain(payload.get('round'))[:40]
    review = {'status': 'disputed', 'by': 'Biggy GUI', 'at': dissent['raised_at'], 'note': 'Dispute over ' + work}
    if item.get('link'):
        stamp_doc(item['link'], review)
    item['review'], item['dissent'] = review, dissent
    out = _write_board(base, board_id, board, board.get('rev', 0))
    return dict(out, item_id=item['id'], review=review, dissent=dissent)


def _ledger_rule(ledger_item: str, state: str, reason: str) -> None:
    """Record Rick's ruling on the governance ledger. A refusal there stops the ruling here."""
    import subprocess
    cli = os.environ.get('BIGGY_GOV_CLI') or DEFAULT_GOV_CLI
    try:
        r = subprocess.run([cli, 'state', ledger_item, state, '--by', 'rick', '--reason', reason],
                           capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise WhiteboardError(f'The governance ledger could not be reached: {e}', status=502)
    if r.returncode != 0:
        said = _plain(r.stdout + ' ' + r.stderr)[:300]
        raise WhiteboardError(f'The governance ledger refused the ruling: {said}', status=409)


def _precedent(board_id: str, item: dict, dissent: dict, ruling: dict) -> None:
    p = _doc_path(PRECEDENTS_REL)
    p.parent.mkdir(parents=True, exist_ok=True)
    head = ('# Governance precedents\n\nRick\'s rulings on disputes, newest last. Written by the Whiteboard when he rules.\n\n'
            '| When | Work | Ruling | Note | Sides | Where |\n|---|---|---|---|---|---|\n')
    text = p.read_text(encoding='utf-8') if p.is_file() else head
    cell = lambda s: _plain(s).replace('|', '/')
    sides = '; '.join(f"{x['side']} {x['identity']}" + (f" ({x['verdict']})" if x.get('verdict') else '') for x in dissent['positions'])
    where = f'board {board_id}, item {item["id"]}' + (f', ledger {dissent["ledger_item"]}' if dissent.get('ledger_item') else '')
    row = (f"| {ruling['at'].replace('T', ' ')[:16]} | {cell(dissent['work'])} | {ruling['label']} | {cell(ruling.get('note', ''))} "
           f"| {cell(sides)} | {cell(where)} |\n")
    _atomic_write(p, text + ('' if text.endswith('\n') else '\n') + row)


def rule(payload, *, owner: bool) -> dict:
    """Rick's ruling on a disputed item. Nobody else can rule."""
    if not owner:
        raise WhiteboardError('Only Rick can rule on a dispute', status=403)
    base, board_id, board, item = _load_item(payload)
    dissent = item.get('dissent')
    if (item.get('review') or {}).get('status') != 'disputed' or not isinstance(dissent, dict):
        raise WhiteboardError('This item is not disputed', status=409)
    key = payload.get('ruling')
    if key not in RULINGS:
        raise WhiteboardError('Unknown ruling')
    label, status = RULINGS[key]
    note = _plain(payload.get('note'))[:500]
    if key == 'changes_requested' and not note:
        raise WhiteboardError('Say what needs to change')
    ruling = {'ruling': key, 'label': label, 'by': OWNER_NAME, 'at': _now()}
    if note:
        ruling['note'] = note
    review = {'status': status, 'by': OWNER_NAME, 'at': ruling['at'],
              'note': f'Ruling on the dispute: {label}' + (f'. {note}' if note else '')}
    if dissent.get('ledger_item'):
        _ledger_rule(dissent['ledger_item'], status, f'Whiteboard ruling by Rick: {label}' + (f'. {note}' if note else ''))
    if item.get('link'):
        stamp_doc(item['link'], review, _ruling_line(ruling, dissent.get('work') or item.get('text') or ''))
    item['review'], item['dissent'] = review, dict(dissent, ruling=ruling)
    out = _write_board(base, board_id, board, board.get('rev', 0))
    warning = None
    try:
        _precedent(board_id, item, dissent, ruling)
    except (OSError, WhiteboardError) as e:      # the ruling stands; say the log line is missing
        warning = f'Ruling recorded, but {PRECEDENTS_REL} could not be written: {e}'
    return dict(out, item_id=item['id'], review=review, dissent=item['dissent'], **({'warning': warning} if warning else {}))


def is_owner(handler) -> bool:
    """Rick's signed-in owner session on the Biggy profile (same check as A2A settings)."""
    try:
        from api.paperclip_attention_notifications import account_scope
        from api.profiles import get_active_profile_name
        return bool(account_scope(handler)) and get_active_profile_name() == 'biggy'
    except Exception:
        return False


def handle_http(handler, parsed, method):
    from api.helpers import j, read_body
    path = parsed.path[len(PREFIX):] or '/'
    q = {k: v[0] for k, v in parse_qs(parsed.query or '').items()}
    try:
        if method == 'GET' and path == '/boards':
            return j(handler, list_boards())
        if method == 'GET' and path == '/board':
            return j(handler, get_board(q.get('id')))
        if method == 'POST' and path == '/save':
            return j(handler, save_board(read_body(handler)))
        if method == 'GET' and path == '/doc':
            return j(handler, get_doc(q.get('path')))
        if method == 'GET' and path == '/docs':
            return j(handler, find_docs(q.get('q')))
        if method == 'POST' and path == '/review':
            return j(handler, set_review(read_body(handler), owner=is_owner(handler)))
        if method == 'POST' and path == '/dispute':
            return j(handler, raise_dispute(read_body(handler)))
        if method == 'POST' and path == '/ruling':
            return j(handler, rule(read_body(handler), owner=is_owner(handler)))
        if method == 'GET' and path == '/whoami':
            # The editor calls this on open: warm the Build Docs list so the link picker answers at once.
            threading.Thread(target=_doc_list, daemon=True, name='wb-docs-warm').start()
            return j(handler, {'owner': is_owner(handler)})
        return j(handler, {'error': 'not found'}, status=404)
    except WhiteboardError as e:
        return j(handler, {'error': str(e), **e.extra}, status=e.status)
    except (OSError, ValueError) as e:
        return j(handler, {'error': f'Whiteboard store error: {e}'}, status=500)
