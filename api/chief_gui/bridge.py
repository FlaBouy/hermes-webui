"""Console-owned loopback transport; no ChatGPT credentials or private API calls."""
import hmac
import json
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOM = '212320ea54408196a7cdc61cb03f148a'

class Relay:
    def __init__(self, token, port=5017):
        self.token = token
        self.lock = getattr(self, '_lock_factory', threading.Lock)()
        self.snapshot = None
        self.last_seen = 0
        self.owner = None
        self.job = None
        relay = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_): pass
            def reply(self, status, value):
                body = json.dumps(value).encode()
                self.send_response(status)
                self.send_header('Content-Type','application/json')
                self.send_header('Cache-Control','no-store')
                self.send_header('Content-Length',str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def do_GET(self):
                if not self.authorized(): return
                if self.path == '/connect/poll':
                    service=getattr(relay,'connect_service',None)
                    try:return self.reply(200,service.poll(self.headers) if service else {'connect':None})
                    except PermissionError:return self.reply(403,{'error':'Connect binding refused'})
                    except (ValueError,RuntimeError,OSError):return self.reply(409,{'error':'Connection unavailable'})
                if self.path == '/control/poll':
                    service=getattr(relay,'control_service',None)
                    try:return self.reply(200,service.poll(self.headers) if service else {'command':None})
                    except PermissionError:return self.reply(403,{'error':'Control binding refused'})
                    except (ValueError,RuntimeError,OSError):return self.reply(409,{'error':'Control remains unavailable; no replay'})
                if self.path == '/next-call':
                    service=getattr(relay,'native_call_service',None)
                    try:return self.reply(200,{'call':service.claim(self.headers.get('X-Chief-Tab')) if service else None})
                    except (ValueError,RuntimeError,OSError):return self.reply(409,{'error':'Native Call remains locked; never replay'})
                with relay.lock:
                    if self.path == '/next':
                        owner = self.headers.get('X-Chief-Tab')
                        if owner != relay.owner: return self.reply(409, {'error':'Unbound tab'})
                        claim=getattr(relay,'claim_next',None)
                        if callable(claim):
                            try:return self.reply(200,{'job':claim(owner)})
                            except ValueError:return self.reply(409,{'error':'Unbound tab'})
                            except RuntimeError:return self.reply(503,{'error':'Durable claim unavailable; no retry'})
                        job = relay.job
                        if job and job['phase'] == 'queued':
                            job['phase'] = 'claimed'
                            return self.reply(200, {'job':dict(job)})
                        return self.reply(200, {'job':None})
                    return self.reply(404, {'error':'Unknown route'})
            def do_POST(self):
                if not self.authorized(): return
                if self.path in ('/connect/result','/connect/claim-create','/connect/bind-observer'):
                    try:
                        size=int(self.headers.get('Content-Length','0'))
                        if not 0<size<=2048:raise ValueError('body_size')
                        service=getattr(relay,'connect_service',None)
                        if service is None:raise ValueError('No connect coordinator')
                        method=service.claim_create if self.path=='/connect/claim-create' else service.bind_observer if self.path=='/connect/bind-observer' else service.result
                        return self.reply(200,method(self.headers,json.loads(self.rfile.read(size))))
                    except PermissionError:return self.reply(403,{'error':'Connect binding refused'})
                    except (ValueError,TypeError,KeyError,RuntimeError,OSError):return self.reply(409,{'error':'Connect remains unavailable'})
                if self.path == '/control/result':
                    try:
                        size=int(self.headers.get('Content-Length','0'))
                        if not 0<size<=2048:raise ValueError('body_size')
                        service=getattr(relay,'control_service',None)
                        if service is None:raise ValueError('No recovery control')
                        service.result(self.headers,json.loads(self.rfile.read(size)))
                        return self.reply(200,{'ok':True})
                    except PermissionError:return self.reply(403,{'error':'Control binding refused'})
                    except (ValueError,TypeError,KeyError,RuntimeError,OSError):return self.reply(409,{'error':'Control outcome unresolved; no replay'})
                if self.path == '/observe-call':
                    try:
                        length=int(self.headers.get('Content-Length','0'))
                        if not 0<length<=2048:raise ValueError('body_size')
                        value=json.loads(self.rfile.read(length));service=getattr(relay,'native_call_service',None)
                        if service is None:raise ValueError('No Call custody')
                        service.observe(self.headers.get('X-Chief-Tab'),value)
                        return self.reply(200,{'ok':True})
                    except (ValueError,TypeError,KeyError,RuntimeError,OSError):return self.reply(409,{'error':'Native Call outcome unresolved; never replay'})
                if self.path in ('/gui/ensure','/gui/read','/gui/submit'):
                    try:
                        length = int(self.headers.get('Content-Length','0'))
                        if not 0 < length <= 131072: raise ValueError('Invalid body size')
                        data = json.loads(self.rfile.read(length))
                        result = relay.gui_call(self.path.rsplit('/',1)[1],data,self.headers.get('X-Chief-GUI-Origin'),self.headers.get('X-Chief-GUI-Tab'))
                        return self.reply(200,result)
                    except (ValueError, KeyError, TypeError) as error:
                        return self.reply(409,{'error':str(error)})
                if self.path != '/observe': return self.reply(404, {'error':'Unknown route'})
                length = None
                size = None
                kind = 'unknown'
                def note(code, status):
                    callback=getattr(relay, 'observe_transport_result', None)
                    if callback is not None:callback(code, status, size, kind, self.headers.get('X-Chief-Tab'))
                note('STARTED', None)
                try:
                    length = int(self.headers.get('Content-Length','0'))
                    size = length if 0 <= length <= 2147483647 else None
                    if not 0 < length <= 131072:
                        note('BODY_SIZE_REJECTED',409)
                        raise ValueError('Invalid body size')
                    data = json.loads(self.rfile.read(length))
                    if isinstance(data,dict):
                        kind=data.get('kind') if data.get('kind') in ('row_shape_diagnostic','observer_health_diagnostic') else 'transcript' if 'messages' in data else 'unknown'
                    bootstrap = getattr(relay, 'observer_identity_bootstrap', None)
                    if callable(bootstrap) and bootstrap(data, self.headers.get('X-Chief-Tab')):
                        # Identity metadata only. Never refresh last accepted transcript,
                        # call state, tab owner, job or delivery receipts on this path.
                        note('BOOTSTRAP_IDENTITY_ONLY', 200)
                        return self.reply(200, {'ok': True,
                            'observation_accepted': False, 'identity_bootstrap_only': True,
                            'delivery': None, 'native_call_ended': None})
                    relay.observe(data, self.headers.get('X-Chief-Tab'))
                    service=getattr(relay,'native_call_service',None)
                    if service is not None:service.observe_snapshot(self.headers.get('X-Chief-Tab'))
                    note('ACCEPTED',200)
                    self.reply(200, {'ok':True,'delivery':relay.delivery_for_observer(self.headers.get('X-Chief-Tab')) if hasattr(relay,'delivery_for_observer')else None,'native_call_ended':service.ended_for_observer(self.headers.get('X-Chief-Tab')) if service is not None else None})
                except (ValueError, KeyError, TypeError) as error:
                    if length is None:
                        note('BODY_SIZE_REJECTED',409)
                    elif not 0 < length <= 131072:
                        pass  # Recorded without parsing the rejected body.
                    else:
                        code='INVALID_JSON' if isinstance(error,json.JSONDecodeError) else 'TAB_BINDING_REJECTED' if 'tab' in str(error).lower() else 'VALIDATION_REJECTED'
                        note(code,409)
                    self.reply(409, {'error':str(error)})
                except (OSError,RuntimeError):
                    note('RECEIVER_UNAVAILABLE',503)
                    self.reply(503,{'error':'Observer receiver unavailable'})
            def authorized(self):
                if self.headers.get('Host') != f'127.0.0.1:{relay.server.server_port}':
                    self.reply(403, {'error':'Invalid host'}); return False
                if not hmac.compare_digest(self.headers.get('X-Chief-Key',''), relay.token):
                    self.reply(403, {'error':'Unauthorized'}); return False
                return True
        self.server = ThreadingHTTPServer(('127.0.0.1',port),Handler)
        self.thread = threading.Thread(target=self.server.serve_forever,daemon=True)
        if not getattr(self, '_defer_listener', False):
            self.thread.start()
    def observe(self, data, owner):
        with self.lock:
            if not owner or data.get('room') != ROOM:
                raise ValueError('Wrong Chief room')
            if self.owner is not None and self.owner != owner:
                raise ValueError('A different tab is already bound; restart console to rebind')
            messages = data.get('messages',[])
            if len(messages)>64 or any(not isinstance(m.get('text'),str) or not m.get('id','').startswith(ROOM+'~') or m.get('speaker') not in ('Rick','Chief') for m in messages):
                raise ValueError('Invalid room messages')
            state = data.get('state','UNKNOWN')
            if state not in ('IDLE','THINKING','WORKING','RESPONDING','UNKNOWN'):
                raise ValueError('Invalid observed state')
            self.owner = owner
            self.snapshot = data
            self.last_seen = time.monotonic()
            job = self.job
            if job and data.get('job_id') == job['id']:
                phase = data.get('phase')
                if phase == 'failed' and (job.get('origin') != 'gui' or job['phase'] == 'claimed'): job.update(phase='failed',error=data.get('error','Browser send failed'))
                elif phase == 'sent' and job['phase'] == 'claimed':
                    echo = next((m for m in messages if m['id']==data.get('owner_message_id') and m['speaker']=='Rick' and m['text'].strip()==job['text'].strip()),None)
                    if not echo: raise ValueError('Owner message echo missing')
                    job.update(phase='sent',baseline=data.get('baseline',[]),owner_message_id=echo['id'])
            if job and job['phase'] == 'sent':
                index = next((i for i,m in enumerate(messages) if m['id']==job['owner_message_id']),None)
                replies = [m for m in messages[index+1:] if m['speaker']=='Chief' and m['id'] not in job['baseline']] if index is not None else []
                if replies and state == 'IDLE' and job.get('origin') != 'gui':
                    job.update(phase='replied',reply_id=replies[-1]['id'])
    def submit(self, text):
        with self.lock:
            if hasattr(self, '_admit_console_submit'): self._admit_console_submit(text)
            if time.monotonic()-self.last_seen>5 or self.snapshot is None: raise RuntimeError('Chief browser link unavailable')
            if self.job and self.job['phase'] not in ('replied','failed'): raise RuntimeError('Chief request already pending; no automatic resend')
            self.job = {'id':str(uuid.uuid4()),'text':text,'phase':'queued'}
            return self.job['id']
    def read(self):
        with self.lock:
            if time.monotonic()-self.last_seen>5 or self.snapshot is None: raise RuntimeError('Chief browser link unavailable; open the bound Master Chief tab')
            return dict(self.snapshot,job=dict(self.job) if self.job else None)
    def close(self):
        if self.thread.is_alive():
            self.server.shutdown()
        self.server.server_close()
        if self.thread.is_alive():
            self.thread.join(timeout=3)
