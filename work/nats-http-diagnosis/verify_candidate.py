import json, threading, http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
import importlib.util
spec=importlib.util.spec_from_file_location('api.chief_gui.staged_http_gateway','work/nats-http-diagnosis/http_gateway_candidate.py')
gateway=importlib.util.module_from_spec(spec); spec.loader.exec_module(gateway)

def deny(handler): raise PermissionError('synthetic denial')
gateway.owner_context=deny
class H(BaseHTTPRequestHandler):
 protocol_version='HTTP/1.1'
 def log_message(self,*args): pass
 def do_POST(self): gateway.handle_http(self,urlparse(self.path),'POST')
 def do_GET(self):
  self.send_response(200);self.send_header('Content-Length','0');self.end_headers()
s=ThreadingHTTPServer(('127.0.0.1',0),H); threading.Thread(target=s.serve_forever,daemon=True).start()
c=http.client.HTTPConnection('127.0.0.1',s.server_port,timeout=3)
body=json.dumps({'clock_probe_id':'00000000-0000-4000-8000-000000000000'},separators=(',',':'))
c.request('POST','/api/chief-gui/connect/status',body,{'Content-Type':'application/json'});r=c.getresponse();print('Denied request:',r.status);r.read()
c.request('GET','/health');r=c.getresponse();print('Next request on same connection:',r.status);r.read()
c.close();s.shutdown();s.server_close()
