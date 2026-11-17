"""Private Realtime/Core phase journal; initialization is explicit only."""
import os,re,sqlite3,stat
from pathlib import Path
from urllib.parse import quote

class CoreJournalRefused(ValueError):pass
_EDGES={('reserved','admission_started'),('admission_started','admitted'),('admitted','provider_started'),('provider_started','provider_completed'),('provider_completed','disposition_started'),('disposition_started','decided')}
def _id(s):return isinstance(s,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}',s) is not None
def _hash(s):return isinstance(s,str) and re.fullmatch(r'[a-f0-9]{64}',s) is not None
class Journal:
 def __init__(self,path):self.path=Path(path)
 @staticmethod
 def initialize(path):
  path=Path(path);parent=path.parent.stat()
  if not stat.S_ISDIR(parent.st_mode) or parent.st_uid!=os.getuid() or parent.st_mode&0o077:raise CoreJournalRefused('unsafe_parent')
  fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600);os.close(fd)
  try:
   db=sqlite3.connect(path,isolation_level=None)
   try:
    db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE');db.execute('CREATE TABLE phases (request_id TEXT PRIMARY KEY,session_id TEXT NOT NULL,turn_id TEXT NOT NULL,context_sha256 TEXT NOT NULL,state TEXT NOT NULL,admission_sha256 TEXT,provider_response_id TEXT,output_sha256 TEXT,disposition_sha256 TEXT)');db.execute('CREATE UNIQUE INDEX phase_turn ON phases(session_id,turn_id)');db.execute('CREATE TABLE rea_reports (job_id TEXT PRIMARY KEY,session_id TEXT NOT NULL,turn_id TEXT NOT NULL,request_id TEXT NOT NULL,report_sha256 TEXT NOT NULL,receipt_sha256 TEXT NOT NULL,state TEXT NOT NULL)');db.commit()
   finally:db.close()
   fd=os.open(path,os.O_RDONLY);os.fsync(fd);os.close(fd);fd=os.open(path.parent,os.O_RDONLY);os.fsync(fd);os.close(fd)
  except Exception:path.unlink(missing_ok=True);raise
 def connect(self):
  s=self.path.lstat()
  if not stat.S_ISREG(s.st_mode) or s.st_uid!=os.getuid() or s.st_mode&0o077 or s.st_nlink!=1:raise CoreJournalRefused('journal_unavailable')
  db=sqlite3.connect('file:'+quote(str(self.path))+'?mode=rw',uri=True,timeout=.1,isolation_level=None);db.execute('PRAGMA synchronous=FULL');return db
 def reserve(self,sid,tid,rid,context):
  if not all(_id(x) for x in (sid,tid,rid)) or not _hash(context):raise CoreJournalRefused('identity_invalid')
  db=self.connect()
  try:
   db.execute('BEGIN IMMEDIATE');old=db.execute('SELECT session_id,turn_id,context_sha256,state FROM phases WHERE request_id=?',(rid,)).fetchone()
   if old:raise CoreJournalRefused('already_reserved_or_unknown')
   db.execute('INSERT INTO phases VALUES (?,?,?,?,?,NULL,NULL,NULL,NULL)',(rid,sid,tid,context,'reserved'));db.commit()
  except BaseException:db.rollback();raise
  finally:db.close()
 def transition(self,sid,tid,rid,context,before,after,*,admission=None,response=None,output=None,disposition=None):
  if (before,after) not in _EDGES or not all(_id(x) for x in (sid,tid,rid)) or not _hash(context):raise CoreJournalRefused('transition_invalid')
  if admission is not None and not _hash(admission) or output is not None and not _hash(output) or disposition is not None and not _hash(disposition) or response is not None and not _id(response):raise CoreJournalRefused('receipt_invalid')
  if after=='admitted' and admission is None or after=='provider_completed' and (response is None or output is None) or after=='decided' and disposition is None:raise CoreJournalRefused('receipt_missing')
  db=self.connect()
  try:
   db.execute('BEGIN IMMEDIATE');cur=db.execute('UPDATE phases SET state=?,admission_sha256=COALESCE(?,admission_sha256),provider_response_id=COALESCE(?,provider_response_id),output_sha256=COALESCE(?,output_sha256),disposition_sha256=COALESCE(?,disposition_sha256) WHERE request_id=? AND session_id=? AND turn_id=? AND context_sha256=? AND state=?',(after,admission,response,output,disposition,rid,sid,tid,context,before))
   if cur.rowcount!=1:raise CoreJournalRefused('phase_changed_or_unknown')
   db.commit()
  except BaseException:db.rollback();raise
  finally:db.close()
 def status(self,rid):
  db=self.connect()
  try:
   row=db.execute('SELECT state,admission_sha256,provider_response_id,output_sha256,disposition_sha256 FROM phases WHERE request_id=?',(rid,)).fetchone()
   return None if row is None else dict(zip(('state','admission_sha256','provider_response_id','output_sha256','disposition_sha256'),row))
  finally:db.close()
 def reserve_report(self,sid,tid,rid,job,report_hash,receipt_hash):
  if not all(_id(x) for x in (sid,tid,rid,job)) or not _hash(report_hash) or not _hash(receipt_hash):raise CoreJournalRefused('report_identity_invalid')
  db=self.connect()
  try:
   db.execute('BEGIN IMMEDIATE')
   if db.execute('SELECT 1 FROM rea_reports WHERE job_id=?',(job,)).fetchone():raise CoreJournalRefused('report_already_reserved_or_unknown')
   db.execute('INSERT INTO rea_reports VALUES (?,?,?,?,?,?,?)',(job,sid,tid,rid,report_hash,receipt_hash,'reserved'));db.commit()
  except BaseException:db.rollback();raise
  finally:db.close()
 def report_transition(self,sid,tid,rid,job,report_hash,receipt_hash,before,after):
  if (before,after) not in {('reserved','saving'),('saving','committed')}:raise CoreJournalRefused('report_transition_invalid')
  db=self.connect()
  try:
   db.execute('BEGIN IMMEDIATE');cur=db.execute('UPDATE rea_reports SET state=? WHERE job_id=? AND session_id=? AND turn_id=? AND request_id=? AND report_sha256=? AND receipt_sha256=? AND state=?',(after,job,sid,tid,rid,report_hash,receipt_hash,before))
   if cur.rowcount!=1:raise CoreJournalRefused('report_changed_or_unknown')
   db.commit()
  except BaseException:db.rollback();raise
  finally:db.close()
 def report_status(self,job):
  db=self.connect()
  try:
   row=db.execute('SELECT session_id,turn_id,request_id,report_sha256,receipt_sha256,state FROM rea_reports WHERE job_id=?',(job,)).fetchone()
   return None if row is None else dict(zip(('session_id','turn_id','request_id','report_sha256','receipt_sha256','state'),row))
  finally:db.close()
