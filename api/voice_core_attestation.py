"""One-use server-side attestation for exact Realtime Core phase input.

Private candidate only: the trusted local caller registers a phase immediately
before sending it; only a separately authenticated Core peer may claim it. A
restart or any uncertain claim is never replayed. No HTTP route is installed.
"""
import hashlib,hmac,ipaddress,json,re,threading

class AttestationRefused(ValueError):pass
def _hash(value):return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()
def _id(s):return isinstance(s,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,128}',s) is not None

class CorePhaseAttestor:
 def __init__(self,*,secret,peers,journal,authorize):
  if not isinstance(secret,str) or len(secret)<32 or not callable(authorize) or not callable(getattr(journal,'status',None)):raise AttestationRefused('attestor_configuration_invalid')
  try:self.peers=frozenset(str(ipaddress.ip_address(p)) for p in peers)
  except Exception:raise AttestationRefused('attestor_configuration_invalid') from None
  if not self.peers:raise AttestationRefused('attestor_configuration_invalid')
  self.__secret=secret;self.journal=journal;self.authorize=authorize;self.lock=threading.Lock();self.pending={}
 def authenticated(self,peer,authorization):
  try:peer=str(ipaddress.ip_address(peer))
  except (ValueError,TypeError):return False
  return peer in self.peers and isinstance(authorization,str) and hmac.compare_digest(authorization,'Bearer '+self.__secret)
 def register(self,payload):
  if not isinstance(payload,dict) or payload.get('schema')!='core.voice-realtime.binding.v1' or payload.get('source')!='biggy_voice_realtime' or payload.get('source_kind')!='realtime_voice_v1' or payload.get('core_phase') not in {'admission','disposition'} or not all(_id(payload.get(k)) for k in ('session_id','turn_id','request_id')):raise AttestationRefused('phase_invalid')
  rid=payload['request_id'];phase=payload['core_phase'];sid=payload['session_id'];tid=payload['turn_id'];expected='admission_started' if phase=='admission' else 'disposition_started'
  state=self.journal.status(rid)
  if not state or state['state']!=expected:raise AttestationRefused('phase_unavailable')
  self.authorize(sid,tid,rid,payload['input_hash']);digest=_hash(payload)
  with self.lock:
   key=(rid,phase)
   if key in self.pending:raise AttestationRefused('phase_already_registered')
   self.pending[key]={'session_id':sid,'turn_id':tid,'request_id':rid,'phase':phase,'payload_sha256':digest,'input_hash':payload['input_hash'],'state':'available'}
  return digest
 def claim(self,*,peer,authorization,body):
  if not self.authenticated(peer,authorization):raise AttestationRefused('claim_unauthorized')
  if not isinstance(body,dict) or set(body)!={'session_id','turn_id','request_id','phase','payload_sha256'} or not all(_id(body.get(k)) for k in ('session_id','turn_id','request_id')) or body.get('phase') not in {'admission','disposition'} or not isinstance(body.get('payload_sha256'),str) or not re.fullmatch(r'[a-f0-9]{64}',body['payload_sha256']):raise AttestationRefused('claim_invalid')
  key=(body['request_id'],body['phase'])
  with self.lock:
   row=self.pending.get(key)
   if not row or row['state']!='available' or any(row[k]!=body[k] for k in body):raise AttestationRefused('claim_unavailable')
   row['state']='claiming';snapshot=dict(row)
  try:
   state=self.journal.status(snapshot['request_id']);expected='admission_started' if snapshot['phase']=='admission' else 'disposition_started'
   if not state or state['state']!=expected:raise AttestationRefused('phase_unavailable')
   self.authorize(snapshot['session_id'],snapshot['turn_id'],snapshot['request_id'],snapshot['input_hash'])
  except Exception:
   with self.lock:row['state']='failed'
   raise AttestationRefused('claim_unconfirmed_no_replay') from None
  with self.lock:
   if row['state']!='claiming':raise AttestationRefused('claim_unavailable')
   row['state']='consumed'
  return {'schema':'core.voice-realtime.attestation.v1','attested':True,**body}
 def consumed(self,request_id,phase,digest):
  with self.lock:
   row=self.pending.get((request_id,phase))
   return bool(row and row['state']=='consumed' and hmac.compare_digest(row['payload_sha256'],digest))
