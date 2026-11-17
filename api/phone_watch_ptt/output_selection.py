"""Metadata-only destination fences. No voice/model/auth or grant creation here."""
import hashlib,re,uuid,time
PROTOCOL='watch-output-v1'
GUI_SELECTION_ENABLED=True  # compatibility rollback keeps fences and sets this False
class OutputSelectionRefused(ValueError):pass
def require(value,reason):
 if not value:raise OutputSelectionRefused(reason)
def uuid_value(value):
 require(isinstance(value,str) and str(uuid.UUID(value))==value,'output_identity');return value

def ensure(db):
 db.execute('CREATE TABLE IF NOT EXISTS watch_output_preference(owner TEXT,profile TEXT,conversation TEXT,peer TEXT,destination TEXT,controller TEXT,revision INTEGER,PRIMARY KEY(owner,profile,conversation))')
 db.execute('CREATE TABLE IF NOT EXISTS watch_output_request(owner TEXT,rid TEXT,profile TEXT,conversation TEXT,peer TEXT,epoch TEXT,destination TEXT,controller TEXT,capable INTEGER,PRIMARY KEY(owner,rid))')
 db.execute('CREATE TABLE IF NOT EXISTS watch_gui_attempt(owner TEXT,rid TEXT,pid TEXT,controller TEXT,client TEXT,current_epoch TEXT,original_epoch TEXT,reply_hash TEXT,state TEXT,next_offset INTEGER,sequence INTEGER,updated_ms INTEGER,PRIMARY KEY(owner,rid))')
def initialize(db):
 """One-time legacy provenance; routine opens never recreate missing fences."""
 ensure(db);db.execute('CREATE TABLE IF NOT EXISTS watch_output_migration(version INTEGER PRIMARY KEY)')
 db.execute('BEGIN IMMEDIATE')
 try:
  if db.execute('SELECT 1 FROM watch_output_migration WHERE version=1').fetchone()is None:
   rows=db.execute('SELECT owner,rid,profile,conversation,peer,epoch FROM watch_binding').fetchall()
   require(len(rows)<=10000,'output_capacity')
   for owner,rid,profile,conversation,peer,epoch in rows:
    db.execute("INSERT OR IGNORE INTO watch_output_request VALUES(?,?,?,?,?,?,'phone','',0)",(owner,rid,profile,conversation,peer,epoch))
   db.execute('INSERT INTO watch_output_migration VALUES(1)')
  db.execute('COMMIT')
 except BaseException:
  if db.in_transaction:db.execute('ROLLBACK')
  raise

def request(db,owner,rid):
 ensure(db);row=db.execute('SELECT profile,conversation,peer,epoch,destination,controller,capable FROM watch_output_request WHERE owner=? AND rid=?',(owner,rid)).fetchone()
 return dict(zip(('profile','conversation','peer','epoch','destination','controller','capable'),row))if row else None
def preference(db,target):
 ensure(db);row=db.execute('SELECT peer,destination,controller,revision FROM watch_output_preference WHERE owner=? AND profile=? AND conversation=?',(target.owner,target.profile,target.conversation)).fetchone()
 if not row:return {'peer':target.peer,'destination':'phone','controller':'','revision':0}
 return dict(zip(('peer','destination','controller','revision'),row))
def set_preference(db,target,controller,destination,expected):
 require(destination in {'phone','gui'} and isinstance(controller,str) and re.fullmatch('[0-9a-f]{64}',controller),'output_controller')
 require(type(expected)is int and expected>=0,'output_revision')
 require(destination=='phone' or GUI_SELECTION_ENABLED,'gui_creation_disabled')
 ensure(db);db.execute('BEGIN IMMEDIATE')
 try:
  old=preference(db,target);require(old['revision']==expected,'output_revision_changed')
  row={'peer':target.peer,'destination':destination,'controller':controller if destination=='gui'else'','revision':expected+1}
  db.execute('INSERT OR REPLACE INTO watch_output_preference VALUES(?,?,?,?,?,?,?)',(target.owner,target.profile,target.conversation,target.peer,destination,row['controller'],row['revision']))
  db.execute('COMMIT');return row
 except BaseException:
  if db.in_transaction:db.execute('ROLLBACK')
  raise
def bind_fresh(db,target,rid,capable):
 """Caller serializes with original Watch binding insert, before ASR/provider work."""
 ensure(db);require(request(db,target.owner,rid)is None,'output_already_bound')
 require(db.execute('SELECT count(*) FROM watch_output_request').fetchone()[0]<10000,'output_capacity')
 p=preference(db,target)
 gui=bool(capable and GUI_SELECTION_ENABLED and p['destination']=='gui' and p['peer']==target.peer and p['controller'])
 db.execute('INSERT INTO watch_output_request VALUES(?,?,?,?,?,?,?,?,?)',(target.owner,rid,target.profile,target.conversation,target.peer,target.epoch,'gui'if gui else'phone',p['controller']if gui else'',int(bool(capable))))
 return request(db,target.owner,rid)
def metadata(db,target,rid):
 r=request(db,target.owner,rid)
 require(r is not None,'output_fence_missing')
 require(all(r[k]==getattr(target,k)for k in ('profile','conversation','peer')),'output_scope')
 return {'protocol':PROTOCOL,'destination':r['destination'],'legacy':not bool(r['capable']),'retired':bool(r['destination']=='gui'and not GUI_SELECTION_ENABLED)}
def require_phone(db,target,rid):
 require(metadata(db,target,rid)['destination']=='phone','request_selected_gui')
