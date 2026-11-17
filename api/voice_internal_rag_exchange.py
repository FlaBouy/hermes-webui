"""Private exact-turn internal RAG exchange; no listener or installation.

The executor authenticates independently of its untrusted reference. Original
public RAG authorization is untouched. Stored rows contain only hashes/state;
missing process memory or lost response never authorizes a retry.
"""
import hashlib,hmac,json,os,re,secrets,sqlite3,stat,threading,time
from pathlib import Path
from urllib.parse import quote
class RagExchangeRefused(ValueError):pass

def _sha(value):return hashlib.sha256(value.encode('utf-8')).hexdigest()
def _canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False)

class RagExchange:
 @staticmethod
 def initialize(path):
  path=Path(path);parent=path.parent.stat()
  if not stat.S_ISDIR(parent.st_mode) or parent.st_uid!=os.getuid() or parent.st_mode&0o077:raise RagExchangeRefused('unsafe_parent')
  fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600);os.close(fd)
  try:
   db=sqlite3.connect(path,isolation_level=None)
   try:
    db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE');db.execute('CREATE TABLE rag_exchange (ref_hash TEXT PRIMARY KEY, call_hash TEXT NOT NULL UNIQUE, state TEXT NOT NULL, result_hash TEXT)');db.commit()
   finally:db.close()
   fd=os.open(path,os.O_RDONLY);os.fsync(fd);os.close(fd);fd=os.open(path.parent,os.O_RDONLY);os.fsync(fd);os.close(fd)
  except BaseException:path.unlink(missing_ok=True);raise
 def __init__(self,path,admission,session_getter,executor_secret,*,timeout=30):
  if not isinstance(executor_secret,str) or len(executor_secret)<32 or not callable(session_getter) or not 1<=timeout<=180:raise RagExchangeRefused('configuration_invalid')
  self.path=Path(path);self.admission=admission;self.get_session=session_getter;self.secret=executor_secret;self.timeout=timeout;self.lock=threading.RLock();self.slots={}
 def _db(self):
  st=self.path.lstat()
  if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077 or st.st_nlink!=1:raise RagExchangeRefused('journal_unavailable')
  db=sqlite3.connect('file:'+quote(str(self.path))+'?mode=rw',uri=True,timeout=.1,isolation_level=None);db.execute('PRAGMA synchronous=FULL');return db
 def _auth(self,secret):
  if not isinstance(secret,str) or not hmac.compare_digest(secret,self.secret):raise RagExchangeRefused('executor_auth_failed')
 def exchange(self,call,query,correlation):
  if (not isinstance(call,dict) or call.get('capability_id') not in {'rag.document.location','rag.qualified.quotation'} or not isinstance(query,str) or not 1<=len(query)<=1000
      or not isinstance(correlation,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',correlation)):raise RagExchangeRefused('request_invalid')
  session=self.get_session(call.get('input',{}).get('session_id'));self.admission.authorize_tool_dispatch(session,call)
  ref=secrets.token_urlsafe(32);key=_sha(ref);call_hash=_sha(_canonical(call));slot={'call':call,'query':query,'correlation':correlation,'session':session,'event':threading.Event(),'result':None,'ref':ref}
  with self.lock:
   if any(x['call']==call for x in self.slots.values()):raise RagExchangeRefused('request_already_offered')
   db=self._db()
   try:db.execute('BEGIN IMMEDIATE');db.execute('INSERT INTO rag_exchange VALUES (?, ?, \'offered\', NULL)',(key,call_hash));db.commit();self.slots[key]=slot
   except sqlite3.IntegrityError:db.rollback();raise RagExchangeRefused('request_already_offered') from None
   finally:db.close()
  deadline=time.monotonic()+self.timeout
  while time.monotonic()<deadline:
   if slot['event'].wait(.1):return slot['result']
  with self.lock:
   if slot['event'].is_set():return slot['result']
   db=self._db()
   try:db.execute('BEGIN IMMEDIATE');db.execute("UPDATE rag_exchange SET state='unknown' WHERE ref_hash=? AND state IN ('offered','claimed')",(key,));db.commit()
   finally:db.close()
   self.slots.pop(key,None)
  raise RagExchangeRefused('rag_result_unknown')
 def pending_reference(self,request_id):
  with self.lock:
   matches=[slot['ref'] for slot in self.slots.values() if slot['call'].get('correlation_id')==request_id]
  return matches[0] if len(matches)==1 else None
 def _lookup(self,secret,ref):
  self._auth(secret)
  if not isinstance(ref,str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',ref):raise RagExchangeRefused('reference_invalid')
  key=_sha(ref)
  with self.lock:slot=self.slots.get(key)
  if not slot:raise RagExchangeRefused('reference_unknown')
  return key,slot
 def claim(self,secret,ref):
  key,slot=self._lookup(secret,ref)
  def commit():
   db=self._db()
   try:
    db.execute('BEGIN IMMEDIATE')
    if db.execute("UPDATE rag_exchange SET state='claimed' WHERE ref_hash=? AND call_hash=? AND state='offered'",(key,_sha(_canonical(slot['call'])))).rowcount!=1:raise RagExchangeRefused('claim_changed')
    db.commit()
   finally:db.close()
  self.admission.commit_internal_rag_claim(slot['session'],slot['call'],commit)
  return {'server_attested':True,'body':{'authority':'owner_local_biggy_chat','objective':slot['query'],'correlation_id':slot['correlation'],'session_id':slot['session'].session_id,'source':'biggy_chat',**({'quotation_request':True} if slot['call'].get('capability_id')=='rag.qualified.quotation' else {})}}
 def complete(self,secret,ref,result):
  key,slot=self._lookup(secret,ref)
  if not isinstance(result,dict):raise RagExchangeRefused('result_invalid')
  raw=_canonical(result)
  if len(raw.encode())>1048576:raise RagExchangeRefused('result_invalid')
  def commit():
   db=self._db()
   try:
    db.execute('BEGIN IMMEDIATE')
    if db.execute("UPDATE rag_exchange SET state='returned',result_hash=? WHERE ref_hash=? AND call_hash=? AND state='claimed'",(_sha(raw),key,_sha(_canonical(slot['call'])))).rowcount!=1:raise RagExchangeRefused('result_changed')
    db.commit()
   finally:db.close()
  self.admission.commit_internal_rag_claim(slot['session'],slot['call'],commit)
  with self.lock:
   if self.slots.get(key) is not slot:raise RagExchangeRefused('result_changed')
   slot['result']=result;slot['event'].set();self.slots.pop(key,None)
  return {'ok':True,'accepted':True,'replayed':False}
