"""Signed owner Calendar browser bridge; loopback alone grants no authority."""
import json
from urllib.parse import parse_qs, urlsplit


def authorize(handler, mutating=False):
    # Same established signed owner principal as Mail; never local-network trust.
    from api.pa_mail_owner import principal
    from api.routes import _check_same_origin_browser_request
    from api.auth import verify_csrf_token, CSRF_HEADER_NAME
    try:cookie, live = principal(handler)
    except PermissionError:raise PermissionError('Sign in normally to use Calendar actions') from None
    if not _check_same_origin_browser_request(handler, require_provenance=True):
        raise PermissionError('Same-origin signed Biggy owner session required')
    if mutating and not verify_csrf_token(cookie, handler.headers.get(CSRF_HEADER_NAME) or handler.headers.get('X-CSRF-Token') or ''):
        raise PermissionError('Calendar CSRF verification required')
    headers = {k: handler.headers.get('X-Biggy-Calendar-' + k) for k in ('Owner', 'Session', 'Turn', 'Client', 'Command', 'Request')}
    if any(v is not None for v in headers.values()):
        import re
        from api.brain_artifacts import principal as owner_identity
        from api.models import get_session
        if not all(isinstance(v, str) and 0 < len(v) <= 160 for v in headers.values()) or not re.fullmatch('[a-f0-9]{12}', headers['Turn']) or not re.fullmatch('[a-f0-9]{32}', headers['Request']):
            raise PermissionError('Exact Calendar Voice owner/session/turn/client required')
        initial_identity = owner_identity(handler)
        if initial_identity['account'] != headers['Owner']:
            raise PermissionError('Calendar owner changed')
        initial_session = get_session(headers['Session'])
        def current():
            live()
            session = get_session(headers['Session'])
            identity = owner_identity(handler)
            if identity != initial_identity or session is not initial_session or session.profile != 'biggy' or getattr(session, 'read_only', False):
                raise PermissionError('Calendar owner or active conversation changed')
            from api.voicemodule_proxy import _forward
            phase_path = urlsplit(handler.path).path
            phase = 'context' if phase_path.endswith('calendar-context') else 'list' if phase_path.endswith('calendar-list') else 'action'
            status, mime, raw = _forward('POST', '/v1/gui/ack', '', json.dumps({'client_id': headers['Client'], 'command_id': headers['Command'], 'calendar_check': headers['Request']}).encode(), 'application/json')
            if status != 200 or len(raw) > 8192:raise PermissionError('Calendar command is no longer current')
            proof = json.loads(raw)
            expected = {'ok': True, 'client_id': headers['Client'], 'command_id': headers['Command'], 'request_id': headers['Request'], 'turn_id': headers['Turn'], 'phase': phase, 'owner': {'account': headers['Owner'], 'session_id': headers['Session']}}
            if proof != expected:raise PermissionError('Calendar command stopped, expired or changed')
        current()
        return current
    live()
    return live


def handle(handler, parsed, post=False):
    from api.helpers import j
    from api import biggy_pa_sources as source
    try:
        live = authorize(handler, mutating=post)
        if not post:
            if parsed.path not in ('/api/biggy/pa/calendar-context', '/api/biggy/pa/calendar-list'):raise ValueError('GET context/list only')
            query = parse_qs(parsed.query, keep_blank_values=True)
            if parsed.path == '/api/biggy/pa/calendar-list':
                if set(query) != {'calendar_id', 'start', 'end'} or any(len(v) != 1 for v in query.values()):raise ValueError('Exact bounded calendar range required')
                context = source.calendar_write_context(query['calendar_id'][0])
                result = source.calendar_snapshot(query['start'][0], query['end'][0], [context['expected']['calendar_id']])
                live()
                return j(handler, {**result, 'write_context': context})
            if set(query) - {'calendar_id', 'event_id'} or any(len(v) != 1 for v in query.values()):raise ValueError('Exact context query required')
            result = source.calendar_write_context(query.get('calendar_id', ['primary'])[0], query.get('event_id', [None])[0])
            live()
            return j(handler, result)
        if parsed.path != '/api/biggy/pa/calendar-action':raise ValueError('POST action only')
        if handler.headers.get('Content-Type', '').split(';')[0].strip().lower() != 'application/json':raise ValueError('application/json required')
        length = int(handler.headers.get('Content-Length', '0'))
        if not 0 < length <= 32768:raise ValueError('Bounded calendar request required')
        body = json.loads(handler.rfile.read(length))
        if not isinstance(body, dict) or body.get('schema') != 'biggy-calendar-write-v1' or body.get('action') not in ('create', 'update'):raise ValueError('Create/update only')
        payload = {k: v for k, v in body.items() if k != 'action'}
        result = (source.create_calendar_event if body['action'] == 'create' else source.update_calendar_event)(payload, _authority_check=live)
        return j(handler, result)
    except PermissionError as exc:
        handler.close_connection = True
        return j(handler, {'ok': False, 'status': 'not_submitted', 'error': str(exc)}, status=403)
    except (ValueError, TypeError, KeyError) as exc:
        handler.close_connection = True
        return j(handler, {'ok': False, 'status': 'not_submitted', 'error': str(exc)}, status=400)
    except Exception:
        handler.close_connection = True
        return j(handler, {'ok': False, 'status': 'unavailable', 'error': 'Calendar unavailable; do not repeat an uncertain operation'}, status=502)
