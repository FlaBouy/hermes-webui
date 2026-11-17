"""Prototype of a local physical Stop edge, restricted to legacy sidecar audio.

No HTTP route or credential provisioning is installed here. The composition
must provide independently secured, process-bound configuration for BOTH
processes and a verified shared monotonic clock/boot identity before use.
"""
import hmac,re,secrets,threading,time,uuid

class PedalStopRefused(ValueError):pass

class PedalStopGate:
    def __init__(self,manager,*,credential,boot_id,pedal_instance,clock_ns=time.monotonic_ns,wall_ns=time.time_ns,max_age_ns=2_000_000_000,max_clock_skew_ns=100_000_000):
        if (not isinstance(credential,str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',credential)
            or not isinstance(boot_id,str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',boot_id)
            or not isinstance(pedal_instance,str) or not re.fullmatch(r'[a-f0-9]{32}',pedal_instance)
            or not isinstance(max_age_ns,int) or isinstance(max_age_ns,bool) or not 0<max_age_ns<=5_000_000_000
            or not isinstance(max_clock_skew_ns,int) or isinstance(max_clock_skew_ns,bool) or not 0<=max_clock_skew_ns<=100_000_000):
            raise PedalStopRefused('pedal_gate_configuration_invalid')
        sidecar_instance=getattr(manager,'instance',None)
        if not isinstance(sidecar_instance,str) or not re.fullmatch(r'[a-f0-9]{32}',sidecar_instance):raise PedalStopRefused('sidecar_instance_invalid')
        self.manager=manager;self.credential=credential;self.boot_id=boot_id;self.pedal_instance=pedal_instance;self.sidecar_instance=sidecar_instance;self.gate_instance=secrets.token_hex(16)
        self.clock_ns=clock_ns;self.wall_ns=wall_ns;self.max_age_ns=max_age_ns;self.max_clock_skew_ns=max_clock_skew_ns;self.lock=threading.Lock();self.last_sequence=0;self.last_edge=-1;self.nonces={}

    def stop(self,credential,event):
        if not isinstance(credential,str) or not hmac.compare_digest(self.credential,credential):raise PedalStopRefused('pedal_auth_refused')
        fields={'boot_id','pedal_instance','sidecar_instance','gate_instance','sequence','edge_ns','edge_wall_ns','nonce'}
        if (not isinstance(event,dict) or set(event)!=fields or event.get('boot_id')!=self.boot_id
            or event.get('pedal_instance')!=self.pedal_instance
            or event.get('sidecar_instance')!=self.sidecar_instance or getattr(self.manager,'instance',None)!=self.sidecar_instance
            or event.get('gate_instance')!=self.gate_instance
            or not isinstance(event.get('sequence'),int) or isinstance(event.get('sequence'),bool) or event['sequence']<1
            or not isinstance(event.get('edge_ns'),int) or isinstance(event.get('edge_ns'),bool) or event['edge_ns']<0
            or not isinstance(event.get('edge_wall_ns'),int) or isinstance(event.get('edge_wall_ns'),bool) or event['edge_wall_ns']<0):
            raise PedalStopRefused('pedal_event_invalid')
        try:valid_nonce=str(uuid.UUID(event['nonce']))==event['nonce']
        except (ValueError,TypeError,KeyError,AttributeError):valid_nonce=False
        if not valid_nonce:raise PedalStopRefused('pedal_event_invalid')
        with self.lock:
            now=self.clock_ns();wall=self.wall_ns();edge=event['edge_ns'];wall_age=wall-event['edge_wall_ns'];age=now-edge
            self.nonces={key:when for key,when in self.nonces.items() if now-when<=self.max_age_ns}
            if (edge>now or age>self.max_age_ns or wall_age<0 or wall_age>self.max_age_ns
                or abs(wall_age-age)>self.max_clock_skew_ns or event['sequence']<=self.last_sequence or edge<=self.last_edge
                or event['nonce'] in self.nonces or len(self.nonces)>=256):
                raise PedalStopRefused('pedal_event_stale_or_replayed')
            # Consume before action. On any error the event is unknown and is
            # not automatically replayed against a potentially newer output.
            self.last_sequence=event['sequence'];self.last_edge=edge;self.nonces[event['nonce']]=edge
        return self.manager.request_stop_before_edge(edge)

class PedalStopRegistry:
    """One explicitly authenticated pedal process per sidecar incarnation.

    Re-registering the same process is idempotent and does not reset replay
    fences. A different process gets a fresh gate; old edges cannot follow it.
    """
    def __init__(self,manager,*,credential,boot_id,clock_ns=time.monotonic_ns,wall_ns=time.time_ns):
        self.manager=manager;self.credential=credential;self.boot_id=boot_id;self.clock_ns=clock_ns;self.wall_ns=wall_ns
        self.lock=threading.Lock();self.gate=None
    def _auth(self,credential):
        if not isinstance(credential,str) or not isinstance(self.credential,str) or not hmac.compare_digest(self.credential,credential):raise PedalStopRefused('pedal_auth_refused')
    def register(self,credential,body):
        self._auth(credential)
        if (not isinstance(body,dict) or set(body)!={'boot_id','pedal_instance'} or body.get('boot_id')!=self.boot_id
            or not isinstance(body.get('pedal_instance'),str) or not re.fullmatch(r'[a-f0-9]{32}',body['pedal_instance'])):
            raise PedalStopRefused('pedal_registration_invalid')
        with self.lock:
            if self.gate is None or self.gate.pedal_instance!=body['pedal_instance']:
                self.gate=PedalStopGate(self.manager,credential=self.credential,boot_id=self.boot_id,pedal_instance=body['pedal_instance'],clock_ns=self.clock_ns,wall_ns=self.wall_ns)
            return {'boot_id':self.boot_id,'pedal_instance':self.gate.pedal_instance,'sidecar_instance':self.gate.sidecar_instance,'gate_instance':self.gate.gate_instance}
    def stop(self,credential,event):
        self._auth(credential)
        with self.lock:
            if self.gate is None:raise PedalStopRefused('pedal_registration_required')
            return self.gate.stop(credential,event)
