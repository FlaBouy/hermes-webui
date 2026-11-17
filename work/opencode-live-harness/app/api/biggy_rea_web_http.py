"""New website branches beneath existing authenticated Biggy route/auth/CSRF guards."""
from pathlib import Path
from urllib.parse import parse_qs
import hashlib
from api.biggy_rea_web import Manager, _MANAGERS, _LOCK

PREFIX = '/api/biggy/rea/website/'

def handle_http(handler, parsed, method, body, *, get_session, visible, respond):
    if not parsed.path.startswith(PREFIX):
        return False
    try:
        name = parsed.path[len(PREFIX):]
        if (method, name) not in {('GET','latest'),('GET','status'),('GET','result'),('GET','screenshot'),('POST','start'),('POST','cancel'),('POST','interpret')}:
            raise ValueError('Unknown website analysis action.')
        if method == 'GET':
            query = parse_qs(parsed.query)
            if any(len(v) != 1 for v in query.values()):
                raise ValueError('Duplicate request fields.')
            data = {k:v[0] for k,v in query.items()}
        else:
            data = body
        if not isinstance(data, dict):
            raise ValueError('Invalid analysis request.')
        sid = data.get('session_id')
        session = get_session(sid)
        if session.profile != 'biggy' or not visible(session.profile, handler) or getattr(session, 'read_only', False):
            raise PermissionError('Select a writable Biggy conversation.')
        from api.profiles import get_active_hermes_home, get_hermes_home_for_profile
        from api.config import STATE_DIR
        import time
        from api.auth import ensure_trusted_auth_session, trusted_session_allows_active_profile, is_auth_enabled
        from api.local_trust import local_access_view
        from api.biggy_rea_web import digest
        home = Path(get_hermes_home_for_profile('biggy'))
        if home != Path(get_active_hermes_home()) or Path(STATE_DIR) != home / 'webui-state':
            raise PermissionError('Biggy profile changed; reopen the module.')
        # Rick's explicit design decision: new website lane uses existing Biggy
        # authentication. This neither edits nor calls the old static REA gate.
        info = ensure_trusted_auth_session(handler)
        local = local_access_view(handler)
        scope_hash = hashlib.sha256(('biggy:' + sid).encode()).hexdigest()
        if info and trusted_session_allows_active_profile(info) and float(info.get('expiry',0)) > time.time():
            actor = digest({'server_session':info.get('token'),'profile':'biggy'})
            auth_type, expiry = 'biggy_session', int(info['expiry'])
        elif local.get('local_access') is True:
            actor = digest({'server_local_actor':local.get('user'),'profile':'biggy'})
            auth_type, expiry = 'trusted_local', int(time.time()) + 600
        else:
            raise PermissionError('Existing Biggy authentication is required.')
        owner_binding = {'actor_hash':actor,'qualified':True,'auth_type':auth_type,
                         'scope_hash':scope_hash,'expires_at':expiry}
        worker = Path(__file__).with_name('biggy-rea-browser.mjs')
        with _LOCK:
            manager = _MANAGERS.setdefault(str(STATE_DIR), None)
            if manager is None:
                manager = _MANAGERS[str(STATE_DIR)] = Manager(Path(STATE_DIR)/'rea-websites',worker)
        if name == 'latest':
            if set(data) != {'session_id'}:
                raise ValueError('Unexpected request fields.')
            jobs = [j for j in manager.jobs.values() if j['session_id']==sid and j['actor']==actor]
            return respond(handler,manager.public(max(jobs,key=lambda j:j['created_at'])) if jobs else {'schema':'biggy.rea.website.v1','status':'idle'})
        expected = {'session_id','request_id','url','question'} if name=='start' else ({'session_id','request_id','report_request_id'} if name=='interpret' else {'session_id','request_id'})
        if set(data) != expected:
            raise ValueError('Unexpected request fields.')
        if name=='start':
            if getattr(session,'is_streaming',False) or getattr(session,'active_stream_id',None):
                raise ValueError('Finish the active conversation reply before analysis.')
            result=manager.start(sid=sid,actor=actor,owner=owner_binding,rid=data['request_id'],
                url=data['url'],question=data['question'],session=session)
        else:
            job=manager.owned(data['request_id'],sid,actor)
            if name=='interpret': result=manager.interpret(job,session,data['report_request_id'])
            elif name=='cancel': result=manager.cancel(job)
            elif name=='screenshot':
                if not job.get('screenshot_available'):
                    raise ValueError('No screenshot was captured.')
                image=(manager.root/job['request_id']/'screenshot.png').read_bytes()
                handler.send_response(200);handler.send_header('Content-Type','image/png');handler.send_header('Cache-Control','no-store')
                handler.send_header('Content-Length',str(len(image)));handler.end_headers();handler.wfile.write(image);return True
            else: result=manager.public(job,report=name=='result')
        return respond(handler,result)
    except PermissionError:
        return respond(handler,{'error':'Current Biggy authentication and writable conversation are required.','execution_started':False},status=403)
    except (KeyError,ValueError) as exc:
        return respond(handler,{'error':str(exc)[:250],'automatic_retry':False},status=409)
    except Exception:
        return respond(handler,{'error':'Website analysis is unavailable. No automatic retry was issued.','automatic_retry':False},status=503)
