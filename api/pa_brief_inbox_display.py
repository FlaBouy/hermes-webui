"""Current owner's Inbox metadata for GUI display only; no Core receipt or writes."""
import json,os,re,subprocess,sys,threading,time
from datetime import datetime,timezone
from pathlib import Path
SCHEMA='pa.brief.inbox-display.v1'
AUTHORITY='current-inbox-metadata-only-not-Core-receipt'
RUNTIME_ROOT=Path('/Users/rick/hermes-webui')
MAX_MESSAGES=500
MAX_BYTES=524288
READ_SECONDS=7
_GATE=threading.Lock()
def unavailable():
 return {'schema':SCHEMA,'profile':'biggy','authority':AUTHORITY,'complete':False,'messages':[],'read_at':datetime.now(timezone.utc).isoformat()}
def collect_inbox(source,*,clock=time.monotonic,budget=6.5):
 deadline=clock()+budget
 def execute(request):
  if clock()>=deadline:raise TimeoutError('Inbox deadline')
  value=request.execute(num_retries=0)
  if clock()>=deadline:raise TimeoutError('Inbox deadline')
  if not isinstance(value,dict) or len(json.dumps(value).encode())>MAX_BYTES:raise ValueError('Inbox response bound')
  return value
 if source._hermes_home()!=Path('/Users/rick/.hermes/profiles/biggy') or source._connection_payload().get('profile')!='biggy':raise ValueError('Inbox profile binding')
 source._require_scope(source.GMAIL_READ_SCOPE)
 service=source._google_service('gmail','v1');users=service.users()
 if execute(users.getProfile(userId='me',fields='emailAddress')).get('emailAddress')!='flabouy@gmail.com':raise ValueError('Inbox account binding')
 resource=users.messages();ids=[];seen=set();tokens=set();token=None
 for _ in range(6):
  args={'userId':'me','labelIds':['INBOX'],'maxResults':100,'includeSpamTrash':False,'fields':'messages(id,threadId),nextPageToken'}
  if token:args['pageToken']=token
  page=execute(resource.list(**args));items=page.get('messages',[])
  if not isinstance(items,list) or len(items)>100:raise ValueError('Inbox list shape')
  for item in items:
   ident=item.get('id') if isinstance(item,dict) else None
   if not isinstance(ident,str) or not re.fullmatch('[a-f0-9]{1,64}',ident):raise ValueError('Inbox invalid identity')
   if ident in seen:continue
   seen.add(ident);ids.append(ident)
   if len(ids)>MAX_MESSAGES:raise ValueError('Inbox message bound')
  token=page.get('nextPageToken')
  if token is None:break
  if not isinstance(token,str) or not token or len(token)>2048 or token in tokens:raise ValueError('Inbox pagination shape')
  tokens.add(token)
 else:raise ValueError('Inbox pagination incomplete')
 rows=[]
 for ident in ids:
  item=execute(resource.get(userId='me',id=ident,format='metadata',metadataHeaders=['From','Subject','Date'],fields='id,threadId,labelIds,internalDate,payload/headers'))
  if item.get('id')!=ident or not isinstance(item.get('labelIds'),list) or 'INBOX'not in item['labelIds']:raise ValueError('Inbox message changed')
  thread=item.get('threadId')
  if not isinstance(thread,str) or not re.fullmatch('[a-f0-9]{1,64}',thread):raise ValueError('Inbox thread binding')
  headers=item.get('payload',{}).get('headers',[])
  if not isinstance(headers,list) or len(headers)>20:raise ValueError('Inbox headers bound')
  def header(name,maximum):
   values=[h.get('value') for h in headers if isinstance(h,dict)and str(h.get('name','')).lower()==name.lower()]
   if len(values)>1:raise ValueError('Inbox ambiguous header')
   value=values[0] if values else ''
   if not isinstance(value,str) or len(value)>maximum or any(ord(c)<32 or ord(c)==127 for c in value):raise ValueError('Inbox header bound')
   return value
  date=header('Date',200);internal=item.get('internalDate')
  if not isinstance(internal,str) or not internal.isdigit() or not 0<int(internal)<=int(time.time()*1000)+30000:raise ValueError('Inbox date binding')
  rows.append({'id':ident,'thread_id':thread,'from':header('From',500),'subject':header('Subject',1000),'date':date,'internal_date':internal,'unread':'UNREAD'in item['labelIds'],'url':'https://mail.google.com/mail/u/0/#inbox/'+ident})
 packet={'schema':SCHEMA,'profile':'biggy','account':'flabouy@gmail.com','authority':AUTHORITY,'complete':True,'messages':rows,'message_count':len(rows),'thread_count':len({r['thread_id']for r in rows}),'unread_count':sum(r['unread']for r in rows),'read_at':datetime.now(timezone.utc).isoformat()}
 if len(json.dumps(packet).encode())>MAX_BYTES:raise ValueError('Inbox result bound')
 return packet
def read_inbox_display(config):
 config.validate()
 if config.profile!='biggy' or Path(config.profile_home)!=Path('/Users/rick/.hermes/profiles/biggy'):raise ValueError('Inbox profile binding')
 if not _GATE.acquire(blocking=False):return unavailable()
 try:
  env=dict(os.environ,HERMES_HOME=str(config.profile_home))
  try:
   result=subprocess.run([sys.executable,str(Path(__file__).resolve()),'--read'],cwd=RUNTIME_ROOT,env=env,capture_output=True,timeout=READ_SECONDS,check=False)
   if result.returncode or not 0<len(result.stdout)<=MAX_BYTES:return unavailable()
   packet=json.loads(result.stdout)
   if packet.get('schema')!=SCHEMA or packet.get('account')!='flabouy@gmail.com' or packet.get('complete')is not True:return unavailable()
   return packet
  except (OSError,ValueError,subprocess.TimeoutExpired):return unavailable()
 finally:_GATE.release()
if __name__=='__main__':
 try:
  sys.path.insert(0,str(RUNTIME_ROOT))
  from api import biggy_pa_sources
  print(json.dumps(collect_inbox(biggy_pa_sources)))
 except Exception:sys.exit(1)
