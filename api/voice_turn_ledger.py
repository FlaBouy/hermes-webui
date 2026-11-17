"""PRIVATE PROTOTYPE: local durable admission for one PA Core turn.

No runtime integration or network endpoint. Explicit initialization is required;
no owner transcript, bearer secret or audio is stored. Unknown work is held.
"""
import hashlib,hmac,json,os,re,secrets,sqlite3,stat,uuid
from pathlib import Path
from urllib.parse import quote

class TurnRefused(ValueError):pass

def _sha(value):return hashlib.sha256(value.encode('utf-8')).hexdigest()
def _id(value):return isinstance(value,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}',value) is not None
def _hex(value):return isinstance(value,str) and re.fullmatch(r'[a-f0-9]{64}',value) is not None

class Ledger:
 def __init__(self,path):self.path=Path(path)
 @staticmethod
 def initialize(path):
  path=Path(path);parent=path.parent.stat()
  if not stat.S_ISDIR(parent.st_mode) or parent.st_uid!=os.getuid() or parent.st_mode&0o077:raise TurnRefused('unsafe_parent')
  fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600);os.close(fd)
  try:
   c=sqlite3.connect(path,isolation_level=None)
   try:
    c.execute('PRAGMA synchronous=FULL');c.execute('BEGIN IMMEDIATE');c.execute('CREATE TABLE turns (request_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, turn_id TEXT NOT NULL, input_sha256 TEXT NOT NULL, source TEXT NOT NULL, admit_sha256 TEXT NOT NULL, claim_sha256 TEXT, state TEXT NOT NULL, decision TEXT, receipt_sha256 TEXT)');c.execute('CREATE UNIQUE INDEX turns_one_session_turn ON turns(session_id,turn_id)');c.commit()
   finally:c.close()
   fd=os.open(path,os.O_RDONLY);os.fsync(fd);os.close(fd);fd=os.open(path.parent,os.O_RDONLY);os.fsync(fd);os.close(fd)
  except Exception:path.unlink(missing_ok=True);raise
 def _connection(self):
  info=self.path.lstat()
  if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077 or info.st_nlink!=1:raise TurnRefused('ledger_unavailable')
  c=sqlite3.connect('file:'+quote(str(self.path))+'?mode=rw',uri=True,timeout=.1,isolation_level=None);c.execute('PRAGMA synchronous=FULL');return c
 def reserve(self,session_id,turn_id,request_id,input_sha256,source):
  if not all(_id(x) for x in (session_id,turn_id,request_id)) or not _hex(input_sha256) or source not in {'typed','physical','browser_voice','browser_realtime','ui_weather'}:raise TurnRefused('invalid_turn')
  c=self._connection();token=secrets.token_urlsafe(32)
  try:
   c.execute('BEGIN IMMEDIATE');old=c.execute('SELECT session_id,turn_id,input_sha256,source,state FROM turns WHERE request_id=?',(request_id,)).fetchone()
   if old:
    if old[:4]!=(session_id,turn_id,input_sha256,source):raise TurnRefused('identity_conflict')
    c.commit();return {'state':old[4],'new':False,'retry':False}
   prior=c.execute('SELECT request_id FROM turns WHERE session_id=? AND turn_id=?',(session_id,turn_id)).fetchone()
   if prior:raise TurnRefused('turn_already_reserved')
   c.execute('INSERT INTO turns VALUES (?,?,?,?,?,?,NULL,?,NULL,NULL)',(request_id,session_id,turn_id,input_sha256,source,_sha(token),'reserved'));c.commit()
   return {'state':'reserved','new':True,'capability':token}
  except BaseException:c.rollback();raise
  finally:c.close()
 def claim(self,session_id,turn_id,request_id,input_sha256,source,capability):
  if not isinstance(capability,str):raise TurnRefused('invalid_capability')
  c=self._connection();claim=secrets.token_urlsafe(32)
  try:
   c.execute('BEGIN IMMEDIATE');row=c.execute('SELECT session_id,turn_id,input_sha256,source,admit_sha256,state FROM turns WHERE request_id=?',(request_id,)).fetchone()
   if not row or row[:4]!=(session_id,turn_id,input_sha256,source) or not hmac.compare_digest(row[4],_sha(capability)):raise TurnRefused('identity_or_capability_mismatch')
   if row[5] not in {'reserved','provider_started'}:c.commit();return {'state':row[5],'claimed':False,'retry':False}
   c.execute("UPDATE turns SET state='claimed',claim_sha256=? WHERE request_id=? AND state IN ('reserved','provider_started')",(_sha(claim),request_id));c.commit()
   return {'state':'claimed','claimed':True,'claim_capability':claim}
  except BaseException:c.rollback();raise
  finally:c.close()
 def mark_provider_started(self,session_id,turn_id,request_id,input_sha256,source,capability):
  if not isinstance(capability,str):raise TurnRefused('invalid_capability')
  c=self._connection()
  try:
   c.execute('BEGIN IMMEDIATE');row=c.execute('SELECT session_id,turn_id,input_sha256,source,admit_sha256,state FROM turns WHERE request_id=?',(request_id,)).fetchone()
   if not row or row[:4]!=(session_id,turn_id,input_sha256,source) or not hmac.compare_digest(row[4],_sha(capability)):raise TurnRefused('identity_or_capability_mismatch')
   if row[5]!='reserved':c.commit();return {'started':False,'state':row[5],'retry':False}
   if c.execute("UPDATE turns SET state='provider_started' WHERE request_id=? AND state='reserved'",(request_id,)).rowcount!=1:raise TurnRefused('concurrent_provider_start')
   c.commit();return {'started':True,'state':'provider_started'}
  except BaseException:c.rollback();raise
  finally:c.close()
 def commit_dispatch(self,session_id,turn_id,request_id,input_sha256,source,claim_capability):
  if not isinstance(claim_capability,str):raise TurnRefused('invalid_claim')
  c=self._connection()
  try:
   c.execute('BEGIN IMMEDIATE');row=c.execute('SELECT session_id,turn_id,input_sha256,source,claim_sha256,state FROM turns WHERE request_id=?',(request_id,)).fetchone()
   if not row or row[:4]!=(session_id,turn_id,input_sha256,source) or not row[4] or not hmac.compare_digest(row[4],_sha(claim_capability)):raise TurnRefused('claim_mismatch')
   if row[5]!='claimed':c.commit();return {'committed':False,'state':row[5],'retry':False}
   if c.execute("UPDATE turns SET state='dispatch_committed' WHERE request_id=? AND state='claimed'",(request_id,)).rowcount!=1:raise TurnRefused('concurrent_dispatch')
   c.commit();return {'committed':True,'state':'dispatch_committed'}
  except BaseException:c.rollback();raise
  finally:c.close()
 def decision(self,request_id,claim_capability,decision,receipt_sha256):
  if not _id(request_id) or not isinstance(claim_capability,str) or decision not in {'DIRECT_FAST','PA_CORE','REFUSE','PAPERCLIP_NATIVE','NATIVE_GPT'} or not _hex(receipt_sha256):raise TurnRefused('invalid_decision')
  c=self._connection()
  try:
   c.execute('BEGIN IMMEDIATE');row=c.execute('SELECT claim_sha256,state,decision,receipt_sha256 FROM turns WHERE request_id=?',(request_id,)).fetchone()
   if not row or not row[0] or not hmac.compare_digest(row[0],_sha(claim_capability)):raise TurnRefused('claim_mismatch')
   expected='dispatch_committed' if decision in {'PA_CORE','PAPERCLIP_NATIVE','NATIVE_GPT'} else 'claimed'
   if row[1]!=expected:
    if row[1]=='decided' and row[2:]==(decision,receipt_sha256):c.commit();return {'state':'decided','decision':decision,'duplicate':True}
    raise TurnRefused('terminal_or_changed')
   if c.execute("UPDATE turns SET state='decided',decision=?,receipt_sha256=? WHERE request_id=? AND state=?",(decision,receipt_sha256,request_id,expected)).rowcount!=1:raise TurnRefused('concurrent_decision')
   c.commit();return {'state':'decided','decision':decision,'duplicate':False}
  except BaseException:c.rollback();raise
  finally:c.close()
 def mark_dispatch_unknown(self,request_id,claim_capability):
  if not _id(request_id) or not isinstance(claim_capability,str):raise TurnRefused('invalid_claim')
  c=self._connection()
  try:
   c.execute('BEGIN IMMEDIATE');row=c.execute('SELECT claim_sha256,state FROM turns WHERE request_id=?',(request_id,)).fetchone()
   if not row or not row[0] or not hmac.compare_digest(row[0],_sha(claim_capability)):raise TurnRefused('claim_mismatch')
   if row[1]!='dispatch_committed':c.commit();return {'state':row[1],'changed':False,'retry':False}
   if c.execute("UPDATE turns SET state='dispatch_unknown' WHERE request_id=? AND state='dispatch_committed'",(request_id,)).rowcount!=1:raise TurnRefused('concurrent_dispatch')
   c.commit();return {'state':'dispatch_unknown','changed':True,'retry':False}
  except BaseException:c.rollback();raise
  finally:c.close()
 def claim_and_decide(self,session_id,turn_id,request_id,input_sha256,source,capability,decision,receipt_sha256):
  """One atomic n8n decision, one local round trip, no replay capability."""
  if not isinstance(capability,str) or decision not in {'DIRECT_FAST','PA_CORE','REFUSE','LOCAL_VIEW'} or not _hex(receipt_sha256):raise TurnRefused('invalid_decision')
  c=self._connection()
  try:
   c.execute('BEGIN IMMEDIATE');row=c.execute('SELECT session_id,turn_id,input_sha256,source,admit_sha256,state,decision FROM turns WHERE request_id=?',(request_id,)).fetchone()
   if not row or row[:4]!=(session_id,turn_id,input_sha256,source) or not hmac.compare_digest(row[4],_sha(capability)):raise TurnRefused('identity_or_capability_mismatch')
   if decision=='LOCAL_VIEW' and source!='ui_weather':raise TurnRefused('decision_source_mismatch')
   if row[5]!='reserved':c.commit();return {'state':row[5],'accepted':False,'retry':False}
   changed=c.execute("UPDATE turns SET state='decided',decision=?,receipt_sha256=? WHERE request_id=? AND state='reserved'",(decision,receipt_sha256,request_id)).rowcount
   if changed!=1:raise TurnRefused('concurrent_decision')
   c.commit();return {'state':'decided','accepted':True,'decision':decision}
  except BaseException:c.rollback();raise
  finally:c.close()
 def status(self,session_id,request_id):
  c=self._connection()
  try:
   row=c.execute('SELECT state,decision FROM turns WHERE session_id=? AND request_id=?',(session_id,request_id)).fetchone()
   return {'found':False} if row is None else {'found':True,'state':row[0],'decision':row[1]}
  finally:c.close()
