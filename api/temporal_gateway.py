"""Read-only Temporal utility mount; called after existing Biggy check_auth."""
import base64,hashlib,http.client,json,re,html,os,subprocess
from urllib.parse import urlsplit,parse_qsl,unquote
from pathlib import Path
PREFIX='/temporal/';ORIGIN='https://smedley.tail061f03.ts.net:8790';HOST_PORT=8790;UPSTREAM_PORT=18833;NAMESPACE='temporal-task-controller';MAX_RESPONSE=16*1024*1024
TASK_ID=r'[A-Za-z0-9][A-Za-z0-9_.-]{0,95}'
CONTROLLER='/Users/rick/Library/Application Support/RickTemporal/standup-2026-11-07'
OWNER_PATH='/temporal/owner-actions'
MONITOR_PATH='/temporal/task-observations'
LABEL_PATH='/temporal/native-table-labels'
LABEL_SCRIPT=Path(__file__).resolve().parents[1]/'static/temporal-native-table-labels.js'
LABEL_SCRIPT_SHA='fef237897fb87d06e553e0a2c1c67a3525a92b52293b3639d8d0d5d7cb976038'
OWNER_PAGE='''<!doctype html><html lang="en" class="dark"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Temporal owner decisions</title>
<link rel="stylesheet" href="/static/style.css"><link rel="stylesheet" href="/static/biggy-brand.css">
<link rel="stylesheet" href="/static/temporal-owner-actions.css?v=20261109-release-1">
<script defer src="/static/biggy-owner-disposition.js?v=20261109-disposition-1"></script>
<script defer src="/static/temporal-owner-actions.js?v=20261110-native-restore-1"></script></head>
<body data-biggy-shell-ready="true" class="temporal-owner-surface"><main id="temporalOwnerDecisions" class="biggy-temporal-owner-decisions">
<h1>Temporal tasks and owner decisions</h1><p id="decisionStatus" role="status" aria-live="polite"></p>
<div id="decisionList"></div>
<section class="temporal-decision-card" aria-labelledby="taskDispositionHeading">
<h2 id="taskDispositionHeading">Task cards</h2>
<label for="temporalCardSelect">Recent tasks</label> <select id="temporalCardSelect"><option value="">Select a task</option></select>
<form id="temporalCardLookup"><label for="temporalCardId">Or enter an exact Temporal task ID</label>
<input id="temporalCardId" required maxlength="96" autocomplete="off" spellcheck="false">
<button class="biggy-settings-session-control" type="submit">Open task card</button></form>
<div id="temporalCardDisposition"></div></section></main></body></html>'''

def owner_reply(h,value,status=200,kind='application/json'):
 data=(json.dumps(value,ensure_ascii=False).encode() if kind=='application/json' else value.encode())
 h.send_response(status);h.send_header('Content-Type',kind);h.send_header('Content-Length',str(len(data)))
 h.send_header('Cache-Control','no-store');h.send_header('X-Frame-Options','SAMEORIGIN')
 h.send_header('X-Content-Type-Options','nosniff')
 h.send_header('Content-Security-Policy',"default-src 'self'; frame-ancestors 'self'; object-src 'none'; form-action 'none'")
 h._skip_default_csp_report_only_once=True;h.end_headers()
 if h.command!='HEAD':h.wfile.write(data)
 return True

