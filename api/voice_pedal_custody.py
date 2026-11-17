"""Local pedal producer reservation: no inferred user or acoustic receipt."""
import hashlib,os,secrets,threading,uuid
from api.voice_shared_config import open_configured_shared_journal

class PedalCustodyRefused(ValueError):pass

class PedalCustody:
 def __init__(self,path):
  self.pid=os.getpid();self.instance=secrets.token_hex(16);self.store=open_configured_shared_journal(path)
 def reserve(self):
  if os.getpid()!=self.pid:raise PedalCustodyRefused('pedal_process_changed')
  token=secrets.token_urlsafe(32);identity={'transport':'legacy_pedal','pedal_instance':self.instance,'operation_id':str(uuid.uuid4()),'close_sha256':hashlib.sha256(token.encode()).hexdigest()}
  with self.store.transaction():self.store.claim_legacy_pedal(identity)
  return PedalTicket(self,identity,token)

class PedalTicket:
 def __init__(self,owner,identity,token):
  self.owner=owner;self.identity=identity;self.token=token;self.lock=threading.Lock();self.children=[];self.closed=False;self.released=False;self.spawn_uncertain=False;self.waiter_started=False
 def popen(self,popen,*args,**kwargs):
  # Atomic with finish; Stop itself never waits on this lock.
  with self.lock:
   if self.closed or os.getpid()!=self.owner.pid:raise PedalCustodyRefused('pedal_output_closed')
   self.spawn_uncertain=True
   kwargs={**kwargs,'start_new_session':True}
   child=popen(*args,**kwargs);self.children.append(child)
   if os.getpgid(child.pid)!=child.pid:raise PedalCustodyRefused('pedal_group_identity_unavailable')
   self.spawn_uncertain=False;return child
 def abandon(self):
  # A failed transfer to a background worker cannot prove no launch occurred.
  with self.lock:
   self.closed=True
   try:
    with self.owner.store.transaction():self.owner.store.mark_shared_turn_unknown(self.identity)
   except Exception:pass

 def finish(self,*,start_waiter=True):
  if os.getpid()!=self.owner.pid:raise PedalCustodyRefused('pedal_process_changed')
  with self.lock:
   if self.released:return True
   self.closed=True
   try:
    if self.spawn_uncertain:raise PedalCustodyRefused('pedal_spawn_uncertain')
    for child in self.children:
     if child.poll() is None:raise PedalCustodyRefused('pedal_child_unsettled')
     child.wait(timeout=0)
     try:os.killpg(child.pid,0)
     except ProcessLookupError:pass
     else:raise PedalCustodyRefused('pedal_group_unsettled')
    with self.owner.store.transaction():self.owner.store.release_legacy_pedal(self.identity,self.token)
    self.token='';self.released=True;return True
   except Exception:
    try:
     with self.owner.store.transaction():self.owner.store.mark_shared_turn_unknown(self.identity)
    except Exception:pass
    should_wait=start_waiter and not self.spawn_uncertain and bool(self.children) and not self.waiter_started
    if should_wait:self.waiter_started=True
  if should_wait:
   # No signal and no network: this worker only observes exact tracked children
   # and their process groups after output creation has been permanently closed.
   def wait_exact():
    import time
    deadline=time.monotonic()+30
    while time.monotonic()<deadline:
     if self.finish(start_waiter=False):return
     time.sleep(.2)
   try:threading.Thread(target=wait_exact,daemon=True).start()
   except Exception:pass
  return False
