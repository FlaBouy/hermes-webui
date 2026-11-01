"""Metadata-only voice lease renewal. A replay cannot extend or revive a revoked hour."""
import uuid
from datetime import datetime, timezone, timedelta
from .existing_webui import Target

def ensure(db):
 db.execute('CREATE TABLE IF NOT EXISTS watch_link_renewal(owner TEXT,nonce TEXT,conversation TEXT,peer TEXT,epoch TEXT,expires_ms INTEGER,revoked INTEGER DEFAULT 0,PRIMARY KEY(owner,nonce))')

def renew(db,owner,conversation,peer,nonce,now,current=None):
 if str(uuid.UUID(nonce))!=nonce:raise ValueError('renewal id')
 ensure(db)
 db.execute('BEGIN IMMEDIATE')
 try:
  row=db.execute('SELECT conversation,peer,epoch,expires_ms,revoked FROM watch_link_renewal WHERE owner=? AND nonce=?',(owner,nonce)).fetchone()
  now_ms=int(now.timestamp()*1000)
  if row:
   if row[0]!=conversation or row[1]!=peer:raise ValueError('renewal selection mismatch')
   if row[4] or row[3]<=now_ms:raise LookupError('renewal expired or revoked')
   target=Target(owner,'biggy',conversation,peer,row[2],datetime.fromtimestamp(row[3]/1000,timezone.utc))
  else:
   saved=db.execute('SELECT epoch,expires_ms FROM watch_link_renewal WHERE owner=? AND conversation=? AND peer=? AND expires_ms>? AND revoked=0 ORDER BY expires_ms DESC LIMIT 1',(owner,conversation,peer,now_ms)).fetchone()
   if current is not None and current.owner==owner and current.conversation==conversation and current.peer==peer and current.expires_at>now:target=current
   elif saved:target=Target(owner,'biggy',conversation,peer,saved[0],datetime.fromtimestamp(saved[1]/1000,timezone.utc))
   else:target=Target(owner,'biggy',conversation,peer,str(uuid.uuid4()),now+timedelta(hours=1))
   db.execute('INSERT INTO watch_link_renewal(owner,nonce,conversation,peer,epoch,expires_ms) VALUES(?,?,?,?,?,?)',(owner,nonce,conversation,peer,target.epoch,int(target.expires_at.timestamp()*1000)))
  db.execute('COMMIT');return target
 except BaseException:
  db.execute('ROLLBACK');raise

def revoke(db,owner,epoch):
 ensure(db);db.execute('UPDATE watch_link_renewal SET revoked=1 WHERE owner=? AND epoch=?',(owner,epoch))

def restore(db,owner,epoch,now):
 """Restore only an already-recorded original lease; never create/extend authority."""
 try:
  if str(uuid.UUID(epoch))!=epoch:return None
 except (ValueError,TypeError,AttributeError):return None
 ensure(db)
 rows=db.execute('SELECT conversation,peer,expires_ms,revoked FROM watch_link_renewal WHERE owner=? AND epoch=?',(owner,epoch)).fetchall()
 if not rows or any(r[3] for r in rows):return None
 values={(r[0],r[1],r[2]) for r in rows}
 if len(values)!=1:return None
 conversation,peer,expires_ms=next(iter(values));remaining=expires_ms-int(now.timestamp()*1000)
 if not 0<remaining<=3600000:return None
 target=Target(owner,'biggy',conversation,peer,epoch,datetime.fromtimestamp(expires_ms/1000,timezone.utc))
 target.validate(peer,epoch,now);return target

def remember_bound(db,target,now):
 """Persist the exact explicit bind, including its original expiration, before reply."""
 target.validate(target.peer,target.epoch,now)
 remaining=int(target.expires_at.timestamp()*1000)-int(now.timestamp()*1000)
 if not 0<remaining<=3600000:raise ValueError('original bind expiry')
 ensure(db);nonce='bind:'+target.epoch
 existing=db.execute('SELECT conversation,peer,epoch,expires_ms,revoked FROM watch_link_renewal WHERE owner=? AND nonce=?',(target.owner,nonce)).fetchone()
 expected=(target.conversation,target.peer,target.epoch,int(target.expires_at.timestamp()*1000),0)
 if existing is not None:
  if tuple(existing)!=expected:raise ValueError('original bind scope mismatch')
  return
 db.execute('INSERT INTO watch_link_renewal(owner,nonce,conversation,peer,epoch,expires_ms) VALUES(?,?,?,?,?,?)',(target.owner,nonce,*expected[:4]))
