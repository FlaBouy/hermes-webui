"""Local isolated approval ledger. No production routes or provider connector."""
import contextlib,hashlib,hmac,json,os,sqlite3,stat,time,uuid
from pathlib import Path
from .limits import LIMITS
class Denied(Exception):pass
class Uncertain(Exception):pass
def canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)
def hashed(value):return hashlib.sha256(canonical(value).encode()).hexdigest()
POLICY='durable-synthetic-policy-v1'
class Store:
    def __init__(self,path,key,*,create=False,clock=time.time):
        self.path=Path(path);self.key=key;self.clock=clock
        if len(key)!=32:raise Denied('Ledger key unavailable')
        parent=self.path.parent
        if parent.is_symlink() or not parent.is_dir() or parent.stat().st_uid!=os.getuid() or parent.stat().st_mode&0o077:raise Denied('Private local directory required')
        if not self.path.exists():
            if not create:raise Denied('Ledger is missing')
            fd=os.open(self.path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600);os.close(fd)
            with self.connection() as c:
                c.executescript('''CREATE TABLE sources(id TEXT PRIMARY KEY,revision INTEGER NOT NULL,body TEXT NOT NULL,mac TEXT NOT NULL);
CREATE TABLE candidates(id TEXT PRIMARY KEY,binding TEXT UNIQUE NOT NULL,body TEXT NOT NULL,mac TEXT NOT NULL,state TEXT NOT NULL);
CREATE TABLE receipts(id INTEGER PRIMARY KEY AUTOINCREMENT,candidate TEXT NOT NULL,kind TEXT NOT NULL,body TEXT NOT NULL,previous TEXT NOT NULL,mac TEXT NOT NULL);
PRAGMA user_version=1;''')
        info=self.path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_nlink!=1 or info.st_mode&0o077:raise Denied('Unsafe ledger file')
        with self.connection() as c:
            tables={x[0] for x in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            if c.execute('PRAGMA user_version').fetchone()[0]!=1 or tables!={'sources','candidates','receipts'}:raise Denied('Unknown ledger schema')
            self.verify_audit(c)
    @contextlib.contextmanager
    def connection(self):
        c=sqlite3.connect(self.path,timeout=2,isolation_level=None)
        c.row_factory=sqlite3.Row;c.execute('PRAGMA synchronous=FULL');c.execute('PRAGMA foreign_keys=ON')
        try:yield c
        finally:c.close()
    @contextlib.contextmanager
    def transaction(self):
        with self.connection() as c:
            c.execute('BEGIN IMMEDIATE')
            try:
                self.verify_audit(c);yield c;c.execute('COMMIT')
            except BaseException:
                c.execute('ROLLBACK');raise
    def mac(self,value):return hmac.new(self.key,canonical(value).encode(),hashlib.sha256).hexdigest()
    def seal(self,body):return canonical(body),self.mac(body)
    def read(self,row):
        if row is None:raise Denied('Unknown object')
        body=json.loads(row['body'])
        if not hmac.compare_digest(row['mac'],self.mac(body)):raise Denied('Ledger record integrity failure')
        return body
    def event(self,c,candidate,kind,**meta):
        prev=c.execute('SELECT mac FROM receipts ORDER BY id DESC LIMIT 1').fetchone();previous=prev[0] if prev else 'ROOT'
        body={'candidate':candidate,'kind':kind,'at':self.clock(),**meta};raw=canonical(body);mac=self.mac({'body':body,'previous':previous})
        c.execute('INSERT INTO receipts(candidate,kind,body,previous,mac)VALUES(?,?,?,?,?)',(candidate,kind,raw,previous,mac))
    def verify_audit(self,c):
        previous='ROOT'
        for row in c.execute('SELECT * FROM receipts ORDER BY id'):
            body=json.loads(row['body'])
            if row['previous']!=previous or row['candidate']!=body['candidate'] or row['kind']!=body['kind'] or not hmac.compare_digest(row['mac'],self.mac({'body':body,'previous':previous})):raise Denied('Audit integrity failure')
            previous=row['mac']
    def publish_source(self,source_id,revision,payload,*,profile='biggy',account='fixture-account',scope='private-pii',mime='text/plain',provenance_hash=None):
        if type(revision)!=int or revision<1 or scope not in ('public','private-pii','engineering','financial','secret'):raise Denied('Invalid trusted source metadata')
        if provenance_hash is not None and (not isinstance(provenance_hash,str) or len(provenance_hash)!=64):raise Denied('Invalid provenance binding')
        body={'provenance_hash':provenance_hash,'source_id':source_id,'revision':revision,'payload_hash':hashed(payload),'profile':profile,'account':account,'scope':scope,'mime':mime}
        with self.transaction() as c:
            old=c.execute('SELECT * FROM sources WHERE id=?',(source_id,)).fetchone()
            if old:
                prior=self.read(old)
                if prior==body:return
                if revision<=prior['revision']:raise Denied('Source revision did not advance')
            raw,mac=self.seal(body);c.execute('INSERT OR REPLACE INTO sources VALUES(?,?,?,?)',(source_id,revision,raw,mac));self.event(c,source_id,'source-published',revision=revision,payload_hash=body['payload_hash'])
    def source(self,c,source_id):
        row=c.execute('SELECT * FROM sources WHERE id=?',(source_id,)).fetchone();body=self.read(row)
        if body['source_id']!=row['id'] or body['revision']!=row['revision']:raise Denied('Source identity mismatch')
        latest=c.execute("SELECT body FROM receipts WHERE candidate=? AND kind='source-published' ORDER BY id DESC LIMIT 1",(source_id,)).fetchone()
        if not latest or any(json.loads(latest[0])[key]!=body[key] for key in ('revision','payload_hash')):raise Denied('Source ledger replay')
        return body
    def candidate(self,c,candidate_id):
        row=c.execute('SELECT * FROM candidates WHERE id=?',(candidate_id,)).fetchone();body=self.read(row)
        if body['id']!=row['id'] or body['binding']!=row['binding'] or body['state']!=row['state']:raise Denied('Candidate identity/state mismatch')
        last=c.execute("SELECT kind,body FROM receipts WHERE candidate=? AND kind!='source-published' ORDER BY id DESC LIMIT 1",(candidate_id,)).fetchone()
        if not last or last['kind'].upper()!=body['state']:raise Denied('Candidate state replay')
        event=json.loads(last['body'])
        if body['state']=='APPROVED' and any(event[k]!=body[k] for k in ('actor','session','expires')):raise Denied('Approval receipt mismatch')
        if body['state'] in ('RESERVED','SENT','UNCERTAIN') and event['attempt']!=body['attempt']:raise Denied('Attempt receipt mismatch')
        return body
    def write_candidate(self,c,body):
        raw,mac=self.seal(body);c.execute('UPDATE candidates SET body=?,mac=?,state=? WHERE id=?',(raw,mac,body['state'],body['id']))
    def stage(self,source_id,revision,raw_payload,masked,scan_binding,*,presentation=None):
        if not isinstance(masked,str) or len(masked.encode())>LIMITS["scan_text_bytes"] or not isinstance(scan_binding,str) or len(scan_binding)!=64:raise Denied('Invalid prepared candidate')
        if presentation is not None and (not isinstance(presentation,dict) or presentation.get("schema")!="biggy.local-mail-review.v1" or len(canonical(presentation).encode())>LIMITS["scan_text_bytes"]):raise Denied("Readable presentation exceeds bound or schema")
        with self.transaction() as c:
            source=self.source(c,source_id)
            if source['scope'] not in ('public','private-pii') or source['profile']!='biggy' or source['revision']!=revision or source['payload_hash']!=hashed(raw_payload):raise Denied('Source mismatch or local-only policy')
            binding=hashed({'source':source,'masked':masked,'presentation_hash':hashed(presentation),'scan':scan_binding,'destination':'synthetic-local-sink','policy':POLICY})
            if c.execute('SELECT 1 FROM candidates WHERE binding=?',(binding,)).fetchone():raise Denied('Existing candidate requires reconciliation; cannot restage')
            body={'id':uuid.uuid4().hex,'binding':binding,'source':source,'payload':masked,'presentation':presentation,'scan_binding':scan_binding,'destination':'synthetic-local-sink','policy':POLICY,'state':'STAGED','created':self.clock(),'actor':None,'session':None,'expires':None,'attempt':None}
            raw,mac=self.seal(body);c.execute('INSERT INTO candidates VALUES(?,?,?,?,?)',(body['id'],binding,raw,mac,body['state']));self.event(c,body['id'],'staged',binding=binding)
            return body
    def preview(self,candidate_id):
        with self.connection() as c:
            self.verify_audit(c);body=self.candidate(c,candidate_id)
            if self.source(c,body['source']['source_id'])!=body['source']:raise Denied('Source changed')
            return body
    def approve(self,candidate_id,preview_hash,*,actor,session,ttl=60):
        if type(ttl)!=int or not 1<=ttl<=300:raise Denied('Invalid expiry')
        with self.transaction() as c:
            body=self.candidate(c,candidate_id)
            if body['state']!='STAGED' or body['policy']!=POLICY or body['binding']!=preview_hash or self.source(c,body['source']['source_id'])!=body['source']:raise Denied('Stale, changed or already reviewed candidate')
            body.update(state='APPROVED',actor=actor,session=session,expires=self.clock()+ttl,approved=self.clock());self.write_candidate(c,body);self.event(c,candidate_id,'approved',binding=body['binding'],actor=actor,session=session,expires=body['expires'])
    def claim(self,candidate_id,*,actor,session):
        with self.transaction() as c:
            body=self.candidate(c,candidate_id)
            if body['state']!='APPROVED' or body['policy']!=POLICY or body['actor']!=actor or body['session']!=session or self.clock()<body['approved'] or self.clock()>body['expires'] or self.source(c,body['source']['source_id'])!=body['source']:raise Denied('No valid bound approval')
            body.update(state='RESERVED',attempt=uuid.uuid4().hex);self.write_candidate(c,body);self.event(c,candidate_id,'reserved',attempt=body['attempt']);return body
    def finish(self,candidate_id,attempt,status,receipt_hash=None):
        if status not in ('SENT','UNCERTAIN'):raise Denied('Invalid receipt disposition')
        with self.transaction() as c:
            body=self.candidate(c,candidate_id)
            if body['state']!='RESERVED' or body['attempt']!=attempt:raise Denied('Receipt does not match reserved attempt')
            body['state']=status;self.write_candidate(c,body);self.event(c,candidate_id,status.lower(),attempt=attempt,receipt_hash=receipt_hash)
