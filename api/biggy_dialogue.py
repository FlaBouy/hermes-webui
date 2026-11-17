"""Explicit owner-question presentation only. No task/action/approval authority."""
from __future__ import annotations
import hashlib,json,re,uuid,fcntl,os,tempfile,time
from pathlib import Path
from urllib.parse import parse_qs
SCHEMA='biggy.owner-questions.v1'
MARKER=re.compile(r'\n<biggy-owner-questions>([^\n]{1,12000})</biggy-owner-questions>\s*\Z')
def digest(text):return hashlib.sha256(text.encode()).hexdigest()
def sideband(text):
 match=MARKER.search(text)
 if not match:return text,None
 try:
  value=json.loads(match[1])
  if set(value)!={'schema','questions','task_ids'} or value['schema']!=SCHEMA:raise ValueError()
  if not isinstance(value['questions'],list) or not 1<=len(value['questions'])<=12 or any(not isinstance(x,str) or not 1<=len(x)<=2000 for x in value['questions']):raise ValueError()
  if not isinstance(value['task_ids'],list) or not 1<=len(value['task_ids'])<=16 or any(str(uuid.UUID(x))!=x for x in value['task_ids']):raise ValueError()
  prose=text[:match.start()].rstrip()
  if not prose:raise ValueError()
  return prose,value
 except (ValueError,TypeError,KeyError,AttributeError,IndexError):return text,None

def root_path():
 from api.config import STATE_DIR
 return Path(STATE_DIR)/'biggy-dialogue.json'
