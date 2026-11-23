"""Candidate dedicated Health HTTP integration. Default off, no new auth bypass."""
from datetime import datetime,timezone
from pathlib import Path
from collections import deque
import hashlib,json,os,threading,time
import stat
from .store import Identity,Store,Refused,MAX_BYTES,reject

PREFIX='/api/biggy/health/phone/'
_rates={};_rate_lock=threading.Lock()
def enabled():return os.environ.get('BIGGY_PHONE_HEALTH_ENABLED')=='1'
def _hash(s):return hashlib.sha256(s.encode()).hexdigest()
def _approved_display_alias(info):
 # Optional new-purpose association: private, explicit owner-approved policy only.
 # Never created by this module, request body, cookie, or phone consent endpoint.
 if info.get('auth_type')!='password'or info.get('bound_profile')!='biggy':return None
 user=info.get('username')
 if not isinstance(user,str)or not user.strip():return None
 parent=root();path=parent/'owner-aliases.json'
 if not path.exists():return None
 pinfo=parent.lstat()
 if stat.S_ISLNK(pinfo.st_mode)or pinfo.st_uid!=os.getuid()or stat.S_IMODE(pinfo.st_mode)&0o077:reject('owner_alias_policy_rejected',403)
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
 try:
  pinfo=os.fstat(fd)
  if not stat.S_ISREG(pinfo.st_mode)or pinfo.st_uid!=os.getuid()or stat.S_IMODE(pinfo.st_mode)&0o077 or pinfo.st_size>8192:reject('owner_alias_policy_rejected',403)
  raw=os.read(fd,8193)
 finally:os.close(fd)
 policy=_decode(raw)
 if set(policy)!={'schema','active','bindings'}or policy['schema']!='biggy.phone-health-owner-alias.v1'or type(policy['active'])is not bool or not isinstance(policy['bindings'],list)or len(policy['bindings'])>1:reject('owner_alias_policy_rejected',403)
 if not policy['active']:return None
 from api.local_trust import _configured_values
 allowed={_hash(v):_hash('existing-owner:'+v)for v in _configured_values('HERMES_WEBUI_TAILSCALE_SERVE_OWNERS')}
 for binding in policy['bindings']:
  if(binding.get('password_username_sha256')==_hash(user.strip().lower())and binding.get('profile')=='biggy'
    and binding.get('read_only_display_alias')is True and binding.get('device_write_authority')is False
    and binding.get('serve_username_sha256')in allowed
    and allowed[binding['serve_username_sha256']]==binding.get('canonical_health_owner_sha256')):
   return binding['canonical_health_owner_sha256']
 return None
def identity(handler,*,device_required=False):
 # Same configured authentication and fresh Serve/middleware match as companion.
 from api.fleet_nats.http import auth_context
 principal,profile,cookie=auth_context(handler)
 if not principal or profile!='biggy':reject('authenticated_owner_required',403)
 from api.local_trust import classify_tailscale_serve
 s=classify_tailscale_serve(handler)
 if(s.get('trusted')is True and s.get('actor')=='tailscale-serve'and s.get('reason')=='tailscale-serve-owner-device'
    and all(getattr(handler,'_local_trust_'+k,None)==s.get(k)for k in('actor','user','peer','reason'))):
  return Identity(_hash('existing-owner:'+s['user']),_hash('existing-device:'+s['peer']))
 if not device_required and cookie:
  from api.auth import get_session_info
  info=get_session_info(cookie)or{};user=info.get('username')
  if isinstance(user,str)and user.strip()and info.get('bound_profile')in(None,'biggy'):
   # Only an already verified named owner can join the same stored owner scope.
   return Identity(_approved_display_alias(info)or _hash('existing-owner:'+user.strip().lower()),None)
 reject('existing_named_owner_device_required',403)
def root():
 from api.config import STATE_DIR
 return Path(STATE_DIR)/'phone-health-private'
def _rate(who):
 tick=time.monotonic();key=(who.owner,who.device)
 with _rate_lock:
  for k in list(_rates):
   while _rates[k]and _rates[k][0]<tick-60:_rates[k].popleft()
   if not _rates[k]:del _rates[k]
  if key not in _rates and len(_rates)>=4096:reject('rate_capacity',429)
  events=_rates.setdefault(key,deque())
  if len(events)>=60:reject('rate_limited',429)  # one full S26 cycle (BP, 7 daily feeds, HR/O2, cuff + status) is ~16 requests (2026-11-22)
  events.append(tick)
