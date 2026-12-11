"""Production binding for existing Content authority and authenticated owner view.
No synthetic initialization, Notes mutation, provider call or listener.
"""
from contextlib import closing
import hashlib
import html
import json
import os
from pathlib import Path
import sqlite3
import stat
from urllib.parse import parse_qs,quote
from api import content_poc as core
from api.content_artifacts import Adapter

PREFIX='/api/biggy/shared'
class NotesSources:
    def __init__(self,home):
        self.home=Path(home);self.path=self.home/'webui-state/biggy-notes/notes.sqlite'
        self.binding='profile:'+hashlib.sha256(str(self.home).encode()).hexdigest()[:24]
    def _rows(self):
        from api.pa_planner_passive_cache import _safe_path
        from api.biggy_notes import Notes
        _safe_path(self.path)
        if not self.path.exists():return []
        info=self.path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_size>64*1024*1024:
            raise core.Unavailable('Notes source is not a bounded owned file')
        with closing(sqlite3.connect('file:'+quote(str(self.path))+'?mode=ro',uri=True,timeout=5)) as db:
            db.execute('PRAGMA trusted_schema=OFF');db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
            if db.execute('PRAGMA user_version').fetchone()!=(1,):raise core.Unavailable('Notes source version unavailable')
            try:Notes._validate(db)
            except ValueError as exc:raise core.Unavailable('Notes source is invalid; original bytes are preserved') from exc
            rows=[json.loads(x[0]) for x in db.execute('SELECT payload FROM notes')]
        after=self.path.lstat()
        if (info.st_dev,info.st_ino)!=(after.st_dev,after.st_ino):raise core.Unavailable('Notes source changed file identity')
        return sorted((r for r in rows if not r.get('deleted_at')),key=lambda r:(r['updated'],r['id']),reverse=True)
    def reference(self,row):
        return {'namespace':'biggy_note','account_id':self.binding,'id':row['id'],'observed_revision':'version:'+str(row['version'])}
    def catalog(self,limit=100,offset=0):
        core.integer(limit,1,100);core.integer(offset,0,1000000)
        rows=self._rows();page=rows[offset:offset+limit]
        return {'sources':[dict(self.reference(r)) for r in page],
                'labels':{r['id']:r['title'] or 'Untitled note' for r in page},
                'total':len(rows),'offset':offset,'limit':limit,'complete':offset+len(page)>=len(rows)}
    def resolve(self,ref):
        core.source_reference(ref)
        if ref['namespace']!='biggy_note' or ref['account_id']!=self.binding:raise core.Unavailable('Notes source account does not match the active profile')
        row=next((r for r in self._rows() if r['id']==ref['id']),None)
        if row is None:raise core.Unavailable('Selected note is absent or in Trash')
        current=self.reference(row)
        if current!=ref:raise core.Conflict('Selected note revision changed; select its current revision')
        return {'reference':current,'source_time':row['updated'],'observed_at':core.stamp(),'qualification':'verified_current','historical_evidence':None}
    def current(self):
        rows=self._rows()
        if not rows:raise core.Unavailable('No saved Notes source is available; create or restore a note first')
        return self.resolve(self.reference(rows[0]))


def adapter_for_home(home,*,mode,actor):
    """Home, mode and actor must be injected by existing authenticated server context."""
    home=Path(home)
    if not home.is_absolute() or home.name!='biggy' or mode not in {'owner','pa','read'}:raise PermissionError('Trusted Biggy profile context required')
    core.label(actor,160)
    source=NotesSources(home)
    brief_sources={}
    def resolve_source(ref):
        if ref.get('namespace')=='content_brief':return brief_sources['store'].resolve(ref)
        return source.resolve(ref)
    store=core.Content(home,inspect_source=source.current,resolve_source=resolve_source,actor=actor,
                       draft_kind='pa_proposal' if mode=='pa' else 'owner_draft',
                       mutations_enabled=os.environ.get('HERMES_WEBUI_BIGGY_CONTENT_WRITES','1').strip().lower() not in {'0','false','off','no'})
    result=Adapter(store,capability={'owner':'approve','pa':'write','read':'read'}[mode],sources=lambda:source.catalog()['sources'])
    from api.content_briefs import BriefSources
    brief_sources['store']=BriefSources(result.store)
    result.production_sources=source
    return result

def captured_adapter(*,mode,actor):
    from api.profiles import get_active_hermes_home,get_hermes_home_for_profile
    home=get_active_hermes_home()
    if Path(home)!=Path(get_hermes_home_for_profile('biggy')):raise PermissionError('The active profile must be Biggy')
    return adapter_for_home(home,mode=mode,actor=actor)

