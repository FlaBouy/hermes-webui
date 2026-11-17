"""Opt-in browser Library receivers on the existing authenticated WebUI only.
No listener, session creation, device transport, provider stream or credentials.
"""
from dataclasses import dataclass
from functools import wraps
from pathlib import Path
from urllib.parse import urlencode,urlsplit
import hashlib,json,os,re,secrets,sqlite3,threading,time
from contextvars import ContextVar
_READ_DEADLINE=ContextVar('receiver_metadata_deadline',default=None)

INSTANCE='smedley-navidrome-v1'
TTL=30
ID=re.compile(r'[A-Za-z0-9_-]{1,128}')
class Denied(ValueError):pass

def digest(v):return hashlib.sha256(json.dumps(v,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
def locked(fn):
 @wraps(fn)
 def call(self,*a,**k):
  with self.lock:return fn(self,*a,**k)
 return call
@dataclass(frozen=True)
class Context:
 principal:str
 session:str
 origin:str
 authorized:object

def context(handler,auth=None,profile=None):
 if auth is None:
  from api import auth
 if profile is None:
  from api.profiles import get_active_profile_name
  profile=get_active_profile_name()
 if not auth.is_auth_enabled() or not isinstance(profile,str) or not profile:raise Denied('Existing owner sign-in required')
 cookie=auth.parse_cookie(handler);info=auth.get_session_info(cookie) if cookie else None
 if not info or not info.get('token') or (info.get('bound_profile') and info['bound_profile']!=profile):raise Denied('Existing authenticated profile-bound session required')
 kind=info.get('auth_type')
 if kind=='trusted' and info.get('username'):owner=['trusted',info['username'],profile]
 elif kind in {None,'password'}:owner=['existing-password-owner',info.get('username') or 'single-owner-password',profile]
 else:raise Denied('Owner session type unavailable')
 raw=handler.headers.get('X-Biggy-Document-Origin','');u=urlsplit(raw)
 if u.scheme not in {'http','https'} or u.netloc!=handler.headers.get('Host') or u.path or u.query or u.fragment or u.username is not None or u.password is not None:raise Denied('Same document origin required')
 principal=digest(owner);session=digest([info['token'],profile])
 def valid():
  fresh=auth.get_session_info(cookie)
  return bool(fresh and fresh.get('token')==info['token'] and fresh.get('auth_type')==kind and fresh.get('username')==info.get('username') and (not fresh.get('bound_profile') or fresh['bound_profile']==profile))
 return Context(principal,session,raw,valid)

class Receivers:
 def __init__(self,path,resolver,clock=time.time):
  self.clock=clock;self.resolver=resolver;self.lock=threading.RLock();self.receivers={};self.checks={}
  path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
  if path.exists():
   if path.is_symlink() or path.stat().st_mode&0o077:raise Denied('Private receipt storage required')
  else:
   fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.close(fd)
  self.db=sqlite3.connect(path,isolation_level=None,check_same_thread=False);self.db.execute('PRAGMA synchronous=FULL')
  self.db.executescript('CREATE TABLE IF NOT EXISTS operations(session TEXT,op TEXT,hash TEXT,result TEXT,PRIMARY KEY(session,op)); CREATE TABLE IF NOT EXISTS deliveries(id TEXT PRIMARY KEY,receiver TEXT,epoch TEXT,event TEXT,status TEXT,sender TEXT,operation TEXT);')
 def close(self):self.db.close()
 def alive(self,ctx):
  if not ctx.authorized():raise Denied('Owner session expired; no automatic reconnect or arm')
 def rid(self,ctx,tab):
  if not isinstance(tab,str) or not ID.fullmatch(tab):raise Denied('Current tab identifier required')
  return digest([ctx.session,tab])
 def prune(self):
  for key,r in list(self.receivers.items()):
   if not 0<=self.clock()-r['at']<=TTL or not r['context'].authorized():self.receivers.pop(key)
 def scope(self,ctx,key,epoch):
  self.alive(ctx);self.prune();r=self.receivers.get(key)
  if not r or r['epoch']!=epoch or r['principal']!=ctx.principal or r['origin']!=ctx.origin:raise Denied('Output disconnected, expired or outside owner/Library origin')
  return r
 def own(self,ctx,body):
  r=self.scope(ctx,self.rid(ctx,body['tab_id']),body['epoch'])
  if r['session']!=ctx.session:raise Denied('Receiving session mismatch')
  return r
 def source_plan(self,actor,selection,mode):
  token=_READ_DEADLINE.set(time.monotonic()+5)
  try:return self.resolver.resolve(actor,selection,mode)
  finally:_READ_DEADLINE.reset(token)
 def terminal(self,op,status):
  row=self.db.execute('SELECT sender,operation FROM deliveries WHERE id=?',(op,)).fetchone()
  result={'status':status,'delivery_id':op,'retry':False,'audible_verified':False}
  self.db.execute('BEGIN IMMEDIATE')
  try:
   self.db.execute('UPDATE deliveries SET status=? WHERE id=?',(status,op))
   self.db.execute('UPDATE operations SET result=? WHERE session=? AND op=?',(json.dumps(result),row[0],row[1]));self.db.execute('COMMIT')
  except BaseException:
   if self.db.in_transaction:self.db.execute('ROLLBACK')
   raise
 def public(self,r):
  return {k:r[k] for k in ['id','epoch','name','queue_revision','state_revision','media_state','current_index','current_track_id']}|{'delivery_state':(self.db.execute('SELECT status FROM deliveries WHERE id=?',(r['outstanding'],)).fetchone() or ['unknown'])[0] if r['outstanding'] else 'none','availability':'armed','expires_in_seconds':max(0,TTL-(self.clock()-r['at'])),'library_instance':INSTANCE,'queue':[{'track_id':e['track_id'],'title':e['title'],'artist':e['artist']} for e in r['queue']],'playback_policy':'Explicit single-track Play; queue edits never start playback','audible_verified':False}
 @locked
 def arm(self,ctx,b):
  self.alive(ctx)
  if set(b)!={'tab_id','name','library_instance','local_arm','media_ready'} or b['local_arm'] is not True or b['media_ready'] is not True or b['library_instance']!=INSTANCE:raise Denied('Explicit local arm and same Library required')
  name=b['name']
  if not isinstance(name,str) or not re.fullmatch(r'[\w .()_-]{1,40}',name,re.UNICODE) or not name.strip():raise Denied('Use a short name with letters, numbers, spaces or .()_-')
  self.prune();key=self.rid(ctx,b['tab_id']);old=self.receivers.get(key)
  if old:raise Denied('Already armed; disconnect before rearming')
  self.prune()
  if len(self.receivers)>=32:raise Denied('Receiver limit reached')
  r={'id':key,'epoch':secrets.token_hex(16),'name':name.strip()+' · '+key[:6],'principal':ctx.principal,'session':ctx.session,'origin':ctx.origin,'context':ctx,'at':self.clock(),'queue':[],'queue_revision':0,'state_revision':0,'media_state':'idle','current_index':None,'current_track_id':None,'outstanding':None}
  self.receivers[key]=r;return self.public(r)
 @locked
 def list(self,ctx):
  self.alive(ctx);self.prune();return {'library_instance':INSTANCE,'outputs':[self.public(r) for r in self.receivers.values() if r['principal']==ctx.principal and r['origin']==ctx.origin]}
 @locked
 def heartbeat(self,ctx,b):
  if set(b)!={'tab_id','epoch'}:raise Denied('Strict heartbeat required')
  r=self.own(ctx,b);r['at']=self.clock();return self.public(r)
 @locked
 def disconnect(self,ctx,b):
  if set(b)!={'tab_id','epoch'}:raise Denied('Strict disconnect required')
  r=self.own(ctx,b);self.receivers.pop(r['id']);return {'status':'disconnected','audible_verified':False}
 def duplicate(self,ctx,op,b):
  if not isinstance(op,str) or not ID.fullmatch(op):raise Denied('Operation ID required')
  h=digest(b);old=self.db.execute('SELECT hash,result FROM operations WHERE session=? AND op=?',(ctx.session,op)).fetchone()
  if old:
   if old[0]!=h:raise Denied('Operation reused with different inputs')
   return h,{**json.loads(old[1]),'duplicate':True}
  return h,None
 @locked
 def queue(self,ctx,b):
  if set(b)!={'receiver_id','epoch','expected_queue_revision','operation_id','selection','mode'} or b['mode'] not in {'append','replace'}:raise Denied('Explicit append/replace queue intent required')
  r=self.scope(ctx,b['receiver_id'],b['epoch']);h,old=self.duplicate(ctx,b['operation_id'],b)
  if old:return old
  if type(b['expected_queue_revision']) is not int or b['expected_queue_revision']!=r['queue_revision']:raise Denied('Queue changed; refresh before editing')
  plan=self.source_plan(ctx.session,b['selection'],b['mode'])
  self.scope(ctx,r['id'],r['epoch'])
  entries=plan['entries'];queue=(r['queue']+entries) if b['mode']=='append' else entries
  if len(queue)>100:raise Denied('Queue exceeds 100 tracks; no partial edit')
  result={'status':'queue_prepared','queue_revision':r['queue_revision']+1,'playback_started':False,'audible_verified':False}
  self.db.execute('INSERT INTO operations VALUES(?,?,?,?)',(ctx.session,b['operation_id'],h,json.dumps(result)))
  r['queue']=queue;r['queue_revision']+=1
  if b['mode']=='replace':r['current_index']=None
  return result
 @locked
 def command(self,ctx,b):
  if set(b)!={'receiver_id','epoch','expected_queue_revision','expected_state_revision','operation_id','action','index','explicit_intent'} or b['explicit_intent'] is not True or b['action'] not in {'play_track','pause','stop'}:raise Denied('Explicit typed playback intent required')
  r=self.scope(ctx,b['receiver_id'],b['epoch']);h,old=self.duplicate(ctx,b['operation_id'],b)
  if old:return old
  if type(b['expected_state_revision']) is not int or type(b['expected_queue_revision']) is not int or b['expected_queue_revision']!=r['queue_revision'] or b['expected_state_revision']!=r['state_revision']:raise Denied('Output/queue changed; refresh before playback')
  if r['outstanding']:raise Denied('Output has unresolved delivery; inspect before another command')
  entry=None
  if b['action']=='play_track':
   if type(b['index']) is not int or not 0<=b['index']<len(r['queue']):raise Denied('Choose one exact queued track')
   entry=r['queue'][b['index']]
  elif b['index'] is not None:raise Denied('Transport action has no track index')
  def check():
   if not ctx.authorized():raise Denied('Sending owner session expired')
   if entry:
    fresh=self.source_plan(ctx.session,{'kind':'tracks','ids':[entry['track_id']]},'replace')['entries'][0]
    keys=['track_id','title','artist','album','album_id','declared_content_type','duration_seconds','disc','track']
    if any(fresh[k]!=entry[k] for k in keys):raise Denied('Library source changed; rebuild queue')
   self.scope(ctx,r['id'],r['epoch'])
  check()
  op=secrets.token_hex(16);event={'delivery_id':op,'receiver_id':r['id'],'epoch':r['epoch'],'action':b['action'],'track_id':entry['track_id'] if entry else None,'declared_content_type':entry['declared_content_type'] if entry else None,'library_instance':INSTANCE,'origin':ctx.origin,'expected_state_revision':r['state_revision'],'expected_queue_revision':r['queue_revision'],'index':b['index'],'deadline':self.clock()+6}
  result={'status':'prepared','delivery_id':op,'retry':False,'audible_verified':False}
  self.db.execute('BEGIN IMMEDIATE')
  try:
   self.db.execute('INSERT INTO operations VALUES(?,?,?,?)',(ctx.session,b['operation_id'],h,json.dumps(result)))
   self.db.execute('INSERT INTO deliveries VALUES(?,?,?,?,?,?,?)',(op,r['id'],r['epoch'],json.dumps(event),'prepared',ctx.session,b['operation_id']));self.db.execute('COMMIT')
  except BaseException:
   if self.db.in_transaction:self.db.execute('ROLLBACK')
   raise
  self.checks[op]=check;r['outstanding']=op;return result
 @locked
 def claim(self,ctx,b):
  if set(b)!={'tab_id','epoch'}:raise Denied('Strict receiving-tab claim required')
  r=self.own(ctx,b);op=r['outstanding']
  if not op:return {'event':None}
  row=self.db.execute('SELECT event,status FROM deliveries WHERE id=?',(op,)).fetchone()
  if not row or row[1]!='prepared':return {'event':None}
  event=json.loads(row[0])
  try:
   if self.clock()>event['deadline'] or event['expected_queue_revision']!=r['queue_revision'] or event['expected_state_revision']!=r['state_revision']:raise Denied('Delivery expired or queue/state changed')
   self.checks[op]()
   if self.clock()>event['deadline']:raise Denied('Delivery expired during source revalidation')
  except Exception:
   self.terminal(op,'not_sent');r['outstanding']=None;return {'event':None,'status':'not_sent'}
  # Commit uncertainty before returning bytes. Never claim again after loss/reconnect.
  self.terminal(op,'delivery_unknown');event['valid_for_ms']=max(0,int((event['deadline']-self.clock())*1000));return {'event':event}
 @locked
 def observe(self,ctx,b):
  if set(b)!={'tab_id','epoch','expected_state_revision','state'} or b['state'] not in {'ended','paused_local','error_unknown'}:raise Denied('Typed local media observation required')
  r=self.own(ctx,b)
  if type(b['expected_state_revision']) is not int or b['expected_state_revision']!=r['state_revision']:raise Denied('Observation revision changed')
  if r['outstanding']:
   row=self.db.execute('SELECT status FROM deliveries WHERE id=?',(r['outstanding'],)).fetchone()
   if not row or row[0]!='prepared':raise Denied('Delivery receipt unresolved')
   self.terminal(r['outstanding'],'not_sent');r['outstanding']=None
  r['media_state']=b['state'];r['state_revision']+=1;return self.public(r)
 @locked
 def receipt(self,ctx,b):
  if set(b)!={'tab_id','epoch','delivery_id','status'} or b['status'] not in {'browser_playing','paused','stopped','blocked_autoplay','not_sent_state_changed','not_sent_incompatible_format','error_unknown'}:raise Denied('Typed receiving-tab receipt required')
  r=self.own(ctx,b)
  if b['delivery_id']!=r['outstanding']:raise Denied('Receipt does not match outstanding delivery')
  row=self.db.execute('SELECT event,status FROM deliveries WHERE id=?',(b['delivery_id'],)).fetchone()
  if not row or row[1]!='delivery_unknown':raise Denied('Delivery not outstanding')
  event=json.loads(row[0]);expected={'play_track':{'browser_playing','blocked_autoplay','not_sent_state_changed','not_sent_incompatible_format','error_unknown'},'pause':{'paused','not_sent_state_changed','error_unknown'},'stop':{'stopped','not_sent_state_changed','error_unknown'}}
  if b['status'] not in expected[event['action']]:raise Denied('Receipt/action mismatch')
  self.terminal(b['delivery_id'],b['status'])
  r['state_revision']+=1;r['media_state']=b['status']
  if b['status']=='browser_playing':r['current_index']=event['index'];r['current_track_id']=event['track_id']
  if b['status']=='stopped':r['current_track_id']=None;r['current_index']=None
  if b['status']!='error_unknown':r['outstanding']=None
  return {**self.public(r),'retry':False,'audible_verified':False}

_STORE=None
_STORE_LOCK=threading.Lock()
def store():
 global _STORE
 with _STORE_LOCK:
  if _STORE is None:
   from api.biggy_library_source import LibrarySourceResolver
   from api.biggy_music import BASE,PREFIX,USER_HEADER
   from urllib.request import Request,urlopen
   def read(method,params):
    if method not in {'getSong','getAlbum','getPlayQueue'}:raise Denied('Read-only Library metadata required')
    query=urlencode({'v':'1.16.1','c':'BiggyLibrary','f':'json',**params})
    remaining=(_READ_DEADLINE.get() or time.monotonic()+5)-time.monotonic()
    if remaining<=0:raise Denied('Metadata deadline exceeded')
    with urlopen(Request(BASE+PREFIX+'rest/'+method+'.view?'+query,headers=USER_HEADER),timeout=min(5,remaining)) as response:raw=response.read(524289)
    if len(raw)>524288:raise Denied('Metadata response too large')
    return json.loads(raw)
   _STORE=Receivers(Path.home()/'Library/Application Support/BiggyMediaControl/browser-receiver-receipts.sqlite3',LibrarySourceResolver(read,INSTANCE))
 return _STORE

def handle_http(handler,parsed,method,backend=None,auth=None,profile=None):
 from api.routes import j
 try:
  ctx=context(handler,auth,profile)
  if handler.headers.get('Sec-Fetch-Site')=='cross-site':raise Denied('Same-origin receiver request required')
  path=parsed.path.removeprefix('/api/biggy/audio-receivers/')
  if parsed.query and not (method=='GET' and path=='search'):raise Denied('No query credentials or arguments')
  if method=='GET' and path=='search':
   from urllib.parse import parse_qs
   args=parse_qs(parsed.query,keep_blank_values=True)
   if set(args)!={'q'} or len(args['q'])!=1 or len(args['q'][0])>200:raise Denied('Bounded search required')
   from api.biggy_music import library
   return j(handler,library(args['q'][0]))
  if method=='GET' and path=='status':return j(handler,(backend or store()).list(ctx))
  if method!='POST' or path not in {'arm','heartbeat','disconnect','queue','command','claim','receipt','observe'}:return j(handler,{'error':'Not found'},status=404)
  if handler.headers.get('Origin')!=ctx.origin or handler.headers.get('Content-Type')!='application/json' or handler.headers.get('Transfer-Encoding') or handler.headers.get('X-Biggy-Audio-Request')!='1':raise Denied('Same-origin JSON receiver request required')
  n=int(handler.headers.get('Content-Length','0'))
  if not 0<n<=32768:raise Denied('Bounded receiver request required')
  body=json.loads(handler.rfile.read(n))
  if not isinstance(body,dict):raise Denied('Typed receiver request required')
  result=getattr(backend or store(),path)(ctx,body);return j(handler,result)
 except (Denied,ValueError,KeyError,TypeError):return j(handler,{'error':'Receiver request refused; refresh scope/state or sign in. No automatic retry.'},status=403)
 except Exception:return j(handler,{'error':'Receiver outcome unavailable; inspect current state. Do not retry automatically.'},status=503)


def serve_page(handler):
 body=(Path(__file__).resolve().parent.parent/'static/biggy-audio-outputs.html').read_bytes()
 handler.send_response(200)
 for k,v in {'Content-Type':'text/html; charset=utf-8','Content-Length':str(len(body)),'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; media-src 'self'; connect-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"}.items():handler.send_header(k,v)
 handler.end_headers();handler.wfile.write(body);return True
