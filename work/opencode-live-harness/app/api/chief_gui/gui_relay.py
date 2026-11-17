"""Additive candidate. No login, remote listener or production mutations."""
import time
import uuid
if __package__:
    from .bridge import Relay, ROOM
    from .exclusive_marker import ExclusiveMarker
else:
    from bridge import Relay, ROOM
    from exclusive_marker import ExclusiveMarker

SCHEMA = 'chief.gui-relay.v1'

class GuiRelay(Relay):
    def __init__(self, token, gui_origin, port=5017):
        self.gui_origin = gui_origin
        self.gui_owner = None
        self.receipts = {}
        self.experiment = None
        self.experiment_profile = None
        super().__init__(token, port)

    def gui_call(self, method, data, origin, tab):
        if not self.gui_origin or origin != self.gui_origin or not tab:
            raise ValueError('GUI origin/machine mapping not qualified')
        if data.get('schema') != SCHEMA or data.get('room') != ROOM:
            raise ValueError('Wrong schema or room')
        with self.lock:
            identity = (origin, str(tab))
            if self.gui_owner and self.gui_owner != identity:
                raise ValueError('Different GUI tab already bound')
            self.gui_owner = identity
            base = dict(schema=SCHEMA, room=ROOM, observed_at_ms=int(time.time()*1000))
            if method == 'submit':
                rid, text = data.get('request_id'), data.get('text')
                try: uuid.UUID(rid)
                except (ValueError, TypeError, AttributeError): raise ValueError('Invalid RID')
                if not isinstance(text,str) or not text.strip() or len(text)>8000:
                    raise ValueError('Invalid text')
                old = self.receipts.get(rid)
                if old:
                    if old['text'] != text: raise ValueError('RID conflict')
                    return dict(old['receipt'])
                if len(self.receipts)>=1024: raise ValueError('Receipt capacity; no eviction of uncertain jobs')
                if self.job and self.job['phase'] not in ('replied','failed'):
                    return dict(base,request_id=rid,accepted=False,outcome='rejected_before_queue',error='busy')
                if self.snapshot is None or time.monotonic()-self.last_seen>5:
                    return dict(base,request_id=rid,accepted=False,outcome='rejected_before_queue',error='disconnected')
                experimental = data.get('mode') == 'exclusive_marker_echo'
                if self.experiment is not None and not experimental:
                    return dict(base,request_id=rid,accepted=False,outcome='rejected_before_queue',error='exclusive experiment reserved; normal submit blocked')
                if experimental:
                    exp = self.experiment
                    if exp and self.clock_expired():exp.unknown('experimental offer timeout')
                    if exp and self.snapshot['messages']!=exp.baseline:exp.unknown('baseline changed before submission')
                    if not exp or exp.phase!='prepared' or rid!=exp.request_id or text!=exp.prompt or data.get('profile')!=self.experiment_profile:
                        return dict(base,request_id=rid,accepted=False,outcome='rejected_before_queue',error='experiment not armed or binding mismatch')
                self.job = dict(id=str(uuid.uuid4()),text=text,phase='queued',request_id=rid,origin='gui',started=time.monotonic())
                if experimental:
                    self.job['experimental']=True
                    self.experiment.accepted('accepted')
                receipt=dict(base,request_id=rid,accepted=True,outcome='accepted')
                self.receipts[rid]=dict(text=text,receipt=receipt,job=self.job)
                return dict(receipt)
            if method not in ('read','ensure'): raise ValueError('Unknown method')
            fresh=self.snapshot is not None and time.monotonic()-self.last_seen<=5
            job=self.job
            unknown=bool(job and job.get('origin')=='gui' and job['phase'] not in ('replied','failed') and time.monotonic()-job['started']>30)
            connection='unknown' if unknown else 'disconnected' if not fresh else 'busy' if job and job['phase'] not in ('replied','failed') else 'ready'
            result=dict(base,connection=connection,messages=self.snapshot.get('messages',[]) if fresh else [])
            if job:
                result['job']={k:v for k,v in job.items() if k in ('request_id','phase','owner_message_id','reply_id','correlation')}
            if unknown: result['capability_gap']='exact_reply_link_missing_or_send_outcome_unknown'
            if job and job.get('experimental') and self.experiment:
                result['experimental_job']=self.experiment.receipt()
                if self.experiment.phase=='unknown':result['connection']='unknown'
            if self.experiment and self.experiment.phase=='prepared':
                if self.clock_expired():
                    self.experiment.unknown('armed offer timeout')
                    result['connection']='unknown'
                else:result['experimental_offer']=dict(request_id=self.experiment.request_id,text=self.experiment.prompt,mode='exclusive_marker_echo',profile=self.experiment_profile,schema=SCHEMA,room=ROOM,expires_after_seconds=30)
            return result

    # Staged base guards GUI completion inside its existing observation lock.
    def clock_expired(self):return self.experiment.clock()-self.experiment.started>30

    def _admit_console_submit(self, text):
        # Called by staged base under the shared lock before any job creation.
        if self.experiment is not None:raise RuntimeError('Exclusive experimental slot reserved; console draft not sent')

    def read(self):
        data=super().read()
        with self.lock:
            if self.experiment:
                data['experimental_job']=self.experiment.receipt()
        return data
    def arm_experiment(self, profile, room, *, exclusive=False):
        """Local operator preflight only. Not exposed as a browser/HTTP route."""
        with self.lock:
            if not profile or room!=ROOM or exclusive is not True:raise ValueError('Unqualified exclusive profile/room')
            if self.job and self.job['phase'] not in ('replied','failed'):raise ValueError('Pending slot occupied')
            if self.experiment is not None:raise ValueError('Only one experimental submission per process')
            if not self.snapshot or time.monotonic()-self.last_seen>5:raise ValueError('Stale browser link')
            if len(self.snapshot['messages'])>62:raise ValueError('Baseline exceeds 62-row capacity; no prompt armed or sent')
            self.experiment=ExclusiveMarker(self.snapshot['messages'],enabled=True)
            self.experiment_profile=profile
            return dict(request_id=self.experiment.request_id,text=self.experiment.prompt,mode='exclusive_marker_echo',profile=profile,schema=SCHEMA,room=ROOM)

    def observe(self, data, owner):
        super().observe(data, owner)
        with self.lock:
            if self.job and self.job.get('experimental'):
                if self.job['phase']=='failed':self.experiment.unknown('browser refused experimental send; no retry')
                else:self.experiment.observe(data['room'],data['messages'])

    def confirm_experimental_final(self, request_id, reply_id, profile, *, owner_confirmed=False):
        """Separate local operator evidence gate, never a page-controlled flag."""
        with self.lock:
            exp=self.experiment
            if not exp or request_id!=exp.request_id or profile!=self.experiment_profile or owner_confirmed is not True:
                raise ValueError('Explicit final evidence and exact binding required')
            if not self.job or not self.job.get('experimental') or self.job['phase']!='sent':
                return exp.unknown('submission not confirmed sent')
            if reply_id!=exp.reply_id:return exp.unknown('reply ID mismatch')
            receipt=exp.observe(ROOM,self.snapshot['messages'],authoritative_final=True)
            # Never change normal job to replied or forge exact_reply_link.
            return receipt

