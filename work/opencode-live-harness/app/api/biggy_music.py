"""Fixed local Navidrome bridge, after Biggy's existing authentication gate.

Only this proxy supplies the non-admin music identity. Client credentials, cookies
and forwarded identity headers are never passed to Navidrome.
"""
import http.client
import json
from urllib.parse import unquote, urlencode, urlparse
from urllib.request import Request, urlopen

PREFIX = '/biggy-music/'
BASE = 'http://127.0.0.1:4533'
USER_HEADER = {'X-Biggy-Music-User': 'biggy-media'}


def library(query=''):
    query = str(query or '').strip()
    if len(query) > 200:
        raise ValueError('Music search is limited to 200 characters')
    params = {'v': '1.16.1', 'c': 'Biggy', 'f': 'json', 'query': query,
              'songCount': 30, 'albumCount': 15, 'artistCount': 15}
    req = Request(BASE + PREFIX + 'rest/search3.view?' + urlencode(params), headers=USER_HEADER)
    try:
        with urlopen(req, timeout=5) as response:
            body = response.read(524289)
        if len(body) > 524288:
            raise ValueError('Music response too large')
        data = json.loads(body)['subsonic-response']
        if data.get('status') != 'ok':
            raise ValueError('Music library unavailable')
        found = data.get('searchResult3', {})
        return {'provider': 'Navidrome', 'query': query, 'playback_started': False,
                'songs': [{k: song.get(k) for k in ('id', 'title', 'artist', 'album', 'duration')}
                          for song in found.get('song', [])],
                'albums': [{k: album.get(k) for k in ('id', 'name', 'artist', 'songCount')}
                           for album in found.get('album', [])],
                'artists': [{k: artist.get(k) for k in ('id', 'name', 'albumCount')}
                            for artist in found.get('artist', [])],
                'library_url': PREFIX, 'limit': 30}
    except (OSError, KeyError, json.JSONDecodeError) as exc:
        raise RuntimeError('Navidrome library unavailable; playback unchanged') from exc


def handle_http(handler, parsed, method):
    from api.routes import j
    decoded = unquote(parsed.path)
    if (not decoded.startswith(PREFIX) or '..' in decoded.split('/') or
            '\\' in decoded or any(ord(c) < 32 for c in decoded)):
        return j(handler, {'error': 'Invalid music path'}, status=400)
    if '/auth/' in decoded or decoded.startswith(PREFIX + 'api/user'):
        return j(handler, {'error': 'Account administration is local only'}, status=403)
    origin = handler.headers.get('Origin')
    if (handler.headers.get('Sec-Fetch-Site') == 'cross-site' or
            (origin and (urlparse(origin).netloc != handler.headers.get('Host') or
                         urlparse(origin).scheme not in {'http', 'https'}))):
        return j(handler, {'error': 'Same-origin music request required'}, status=403)
    if decoded == PREFIX + 'discovery/imports' or decoded.startswith(PREFIX + 'discovery/imports/'):
        from api.biggy_music_import import handle_http as import_http
        return import_http(handler, parsed, method, j)
    if decoded == PREFIX + 'discovery/artwork':
        from api.biggy_music_artwork import handle_http as artwork_http
        return artwork_http(handler, parsed, method, j)
    if decoded == PREFIX + 'discovery/player':
        from api.biggy_music_preview import handle_http as preview_http
        return preview_http(handler, parsed, method, j)
    if decoded.startswith(PREFIX + 'discovery/'):
        from api.biggy_music_discovery import handle_http as discovery_http
        return discovery_http(handler, parsed, method, j)
    body = None
    if method != 'GET':
        if not origin:
            return j(handler, {'error': 'Origin required'}, status=403)
        try:
            size = int(handler.headers.get('Content-Length', '0'))
            if not 0 <= size <= 1048576 or handler.headers.get('Transfer-Encoding'):
                raise ValueError()
            body = handler.rfile.read(size)
        except ValueError:
            return j(handler, {'error': 'Invalid music request size'}, status=400)
    headers = dict(USER_HEADER)
    for name in ('Content-Type', 'Range', 'If-None-Match', 'If-Modified-Since'):
        value = handler.headers.get(name)
        if value:
            headers[name] = value
    connection = http.client.HTTPConnection('127.0.0.1', 4533, timeout=15)
    started = False
    try:
        target = parsed.path + ('?' + parsed.query if parsed.query else '')
        connection.request(method, target, body=body, headers=headers)
        response = connection.getresponse()
        handler.send_response(response.status)
        for name in ('Content-Type', 'Content-Length', 'Content-Range', 'Accept-Ranges',
                     'ETag', 'Last-Modified', 'X-Total-Count', 'X-ND-Authorization'):
            value = response.getheader(name)
            if value is not None:
                handler.send_header(name, value)
        location = response.getheader('Location')
        if location and location.startswith(PREFIX) and not location.startswith('//'):
            handler.send_header('Location', location)
        handler.send_header('Cache-Control', 'no-store')
        handler.send_header('X-Content-Type-Options', 'nosniff')
        handler.send_header('X-Frame-Options', 'SAMEORIGIN')
        handler.send_header('Connection', 'close')
        handler.end_headers()
        started = True
        handler.close_connection = True
        while chunk := response.read(65536):
            handler.wfile.write(chunk)
    except (OSError, http.client.HTTPException):
        if not started:
            return j(handler, {'error': 'Music server unavailable'}, status=503)
    finally:
        connection.close()
    return True