def owner_view(handler,adapter,*,advanced=False):
    from api.auth import csrf_token_for_session,is_auth_enabled,parse_cookie,verify_session
    token=''
    if is_auth_enabled():
        from api.local_trust import anonymous_local_browser_allowed
        cookie=getattr(handler,'_trusted_auth_session_cookie_value',None) or parse_cookie(handler)
        if cookie and verify_session(cookie):
            token=csrf_token_for_session(cookie) or ''
            if not token:raise core.Unavailable('Authenticated content token is unavailable')
        elif not anonymous_local_browser_allowed(handler):raise PermissionError('Authenticated content owner required')
    path=Path(__file__).resolve().parents[1]/('static/content-artifacts.html' if advanced else 'static/content-simple.html')
    raw=path.read_text()
    for key,value in {'@@CSRF@@':token,'@@BINDING@@':adapter.store.content.binding_id,'@@ACCOUNT@@':adapter.store.content.binding_id,'@@WRITES@@':'1' if adapter.store.content.mutations_enabled else '0'}.items():raw=raw.replace(key,html.escape(value,quote=True))
    body=raw.encode();handler.send_response(200);handler._skip_default_csp_report_only_once=True
    headers={'Content-Type':'text/html; charset=utf-8','Content-Length':str(len(body)),'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','X-Frame-Options':'SAMEORIGIN','Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; media-src 'self' blob:; connect-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'self'"}
    for name,value in headers.items():handler.send_header(name,value)
    handler.end_headers();handler.wfile.write(body);return True

def handle_owner(handler,parsed,*,post=False):
    """Caller is existing authenticated/Host/Origin/CSRF dispatch; no alternate auth."""
    from api.helpers import j
    try:
        adapter=captured_adapter(mode='owner',actor='authenticated_owner')
        query=parse_qs(parsed.query or '',keep_blank_values=True)
        if any(len(values)!=1 or values[0]=='' for values in query.values()):raise ValueError('Invalid content query')
        query={k:v[0] for k,v in query.items()}
        if parsed.path==PREFIX+'/content/advanced-view':
            if post or query:raise ValueError('Invalid content view request')
            return owner_view(handler,adapter,advanced=True)
        if parsed.path in {'/api/biggy/pa/content/view',PREFIX+'/content/view'}:
            if post or query:raise ValueError('Invalid content view request')
            return owner_view(handler,adapter)
        if not parsed.path.startswith(PREFIX+'/content/'):return False
        if parsed.path==PREFIX+'/content/video':
            if post:raise ValueError('Video preview is read-only')
            from api.content_video import VideoIntake
            return VideoIntake(adapter.store).serve(handler,query)
        body=None;envelope_hash=None
        if post:
            if parsed.path!=PREFIX+'/content/tool' or query:raise ValueError('Invalid content action route')
            if (handler.headers.get('Content-Type') or '').split(';')[0].lower()!='application/json':raise ValueError('JSON required')
            size=int(handler.headers.get('Content-Length','0'))
            if not 0<size<=6*1024*1024:raise ValueError('Bounded content request required')
            body=json.loads(handler.rfile.read(size))
            core.exact(body,'tool operation_id values binding_id')
            envelope_hash=core.digest(body)
            if body.pop('binding_id')!=adapter.store.content.binding_id:raise core.Conflict('Active profile changed; reload before saving')
            if body['tool']=='content.legacy.import':
                if not adapter.store.content.mutations_enabled:raise core.Unavailable('Content writes are disabled; saved records remain readable')
                core.exact(body['values'],'confirmed')
                if body['values']['confirmed'] is not True:raise ValueError('Explicit historical asset adoption required')
                import base64
                return j(handler,adapter.store.add_asset({'title':'Approved historical Daily Bones reference','png_base64':base64.b64encode(core.asset_bytes()).decode(),'approved':True,'rights':'Existing owner-approved historical reference, explicitly adopted for reuse'}))
        elif parsed.path==PREFIX+'/content/sources':
            if set(query)-{'offset','limit'}:raise ValueError('Unknown source selector')
            return j(handler,adapter.production_sources.catalog(int(query.get('limit','100')),int(query.get('offset','0'))))
        status,payload=adapter.http('POST' if post else 'GET',parsed.path,body,query)
        # Controlled local field/CAS refusal is no-effect for this exact envelope.
        # Profile/Host/auth failures occur outside this classification; 5xx stays unknown.
        if post and status in {400,409} and isinstance(payload,dict) and isinstance(body.get('operation_id'),str) and not body.get('tool','').startswith('content.simple.'):
            payload={**payload,'no_effect':True,'operation_id':body['operation_id'],'payload_hash':envelope_hash,'binding_id':adapter.store.content.binding_id}
        if isinstance(payload,dict) and isinstance(payload.get('bytes'),bytes) and isinstance(payload.get('content_type'),str):
            if post:raise ValueError('Unexpected binary action result')
            raw=payload['bytes'];mime=payload['content_type'];handler.send_response(status)
            for k,v in {'Content-Type':mime,'Content-Length':str(len(raw)),'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'}.items():handler.send_header(k,v)
            if parsed.path.endswith('/artifact'):
                ext='png' if mime=='image/png' else 'pdf';handler.send_header('Content-Disposition','attachment; filename="biggy-content-'+query['job_id']+'.'+ext+'"')
            handler.end_headers();handler.wfile.write(raw);return True
        return j(handler,payload,status=status)
    except PermissionError as exc:return j(handler,{'error':str(exc)},status=403)
    except core.Conflict as exc:return j(handler,{'error':str(exc)},status=409)
    except (core.Unavailable,OSError,sqlite3.Error) as exc:
        import logging
        logging.getLogger(__name__).warning('Content request refused (503): %s: %s',type(exc).__name__,exc)
        return j(handler,{'error':'Content or selected Notes source unavailable; saved records remain preserved.'},status=503)
    except (ValueError,TypeError,KeyError):return j(handler,{'error':'Invalid content request'},status=400)
