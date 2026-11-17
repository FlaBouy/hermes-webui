"""Isolated policy protocol proof. No production adapter or cloud destination."""
from dataclasses import dataclass
import hashlib,json,re,threading,time,uuid,ipaddress
from .limits import LIMITS
POLICY='synthetic-policy-v1'
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()
class Denied(Exception):pass
@dataclass(frozen=True)
class Candidate:
    payload:str
    binding:str
    destination:str
    policy:str
class Gate:
    def __init__(self,*,local_review=False):self.local_review=local_review;self.grants={};self.audit=[];self.lock=threading.Lock();self.policy=POLICY;self.prepared=set()
    def event(self,result,**metadata):self.audit.append({'result':result,**metadata})
    def prepare(self,*args,**kwargs):
        try:return self._prepare(*args,**kwargs)
        except Denied:
            self.event("blocked",stage="preparation");raise
    def _prepare(self,text,spans,*,scope,destination,complete=True,scanner_ok=True):
        if self.policy!=POLICY or not scanner_ok or not complete:raise Denied('Unverified policy or incomplete scan')
        if destination!='synthetic-local-sink':raise Denied('Destination not in isolated proof allowlist')
        if scope not in ['private-pii','public']:raise Denied('Local-only or unknown confidentiality')
        if len(text.encode())>LIMITS["scan_text_bytes"]:raise Denied('Input exceeds bound')
        if re.search(r'(?i)(?:sk-(?:test|proj)-[a-z0-9_-]{12,}|password\s*[:=]|api[_ -]?key\s*[:=]|BEGIN .*PRIVATE KEY|PLC program|control narrative|electrical drawing)',text):raise Denied('Secret or engineering content requires local handling')
        if not self.local_review:
            from .classification import local_only_reasons
            if local_only_reasons(text,spans):raise Denied('Protected content requires local handling')
        local_routing=[]
        for match in re.finditer(r'(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])',text):
            try:addr=ipaddress.ip_address(match[0])
            except ValueError:continue
            if addr.is_private:
                if not self.local_review:raise Denied('Internal address requires local handling')
                local_routing.append(match.span())
        for match in re.finditer(r'[0-9a-fA-F]*:[0-9a-fA-F:.%]+',text):
            try:addr=ipaddress.ip_address(match[0].split('%')[0])
            except ValueError:continue
            if addr.is_private or addr.is_link_local or addr.is_loopback:
                if not self.local_review:raise Denied('Internal IPv6 address requires local handling')
                local_routing.append(match.span())
        protected=set()
        for span in spans:
            a,b=span['start'],span['end']
            if type(a)!=int or type(b)!=int or not 0<=a<b<=len(text):raise Denied('Malformed spans')
            protected.update(range(a,b))
        if any(not set(range(a,b)).issubset(protected) for a,b in local_routing):raise Denied('Private routing metadata was not fully masked')
        if scope=='private-pii' and not protected:raise Denied('No verified redaction; local review required')
        # Merge overlapping masks without leaking content across span boundaries.
        runs=[]
        for i in sorted(protected):
            if not runs or i>runs[-1][1]:runs.append([i,i+1])
            else:runs[-1][1]=i+1
        payload=text
        for n,(a,b) in reversed(list(enumerate(runs))):payload=payload[:a]+f'[PRIVATE_{n}]'+payload[b:]
        binding=digest({'purpose':'local-review' if self.local_review else 'outbound-proof','source':text,'payload':payload,'spans':spans,'scope':scope,'destination':destination,'policy':self.policy})
        self.event('prepared',binding=binding,destination=destination,policy=self.policy)
        c=Candidate(payload,binding,destination,self.policy)
        self.prepared.add(digest(c.__dict__))
        return c
    def approve_reviewed_fixture(self,candidate,*,expires_in=30):
        """Trusted test-only stand-in for owner approval; not an authentication UI."""
        if digest(candidate.__dict__) not in self.prepared or candidate.policy!=self.policy:raise Denied("Candidate was not prepared under current policy")
        token=uuid.uuid4().hex
        with self.lock:self.grants[token]=(digest(candidate.__dict__),time.monotonic()+expires_in)
        self.event('fixture-owner-approved',binding=candidate.binding)
        return token
    def transmit(self,*args,**kwargs):
        try:return self._transmit(*args,**kwargs)
        except Denied:
            self.event("blocked",stage="transmission");raise
    def _transmit(self,candidate,token,connector):
        if self.local_review:raise Denied("Local review cannot transmit")
        with self.lock:
            grant=self.grants.pop(token,None)
            if candidate.policy!=self.policy or self.policy!=POLICY or grant is None or grant[0]!=digest(candidate.__dict__) or time.monotonic()>grant[1]:raise Denied('Missing, stale, altered or consumed approval')
        # Reservation is consumed even if the connector outcome is unknown; no automatic replay.
        try:result=connector(candidate.destination,candidate.payload)
        except Exception:
            self.event('transmission-unknown',binding=candidate.binding);raise
        self.event('transmitted',binding=candidate.binding,destination=candidate.destination)
        return result
