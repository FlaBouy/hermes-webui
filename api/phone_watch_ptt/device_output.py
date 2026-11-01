"""Output-only custody in the existing ConversationOwner lock; never a Core/voice admission grant."""
import time
class OutputRefused(ValueError):pass
class DeviceOutput:
 def __init__(self,clock=time.monotonic):self.clock=clock;self.active=None;self.used={}
 def _prune(self):
  now=self.clock();self.used={k:v for k,v in self.used.items()if v>now}
  if self.active and self.active['expires']<=now:self.active=None
 def busy(self):self._prune();return self.active is not None
 @staticmethod
 def identity(target,rid,pid,digest):return(target.owner,target.profile,target.conversation,target.peer,target.epoch,rid,pid,digest)
 def claim(self,identity,remaining,*,blocked,authorize):
  self._prune()
  if authorize()is not True:raise OutputRefused('current_watch_authority_required')
  if blocked():raise OutputRefused('existing_audio_or_native_work_owns_conversation')
  if self.active:
   if self.active['identity']!=identity:raise OutputRefused('another_device_reply_owns_output')
  else:
   if identity in self.used:raise OutputRefused('playback_intent_already_finished')
   if remaining<=0:raise OutputRefused('watch_authority_expired')
   if len(self.used)>=128:raise OutputRefused('output_intent_capacity')
   now=self.clock();self.used[identity]=now+remaining
   self.active={'identity':identity,'expires':now+min(120,remaining),'hard':now+min(300,remaining)}
  self.check(identity,blocked=blocked,authorize=authorize)
 def check(self,identity,*,blocked,authorize):
  self._prune()
  if not self.active or self.active['identity']!=identity:raise OutputRefused('device_output_custody_expired')
  if authorize()is not True or blocked():
   self.active=None;raise OutputRefused('device_output_custody_changed')
  self.active['expires']=min(self.active['hard'],self.clock()+120)
  return True
 def release(self,target,rid,pid):
  self._prune()
  if self.active:
   key=self.active['identity']
   if key[:5]==(target.owner,target.profile,target.conversation,target.peer,target.epoch)and key[5:7]==(rid,pid):self.active=None;return True
  return False

def reserve_intent(db,identity,offset,expires_ms,*,continuing,now_ms):
 """Persist intent consumption before provider I/O; restart cannot silently replay a consumed nonce."""
 db.execute('CREATE TABLE IF NOT EXISTS watch_output_intent(owner TEXT,profile TEXT,conversation TEXT,peer TEXT,epoch TEXT,rid TEXT,pid TEXT,digest TEXT,expires_ms INTEGER,PRIMARY KEY(owner,epoch,rid,pid))')
 db.execute('DELETE FROM watch_output_intent WHERE expires_ms<=?',(now_ms,))
 key=(identity[0],identity[4],identity[5],identity[6])
 row=db.execute('SELECT owner,profile,conversation,peer,epoch,rid,pid,digest FROM watch_output_intent WHERE owner=? AND epoch=? AND rid=? AND pid=?',key).fetchone()
 if row is not None:
  if not continuing or tuple(row)!=identity:raise OutputRefused('playback_intent_already_finished')
  return
 if continuing or offset!=0:raise OutputRefused('fresh_playback_intent_required')
 db.execute('INSERT INTO watch_output_intent VALUES(?,?,?,?,?,?,?,?,?)',(*identity,expires_ms))
