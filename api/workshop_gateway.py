"""Default-off, signed-owner Workshop HTTP boundary and public inert renderer assets."""
import hashlib
import json
import os
from pathlib import Path
import re
import threading
import uuid
from urllib.parse import urlsplit
from api.workshop_scene import DEPENDENCY, LIMITS
from api.workshop_service import Store, public

PREFIX='/api/biggy/workshop/'
ASSETS=Path(__file__).resolve().parents[1]/'static/workshop'
_store=None
_lock=threading.Lock()
_leases={}
_lease_lock=threading.RLock()


def enabled():return os.environ.get('BIGGY_WORKSHOP_ENABLED')=='1'


def store():
    global _store
    with _lock:
        if _store is None:
            from api import config
            root=Path(config.STATE_DIR)/'workshop'
            # Local path remains disabled until exact local model has been qualified.
            _store=Store(root,os.environ.get('BIGGY_WORKSHOP_LOCAL_MODEL') or None)
        return _store


def respond(h,value,status=200,mime='application/json',extra=None):
    if status >= 400: h.close_connection=True
    data=value if isinstance(value,bytes) else json.dumps(value,allow_nan=False).encode()
    h.send_response(status);h.send_header('Content-Type',mime);h.send_header('Content-Length',str(len(data)))
    h.send_header('Cache-Control','no-store');h.send_header('X-Content-Type-Options','nosniff')
    h.send_header('Permissions-Policy','camera=(), microphone=(), geolocation=(), display-capture=()')
    h.send_header('Content-Security-Policy',"default-src 'none'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'")
    for key,value in (extra or {}).items():h.send_header(key,value)
    h._skip_default_csp_report_only_once=True;h.end_headers()
    if h.command!='HEAD':h.wfile.write(data)
    return True


def assets(h,parsed):
    if not parsed.path.startswith('/static/workshop/'):return False
    if not enabled():return respond(h,{'error':'Workshop is disabled'},404)
    name=parsed.path.removeprefix('/static/workshop/')
    allow={'renderer.html':'text/html','renderer.js':'text/javascript','renderer.css':'text/css',
           'property-core.js':'text/javascript','vendor/SkeletonUtils.js':'text/javascript','vendor/GLTFLoader.js':'text/javascript','vendor/BufferGeometryUtils.js':'text/javascript','vendor/three.module.js':'text/javascript','vendor/three.core.js':'text/javascript','vendor/OrbitControls.js':'text/javascript'}
    if h.command not in ('GET','HEAD') or name not in allow or parsed.query:return respond(h,{'error':'Asset unavailable'},404)
    data=(ASSETS/name).read_bytes()
    h.send_response(200);h.send_header('Content-Type',allow[name]);h.send_header('Content-Length',str(len(data)))
    h.send_header('Cache-Control','no-store');h.send_header('X-Content-Type-Options','nosniff')
    # Opaque-origin ES modules need CORS. Only immutable public assets, never gateway data.
    h.send_header('Access-Control-Allow-Origin','*');h.send_header('Cross-Origin-Resource-Policy','cross-origin')
    h.send_header('Content-Security-Policy',"default-src 'none'; script-src 'self'; style-src 'self'; img-src blob:; connect-src blob:; worker-src 'none'; frame-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'; sandbox allow-scripts")
    h.send_header('Permissions-Policy','camera=(), microphone=(), geolocation=(), display-capture=()')
    h._skip_default_csp_report_only_once=True;h.end_headers()
    if h.command!='HEAD':h.wfile.write(data)
    return True


def principal(h):
    from api.auth import parse_cookie, get_session_info, is_auth_enabled, verify_csrf_token
    from api.profiles import get_active_profile_name
    from api.paperclip_attention_notifications import account_scope
    origin=os.environ.get('BIGGY_WORKSHOP_ORIGIN','http://127.0.0.1:8790')
    target=urlsplit(origin)
    if target.scheme not in ('http','https') or target.path or h.headers.get('Host')!=target.netloc or h.server.server_port!=int(os.environ.get('BIGGY_WORKSHOP_BIND_PORT','8790')):
        raise PermissionError('Exact Workshop host required')
    if h.headers.get('Origin') not in (None,origin) or h.headers.get('Sec-Fetch-Site')=='cross-site':raise PermissionError('Origin rejected')
    cookie=parse_cookie(h);info=get_session_info(cookie) if cookie else None
    owner=account_scope(h)
    if not is_auth_enabled() or not info or not owner or get_active_profile_name()!='biggy' or info.get('bound_profile') not in (None,'biggy'):
        raise PermissionError('Signed Biggy owner session required')
    if h.command=='POST' and (h.headers.get('Origin')!=origin or not verify_csrf_token(cookie,h.headers.get('X-Hermes-CSRF-Token') or h.headers.get('X-CSRF-Token') or '')):raise PermissionError('CSRF rejected')
    # Server-derived signed session identity. No client-supplied owner/profile/project.
    return owner,'biggy',hashlib.sha256(cookie.encode()).hexdigest()


