"""Disabled experiment: explicit marker echo, never exact_reply_link."""
import secrets
import time
import uuid
if __package__:
    from .bridge import ROOM
else:
    from bridge import ROOM

class ExclusiveMarker:
    def __init__(self, baseline, *, enabled=False, clock=time.monotonic):
        if not enabled: raise ValueError('Experimental mode requires explicit activation')
        self.clock=clock
        self.started=clock()
        self.request_id=str(uuid.uuid4())
        self.nonce=secrets.token_hex(16)
        self.marker=f'CHIEF_POC:{self.request_id}:{self.nonce}'
        self.expected_reply=f'ACK {self.marker}'
        self.prompt=f'Controlled Chief relay test. Reply with exactly: ACK {self.marker}. Do not perform any other action.'
        self.baseline=[dict(m) for m in baseline]
        self.ids={m['id'] for m in baseline}
        if len(self.ids)!=len(baseline):raise ValueError('Duplicate baseline IDs')
        if any(not m['id'].startswith(ROOM+'~') or m.get('speaker') not in ('Rick','Chief') or not isinstance(m.get('text'),str) for m in baseline):raise ValueError('Wrong baseline room')
        self.phase='prepared'
        self.owner_id=None
        self.reply_id=None
        self.error=None
    def unknown(self, reason):
        self.phase='unknown';self.error=reason
        return self.receipt()
    def accepted(self, outcome):
        if self.phase!='prepared':return self.unknown('duplicate or conflicting submission receipt')
        if outcome!='accepted':return self.unknown('unknown submission')
        self.phase='sent'
        return self.receipt()
    def observe(self, room, messages, *, authoritative_final=False):
        if self.phase in ('unknown','replied'):return self.receipt()
        if self.phase!='sent':return self.unknown('observation before acceptance')
        if self.clock()-self.started>30:return self.unknown('timeout; no resend')
        if room!=ROOM:return self.unknown('room drift')
        if len({m.get('id') for m in messages})!=len(messages):return self.unknown('duplicate message ID')
        current={m.get('id'):m for m in messages}
        if any(current.get(m['id'])!=m for m in self.baseline):return self.unknown('baseline drift or loss')
        new=[m for m in messages if m.get('id') not in self.ids]
        if any(not m.get('id','').startswith(ROOM+'~') or m.get('speaker') not in ('Rick','Chief') or not isinstance(m.get('text'),str) for m in new):return self.unknown('invalid exact-room message')
        owners=[m for m in new if m['speaker']=='Rick']
        chiefs=[m for m in new if m['speaker']=='Chief']
        if len(owners)>1 or len(chiefs)>1:return self.unknown('concurrent or duplicate messages')
        if owners and owners[0]['text']!=self.prompt:return self.unknown('other owner message')
        if chiefs and (not owners or chiefs[0]['text']!=self.expected_reply):return self.unknown('other Chief message or non-exact echo')
        if owners:self.owner_id=owners[0]['id']
        if chiefs:self.reply_id=chiefs[0]['id']
        # A text snapshot alone cannot prove an in-progress row is final. The
        # coordinator must supply separately qualified completion evidence.
        if owners and chiefs and authoritative_final:self.phase='replied'
        return self.receipt()
    def receipt(self):
        return dict(request_id=self.request_id,phase=self.phase,marker=self.marker,owner_message_id=self.owner_id,reply_id=self.reply_id,correlation='exclusive_marker_echo',error=self.error,experimental=True)