def controller_call(action,task=None,body=None,operation=None):
 argv=[CONTROLLER+'/_runtime/.venv/bin/python',CONTROLLER+'/cli.py',action]
 if task:argv.append(task)
 if operation:argv.append(operation)
 child=subprocess.run(argv,input=body,cwd=CONTROLLER,capture_output=True,timeout=7,
                      env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8','PYTHONDONTWRITEBYTECODE':'1'})
 if child.returncode or len(child.stdout)>128*1024:raise ValueError('exact Temporal request unconfirmed')
 return json.loads(child.stdout)

def owner_action(h,parsed):
 from api.auth import get_session_info,parse_cookie,verify_session
 from api.paperclip_attention_notifications import account_scope
 from api.routes import _check_csrf
 path=parsed.path
 if not (path==MONITOR_PATH or path==OWNER_PATH or path.startswith(OWNER_PATH+'/')):return False
 if parsed.query or parsed.scheme or parsed.netloc or not account_scope(h):
  return owner_reply(h,{'error':'Existing Biggy owner account required'},403)
 cookie=parse_cookie(h);info=get_session_info(cookie) if cookie else None
 signed=bool(cookie and info and verify_session(cookie) and info.get('bound_profile') in (None,'biggy'))
 if h.headers.get('Transfer-Encoding'):return owner_reply(h,{'error':'Invalid request framing'},400)
 if h.command in ('GET','HEAD'):
  if h.headers.get('Content-Length','0')!='0':return owner_reply(h,{'error':'Read cannot contain a body'},400)
  if path==OWNER_PATH:return owner_reply(h,OWNER_PAGE,kind='text/html; charset=utf-8')
  try:
   if path==MONITOR_PATH:return owner_reply(h,controller_call('monitor'))
   if path==OWNER_PATH+'/pending':
    result=controller_call('owner-pending');result['canDecide']=signed
    return owner_reply(h,result)
   operation=re.fullmatch(re.escape(OWNER_PATH)+r'/card/('+TASK_ID+r')/operations/([0-9a-f-]{36})',path)
   if operation:
    value=controller_call('owner-card-operation',operation.group(1),operation=operation.group(2))
    return owner_reply(h,value if value else {'error':'Original disposition not observed'},200 if value else 404)
   card=re.fullmatch(re.escape(OWNER_PATH)+r'/card/('+TASK_ID+r')',path)
   if card:
    value=controller_call('owner-card',card.group(1))
    return owner_reply(h,{**value,'canWrite':signed} if value else {'error':'Task not found'},200 if value else 404)
   match=re.fullmatch(re.escape(OWNER_PATH)+r'/proposal/('+TASK_ID+r')',path)
   if match:
    value=controller_call('owner-proposal',match.group(1))
    return owner_reply(h,value if value is not None else {'error':'Proposal not found'},200 if value else 404)
  except (OSError,ValueError,subprocess.SubprocessError):
   return owner_reply(h,{'error':'Temporal source unavailable'},503)
  return owner_reply(h,{'error':'Unknown Temporal owner route'},404)
 disposition=path==OWNER_PATH+'/disposition'
 if h.command!='POST' or (path!=OWNER_PATH+'/decide' and not disposition):
  return owner_reply(h,{'error':'Only the exact owner action routes accept POST'},405)
 if not signed or h.headers.get('Origin')!=ORIGIN or not _check_csrf(h):
  return owner_reply(h,{'error':'Signed Biggy owner session and CSRF verification required'},403)
 length=h.headers.get('Content-Length','')
 if not re.fullmatch(r'[1-9][0-9]{0,3}',length) or int(length)>4096:
  return owner_reply(h,{'error':'Invalid decision body size'},400)
 try:
  body=h.rfile.read(int(length));value=json.loads(body)
  if disposition:
   if (not isinstance(value,dict) or set(value)!={'taskId','revision','operationId','action','reason'} or
       not isinstance(value['taskId'],str) or not re.fullmatch(TASK_ID,value['taskId'])):
    return owner_reply(h,{'error':'Exact task and disposition fields required'},400)
   result=controller_call('owner-disposition',body=body)
   if result.get('outcome')=='rejected':return owner_reply(h,result,409)
   return owner_reply(h,{**result,'canWrite':True})
  if (not isinstance(value,dict) or set(value)!={'task_id','proposal_sha256','decision'} or
      not isinstance(value['task_id'],str) or not re.fullmatch(TASK_ID,value['task_id']) or
      not isinstance(value['proposal_sha256'],str) or not re.fullmatch(r'[0-9a-f]{64}',value['proposal_sha256']) or
      value['decision'] not in ('approve','reject','cancel')):
   return owner_reply(h,{'error':'Exact task, proposal and decision required'},400)
  return owner_reply(h,controller_call('owner-decide',body=body))
 except (OSError,ValueError,subprocess.SubprocessError):
  message=('Disposition unconfirmed. Read the exact card before further action.' if disposition else
           'Decision unconfirmed. Read the original proposal before further action.')
  return owner_reply(h,{'error':message},409)

def reply(h,status,message):
 h.close_connection=True;b=json.dumps({'error':message}).encode();h.send_response(status);h.send_header('Content-Type','application/json');h.send_header('Cache-Control','no-store');h.send_header('Connection','close');h.send_header('Content-Length',str(len(b)));h.end_headers()
 if h.command!='HEAD':h.wfile.write(b)
 return True

# Explicit read endpoints from installed UI API registry and Temporal service GET contracts.
READ_COLLECTIONS=('search-attributes','workflows','workflow-count','worker-count','workers','worker-task-reachability','schedules','schedule-count','batch-operations','archived-workflows','worker-deployments','activities','activity-count','nexus-operations','nexus-operation-count')
FRONTEND_READ_ROUTES=['/namespaces', '/namespaces/temporal\\-task\\-controller', '/namespaces/temporal\\-task\\-controller/activities', '/namespaces/temporal\\-task\\-controller/activities/[^/]+/[^/]+', '/namespaces/temporal\\-task\\-controller/activities/[^/]+/[^/]+/details', '/namespaces/temporal\\-task\\-controller/activities/[^/]+/[^/]+/metadata', '/namespaces/temporal\\-task\\-controller/activities/[^/]+/[^/]+/search\\-attributes', '/namespaces/temporal\\-task\\-controller/activities/[^/]+/[^/]+/workers', '/namespaces/temporal\\-task\\-controller/agents', '/namespaces/temporal\\-task\\-controller/archival', '/namespaces/temporal\\-task\\-controller/archival/[^/]+/[^/]+/history', '/namespaces/temporal\\-task\\-controller/batch\\-operations', '/namespaces/temporal\\-task\\-controller/batch\\-operations/[^/]+', '/namespaces/temporal\\-task\\-controller/catalog', '/namespaces/temporal\\-task\\-controller/catalog/[^/]+', '/namespaces/temporal\\-task\\-controller/nexus\\-operations', '/namespaces/temporal\\-task\\-controller/nexus\\-operations/[^/]+/[^/]+', '/namespaces/temporal\\-task\\-controller/nexus\\-operations/[^/]+/[^/]+/details', '/namespaces/temporal\\-task\\-controller/nexus\\-operations/[^/]+/[^/]+/metadata', '/namespaces/temporal\\-task\\-controller/nexus\\-operations/[^/]+/[^/]+/search\\-attributes', '/namespaces/temporal\\-task\\-controller/schedules', '/namespaces/temporal\\-task\\-controller/schedules/[^/]+', '/namespaces/temporal\\-task\\-controller/task\\-queues', '/namespaces/temporal\\-task\\-controller/task\\-queues/[^/]+', '/namespaces/temporal\\-task\\-controller/worker\\-deployments', '/namespaces/temporal\\-task\\-controller/worker\\-deployments/[^/]+', '/namespaces/temporal\\-task\\-controller/workers', '/namespaces/temporal\\-task\\-controller/workers/deployments', '/namespaces/temporal\\-task\\-controller/workers/deployments/[^/]+', '/namespaces/temporal\\-task\\-controller/workers/[^/]+', '/namespaces/temporal\\-task\\-controller/workflows', '/namespaces/temporal\\-task\\-controller/workflows/[^/]+', '/namespaces/temporal\\-task\\-controller/workflows/[^/]+/[^/]+', '/namespaces/temporal\\-task\\-controller/workflows/[^/]+/[^/]+/call\\-stack', '/namespaces/temporal\\-task\\-controller/workflows/[^/]+/[^/]+/history\\.json', '/namespaces/temporal\\-task\\-controller/workflows/[^/]+/[^/]+/history', '/namespaces/temporal\\-task\\-controller/workflows/[^/]+/[^/]+/history/compact', '/namespaces/temporal\\-task\\-controller/workflows/[^/]+/[^/]+/history/events/[^/]+', '/namespaces/temporal\\-task\\-controller/workflows/[^/]+/[^/]+/history/feed', '/namespaces/temporal\\-task\\-controller/workflows/[^/]+/[^/]+/history/json', '/namespaces/temporal\\-task\\-controller/workflows/[^/]+/[^/]+/memo', '/namespaces/temporal\\-task\\-controller/workflows/[^/]+/[^/]+/metadata', '/namespaces/temporal\\-task\\-controller/workflows/[^/]+/[^/]+/nexus\\-links', '/namespaces/temporal\\-task\\-controller/workflows/[^/]+/[^/]+/pending\\-activities', '/namespaces/temporal\\-task\\-controller/workflows/[^/]+/[^/]+/query', '/namespaces/temporal\\-task\\-controller/workflows/[^/]+/[^/]+/relationships', '/namespaces/temporal\\-task\\-controller/workflows/[^/]+/[^/]+/search\\-attributes', '/namespaces/temporal\\-task\\-controller/workflows/[^/]+/[^/]+/stack\\-trace', '/namespaces/temporal\\-task\\-controller/workflows/[^/]+/[^/]+/timeline', '/namespaces/temporal\\-task\\-controller/workflows/[^/]+/[^/]+/user\\-metadata', '/namespaces/temporal\\-task\\-controller/workflows/[^/]+/[^/]+/workers', '/nexus', '/nexus/[^/]+', '/select\\-namespace']
ID=r'[A-Za-z0-9_.:@+-]+'
def allowed(path):
 if path in ('/','/api/v1/settings','/api/v1/namespaces','/api/v1/cluster-info','/api/v1/system-info','/api/v1/nexus/endpoints'):return True
 if re.fullmatch(r'/api/v1/nexus/endpoints/'+ID,path):return True
 if re.fullmatch(r'/_app/(?:immutable/)?[A-Za-z0-9_./-]+\.(?:js|css|json|woff2?|svg|png|ico)',path):return True
 ns='/api/v1/namespaces/'+NAMESPACE
 if path==ns or path in tuple(ns+'/'+x for x in READ_COLLECTIONS):return True
 for suffix in (r'/workers/describe/'+ID,r'/task-queues/'+ID+r'(?:/(?:worker-build-id-compatibility|worker-versioning-rules))?',r'/(?:schedules|batch-operations|worker-deployments|activities|nexus-operations)/'+ID,r'/worker-deployment-versions/'+ID+r'(?:/'+ID+r')?',r'/workflows/'+ID+r'(?:/(?:history|history-reverse)|/run/[a-fA-F0-9-]+/history.json)?'):
  if re.fullmatch(re.escape(ns)+suffix,path):return True
 return any(re.fullmatch(pattern+'/?',path) for pattern in FRONTEND_READ_ROUTES)

def adapt_html(data):
 text=data.decode('utf-8');scripts=re.findall(r'<script>([\s\S]*?)</script>',text)
 if len(scripts)!=1 or len(re.findall(r'base: ""',scripts[0]))!=1:raise ValueError('Unrecognized Temporal bootstrap')
 old=scripts[0];oldhash=base64.b64encode(hashlib.sha256(old.encode()).digest()).decode()
 if "'sha256-"+oldhash+"'" not in text:raise ValueError('Unrecognized Temporal script CSP')
 new=old.replace('base: ""','base: "/temporal"').replace('import("/_app/','import("/temporal/_app/')
 try:label=LABEL_SCRIPT.read_bytes()
 except OSError:label=b''
 if len(label)<=12000 and hashlib.sha256(label).hexdigest()==LABEL_SCRIPT_SHA and b'</script' not in label.lower():
  new+='\n{\n'+label.decode()+'\n}\n'
 newhash=base64.b64encode(hashlib.sha256(new.encode()).digest()).decode();text=text.replace(old,new).replace("'sha256-"+oldhash+"'","'sha256-"+newhash+"'")
 text=text.replace('href="/_app/','href="/temporal/_app/')
 return text.encode()

def native_labels(h,parsed):
 from api.paperclip_attention_notifications import account_scope
 if not account_scope(h):return owner_reply(h,{'error':'Existing Biggy owner account required'},403)
 if h.command not in ('GET','HEAD'):return owner_reply(h,{'error':'Native labels are read-only'},405)
 if (parsed.scheme or parsed.netloc or h.headers.get('Transfer-Encoding') or
     h.headers.get('Content-Length','0')!='0' or len(parsed.query)>3200):
  return owner_reply(h,{'error':'Invalid native label read'},400)
 try:
  fields=parse_qsl(parsed.query,strict_parsing=True,max_num_fields=32)
  ids=[value for _,value in fields]
  if not fields or any(key!='workflow' or not re.fullmatch(r'durable-task-[0-9a-f]{64}',value)
                       for key,value in fields) or len(set(ids))!=len(ids):
   raise ValueError('exact workflow IDs required')
 except ValueError:
  return owner_reply(h,{'error':'Exact native workflow IDs required'},400)
 try:return owner_reply(h,controller_call('native-table-labels',body=json.dumps(ids).encode()))
 except (OSError,ValueError,subprocess.SubprocessError):
  return owner_reply(h,{'error':'Native workflow labels unavailable'},503)

def unsupported(h,path):
 # 403 means authentication failure to the native UI. Capability restrictions are 501.
 if path.startswith('/api/'):
  return reply(h,501,'This operation is unavailable in the read-only Biggy Temporal dashboard')
 message='This view is unavailable in the read-only dashboard. Use Back to Workflows or Close · Back to Biggy.'
 data=('<!doctype html><html><head><meta charset="utf-8"><title>Temporal view unavailable</title></head><body style="background:#111;color:#ddd;font:16px system-ui;padding:32px"><h1>Temporal view unavailable</h1><p>'+html.escape(message)+'</p><a style="color:#9af" href="/temporal/namespaces/'+NAMESPACE+'/workflows">Back to Workflows</a></body></html>').encode()
 h.send_response(501);h.send_header('Content-Type','text/html; charset=utf-8');h.send_header('Cache-Control','no-store');h.send_header('Content-Length',str(len(data)));h.send_header('X-Frame-Options','SAMEORIGIN');h.send_header('Content-Security-Policy',"default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'self'");h._skip_default_csp_report_only_once=True;h.end_headers()
 if h.command!='HEAD':h.wfile.write(data)
 return True

# SOL11 finite source gate. No app dependency import until all five disk pins qualify.
_BRAIN_CONTROL=Path('/Users/rick/Library/Application Support/RickTemporal/brain-source-SOL11')
_BRAIN_TOKEN=None

def _brain_gated(h,parsed,*,control=None,web=None):
 import fcntl,os,stat,hashlib
 global _BRAIN_TOKEN
 control=_BRAIN_CONTROL if control is None else Path(control)
 web=Path(__file__).absolute().parents[1] if web is None else Path(web)
 fd=None
 def need(ok):
  if not ok:raise ValueError('source gate refused')
 def clean(path,directory=False):
  need(path.is_absolute())
  for q in [path,*path.parents]:need(not q.is_symlink())
  st=path.lstat();need(st.st_uid==os.getuid())
  if directory:need(stat.S_ISDIR(st.st_mode)and stat.S_IMODE(st.st_mode)==0o700)
  return st
 def read(path,limit=32768):
  clean(path);f=os.open(path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
  try:
   a=os.fstat(f);need(stat.S_ISREG(a.st_mode)and a.st_nlink==1 and a.st_uid==os.getuid()and not a.st_mode&0o022 and a.st_size<=limit)
   raw=os.read(f,limit+1);z=path.lstat();need(len(raw)<=limit and(a.st_dev,a.st_ino,a.st_size,a.st_mtime_ns,a.st_ctime_ns)==(z.st_dev,z.st_ino,z.st_size,z.st_mtime_ns,z.st_ctime_ns));return raw,a
  finally:os.close(f)
 try:
  clean(control,True);clean(control/'audit',True)
  lock=control/'bundle.lock';identity=json.loads(read(control/'lock-identity.json')[0]);_,st=read(lock,0)
  need(stat.S_IMODE(st.st_mode)==0o600 and(st.st_dev,st.st_ino)==(identity['dev'],identity['ino']))
  fd=os.open(lock,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK);now=os.fstat(fd);need((now.st_dev,now.st_ino)==(st.st_dev,st.st_ino));fcntl.flock(fd,fcntl.LOCK_SH|fcntl.LOCK_NB);fresh=lock.lstat();need((fresh.st_dev,fresh.st_ino)==(st.st_dev,st.st_ino))
  gate_raw,gst=read(control/'gate.json');need(stat.S_IMODE(gst.st_mode)==0o600);gate=json.loads(gate_raw)
  need(gate['state']=='complete'and gate['task_id']=='BIGGY-BRAIN-DISABLED-PLACEMENT-20261115-SOL-13'and gate['spec_sha256']=='555bdb37ff53d744de30b2ef71f69bbd7533020988bee092c9f37338c40904b9')
  names={'api/temporal_gateway.py','api/brain_artifacts.py','api/brain_observer.py','api/brain-observer-pins.json','static/brain-artifact-adapter.js'}
  need(set(gate['files'])==names and gate['source_bundle_sha256']==hashlib.sha256(json.dumps(gate['plan'],sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest())
  need(gate['plan']['task_id']==gate['task_id']and gate['plan']['spec_sha256']==gate['spec_sha256']and set(gate['plan']['files'])==names)
  ops=json.loads(read(control/'operations.json',262144)[0]);op=ops[gate['operation_id']]
  need(op['state']=='completed'and op['binding']==gate['binding']and op['mode']in ['install','resume'])
  production_mapping=False
  activation=control/'activation-SOL15.json'
  if activation.exists():
   activation_raw,ast=read(activation);need(stat.S_IMODE(ast.st_mode)==0o600);a=json.loads(activation_raw)
   need(set(a)=={'schema','task_id','spec_sha256','base_gate_sha256','base_operation_id','mapping','enabled','files','source_bundle_sha256','activation_id'})
   need(a['schema']=='biggy.brain.activation.v1'and a['task_id']=='BIGGY-BRAIN-OPERATIONAL-20261115-SOL-15'and a['spec_sha256']=='42542aa7e6e6b4193b5c26170cb991e830eedbb8180ee81d2faa1309830c11ad')
   need(a['enabled']is True and a['mapping']=='tasks_artifact_evidence_v1'and a['base_gate_sha256']==hashlib.sha256(gate_raw).hexdigest()and a['base_operation_id']==gate['operation_id'])
   import uuid
   need(str(uuid.UUID(a['activation_id']))==a['activation_id'])
   need(set(a['files'])==names|{'static/biggy-pets.js'})
   need(a['source_bundle_sha256']==hashlib.sha256(json.dumps(a['files'],sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest())
   for rel,hsh in a['files'].items():
    raw,meta=read(web/rel,262144);need(stat.S_IMODE(meta.st_mode)==0o644 and hashlib.sha256(raw).hexdigest()==hsh)
   activation_op=json.loads(read(control/('activation-SOL15-'+a['activation_id']+'.json'))[0])
   need(activation_op['state']=='completed'and activation_op['activation_sha256']==hashlib.sha256(activation_raw).hexdigest()and activation_op['source_bundle_sha256']==a['source_bundle_sha256'])
   token=hashlib.sha256(activation_raw).hexdigest();production_mapping=True
  else:
   for rel in names:
    raw,meta=read(web/rel,262144);need(stat.S_IMODE(meta.st_mode)==gate['plan']['files'][rel]['mode']and hashlib.sha256(raw).hexdigest()==gate['files'][rel]==gate['plan']['files'][rel]['after'])
   need(gate['enablement']=='enabled-source');token=hashlib.sha256(gate_raw).hexdigest()
  from api import brain_artifacts
  if _BRAIN_TOKEN is None:
   brain_artifacts.trusted_bootstrap(enabled=True,audit_dir=control/'audit',production_mapping=production_mapping);_BRAIN_TOKEN=token
  need(_BRAIN_TOKEN==token) # A changed complete contract requires a separately reviewed reload.
  return brain_artifacts.CONNECTOR.serve(h,parsed)
 except (OSError,ValueError,KeyError,TypeError,ImportError):
  return owner_reply(h,{'schema':'biggy.brain.artifact-refusal.v1','artifact_verified':False,'error':'Artifact source disabled or incomplete','publish':False},403)
 finally:
  if fd is not None:os.close(fd)

def handle(h,parsed):
 if not parsed.path.startswith(PREFIX):return False
 from api.auth import is_auth_enabled
 from api.profiles import get_active_profile_name
 if not is_auth_enabled() or get_active_profile_name()!='biggy' or h.headers.get('Host')!=urlsplit(ORIGIN).netloc or h.server.server_port!=HOST_PORT:return reply(h,403,'Temporal is unavailable for this host/profile')
 if h.headers.get('Origin') not in (None,ORIGIN):return reply(h,403,'Temporal origin rejected')
 if parsed.path=='/temporal/brain-artifacts':
  return _brain_gated(h,parsed)
 if owner_action(h,parsed):return True
 if parsed.path==LABEL_PATH:return native_labels(h,parsed)
 if h.command not in ('GET','HEAD'):return reply(h,405,'Temporal utility is read-only')
 if h.headers.get('Transfer-Encoding') or h.headers.get('Content-Length','0')!='0':return reply(h,400,'Temporal read requests cannot contain a body')
 if parsed.scheme or parsed.netloc or '//' in parsed.path:return reply(h,400,'Invalid Temporal path')
 try:segments=[unquote(segment,errors='strict') for segment in parsed.path.split('/')]
 except UnicodeError:return reply(h,400,'Invalid Temporal path')
 if any(segment in ('.','..') or any(c in segment for c in ('/','\\','%')) or any(ord(c)<32 or ord(c)==127 for c in segment) for segment in segments):return reply(h,400,'Invalid Temporal path')
 path='/'.join(segments)[len(PREFIX)-1:]
 upstream_path=parsed.path[len(PREFIX)-1:]
 if not allowed(path):return unsupported(h,path)
 if len(parsed.query)>16000 or any(ord(x)<32 for x in parsed.query):return reply(h,400,'Invalid Temporal query')
 # Query keys are data only, never a backend address. GET is the only upstream method.
 connection=http.client.HTTPConnection('127.0.0.1',UPSTREAM_PORT,timeout=12)
 response_started=False
 try:
  connection.request('GET',upstream_path+('?' + parsed.query if parsed.query else ''),headers={'Host':f'127.0.0.1:{UPSTREAM_PORT}','Accept':h.headers.get('Accept','*/*'),'Accept-Encoding':'identity'})
  response=connection.getresponse();data=response.read(MAX_RESPONSE+1)
  if len(data)>MAX_RESPONSE:return reply(h,502,'Temporal response exceeds limit')
  if 300<=response.status<400:return reply(h,502,'Temporal redirect not forwarded')
  content=response.getheader('Content-Type','application/octet-stream')
  if response.status==200 and content.startswith('text/html'):data=adapt_html(data)
  elif response.status==200 and path=='/api/v1/settings':
   settings=json.loads(data);settings.update({'DefaultNamespace':NAMESPACE,'DisableWriteActions':True,'DisableNewsFetch':True,'NotifyOnNewVersion':False})
   for key in ('WorkflowTerminateDisabled','WorkflowCancelDisabled','WorkflowSignalDisabled','WorkflowUpdateDisabled','WorkflowResetDisabled','WorkflowPauseDisabled','BatchActionsDisabled','StartWorkflowDisabled','ActivityCommandsDisabled'):settings[key]=True
   data=json.dumps(settings).encode()
  elif response.status==200 and path=='/api/v1/namespaces':
   payload=json.loads(data);payload['namespaces']=[x for x in payload.get('namespaces',[]) if x.get('namespaceInfo',{}).get('name')==NAMESPACE];data=json.dumps(payload).encode()
  response_started=True
  h.send_response(response.status);h.send_header('Content-Type',content);h.send_header('Cache-Control','no-store');h.send_header('X-Content-Type-Options','nosniff');h.send_header('X-Frame-Options','SAMEORIGIN');h.send_header('Content-Security-Policy',"frame-src 'self'; frame-ancestors 'self'; object-src 'none'");h._skip_default_csp_report_only_once=True;h.send_header('Content-Length',str(len(data)));h.end_headers()
  if h.command!='HEAD':h.wfile.write(data)
  return True
 except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):
  if response_started:
   h.close_connection=True
   return True
  return reply(h,503,'Temporal dashboard unavailable; return to Biggy and retry')
 except (OSError,http.client.HTTPException,ValueError,UnicodeError):
  if response_started:
   h.close_connection=True
   return True
  return reply(h,503,'Temporal dashboard unavailable; return to Biggy and retry')
 finally:connection.close()
