import time
import io,json,threading
from pathlib import Path
import server
import os
if os.getenv("OPENCODE_TEST_STRICT_AUTH") == "1":
 import api.local_trust as local_trust
 local_trust.anonymous_local_browser_allowed=lambda handler:False
from urllib.parse import urlparse
from api import opencode_runtime
from api import opencode_recovery

if os.getenv('OPENCODE_TEST_CRASH_AFTER_ADMISSION') == '1':
 from api.opencode_start_fence import StartFence
 _real_start_guarded=StartFence.start_guarded
 def _crash_after_guarded(self,*args,**kwargs):
  _real_start_guarded(self,*args,**kwargs)
  os._exit(86)
 StartFence.start_guarded=_crash_after_guarded

TEST_LATE_RELEASE=threading.Event()
CAPTURE=Path("/Users/rick/hermes-webui/work/opencode-live-harness/late-gui-request.json")

class NoVoiceHandler(server.Handler):
 def do_GET(self):
  path=urlparse(self.path).path
  if path in ('/static/ui.js','/static/messages.js'):
   source=(Path(__file__).parent / path.lstrip('/')).read_text()
   for signature in ('function autoReadLastAssistant(){','function speakMessage(btn){','function playNotificationSound(){','function playAttentionSound(key){'):
    source=source.replace(signature,signature+'return;')
   payload=source.encode();self.send_response(200);self.send_header('Content-Type','text/javascript');self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload);return
  return super().do_GET()
 def do_POST(self):
  path=urlparse(self.path).path.lower()
  if path == '/__isolated_test/release':
   length=int(self.headers.get('Content-Length','0'))
   if length:self.rfile.read(length)
   TEST_LATE_RELEASE.set();self.send_response(204);self.send_header('Content-Length','0');self.end_headers();return
  if path == '/api/chat/start':
   length=int(self.headers.get('Content-Length','0'))
   raw=self.rfile.read(length)
   try:body=json.loads(raw)
   except ValueError:body={}
   if body.get('message')=='Synthetic GUI late-arrival test':
    CAPTURE.write_text(json.dumps(body));TEST_LATE_RELEASE.wait(50)
   prior=self.rfile;self.rfile=io.BytesIO(raw)
   try:return super().do_POST()
   finally:self.rfile=prior
  if any(x in path for x in ('speak','tts','audio','voice')):
   length=int(self.headers.get('Content-Length','0'))
   if length:self.rfile.read(min(length,1000000))
   self.send_response(204);self.send_header('Content-Length','0');self.end_headers();return
  return super().do_POST()

def simulated_native(session_id,prompt,model,workspace,stream_id,attachments=None,**kw):
 # No model, NATS, speaker, external network, or real native engine calls.
 from api.models import get_session
 session=get_session(session_id);profile=getattr(session,'profile',None)
 opencode_recovery.update(profile,stream_id,session_id=session_id,phase='synthetic-running')
 time.sleep(20)
 opencode_recovery.worker_finished(stream_id)

if os.getenv('OPENCODE_TEST_REAL_NATIVE') != '1':
 opencode_runtime.run_stream=simulated_native
else:
 # Synthetic settings only; the native worker and LM Studio execution are real.
 opencode_runtime.inherited_settings=lambda session,model,model_provider: {
  'model':'qwen/qwen3.5-35b-a3b','provider':'lmstudio',
  'base_url':'http://127.0.0.1:1234/v1','context':32768,
  'profile_home':'/Users/rick/hermes-webui/work/opencode-live-harness/home'}
if os.getenv('OPENCODE_TEST_NATIVE_ISOLATED') == '1':
 import base64,queue,urllib.request
 from api import opencode_transport
 class IsolatedNative(opencode_transport.OpenCodeProcess):
  def __init__(self,*,workspace,settings,profile_home):
   self.session_id=None;self.native_session_id=None;self.events=queue.Queue()
   self._response=None;self._closed=False;self.submit_lock=threading.Lock();self.process=None
   self.workspace=str(Path(workspace).resolve());self.base='http://127.0.0.1:14096'
   self._opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
   self._auth='Basic '+base64.b64encode(b'opencode:synthetic-local-test').decode()
   if not self.request('GET','/global/health').get('healthy'):raise RuntimeError('Isolated native engine unavailable')
  def request(self,method,path,body=None):
   result=super().request(method,path,body)
   if os.getenv('OPENCODE_TEST_CRASH_AFTER_NATIVE')=='1' and method=='POST' and path.endswith('/prompt_async'):
    os._exit(87)
   return result
 opencode_transport.OpenCodeProcess=IsolatedNative
 opencode_runtime.OpenCodeProcess=IsolatedNative

server.STATE_DIR.mkdir(parents=True,exist_ok=True)
server.SESSION_DIR.mkdir(parents=True,exist_ok=True)
srv=server.QuietHTTPServer(('127.0.0.1',18789),NoVoiceHandler)
print('ISOLATED_GUI_READY',flush=True)
try:srv.serve_forever()
finally:srv.server_close()
