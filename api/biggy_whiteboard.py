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
"""
from __future__ import annotations

import datetime as _dt
import json
import os
import re
import secrets
from pathlib import Path
from urllib.parse import parse_qs

PREFIX = '/api/biggy/whiteboard'
DEFAULT_ROOT = '/Users/rick/Mounts/Z/DATA/Build Docs/Whiteboard/boards'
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
                lines.append(f'Table {tag}'.strip())
                for i, row in enumerate(rows):
                    lines.append('| ' + ' | '.join(_plain(c) for c in row) + ' |')
                    if i == 0:
                        lines.append('|' + '---|' * len(row))
                lines.append('')
            else:
                lines.append(f"- {tag} {_plain(it.get('text'))} ({it['type']})".replace('-  ', '- '))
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
    else:
        board_id = _slug(board.get('title'))
        while (base / (board_id + '.json')).exists():
            board_id = _slug(board.get('title'))
        cur_rev = 0
    board = dict(board, id=board_id, version=1, rev=cur_rev + 1, updated=_now())
    text = json.dumps(board, ensure_ascii=False, indent=1)
    if len(text.encode('utf-8')) > MAX_BYTES:
        raise WhiteboardError('Board is too large')
    _atomic_write(base / (board_id + '.json'), text)
    _atomic_write(base / (board_id + '.md'), summary_markdown(board))
    _snapshot(base, board_id, text)
    return {'id': board_id, 'rev': board['rev'], 'updated': board['updated']}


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
        return j(handler, {'error': 'not found'}, status=404)
    except WhiteboardError as e:
        return j(handler, {'error': str(e), **e.extra}, status=e.status)
    except (OSError, ValueError) as e:
        return j(handler, {'error': f'Whiteboard store error: {e}'}, status=500)