def _decode(body):
 def pairs(items):
  out={}
  for k,v in items:
   if k in out:reject('duplicate_json_key')
   out[k]=v
  return out
 try:return json.loads(body,object_pairs_hook=pairs,parse_constant=lambda _:reject('nonfinite_json'))
 except(UnicodeDecodeError,ValueError,RecursionError):reject('json_rejected')
def _read_body(handler,size):
 deadline=time.monotonic()+4;chunks=[];remaining=size
 conn=getattr(handler,'connection',None);previous=conn.gettimeout()if conn else None
 try:
  while remaining:
   budget=deadline-time.monotonic()
   if budget<=0:reject('body_deadline',408)
   if conn:conn.settimeout(budget)
   chunk=handler.rfile.read1(min(8192,remaining))
   if not chunk:reject('truncated_body')
   remaining-=len(chunk);chunks.append(chunk)
  return b''.join(chunks)
 finally:
  if conn:conn.settimeout(previous)
def handle_http(handler,parsed,method,*,respond=None,identify=None,store_root=None,now=None):
 if not parsed.path.startswith(PREFIX):return False
 if respond is None:
  from api.helpers import j
  respond=j
 headers={'Cache-Control':'no-store','Pragma':'no-cache'}
 def reply(value,status=200):
  if status>=400:handler.close_connection=True # Never reuse unread/refused framing.
  return respond(handler,value,status=status,extra_headers=headers)
 if not enabled():return reply({'error_code':'phone_health_not_activated'},503)
 op=parsed.path[len(PREFIX):]
 if op.startswith('ecg/'):
  try:
   from urllib.parse import parse_qs
   from api import routes
   from .ecg_store import waveform
   if method!='GET' or not routes._check_same_origin_browser_request(handler,require_provenance=True):reject('route_rejected',403)
   who=(identify or identity)(handler,device_required=False);who.require()
   if not op.startswith('ecg/waveforms/'):reject('route_rejected',404)
   recording=op[len('ecg/waveforms/'):]
   q=parse_qs(parsed.query,keep_blank_values=True)
   if set(q)-{'start','count'} or any(len(v)!=1 for v in q.values()):reject('ecg_page_bound_rejected')
   if any(not v[0].isascii() or not v[0].isdigit() or len(v[0])>8 for v in q.values()):reject('ecg_page_bound_rejected')
   return reply(waveform(Path(store_root)if store_root else root(),who,recording,
                        start=int(q.get('start',['0'])[0]),count=int(q.get('count',['5000'])[0])))
  except Refused as e:return reply({'error_code':e.code},e.status)
  except Exception:return reply({'error_code':'ecg_source_unavailable'},503)
 if op=='records':
  try:
   from urllib.parse import parse_qs
   from api import routes
   if method!='GET' or not routes._check_same_origin_browser_request(handler,require_provenance=True):reject('route_rejected',403)
   who=(identify or identity)(handler,device_required=False);who.require()
   q=parse_qs(parsed.query,keep_blank_values=True)
   if set(q)-{'offset'}or any(len(v)!=1 for v in q.values()):reject('table_bound_rejected')
   offset=int(q.get('offset',['0'])[0])
   from .records import snapshot
   return reply(snapshot(Path(store_root)if store_root else root(),who,offset=offset))
  except Refused as e:return reply({'error_code':e.code},e.status)
  except Exception:return reply({'error_code':'health_table_unavailable'},403)
 base=(Path(store_root)if store_root else root()).absolute()
 if op=='full-health':
  from .full_health import handle
  return handle(handler,parsed,method,base,reply,identify)
 if op=='monitor-refresh':
  try:
   from api import routes
   from .monitor_refresh import authorize,coordinator
   if parsed.query or method not in ('GET','POST'):reject('route_rejected',404)
   if os.environ.get('BIGGY_SAMSUNG_DIRECT_ENABLED')!='1':reject('samsung_direct_not_activated',503)
   if not routes._check_same_origin_browser_request(handler,require_provenance=True)or not routes._check_csrf(handler):reject('existing_origin_csrf_required',403)
   checked=now or datetime.now(timezone.utc)
   actor,admission=authorize(handler,base,checked,identify=identify)
   _rate(actor)
   if method=='GET':return reply(coordinator.status(base,admission))
   lengths=handler.headers.get_all('Content-Length')
   if (lengths!=['2'] or handler.headers.get('Content-Type','').split(';',1)[0].strip().lower()!='application/json'
       or handler.headers.get('Transfer-Encoding')or handler.headers.get('Content-Encoding')):reject('bounded_refresh_body_required',415)
   if _read_body(handler,2)!=b'{}':reject('bounded_refresh_body_required',415)
   return reply(coordinator.request(base,admission,checked),202)
  except Refused as e:return reply({'error_code':e.code},e.status)
  except Exception:return reply({'error_code':'monitor_refresh_unavailable'},503)
 cuff=op.startswith('cuff-')
 direct=op.startswith('samsung-')
 if direct:
  if os.environ.get('BIGGY_SAMSUNG_DIRECT_ENABLED')!='1':return reply({'error_code':'samsung_direct_not_activated'},503)
  op=op[len('samsung-'):]
  from .samsung_store import MONITOR_BP_ORIGIN,SamsungStore as SelectedStore
 elif cuff:
  op=op[len('cuff-'):]
  from .cuff_store import CuffStore as SelectedStore
 else:SelectedStore=Store
 selected_root=base/('samsung-direct'if direct else'cuff-source-v1'if cuff else '')
 if parsed.query or op not in {'status','consent','snapshot','revoke'}or (method=='GET'and op!='status')or method not in('GET','POST'):return reply({'error_code':'route_rejected'},404)
 store=None
 try:
  who=(identify or identity)(handler,device_required=True);who.require(True)
  from api import routes
  if not routes._check_same_origin_browser_request(handler,require_provenance=True)or not routes._check_csrf(handler):reject('existing_origin_csrf_required',403)
  if op!='revoke':_rate(who)
  checked=now or datetime.now(timezone.utc)
  if method=='GET':
   # Metadata only. A status request never creates private storage.
   p=selected_root
   if not p.exists()or(cuff and not(p/'health.sqlite3').exists()):return reply({'health_admitted':False})
   store=SelectedStore(p)
   if direct:
    entries=store.db.execute('SELECT epoch,expires,active,origin,metrics FROM admission WHERE owner=? AND device=?',(who.owner,who.device)).fetchall()
    admitted=[{'admission_epoch':r['epoch'],'origin_package':r['origin'],'metrics':json.loads(r['metrics'])}for r in entries if r['active']and(r['expires']is None or r['expires']>checked.timestamp())]
    status={'health_admitted':bool(admitted),'admissions':admitted}
    monitor=next((item for item in admitted if item['origin_package']==MONITOR_BP_ORIGIN and 'blood_pressure' in item['metrics']),None)
    if monitor:
     coverage=store.db.execute('SELECT days FROM coverage WHERE owner=? AND device=? AND origin=? AND metric=?',
                               (who.owner,who.device,MONITOR_BP_ORIGIN,'blood_pressure')).fetchone()
     status['monitor_bp_window_days']=coverage['days'] if coverage else 7
     from .monitor_refresh import coordinator
     command=coordinator.command(base,who,monitor['admission_epoch'],status['monitor_bp_window_days'])
     if command:status['monitor_refresh_request_id']=command
    return reply(status)
   row=store.db.execute('SELECT epoch,expires,active,origin,metrics FROM admission WHERE owner=? AND device=?',(who.owner,who.device)).fetchone()
   active=bool(row and row['active']and(row['expires']is None or row['expires']>checked.timestamp()))
   payload={'health_admitted':active,**({'admission_epoch':row['epoch'],'expires_at':datetime.fromtimestamp(row['expires'],timezone.utc).isoformat()if row['expires']is not None else None,'origin_package':row['origin'],'metrics':json.loads(row['metrics'])}if active else{})}
   if active:
    from .vitals_refresh import status_metadata
    automatic=status_metadata(base,who,'cuff' if cuff else 'hc')
    if automatic:payload['automatic_health']=automatic
   return reply(payload)
  if handler.headers.get('Content-Type','').split(';',1)[0].strip().lower()!='application/json'or handler.headers.get('Transfer-Encoding')or handler.headers.get('Content-Encoding'):reject('json_body_required',415)
  lengths=handler.headers.get_all('Content-Length')if hasattr(handler.headers,'get_all')else[handler.headers.get('Content-Length')]
  if len(lengths)!=1 or not isinstance(lengths[0],str)or not lengths[0].isdigit():reject('bounded_length_required',411)
  size=int(lengths[0])
  if not 0<size<=MAX_BYTES:reject('body_bound_rejected',413)
  body=_read_body(handler,size)
  if len(body)!=size:reject('truncated_body')
  data=_decode(body);store=SelectedStore(selected_root)
  action={'consent':store.consent,'snapshot':store.ingest,'revoke':store.revoke}.get(op)
  if action is None:reject('route_rejected',404)
  automatic=(not direct and op=='snapshot' and isinstance(data,dict) and data.get('retain_unseen') is True)
  if automatic:
   from .vitals_refresh import status_metadata
   state=status_metadata(base,who,'cuff' if cuff else 'hc')
   if not state or not isinstance(data.get('export'),dict) or data['export'].get('window_days')!=state['days']:reject('automatic_health_binding_rejected',403)
  result=action(who,data,checked)
  if automatic:
   from .vitals_refresh import accepted
   accepted(base,who,'cuff' if cuff else 'hc',data)
  if direct and op=='snapshot':
   from .monitor_refresh import coordinator
   coordinator.confirm(base,who,data,result,checked)
  return reply(result)
 except Refused as e:return reply({'error_code':e.code},e.status)
 except Exception:return reply({'error_code':'health_request_refused'},400)
 finally:
  if store:store.close()

