"""Phantom pane, Notifications view (Rick 2026-11-21: pick which phone notifications reach the GUI).
The Phantom phone app keeps content only for apps Rick has picked; this module reads it through the Phantom link.
GET  /api/biggy/pa/phantom/notifications?after=N   -> {listening, apps:[{package, app, allowed, last}], items:[...], latest}
POST /api/biggy/pa/phantom/notifications/allow {"package","allowed"} -> pick / unpick an app (applied on the phone)
"""
import json
import re
from urllib.parse import parse_qs

from api.phantom_watch import LinkError, _link

_PKG = re.compile(r'^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$')


def handle(handler, parsed, post=False):
    from api.helpers import j
    try:
        if not post:
            after = (parse_qs(parsed.query).get('after') or ['0'])[0]
            after = int(after) if after.isdigit() else 0
            return j(handler, _link('GET', '/notifications?after=%d' % after, timeout=10), extra_headers={'Cache-Control': 'no-store'})
        length = int(handler.headers.get('Content-Length', '0'))
        body = json.loads(handler.rfile.read(length)) if 0 < length <= 1024 else {}
        pkg = body.get('package') if isinstance(body, dict) else None
        if not isinstance(pkg, str) or not _PKG.match(pkg):
            return j(handler, {'ok': False, 'error': 'bad package'}, status=400)
        return j(handler, _link('POST', '/notifications/allow', {'package': pkg, 'allowed': bool(body.get('allowed'))}, timeout=10))
    except LinkError as e:
        return j(handler, {'ok': False, 'error': str(e)}, status=503)
    except (ValueError, TypeError):
        return j(handler, {'ok': False, 'error': 'bad request'}, status=400)
