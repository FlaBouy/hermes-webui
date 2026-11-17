"""Read-only privacy-gate telemetry. Visibility never changes enforcement.

A gate runtime owns its lease and fixed event vocabulary. No HTTP producer or
activation endpoint exists. Missing/stale runtime evidence is never 'active'.
"""
from collections import deque
import secrets
import threading
import time

BOUNDARIES=frozenset({'native','core','web','model','speech','tools'})
SCHEMA = 'biggy.security-gate.monitor.v1'
PHASES = frozenset({'scanning','awaiting_review','approved','sending','blocked','sent','error','local_answering','local_answered'})
REASONS = frozenset({'none','private_review','local_only','unsupported_content','source_changed','scan_failed','delivery_uncertain','completed','owner_approved'})
SCOPES = frozenset({'mail-export','records-export','mail-inspection','public-search','local-conversation'})


class Monitor:
    def __init__(self, *, clock=time.monotonic, wall=time.time):
        self.clock = clock
        self.wall = wall
        self.lock = threading.Lock()
        self.token = None
        self.deadline = 0
        self.environment = None
        self.coverage = []
        self.outbound_holds=[]
        self.policy = None
        self.public_search = None
        self.events = deque(maxlen=12)
        self.jobs = {}
        self.counts = {k: 0 for k in ('scanned','blocked','approved','sent','errors')}
        self.sequence = 0
        self.updated = None

    def attach(self, *, environment, coverage, policy, outbound_holds=None, public_search=None):
        if environment not in ('isolated','production','local-only') or not isinstance(coverage,list) or not coverage or len(set(coverage))!=len(coverage) or any(s not in SCOPES for s in coverage) or policy != 'privacy-gate-v1':
            raise ValueError('Qualified runtime coverage required')
        if public_search not in (None,'duckduckgo'):raise ValueError('Fixed public search provider required')
        outbound_holds=[] if outbound_holds is None else outbound_holds
        if not isinstance(outbound_holds,list) or any(x not in BOUNDARIES for x in outbound_holds) or len(set(outbound_holds))!=len(outbound_holds):raise ValueError('Fixed outbound boundaries required')
        with self.lock:
            if self.token and self.clock() <= self.deadline:
                raise ValueError('One accountable gate runtime required')
            self.token=secrets.token_hex(32);self.environment=environment;self.coverage=list(coverage);self.policy=policy;self.outbound_holds=list(outbound_holds);self.public_search=public_search
            self.events.clear();self.jobs.clear();self.counts={k:0 for k in self.counts};self.sequence=0
            self.deadline=self.clock()+10;self.updated=self.wall()
            return self.token

    def _check(self, token):
        if not isinstance(token,str) or not self.token or not secrets.compare_digest(token,self.token) or self.clock()>self.deadline:
            raise ValueError('Runtime lease unavailable')

    def heartbeat(self, token):
        with self.lock:
            self._check(token);self.deadline=self.clock()+10;self.updated=self.wall()

    def emit(self, token, *, job, phase, reason='none', redactions=0, boundary=None):
        # IDs are opaque internal handles; they never reach the response. Free text,
        # filenames, addresses, prompt bodies and detector spans are not accepted.
        if not isinstance(job,str) or not job or len(job)>160 or phase not in PHASES or reason not in REASONS or type(redactions) is not int or not 0<=redactions<=100000:
            raise ValueError('Only fixed safe telemetry fields are accepted')
        if boundary is not None and boundary not in BOUNDARIES:raise ValueError('Fixed outbound boundary required')
        with self.lock:
            self._check(token)
            if job not in self.jobs and len(self.jobs)>=256:
                raise ValueError('Monitor job budget reached')
            prior=self.jobs.get(job)
            if prior==phase:return
            terminal={'blocked','sent','error','local_answered'}
            if prior in terminal:raise ValueError('Terminal telemetry cannot be replayed')
            allowed={None:{'scanning','local_answering'},'local_answering':{'local_answered','error'},'scanning':{'awaiting_review','blocked','error'},'awaiting_review':{'approved','blocked','error'},'approved':{'sending','blocked','error'},'sending':{'sent','blocked','error'}}
            if phase not in allowed.get(prior,set()):raise ValueError('Invalid telemetry transition')
            self.jobs[job]=phase;self.sequence+=1;self.updated=self.wall();self.deadline=self.clock()+10
            if phase=='awaiting_review':self.counts['scanned']+=1
            if phase=='blocked':self.counts['blocked']+=1
            if phase=='approved':self.counts['approved']+=1
            if phase=='sent':self.counts['sent']+=1
            if phase=='error':self.counts['errors']+=1
            self.events.append({'sequence':self.sequence,'phase':phase,'reason':reason,'redactions':redactions,'at':self.updated,'boundary':boundary})

    def detach(self, token):
        with self.lock:
            self._check(token);self.token=None;self.deadline=0;self.updated=self.wall()

    def snapshot(self):
        with self.lock:
            attached=self.token is not None
            fresh=attached and self.clock()<=self.deadline
            phase=next(reversed(self.events))['phase'] if self.events else 'idle'
            return {'schema':SCHEMA,'profile':'biggy','connection':'fresh' if fresh else 'stale' if attached else 'inactive',
                    'enforcing':bool(fresh and self.environment=='production'),'environment':self.environment if attached else None,
                    'public_search':self.public_search if fresh else None,'outbound_holds':list(self.outbound_holds) if fresh else [],'coverage':list(self.coverage) if attached else [],'policy':self.policy if attached else None,
                    'phase':phase if fresh else 'unavailable' if attached else 'inactive','counts':dict(self.counts),
                    'events':list(reversed(self.events)),'updated_at':self.updated,'generated_at':self.wall(),
                    'lease_remaining_ms':max(0,int((self.deadline-self.clock())*1000)) if fresh else 0}


runtime = Monitor()


def handle_get(handler, parsed):
    from api.helpers import j
    from api.profiles import get_active_profile_name
    if get_active_profile_name()!='biggy':
        j(handler,{'error':'Biggy profile required'},status=403,extra_headers={'Cache-Control':'no-store'})
    else:
        j(handler,runtime.snapshot(),extra_headers={'Cache-Control':'no-store'})
    return True
