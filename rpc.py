"""Ordinary bundled Codex app-server stdio client. Never reads auth/config/socket files."""
import json,os,select,signal,subprocess,time,threading
CODEX='/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex'
class Rpc:
 def __init__(self,stderr,experimental=False):
  self.close_lock=threading.Lock();self.closed=False;self.on_request=None
  self.p=subprocess.Popen([CODEX,'app-server','--listen','stdio://'],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=stderr,start_new_session=True)
  os.set_blocking(self.p.stdout.fileno(),False);self.buf=b'';self.events=[];self.seq=0
  try:
   self.call('initialize',{'clientInfo':{'name':'biggy-chief-bridge','version':'0.1'},'capabilities':{'experimentalApi':experimental}},10)
   self.write({'method':'initialized','params':{}})
  except Exception:
   self.close();raise
 def write(self,obj):self.p.stdin.write((json.dumps(obj)+'\n').encode());self.p.stdin.flush()
 def read(self,deadline):
  while time.monotonic()<deadline:
   if b'\n' in self.buf:
    line,self.buf=self.buf.split(b'\n',1);return json.loads(line)
   if select.select([self.p.stdout],[],[],min(.1,max(0,deadline-time.monotonic())))[0]:
    b=os.read(self.p.stdout.fileno(),65536)
    if not b:raise RuntimeError('app-server EOF')
    self.buf+=b
    if len(self.buf)>2_000_000:raise RuntimeError('protocol size bound exceeded')
  raise TimeoutError('bounded protocol deadline')
 def call(self,method,params,seconds=10):
  self.seq+=1;ident=self.seq;self.write({'id':ident,'method':method,'params':params});deadline=time.monotonic()+seconds
  while True:
   obj=self.read(deadline)
   if obj.get('id')==ident:
    if 'error' in obj:raise RuntimeError(json.dumps(obj['error']))
    return obj['result']
   if 'id' in obj and 'method' in obj: # Existing approvals remain enforced; no implicit permission.
    if self.on_request:self.on_request(obj)
    self.write({'id':obj['id'],'error':{'code':-32601,'message':'Bridge cannot approve operations; owner review required'}})
   else:self.events.append(obj)
 def close(self):
  with self.close_lock:
   if self.closed:return
   self.closed=True
   try:self.p.stdin.close();self.p.wait(timeout=1)
   except (subprocess.TimeoutExpired,OSError):
    try:os.killpg(self.p.pid,signal.SIGTERM);self.p.wait(timeout=1)
    except (subprocess.TimeoutExpired,ProcessLookupError):
     try:os.killpg(self.p.pid,signal.SIGKILL)
     except ProcessLookupError:pass
     self.p.wait(timeout=1)

   # The owned process group may contain children even after its leader exits.
   try:os.killpg(self.p.pid,signal.SIGKILL)
   except ProcessLookupError:pass
   self.p.stdout.close()