def _handle(h,parsed):
    if assets(h,parsed):return True
    if not parsed.path.startswith(PREFIX):return False
    if not enabled():return respond(h,{'error':'Workshop is disabled'},404)
    try:
        if parsed.query or parsed.netloc or parsed.scheme or h.headers.get('Transfer-Encoding'):raise ValueError('Invalid request framing')
        if h.command not in ('GET','POST'):return respond(h,{'error':'Method unavailable'},405)
        p=principal(h);path=parsed.path[len(PREFIX):]
        if h.command=='POST' and path=='open':
            if h.headers.get('Content-Length')!='2' or h.rfile.read(2)!=b'{}':raise ValueError('Empty open object required')
            with _lease_lock:
                prior=_leases.get(p[:2])
                if prior:
                    for row in store().listing(p):
                        old=store().get(p,row['id'])
                        if old['session']==prior[1] and old['state'] in ('queued','running','cancel_requested'):
                            store().action((p[0],p[1],prior[1]),old['id'],{'action':'cancel','revision':old['revision']})
                lease=uuid.uuid4().hex;_leases[p[:2]]=(p[2],lease)
            return respond(h,{'lease':lease})
        if path!='capabilities' and '/artifacts/' not in path:
            with _lease_lock:
                active=_leases.get(p[:2]);supplied=h.headers.get('X-Workshop-Lease')
                if not active or active!=(p[2],supplied):raise PermissionError('Workshop view expired; reopen it')
                p=(p[0],p[1],supplied)
        if h.command=='POST' and path=='close':
            if h.headers.get('Content-Length')!='2' or h.rfile.read(2)!=b'{}':raise ValueError('Empty close object required')
            for row in store().listing(p):
                old=store().get(p,row['id'])
                if old['session']==p[2] and old['state'] in ('queued','running','cancel_requested'):
                    store().action(p,old['id'],{'action':'cancel','revision':old['revision']})
            with _lease_lock:_leases.pop(p[:2],None)
            return respond(h,{'state':'closed','cancellation':'active jobs requested; read original outcome on reopen'})
        if h.command=='GET':
            if h.headers.get('Content-Length','0')!='0':raise ValueError('Read body rejected')
            if path=='capabilities':return respond(h,dict(enabled=True,dependency=DEPENDENCY,limits=LIMITS,local_model=store().model_id,arbitrary_js=False,vision=False,subscription=False,property_model={'sha256':'a5fc0c80ae6ca45deba78d6a497b677768bc004b19c2bab5560aedfa3a7c7aee','bytes':5114444,'layers':9,'drawables':410,'triangles':201490,'generation':'bounded layer offset/visibility edits only','stl':False}))
            if path=='property-source':
                from api.workshop_property import source
                return respond(h,source(),mime='model/gltf-binary')
            if path=='jobs':return respond(h,{'jobs':store().listing(p)})
            m=re.fullmatch(r'jobs/([0-9a-f]{32})(?:/artifacts/([0-9a-f]{32}))?',path)
            if m:
                if m[2]:
                    data,a=store().download(p,m[1],m[2]);return respond(h,data,mime=a['mime'],extra={'Content-Disposition':'attachment; filename="'+a['name']+'"'})
                return respond(h,public(store().get(p,m[1])))
        else:
            length=h.headers.get('Content-Length','')
            if not re.fullmatch(r'[1-9][0-9]{0,6}',length) or int(length)>2900000:raise ValueError('Body quota exceeded')
            if h.headers.get('Content-Type','').split(';')[0]!='application/json':raise ValueError('JSON required')
            body=json.loads(h.rfile.read(int(length)))
            if not isinstance(body,dict):raise ValueError('Object required')
            if path=='jobs':
                if set(body)-{'operation','kind','prompt','job','part','scene'}:raise ValueError('Unexpected fields')
                return respond(h,public(store().create(p,body)))
            m=re.fullmatch(r'jobs/([0-9a-f]{32})/(action|export)',path)
            if m:
                allowed={'action','revision','scene'} if m[2]=='action' else {'kind','revision','operation','data'}
                if set(body)-allowed:raise ValueError('Unexpected fields')
                value=store().action(p,m[1],body) if m[2]=='action' else store().export(p,m[1],body)
                return respond(h,public(value) if m[2]=='action' else value)
        return respond(h,{'error':'Unknown Workshop route'},404)
    except PermissionError as e:return respond(h,{'error':str(e)},403)
    except (ValueError,KeyError,TypeError) as e:return respond(h,{'error':str(e)},400)


def handle(h,parsed):
    # Serialize lease validation and scoped mutations: revoked views cannot win a check/use race.
    with _lease_lock:
        return _handle(h,parsed)
