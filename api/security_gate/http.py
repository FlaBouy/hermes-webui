"""Existing-app HTTP for local mail review and separately approved public search."""
from http.cookies import SimpleCookie
import json
import hashlib
from pathlib import Path
import threading
from urllib.parse import parse_qs
from .approval_store import Denied,Uncertain
from .runtime import Runtime,private_json

RUNTIME_BUILD=hashlib.sha256(b''.join(p.read_bytes() for p in sorted(Path(__file__).parent.glob('*.py')))).hexdigest()
COOKIE='biggy_gate_session'
_lock=threading.Lock()
_instance=None


def runtime():
    global _instance
    from api import auth,biggy_pa_sources,profiles
    from api.security_gate_monitor import runtime as monitor
    if profiles.get_active_profile_name()!='biggy':raise Denied('Biggy profile required')
    home=profiles.get_active_hermes_home()
    with _lock:
        if _instance is None:
            config=private_json(home/'webui-state/security-gate/config.json')
            _instance=Runtime(home,config,auth,biggy_pa_sources,profiles,monitor)
        if _instance.home!=home.resolve():raise Denied('Gate profile changed')
    return _instance


def cookie(handler):
    raw=handler.headers.get('Cookie','')
    if len(raw)>16384 or raw.count(COOKIE+'=')>1:raise Denied('Invalid gate session header')
    c=SimpleCookie();c.load(raw);return c[COOKIE].value if COOKIE in c else ''


def body(handler):
    for name in ('Origin','Host','Content-Length','Content-Type','Cookie','X-Biggy-Gate-CSRF'):
        if len(handler.headers.get_all(name,[]))>1:raise Denied('Duplicate request header')
    if handler.headers.get('Content-Type')!='application/json' or handler.headers.get('Transfer-Encoding'):raise Denied('JSON request required')
    length=int(handler.headers.get('Content-Length','0'))
    if not 0<length<=8192:raise Denied('Request exceeds bound')
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:raise Denied('Duplicate request field')
            result[key]=value
        return result
    value=json.loads(handler.rfile.read(length),object_pairs_hook=unique)
    if not isinstance(value,dict):raise Denied('Request object required')
    return value


def handle(handler,parsed,method):
    from api.helpers import j
    try:
        search_route=parsed.path.startswith('/api/biggy/security-gate/search/')
        if parsed.path not in {'/api/biggy/security-gate/access','/api/biggy/security-gate/session','/api/biggy/security-gate/prepare','/api/biggy/security-gate/preview','/api/biggy/security-gate/review','/api/biggy/security-gate/logout','/api/biggy/security-gate/audit',*[f'/api/biggy/security-gate/search/{a}' for a in ('prepare','preview','approve','send','adopt','pending')]}:raise Denied('No external export or action route exists')
        r=runtime();origin='http://'+handler.headers.get('Host','')
        if origin not in r.config['origins']:raise Denied('Use this gate from its configured local GUI')
        session=cookie(handler)
        if method=='GET':
            if parsed.path.endswith('/access'):
                from .public_search import enrolled
                public_search=enrolled(r.root)
                signed_in=bool(r.sessions.get_session_info(session));result={'public_search':'duckduckgo' if public_search else None,'runtime_build':RUNTIME_BUILD,'mode':'local-review-only','external_export':False,'signed_in':signed_in,'csrf':r.sessions.csrf_token_for_session(session) if signed_in else None}
            elif parsed.path.endswith('/search/pending'):
                r.require(session)
                if parsed.query:raise Denied('Pending research does not accept selectors')
                result={'proposals':r.core_research().pending()}
            elif parsed.path.endswith('/audit'):
                r.require(session)
                if parsed.query:raise Denied('Audit does not accept selectors')
                result={'local_routes':r.route_audit.recent(),'public_search':[]}
                if (r.root/'public-search.sqlite').exists():
                    search=r.public_search()
                    with search.store.connection() as c:
                        search.store.verify_audit(c)
                        for row in c.execute('SELECT id FROM candidates ORDER BY rowid DESC LIMIT 30'):
                            item=search.store.candidate(c,row['id'])
                            result['public_search'].append({'id':item['id'],'state':item['state'],'query':item['payload'],'destination':item['destination'],'created':item['created'],'result_status':item.get('result',{}).get('status')})
            elif parsed.path.endswith('/preview'):
                query=parse_qs(parsed.query,strict_parsing=True)
                if set(query)!={'id'} or len(query['id'])!=1:raise Denied('One preview identity required')
                result=(r.public_search() if search_route else r).preview(session,origin,query['id'][0])
            else:raise Denied('Unsupported read operation')
            j(handler,result);return True
        data=body(handler)
        if handler.headers.get('Origin')!=origin:raise Denied('Exact local Origin required')
        if parsed.path.endswith('/session') and set(data)=={'password'}:
            password=data.pop('password')
            try:new=r.login(password)
            finally:password=None
            j(handler,{'signed_in':True,'csrf':r.sessions.csrf_token_for_session(new),'external_export':False},extra_headers={'Set-Cookie':COOKIE+'='+new+'; HttpOnly; SameSite=Strict; Path=/; Max-Age=900'})
            return True
        csrf=handler.headers.get('X-Biggy-Gate-CSRF')
        if not r.sessions.verify_csrf_token(session,csrf):raise Denied('Gate sign-in and request verification required')
        if search_route:
            search=r.public_search()
            if parsed.path.endswith('/adopt') and set(data)=={'id','proposal_id'}:result=r.core_research().adopt(session,csrf,origin,data['proposal_id'],data['id'])
            elif parsed.path.endswith('/prepare') and set(data)=={'id','query'}:result=search.prepare(session,csrf,origin,data['id'],data['query'])
            elif parsed.path.endswith('/approve') and set(data)=={'id','preview_hash','password','reviewed'}:
                password=data.pop('password')
                try:result=search.approve(session,csrf,origin,data['id'],data['preview_hash'],password,data['reviewed'])
                finally:password=None
            elif parsed.path.endswith('/send') and set(data)=={'id','preview_hash'}:result=search.send(session,csrf,origin,data['id'],data['preview_hash'])
            else:raise Denied('Exact public search operation required')
        elif parsed.path.endswith('/prepare') and set(data)=={'thread','expected'}:
            if not isinstance(data['thread'],str):raise Denied('Selected thread required')
            result=r.prepare(session,csrf,origin,data['thread'],data['expected'])
        elif parsed.path.endswith('/review') and set(data)=={'id','preview_hash','password','reviewed'}:
            if data['reviewed'] is not True:raise Denied('Explicit local review acknowledgment required')
            password=data.pop('password')
            try:result=r.review(session,csrf,origin,data['id'],data['preview_hash'],password)
            finally:password=None
        elif parsed.path.endswith('/logout') and not data:
            r.sessions.logout(session)
            j(handler,{'signed_in':False},extra_headers={'Set-Cookie':COOKIE+'=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0'});return True
        else:raise Denied('Unsupported local review operation')
        j(handler,result)
    except Uncertain:j(handler,{'error':'Search attempt is unconfirmed. It may have reached DuckDuckGo; this approval cannot be retried.','public_search_attempt':'uncertain','mail_export':False},status=409)
    except Denied as error:j(handler,{'error':str(error),'external_export':False},status=403)
    except Exception:j(handler,{'error':'Search operation unavailable. Check the retained attempt before preparing another query.' if parsed.path.startswith('/api/biggy/security-gate/search/') else 'Local gate unavailable; nothing was exported','mail_export':False},status=503)
    return True