def _attach_phone_history(handler,display):
 if not enabled():return display
 store=None
 try:
  who=identity(handler);p=root()
  if not p.exists():return display
  now=datetime.now(timezone.utc);phone={'sources':[],'series':[]}
  if (p/'health.sqlite3').exists():
   store=Store(p);phone=store.display(who,now)
  if os.environ.get('BIGGY_SAMSUNG_DIRECT_ENABLED')=='1':
   from .samsung_store import SamsungStore
   direct_path=p/'samsung-direct'
   if direct_path.exists():
    direct_store=SamsungStore(direct_path)
    try:direct=direct_store.display(who,now)
    finally:direct_store.close()
    phone={'sources':phone['sources']+direct['sources'],'series':phone['series']+direct['series']}
  cuff_path=p/'cuff-source-v1'
  if cuff_path.exists():
   cuff_store=None
   try:
    from .cuff_store import CuffStore
    cuff_store=CuffStore(cuff_path);cuff=cuff_store.display(who,now)
    phone={'sources':phone['sources']+cuff['sources'],'series':phone['series']+cuff['series']}
   except Exception:pass # Omit only cuff; preserve previously qualified phone feeds.
   finally:
    if cuff_store:cuff_store.close()
  if not phone['series']:return display
  # Replace only the old unexposed placeholder after actual admitted coverage.
  sources=[s for s in display['sources']if not(s.get('id')=='health_connect'and s.get('state')=='not_exposed'and s.get('reason')=='dashboard_adapter_not_exposed')]
  result={**display,'sources':sources+phone['sources']}
  if any(s['metric']=='blood_pressure'for s in phone['series']):
   result['gaps']=[g for g in display.get('gaps',[])if g!='blood_pressure_adapter_not_exposed']
  history=display.get('history',{'schema':'biggy.health-history.v1','series':[],'window_days':90,'complete':False,'gaps':[]})
  result['history']={**history,'series':list(history['series'])+phone['series'],'gaps':list(history.get('gaps',[]))}
  if any(not s['complete']for s in phone['series']):result['history'].update(complete=False,gaps=result['history']['gaps']+['phone_snapshot_partial'])
  # Phone samples retain phone_current_hr; Oura current_hr is never overwritten.
  return result
 except Exception:return display # Never disclose another/unknown owner's health.
 finally:
  if store:store.close()


def attach_phone_history(handler,display):
 # Keep existing HAL/Oura/phone sources independent of local historical ECG.
 result=_attach_phone_history(handler,display)
 if not enabled():return result
 try:
  from .ecg_store import catalog
  ecg=catalog(root(),identity(handler))
 except Exception:ecg={'state':'unavailable','recordings':[]}
 return {**result,'ecg':ecg}
