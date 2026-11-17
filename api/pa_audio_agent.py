"""Biggy's hands on the Audio pane (top rail): open a view, load a subscription's latest YouTube video,
or bring up a podcast/album in the Library.

The server only decides WHAT to show; the GUI opens it (see static/biggy-phone-view.js). Playback is
started by Rick with the player's own controls: browsers block sound that starts without a click.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

VIEWS = ('receiver', 'speakers', 'shields', 'library', 'youtube')
_VIDEO_ID = re.compile(r'^[A-Za-z0-9_-]{11}$')
_ALBUM_ID = re.compile(r'^[A-Za-z0-9_-]{1,64}$')
_HOSTS = {'youtube.com', 'www.youtube.com', 'm.youtube.com', 'youtu.be', 'www.youtu.be'}
_DASHBOARD = Path(__file__).resolve().parent.parent / 'static' / 'biggy-youtube-dashboard.json'
_lock = threading.Lock()
_state = {'seq': 0, 'at': 0.0, 'command': None}


def _norm(value) -> str:
    return re.sub(r'[^a-z0-9]+', ' ', str(value or '').casefold()).strip()


def state() -> dict:
    with _lock:
        return {'seq': _state['seq'], 'command': _state['command'],
                'age': round(max(0.0, time.time() - _state['at']), 1) if _state['at'] else None}


def _signal(command: dict) -> None:
    with _lock:
        _state['seq'] += 1
        _state['at'] = time.time()
        _state['command'] = command


def open_view(view: str = 'receiver') -> dict:
    view = {'shield': 'shields', 'speaker': 'speakers', 'podcasts': 'library', 'music': 'library'}.get(_norm(view), _norm(view) or 'receiver')
    if view == 'close':
        _signal({'view': 'close'})
        return {'ok': True, 'detail': 'Audio pane closed.'}
    if view not in VIEWS:
        raise ValueError('Audio view must be receiver, speakers, shield, library, youtube or close.')
    _signal({'view': view})
    return {'ok': True, 'detail': f'Audio pane is opening on {view}.'}


def _video_id(url: str) -> str:
    parsed = urlparse(str(url or '').strip())
    host = (parsed.hostname or '').lower()
    if parsed.scheme != 'https' or host not in _HOSTS:
        return ''
    parts = [p for p in parsed.path.split('/') if p]
    if host.endswith('youtu.be'):
        found = parts[0] if len(parts) == 1 else ''
    elif parsed.path == '/watch':
        found = (parse_qs(parsed.query).get('v') or [''])[0]
    else:
        found = parts[1] if len(parts) == 2 and parts[0] in ('embed', 'shorts', 'live') else ''
    return found if _VIDEO_ID.match(found) else ''


def subscriptions() -> list[dict]:
    try:
        payload = json.loads(_DASHBOARD.read_text(encoding='utf-8'))
    except (OSError, ValueError) as exc:
        raise RuntimeError('The YouTube subscription list is unavailable.') from exc
    rows = []
    for item in payload.get('channels') or []:
        if not isinstance(item, dict) or item.get('identity_status') == 'needs-owner-intent-confirmation':
            continue
        if not _VIDEO_ID.match(str(item.get('video_id') or '')):
            continue
        rows.append({'channel': str(item.get('label') or '')[:120], 'title': str(item.get('title') or '')[:200],
                     'published': str(item.get('published') or '')[:30], 'video_id': item['video_id']})
    return rows


def _pick(rows: list[dict], query: str) -> list[dict]:
    words = [w for w in _norm(query).split() if w not in {'the', 'latest', 'newest', 'new', 'video', 'videos', 'youtube',
                                                           'from', 'by', 'on', 'open', 'play', 'show', 'channel', 's'}]
    if not words:
        return []
    by_channel = [r for r in rows if all(any(h.startswith(w) for h in _norm(r['channel']).split()) for w in words)]
    if by_channel:
        return by_channel
    return [r for r in rows if all(w in _norm(r['title']).split() for w in words)]


def resolve_youtube(query: str) -> dict:
    """Name the one subscription video a request means. Decides only; never touches the screen."""
    rows = subscriptions()
    hits = _pick(rows, query)
    if len(hits) == 1:
        return {'ok': True, **{k: hits[0][k] for k in ('channel', 'title', 'published', 'video_id')}}
    if hits:
        return {'ok': False, 'reason': 'ambiguous', 'candidates': [r['channel'] for r in hits][:6]}
    return {'ok': False, 'reason': 'not_subscribed', 'count': len(rows)}


def resolve_podcast(query: str) -> dict:
    """Name the one Library show or album a request means. Decides only; never touches the screen."""
    from api import biggy_music

    found = biggy_music.library(str(query or '').strip())
    albums = [a for a in found.get('albums') or [] if _ALBUM_ID.match(str(a.get('id') or ''))]
    want = _norm(query)
    pool = [a for a in albums if _norm(a.get('name')) == want or _norm(a.get('artist')) == want] or albums
    if len(pool) == 1:
        return {'ok': True, 'album_id': pool[0]['id'], 'name': str(pool[0].get('name') or '')[:120]}
    if pool:
        return {'ok': False, 'reason': 'ambiguous', 'candidates': [str(a.get('name') or '')[:80] for a in pool[:6]]}
    return {'ok': False, 'reason': 'not_found'}


def youtube(query: str = '', url: str = '') -> dict:
    if url:
        video = _video_id(url)
        if not video:
            raise ValueError('That is not a YouTube video link.')
        _signal({'view': 'youtube', 'video_id': video})
        return {'ok': True, 'detail': 'The video is loaded in the Audio pane. Rick presses play.'}
    rows = subscriptions()
    public = [{k: r[k] for k in ('channel', 'title', 'published')} for r in rows]
    if not _norm(query):
        _signal({'view': 'youtube'})
        return {'ok': True, 'subscriptions': public, 'detail': "YouTube is open on Rick's subscriptions (latest video of each)."}
    hits = _pick(rows, query)
    if len(hits) == 1:
        _signal({'view': 'youtube', 'video_id': hits[0]['video_id']})
        return {'ok': True, 'channel': hits[0]['channel'], 'title': hits[0]['title'], 'published': hits[0]['published'],
                'detail': 'That video is loaded in the Audio pane. Rick presses play; browsers do not let Biggy start sound.'}
    if hits:
        return {'ok': False, 'error': 'More than one subscription matches. Ask Rick which one.',
                'candidates': [{k: r[k] for k in ('channel', 'title', 'published')} for r in hits]}
    return {'ok': False, 'error': f'"{str(query)[:60]}" is not one of Rick\'s {len(rows)} YouTube subscriptions. '
                                  'Biggy can open the latest video of a subscribed channel, or any video link Rick gives.',
            'subscriptions': public}


def podcast(query: str = '') -> dict:
    from api import biggy_music

    q = str(query or '').strip()
    if not q:
        _signal({'view': 'library'})
        return {'ok': True, 'detail': 'The Library is open in the Audio pane.'}
    found = biggy_music.library(q)
    albums = [a for a in found.get('albums') or [] if _ALBUM_ID.match(str(a.get('id') or ''))]
    want = _norm(q)
    exact = [a for a in albums if _norm(a.get('name')) == want or _norm(a.get('artist')) == want]
    pool = exact or albums
    if len(pool) == 1:
        _signal({'view': 'library', 'album_id': pool[0]['id']})
        return {'ok': True, 'name': pool[0].get('name'), 'by': pool[0].get('artist'), 'episodes': pool[0].get('songCount'),
                'detail': 'That show is open in the Library. Rick presses play on the episode he wants.'}
    if pool:
        return {'ok': False, 'error': 'More than one show matches. Ask Rick which one, then call again with its exact name.',
                'candidates': [{'name': a.get('name'), 'by': a.get('artist')} for a in pool[:8]]}
    return {'ok': False, 'error': f'Nothing in the Library matches "{q[:60]}".'}