def gui_request(db,target,rid,controller,request_epoch=None):
 r=request(db,target.owner,rid)
 require(r is not None and r['capable'] and r['epoch']==(target.epoch if request_epoch is None else request_epoch) and r['destination']=='gui' and r['controller']==controller and all(r[k]==getattr(target,k)for k in ('profile','conversation','peer')),'gui_controller_scope')
 return r
def attempt(db,owner,rid):
 ensure(db);row=db.execute('SELECT pid,controller,client,current_epoch,original_epoch,reply_hash,state,next_offset,sequence,updated_ms FROM watch_gui_attempt WHERE owner=? AND rid=?',(owner,rid)).fetchone()
 return dict(zip(('pid','controller','client','current_epoch','original_epoch','reply_hash','state','next_offset','sequence','updated_ms'),row))if row else None
def claim_gui(db,target,rid,pid,client,controller,reply_hash,now_ms=None,request_epoch=None):
 require(GUI_SELECTION_ENABLED,'gui_creation_disabled')
 uuid_value(pid);uuid_value(client);r=gui_request(db,target,rid,controller,request_epoch)
 require(re.fullmatch('[0-9a-f]{64}',reply_hash)is not None,'gui_reply_hash')
 # One explicit GUI play attempt per request. Reload/tab/poll never replaces it.
 ensure(db);db.execute('BEGIN IMMEDIATE')
 try:
  require(attempt(db,target.owner,rid)is None,'gui_attempt_already_consumed')
  db.execute('INSERT INTO watch_gui_attempt VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(target.owner,rid,pid,controller,client,target.epoch,r['epoch'],reply_hash,'ready',0,0,now_ms or int(time.time()*1000)))
  db.execute('COMMIT')
 except BaseException:
  if db.in_transaction:db.execute('ROLLBACK')
  raise
 return attempt(db,target.owner,rid)
def owned_attempt(db,target,rid,pid,client,controller):
 a=attempt(db,target.owner,rid);require(a is not None and a['pid']==pid and a['client']==client and a['controller']==controller,'gui_claimant')
 gui_request(db,target,rid,controller,a['original_epoch'])
 return a
def reserve_segment(db,target,rid,pid,client,controller,offset,next_offset):
 require(GUI_SELECTION_ENABLED,'gui_creation_disabled')
 a=owned_attempt(db,target,rid,pid,client,controller)
 require(a['current_epoch']==target.epoch and a['state'] in {'ready','segment_completed'} and a['next_offset']==offset,'gui_segment_consumed')
 require(type(offset)is int and (next_offset==-1 or type(next_offset)is int and offset<next_offset<=10000),'gui_segment_offset')
 changed=db.execute("UPDATE watch_gui_attempt SET state='preparing',next_offset=?,updated_ms=? WHERE owner=? AND rid=? AND pid=? AND state=? AND next_offset=?",(next_offset,int(time.time()*1000),target.owner,rid,pid,a['state'],offset)).rowcount
 require(changed==1,'gui_segment_consumed')
def receipt(db,target,rid,pid,client,controller,stage,sequence):
 a=owned_attempt(db,target,rid,pid,client,controller)
 if stage not in {'paused','failed'}:require(a['current_epoch']==target.epoch,'gui_current_epoch')
 require(type(sequence)is int and sequence==a['sequence']+1,'gui_receipt_sequence')
 allowed={'received':{'preparing'},'playing':{'received'},'segment_completed':{'playing'},'paused':{'ready','preparing','received','playing','segment_completed'},'failed':{'ready','preparing','received','playing','segment_completed'}}
 require(stage in allowed and a['state']in allowed[stage],'gui_receipt_transition')
 state='completed'if stage=='segment_completed'and a['next_offset']==-1 else stage
 changed=db.execute('UPDATE watch_gui_attempt SET state=?,sequence=?,updated_ms=? WHERE owner=? AND rid=? AND pid=? AND state=? AND sequence=?',(state,sequence,int(time.time()*1000),target.owner,rid,pid,a['state'],a['sequence'])).rowcount
 require(changed==1,'gui_receipt_race');return state

def projection(db,target,rid,controller=None):
 r=request(db,target.owner,rid);p=preference(db,target);a=attempt(db,target.owner,rid)
 require(r is not None,'output_fence_missing')
 if r:require(all(r[k]==getattr(target,k)for k in ('profile','conversation','peer'))and r['epoch']==target.epoch,'output_scope')
 return {'destination':r['destination']if r else'phone','capable':bool(r and r['capable']),
  'preference':p['destination']if GUI_SELECTION_ENABLED else'phone','revision':p['revision'],'gui_creation_enabled':GUI_SELECTION_ENABLED,
  'preference_control':bool(controller),'gui_control':bool(r and r['controller']==controller and r['destination']=='gui'),
  'gui_state':a['state']if a else'awaiting_play','gui_attempt_consumed':a is not None,
  'gui_playback_id':a['pid']if a and r and r['controller']==controller else''}

def retire_unclaimed(db,target,rid,pid,client,controller):
 """Stop-only terminal tombstone, even after consent expiry; grants no playback."""
 uuid_value(pid);uuid_value(client);gui_request(db,target,rid,controller)
 ensure(db)
 changed=db.execute("INSERT OR IGNORE INTO watch_gui_attempt VALUES(?,?,?,?,?,?,?,?,'paused',0,1,?)",(target.owner,rid,pid,controller,client,target.epoch,target.epoch,'',int(time.time()*1000))).rowcount
 require(changed==1,'gui_attempt_already_consumed')
 return attempt(db,target.owner,rid)
