"""Private hash-chained routing receipts; no conversation or credential storage."""
import hashlib
import hmac
import uuid
from .approval_store import Store,Denied

class RouteAudit:
    def __init__(self,runtime):
        self.runtime=runtime;path=runtime.root/'route-audit.sqlite'
        key=hmac.new(runtime.store.key,b'biggy-route-audit-v1',hashlib.sha256).digest();self.store=Store(path,key,create=not path.exists())
    def event(self,attempt,kind,*,lane,input_hash=None,result_kind=None):
        if kind not in {'local_started','local_completed','local_failed'} or lane not in {'native','core'}:raise Denied('Fixed local routing receipt required')
        if result_kind not in {None,'answer','needs_source','needs_action'}:raise Denied('Fixed local result kind required')
        with self.store.transaction() as c:
            self.store.event(c,attempt,kind,lane=lane,input_hash=input_hash,result_kind=result_kind,external_transmission=False)
    def start(self,lane,input_hash):
        attempt=uuid.uuid4().hex;self.event(attempt,'local_started',lane=lane,input_hash=input_hash);return attempt
    def recent(self):
        with self.store.connection() as c:
            self.store.verify_audit(c)
            import json
            return [json.loads(x['body']) for x in c.execute('SELECT body FROM receipts ORDER BY id DESC LIMIT 40')]