class Store:
 def __init__(self,path):self.path=Path(path)
 def read(self):
  import stat
  if self.path.is_symlink():raise ValueError('dialogue_alias')
  if not self.path.exists():return {'schema':SCHEMA,'rows':{}}
  fd=os.open(self.path,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
  try:
   before=os.fstat(fd)
   if not stat.S_ISREG(before.st_mode) or before.st_uid!=os.getuid() or before.st_nlink!=1 or before.st_mode&0o077 or before.st_size>2*1024*1024:raise ValueError('dialogue_private_file')
   raw=b''
   while len(raw)<=2*1024*1024:
    part=os.read(fd,65536)
    if not part:break
    raw+=part
   if len(raw)!=before.st_size or (before.st_ino,before.st_mtime_ns,before.st_ctime_ns)!=(os.fstat(fd).st_ino,os.fstat(fd).st_mtime_ns,os.fstat(fd).st_ctime_ns):raise ValueError('dialogue_file_changed')
   value=json.loads(raw)
   if value.get('schema')!=SCHEMA or not isinstance(value.get('rows'),dict):raise ValueError('dialogue_store_invalid')
   return value
  finally:os.close(fd)
 def change(self,fn):
  self.path.parent.mkdir(parents=True,exist_ok=True)
  lock=self.path.with_suffix('.lock')
  fd=os.open(lock,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
  with os.fdopen(fd,'a+') as file:
   fcntl.flock(file,fcntl.LOCK_EX)
   import stat
   info=os.fstat(file.fileno())
   if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_nlink!=1 or info.st_mode&0o077:raise ValueError('dialogue_private_lock')
   data=self.read()
   if data.get('schema')!=SCHEMA or not isinstance(data.get('rows'),dict):raise ValueError('dialogue_store_invalid')
   result=fn(data['rows'])
   raw=json.dumps(data,ensure_ascii=False,separators=(',',':'))
   if len(raw.encode())>2*1024*1024:raise ValueError('dialogue_capacity')
   fd,temp=tempfile.mkstemp(dir=self.path.parent,prefix='.dialogue-')
   try:
    with os.fdopen(fd,'w') as out:out.write(raw);out.flush();os.fsync(out.fileno())
    os.chmod(temp,0o600);os.replace(temp,self.path)
   finally:
    if os.path.exists(temp):os.unlink(temp)
   return result
 def publish(self,binding):
  required={'profile','session_id','message_ref','content_sha256','task_ids','questions','native'}
  if set(binding)!=required or binding['profile']!='biggy' or not re.fullmatch('[A-Za-z0-9_-]{6,128}',binding['session_id']):raise ValueError('dialogue_binding')
  if not re.fullmatch('[a-f0-9]{64}',binding['content_sha256']):raise ValueError('dialogue_hash')
  _,validated=sideband('Questions\n<biggy-owner-questions>'+json.dumps({'schema':SCHEMA,'questions':binding['questions'],'task_ids':binding['task_ids']})+'</biggy-owner-questions>')
  if not validated or not isinstance(binding['message_ref'],dict) or not isinstance(binding['native'],dict):raise ValueError('dialogue_provenance')
  revision=digest(json.dumps(binding,sort_keys=True,separators=(',',':')));event_id=revision
  def insert(rows):
   if event_id not in rows:
    if len(rows)>=10000:raise ValueError('dialogue_capacity')
    rows[event_id]={**binding,'event_id':event_id,'revision':revision,'created_at':time.time(),'state':'pending','voice_state':'pending'}
   return dict(rows[event_id])
  existing=self.read()['rows'].get(event_id)
  if existing:return dict(existing)
  row=self.change(insert)
  from api.session_events import publish_session_list_changed
  publish_session_list_changed('dialogue_questions_ready',profile='biggy',session_id=binding['session_id'])
  return row
 def list(self):return [dict(v) for v in self.read()['rows'].values() if v['state']!='acknowledged']
 def act(self,event_id,revision,action):
  def update(rows):
   row=rows.get(event_id)
   if not row or row['revision']!=revision:raise ValueError('dialogue_revision')
   if action=='shown':row['state']='shown' if row['state']=='pending' else row['state']
   elif action=='ack':row['state']='acknowledged'
   elif action=='claim_voice':
    accepted=row['voice_state']=='pending';row['voice_state']='claimed' if accepted else row['voice_state'];return {'accepted':accepted,**row}
   elif action in {'voice_completed','voice_unavailable','voice_unknown'}:
    if row['voice_state']!='claimed':raise ValueError('dialogue_voice_custody')
    row['voice_state']=action.removeprefix('voice_')
   else:raise ValueError('dialogue_action')
   return dict(row)
  return self.change(update)

def retain_native(row,final):
 """Called only by actual native final retention, including exact recovery."""
 prose,signal=sideband(str(final.get('text') or ''))
 if signal:
  scope=row.get('conversation_scope','')
  if re.fullmatch(r'biggy:[A-Za-z0-9_-]{6,128}',scope) and all(isinstance(row.get(k),str) and row[k] for k in ['request_id','native_turn_id','native_thread_id']):
   binding={'profile':'biggy','session_id':scope.split(':',1)[1],'message_ref':{'response_id':final['id']},'content_sha256':digest(prose),'task_ids':signal['task_ids'],'questions':signal['questions'],'native':{k:row[k] for k in ['request_id','native_turn_id','native_thread_id']}}
   row['dialogue_questions_ready']=binding
   try:Store(root_path()).publish(binding)
   except (OSError,ValueError):row['dialogue_publication_pending']=True
   return prose
 return str(final.get('text') or '')

def matched(row,session):
 if getattr(session,'profile',None)!='biggy' or getattr(session,'session_id',None)!=row['session_id']:return False
 for index,message in enumerate(getattr(session,'messages',[])):
  if message.get('role')=='assistant' and isinstance(message.get('content'),str) and digest(message['content'])==row['content_sha256']:
   ref=row['message_ref']
   timing=message.get('timing') or message.get('voice_timing') or {}
   if ref.get('response_id') and (timing.get('response_id')!=ref['response_id'] or any(timing.get(k)!=v for k,v in row['native'].items())):continue
   if 'index' in ref and (ref['index']!=index or ref.get('timestamp')!=message.get('timestamp')):continue
   return True
 return False

def handle_http(handler,parsed,method,body,*,get_session,visible,respond):
 from api.profiles import get_active_profile_name
 cleanup=method=='POST' and parsed.path.endswith('/invitation') and isinstance(body,dict) and body.get('phase')=='settle' and isinstance(body.get('cleanup_token'),str)
 if get_active_profile_name()!='biggy' and not cleanup:return respond(handler,{'error':'Biggy profile required'},status=403)
 store=Store(root_path())
 def available(row):
  try:
   session=get_session(row['session_id']);return visible(getattr(session,'profile',None),handler) and matched(row,session)
  except (ValueError,FileNotFoundError):return False
 try:
  if parsed.path.endswith('/capabilities'):
   from api.voicemodule_proxy import _forward
   try:
    code,mime,raw=_forward('GET','/v1/health','',None,'');value=json.loads(raw)
    return respond(handler,{'voice_invitation':code==200 and value.get('fixed_questions_invitation')==1})
   except (OSError,ValueError):return respond(handler,{'voice_invitation':False})
  if parsed.path.endswith('/invitation') or parsed.path.endswith('/audio'):
   query={k:v[0] for k,v in parse_qs(parsed.query).items()} if method=='GET' else body
   if not isinstance(query,dict):raise ValueError('invitation_body')
   row=store.read()['rows'].get(query.get('event_id'))
   if row and row.get('revision')!=query.get('revision'):row=None
   client=query.get('client_id','')
   if not row or (not cleanup and not available(row)) or row['voice_state']!='claimed' or not isinstance(client,str) or not re.fullmatch('[A-Za-z0-9_.:-]{1,160}',client):raise ValueError('invitation_source')
   binding={'kind':'questions-ready','version':1,'profile':'biggy','session_id':row['session_id'],'client_id':client,'event_id':row['event_id'],'revision':row['revision']}
   from api.voicemodule_proxy import _forward,_send
   from urllib.parse import urlencode
   if method=='GET':
    audio=query.get('audio_id','')
    if not re.fullmatch('[a-f0-9]{12}',audio):raise ValueError('audio_identity')
    code,mime,raw=_forward('GET','/v1/announcement/audio/'+audio,urlencode(binding),None,'')
   else:
    phase=query.get('phase')
    if phase not in {'prepare','settle'} or set(query)-{'event_id','revision','client_id','phase','outcome','cleanup_token'}:raise ValueError('invitation_phase')
    if phase=='settle':binding.update(outcome=query.get('outcome'),cleanup_token=query.get('cleanup_token'))
    import http.client
    code,mime,raw=_forward('POST','/v1/announcement'+('/settle' if phase=='settle' else ''),'',json.dumps(binding).encode(),'application/json',connect=lambda host,port,timeout:http.client.HTTPConnection(host,port,timeout=190 if phase=='prepare' else timeout))
   return _send(handler,code,raw,mime)
  if method=='GET':return respond(handler,{'schema':SCHEMA,'questions_ready':[r for r in store.list() if available(r)]})
  if not isinstance(body,dict):raise ValueError('dialogue_body')
  if set(body)!={'event_id','revision','action'}:raise ValueError('dialogue_action_body')
  existing=store.read()['rows'].get(body['event_id'])
  if not existing or not available(existing):raise ValueError('dialogue_source_unavailable')
  return respond(handler,store.act(body['event_id'],body['revision'],body['action']))
 except (ValueError,KeyError,TypeError):return respond(handler,{'error':'Dialogue identity or revision refused'},status=409)

def retry_publication(row):
 if row.get('state')!='completed' or not isinstance(row.get('dialogue_questions_ready'),dict):return
 try:
  Store(root_path()).publish(row['dialogue_questions_ready']);row.pop('dialogue_publication_pending',None)
 except (OSError,ValueError,TypeError):row['dialogue_publication_pending']=True
