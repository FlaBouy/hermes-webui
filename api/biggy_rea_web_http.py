"""REA owner/profile auth is independent of optional general-chat selection."""
from pathlib import Path
from urllib.parse import parse_qs
import hashlib
from api.biggy_rea_web import Manager, _MANAGERS, _LOCK, is_internal_job

PREFIX = '/api/biggy/rea/website/'


def owner_context(handler, *, visible):
    from api.profiles import get_active_hermes_home, get_hermes_home_for_profile
    from api.config import STATE_DIR
    import time
    from api.auth import ensure_trusted_auth_session, trusted_session_allows_active_profile
    from api.local_trust import local_access_view
    from api.biggy_rea_web import digest
    home = Path(get_hermes_home_for_profile('biggy'))
    if not visible('biggy',handler) or home != Path(get_active_hermes_home()) or Path(STATE_DIR) != home/'webui-state':
        raise PermissionError('Open the Biggy profile before REA.')
    info = ensure_trusted_auth_session(handler)
    local = local_access_view(handler)
    if info and trusted_session_allows_active_profile(info) and float(info.get('expiry',0)) > time.time():
        actor = digest({'server_session':info.get('token'),'profile':'biggy'})
        auth_type,expiry = 'biggy_session',int(info['expiry'])
    elif local.get('local_access') is True:
        actor = digest({'server_local_actor':local.get('user'),'profile':'biggy'})
        auth_type,expiry = 'trusted_local',int(time.time())+600
    else:
        raise PermissionError('Existing Biggy authentication is required.')
    owner = {'actor_hash':actor,'qualified':True,'auth_type':auth_type,'expires_at':expiry}
    with _LOCK:
        manager = _MANAGERS.setdefault(str(STATE_DIR),None)
        if manager is None:
            manager = _MANAGERS[str(STATE_DIR)] = Manager(Path(STATE_DIR)/'rea-websites',Path(__file__).with_name('biggy-rea-browser.mjs'))
    return manager,actor,owner


def origin_session(job, manager, handler, *, get_session, visible, metadata_only=True):
    if job.get('context_kind') is not None:
        if not is_internal_job(job):
            raise PermissionError('Saved internal analysis binding changed.')
        return manager.internal_session(job)
    session = get_session(job['session_id'],metadata_only=metadata_only)
    if session.profile != 'biggy' or not visible(session.profile,handler) or getattr(session,'read_only',False):
        raise PermissionError('The original Biggy conversation is unavailable or read only.')
    return session


def context(handler,sid,*,get_session,visible):
    """Compatibility accessor; no caller needs a selected canonical chat for auth."""
    manager,actor,owner = owner_context(handler,visible=visible)
    if not sid:
        return None,manager,actor,owner
    session = get_session(sid,metadata_only=True)
    if session.profile != 'biggy' or not visible(session.profile,handler) or getattr(session,'read_only',False):
        raise PermissionError('The Biggy conversation is unavailable or read only.')
    owner['scope_hash'] = hashlib.sha256(('biggy:'+sid).encode()).hexdigest()
    return session,manager,actor,owner


def handle_http(handler,parsed,method,body,*,get_session,visible,respond):
    if not parsed.path.startswith(PREFIX):
        return False
    try:
        name = parsed.path[len(PREFIX):]
        if (method,name) not in {('GET','review'),('POST','review'),('GET','history'),('GET','latest'),('GET','status'),('GET','result'),('GET','screenshot'),('POST','start'),('POST','cancel'),('POST','interpret')}:
            raise ValueError('Unknown website analysis action.')
        if method == 'GET':
            query = parse_qs(parsed.query,keep_blank_values=True)
            if any(len(v)!=1 for v in query.values()):
                raise ValueError('Duplicate request fields.')
            data = {k:v[0] for k,v in query.items()}
        else:
            data = body
        if not isinstance(data,dict):
            raise ValueError('Invalid analysis request.')
        sid = data.get('session_id')
        if sid is not None and not isinstance(sid,str):
            raise ValueError('Invalid analysis origin identity.')
        sid = sid or None
        manager,actor,owner = owner_context(handler,visible=visible)
        def access(job,full=False):
            return origin_session(job,manager,handler,get_session=get_session,visible=visible,metadata_only=not full)
        def allowed(job):
            try:
                access(job)
                return True
            except Exception:
                return False
        if name in {'history','latest'}:
            if set(data)-{'session_id'}:
                raise ValueError('Unexpected request fields.')
            if name == 'history':
                return respond(handler,{'schema':'biggy.rea.website.history.v1','runs':manager.history(actor,job_visible=allowed),
                    'coverage':'Current authenticated actor and accessible Biggy analysis contexts only; earlier sign-ins may have separate ownership.'})
            jobs = [j for j in manager.jobs.values() if j['actor']==actor and (sid is None or j['session_id']==sid) and allowed(j)]
            return respond(handler,manager.public(max(jobs,key=lambda j:j['created_at'])) if jobs else {'schema':'biggy.rea.website.v1','status':'idle'})
        expected = {'request_id','url','question'} if name=='start' else {'request_id','report_request_id'} if name=='interpret' else {'request_id','report_sha256','review_request_id','question'} if name=='review' and method=='POST' else {'request_id','report_sha256'} if name=='review' else {'request_id'}
        if set(data)-{'session_id'} != expected:
            raise ValueError('Unexpected request fields.')
        if name=='start':
            # Selected-chat input is only a backwards-compatible assertion. New
            # analysis always owns a private server-generated run context.
            if sid is not None:
                context(handler,sid,get_session=get_session,visible=visible)
            result = manager.start_internal(actor=actor,owner=owner,rid=data['request_id'],url=data['url'],question=data['question'])
        else:
            # Resolve origin only from an owner-qualified saved job. A supplied
            # origin must agree; an absent selected main chat grants no new scope.
            import uuid
            rid = str(uuid.UUID(data['request_id']))
            prior = manager.jobs[rid]
            job = manager.owned(rid,prior['session_id'] if sid is None else sid,actor)
            session = access(job,full=name=='interpret')
            if name=='review':
                from api.rea_website_review import ReviewStore
                with _LOCK:
                    if not hasattr(manager,'review_store'):
                        manager.review_store = ReviewStore(manager)
                    reviews = manager.review_store
                result = reviews.start(job,data['report_sha256'],data['review_request_id'],data['question']) if method=='POST' else reviews.read(job,data['report_sha256'])
            elif name=='interpret':
                result = manager.interpret(job,session,data['report_request_id'])
            elif name=='cancel':
                result = manager.cancel(job)
            elif name=='screenshot':
                if not job.get('screenshot_available'):
                    raise ValueError('No screenshot was captured.')
                image = (manager.root/job['request_id']/'screenshot.png').read_bytes()
                handler.send_response(200);handler.send_header('Content-Type','image/png');handler.send_header('Cache-Control','no-store')
                handler.send_header('Content-Length',str(len(image)));handler.end_headers();handler.wfile.write(image);return True
            else:
                result = manager.public(job,report=name=='result')
        return respond(handler,result)
    except PermissionError:
        return respond(handler,{'error':'Current Biggy authentication and access to this analysis are required.','execution_started':False},status=403)
    except (KeyError,ValueError) as exc:
        return respond(handler,{'error':str(exc)[:250],'automatic_retry':False},status=409)
    except Exception:
        return respond(handler,{'error':'Website analysis is unavailable. No automatic retry was issued.','automatic_retry':False},status=503)
