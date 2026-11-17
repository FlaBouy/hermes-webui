"""Turn-scoped managed-output coordinator; private staged overhaul component.

Callers must hold the existing OWNER lock; this class does not manipulate OWNER,
start a provider, or infer hardware completion. `store` must be a durable atomic
journal with read/save methods. Unknown or interrupted operations keep the hold.
"""
from __future__ import annotations
import copy,fcntl,hashlib,hmac,json,logging,os,re,sqlite3,stat,threading,time,uuid
from urllib.parse import quote
from contextlib import contextmanager
from pathlib import Path

class AuthorityRefused(ValueError):pass

def _digest(value):return hashlib.sha256(value.encode('utf-8')).hexdigest()

class _Settled(dict):
    def __init__(self,connection):super().__init__();self.connection=connection
    def __contains__(self,key):
        return dict.__contains__(self,key) or self.connection.execute('SELECT 1 FROM settled WHERE operation_id=?',(key,)).fetchone() is not None
    def get(self,key,default=None):
        if dict.__contains__(self,key):return dict.get(self,key)
        row=self.connection.execute('SELECT payload FROM settled WHERE operation_id=?',(key,)).fetchone()
        return json.loads(row[0]) if row else default
    def values(self):
        for row in self.connection.execute('SELECT payload FROM settled'):yield json.loads(row[0])
        yield from dict.values(self)

class Journal:
    """Private local SQLite journal; explicit initialization, never implicit repair."""
    def __init__(self,path,*,schema=2):
        if schema not in (2,4):raise AuthorityRefused('journal_schema_unsupported')
        self.path=Path(path);self.local=threading.local();self.schema=schema
    @staticmethod
    def initialize(path,*,schema=2):
        if schema not in (2,4):raise AuthorityRefused('journal_schema_unsupported')
        # Controlled migration or disposable test ONLY, never called at startup.
        path=Path(path);info=path.parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077:raise AuthorityRefused('journal_parent_unavailable')
        created=[]
        try:
            for p in (path,Path(str(path)+'.lock')):
                fd=os.open(p,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600);os.close(fd);created.append(p)
            db=sqlite3.connect(str(path),isolation_level=None)
            try:
                db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE')
                db.execute('CREATE TABLE audio_state (id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER NOT NULL, active TEXT)')
                db.execute('INSERT INTO audio_state VALUES (1,?,NULL)',(schema,))
                db.execute('CREATE TABLE settled (operation_id TEXT PRIMARY KEY, origin TEXT NOT NULL, session_id TEXT NOT NULL, request_id TEXT NOT NULL, stream_id TEXT, purpose TEXT, payload TEXT NOT NULL)')
                db.execute('CREATE INDEX settled_turn ON settled(origin,session_id,request_id,stream_id,purpose)')
                db.execute('CREATE TABLE output_progress (session_id TEXT NOT NULL, request_id TEXT NOT NULL, output_sha256 TEXT NOT NULL, total INTEGER NOT NULL, next_offset INTEGER NOT NULL, state TEXT NOT NULL, origin TEXT NOT NULL, PRIMARY KEY(session_id,request_id))')
                db.execute('CREATE TABLE browser_output (playback_id TEXT PRIMARY KEY, session_id TEXT NOT NULL, turn_id TEXT NOT NULL, request_id TEXT NOT NULL, client_id TEXT NOT NULL, cleanup_sha256 TEXT NOT NULL, lease_sha256 TEXT NOT NULL, output_sha256 TEXT NOT NULL, total INTEGER NOT NULL, offset INTEGER NOT NULL, next_offset INTEGER, state TEXT NOT NULL)')
                if schema==4:
                    db.execute('CREATE TABLE shared_turn (id INTEGER PRIMARY KEY CHECK(id=1), identity TEXT NOT NULL, state TEXT NOT NULL CHECK(state IN (\'active\',\'unknown\')), exposure TEXT NOT NULL CHECK(exposure IN (\'reserved\',\'published\')))')
                    db.execute('CREATE TABLE audio_edge (operation_id TEXT PRIMARY KEY, boot_id TEXT NOT NULL, admitted_ns INTEGER NOT NULL)')
                db.commit()
            finally:db.close()
            fd=os.open(path,os.O_RDONLY);os.fsync(fd);os.close(fd);fd=os.open(path.parent,os.O_RDONLY);os.fsync(fd);os.close(fd)
        except Exception:
            for p in created:
                try:p.unlink()
                except FileNotFoundError:pass
            raise
    @contextmanager
    def transaction(self):
        if getattr(self.local,'db',None) is not None:raise AuthorityRefused('nested_journal_transaction')
        parent_info=self.path.parent.lstat() if self.schema==4 else None
        if parent_info is not None and (not stat.S_ISDIR(parent_info.st_mode) or parent_info.st_uid!=os.getuid() or parent_info.st_mode&0o077):raise AuthorityRefused('journal_parent_unavailable')
        fd=os.open(str(self.path)+'.lock',os.O_RDWR|os.O_NOFOLLOW);held=False;db=None
        try:
            info=os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077 or info.st_nlink!=1:raise AuthorityRefused('journal_lock_unavailable')
            deadline=time.monotonic()+.1
            while True:
                try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);held=True;break
                except BlockingIOError:
                    if time.monotonic()>=deadline:raise AuthorityRefused('journal_lock_busy')
                    time.sleep(.005)
            current=Path(str(self.path)+'.lock').lstat()
            if (current.st_dev,current.st_ino,current.st_uid,current.st_mode,current.st_nlink)!=(info.st_dev,info.st_ino,info.st_uid,info.st_mode,info.st_nlink):raise AuthorityRefused('journal_lock_replaced')
            if parent_info is not None:
                now=self.path.parent.lstat()
                if (now.st_dev,now.st_ino,now.st_uid,now.st_mode)!=(parent_info.st_dev,parent_info.st_ino,parent_info.st_uid,parent_info.st_mode):raise AuthorityRefused('journal_parent_replaced')
            fileinfo=self.path.lstat()
            if not stat.S_ISREG(fileinfo.st_mode) or fileinfo.st_uid!=os.getuid() or fileinfo.st_mode&0o077 or fileinfo.st_nlink!=1:raise AuthorityRefused('journal_unavailable')
            db=sqlite3.connect('file:'+quote(str(self.path))+'?mode=rw',uri=True,timeout=.1,isolation_level=None)
            db.execute('PRAGMA synchronous=FULL');db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT version FROM audio_state WHERE id=1').fetchone()!=(self.schema,):raise AuthorityRefused('journal_schema_unsupported')
            self.local.db=db
            yield
            db.commit()
        except Exception:
            if db is not None:db.rollback()
            raise
        finally:
            self.local.db=None
            if db is not None:db.close()
            if held:fcntl.flock(fd,fcntl.LOCK_UN)
            os.close(fd)
    def _db(self):
        db=getattr(self.local,'db',None)
        if db is None:raise AuthorityRefused('journal_transaction_required')
        return db
    def read(self):
        if getattr(self.local,'db',None) is None:
            with self.transaction():
                value=self.read();return {'version':1,'active':value['active'],'settled':{v['identity']['operation_id']:v for v in value['settled'].values()}}
        db=self._db();row=db.execute('SELECT active FROM audio_state WHERE id=1').fetchone()
        if row is None:raise AuthorityRefused('journal_invalid')
        active=json.loads(row[0]) if row[0] is not None else None
        if active is not None and not isinstance(active,dict):raise AuthorityRefused('journal_invalid')
        return {'version':1,'active':active,'settled':_Settled(db)}
    def shared_turn(self):
        if self.schema!=4:raise AuthorityRefused('shared_custody_unavailable')
        row=self._db().execute('SELECT identity,state,exposure FROM shared_turn WHERE id=1').fetchone()
        if row is None:return None
        try:identity=json.loads(row[0])
        except Exception:raise AuthorityRefused('shared_custody_invalid') from None
        if not isinstance(identity,dict) or row[1] not in ('active','unknown') or row[2] not in ('reserved','published'):raise AuthorityRefused('shared_custody_invalid')
        return {'identity':identity,'state':row[1],'exposure':row[2]}
    def mark_audio_edge(self,operation_id,boot_id,admitted_ns):
        if (self.schema!=4 or not isinstance(operation_id,str) or not isinstance(boot_id,str) or not re.fullmatch(r'[a-f0-9]{64}',boot_id)
            or type(admitted_ns) is not int or admitted_ns<=0):raise AuthorityRefused('audio_edge_invalid')
        self._db().execute('INSERT INTO audio_edge VALUES (?,?,?)',(operation_id,boot_id,admitted_ns))
    def audio_edge(self,operation_id):
        if self.schema!=4:raise AuthorityRefused('shared_custody_unavailable')
        row=self._db().execute('SELECT boot_id,admitted_ns FROM audio_edge WHERE operation_id=?',(operation_id,)).fetchone()
        if row is None:return None
        if not isinstance(row[0],str) or not re.fullmatch(r'[a-f0-9]{64}',row[0]) or type(row[1]) is not int or row[1]<=0:raise AuthorityRefused('audio_edge_invalid')
        return {'boot_id':row[0],'admitted_ns':row[1]}
    def retire_audio_edge(self,operation_id):
        if self.schema!=4:raise AuthorityRefused('shared_custody_unavailable')
        if self._db().execute('DELETE FROM audio_edge WHERE operation_id=?',(operation_id,)).rowcount!=1:raise AuthorityRefused('audio_edge_missing')
    def claim_shared_turn(self,identity,*,exposure='reserved'):
        # Internal caller holds the same cross-process transaction as audio admission.
        required={'session_id','lease_sha256','owner_instance','transport'}
        if (self.schema!=4 or exposure not in {'reserved','published'} or not isinstance(identity,dict)
            or not required.issubset(identity) or set(identity)-required not in (set(),{'browser_close_sha256'},{'physical_close_sha256'})
            or any(not isinstance(identity.get(k),str) for k in identity)
            or ('browser_close_sha256' in identity and (identity.get('transport')!='browser' or not re.fullmatch(r'[a-f0-9]{64}',identity['browser_close_sha256'])))
            or ('physical_close_sha256' in identity and (identity.get('transport')!='physical_pedal' or not re.fullmatch(r'[a-f0-9]{64}',identity['physical_close_sha256'])))
            or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',identity['session_id'])
            or not re.fullmatch(r'[a-f0-9]{64}',identity['lease_sha256'])
            or not re.fullmatch(r'[a-f0-9]{32}',identity['owner_instance'])
            or identity['transport'] not in {'browser','physical_pedal'}):raise AuthorityRefused('shared_custody_identity_invalid')
        if self.shared_turn() is not None or self.read().get('active') is not None or self.has_unsettled_output():raise AuthorityRefused('shared_custody_unsettled')
        self._db().execute('INSERT INTO shared_turn(id,identity,state,exposure) VALUES (1,?,\'active\',?)',(json.dumps(identity,sort_keys=True,separators=(',',':')),exposure))
    def claim_legacy_sidecar(self,identity):
        """Reserve hardware for one real sidecar operation, without a user claim."""
        required={'transport','sidecar_instance','operation_id','stop_sha256'}
        if (self.schema!=4 or not isinstance(identity,dict) or set(identity)!=required
            or identity.get('transport')!='legacy_sidecar'
            or not re.fullmatch(r'[a-f0-9]{32}',str(identity.get('sidecar_instance','')))
            or not re.fullmatch(r'[a-f0-9]{64}',str(identity.get('stop_sha256','')))):
            raise AuthorityRefused('legacy_sidecar_identity_invalid')
        try:valid_uuid=str(uuid.UUID(identity['operation_id']))==identity['operation_id']
        except (ValueError,TypeError,KeyError):valid_uuid=False
        if not valid_uuid:raise AuthorityRefused('legacy_sidecar_identity_invalid')
        if self.shared_turn() is not None or self.read().get('active') is not None or self.has_unsettled_output():raise AuthorityRefused('shared_custody_unsettled')
        # Published from the first commit: a spawned worker may run or a
        # response may escape, so crash never implies unexposed retirement.
        self._db().execute("INSERT INTO shared_turn(id,identity,state,exposure) VALUES (1,?,'active','published')",(json.dumps(identity,sort_keys=True,separators=(',',':')),))
    def release_legacy_sidecar(self,identity,stop_token):
        """Consume exact sidecar-owned process-terminal attestation, not delivery proof.

        Only the sidecar worker holding this operation's live process identity
        may call this after its child and process group are verified terminal.
        """
        current=self.shared_turn()
        if (not current or current['identity']!=identity or current['exposure']!='published'
            or identity.get('transport')!='legacy_sidecar' or not isinstance(stop_token,str)
            or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',stop_token)
            or not hmac.compare_digest(identity.get('stop_sha256',''),_digest(stop_token))):
            raise AuthorityRefused('legacy_sidecar_receipt_changed')
        if self.read().get('active') is not None or self.has_unsettled_output():raise AuthorityRefused('shared_custody_unsettled')
        self._db().execute('DELETE FROM shared_turn WHERE id=1')

    def claim_legacy_pedal(self,identity):
        required={'transport','pedal_instance','operation_id','close_sha256'}
        if (self.schema!=4 or not isinstance(identity,dict) or set(identity)!=required
            or identity.get('transport')!='legacy_pedal'
            or not re.fullmatch(r'[a-f0-9]{32}',str(identity.get('pedal_instance','')))
            or not re.fullmatch(r'[a-f0-9]{64}',str(identity.get('close_sha256','')))):
            raise AuthorityRefused('legacy_pedal_identity_invalid')
        try:valid_uuid=str(uuid.UUID(identity['operation_id']))==identity['operation_id']
        except (ValueError,TypeError,KeyError):valid_uuid=False
        if not valid_uuid:raise AuthorityRefused('legacy_pedal_identity_invalid')
        if self.shared_turn() is not None or self.read().get('active') is not None or self.has_unsettled_output():raise AuthorityRefused('shared_custody_unsettled')
        self._db().execute("INSERT INTO shared_turn(id,identity,state,exposure) VALUES (1,?,'active','published')",(json.dumps(identity,sort_keys=True,separators=(',',':')),))
    def release_legacy_pedal(self,identity,close_token):
        """Original pedal worker attests every tracked local player has ended."""
        current=self.shared_turn()
        if (not current or current['identity']!=identity or current['exposure']!='published'
            or identity.get('transport')!='legacy_pedal' or not isinstance(close_token,str)
            or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',close_token)
            or not hmac.compare_digest(identity.get('close_sha256',''),_digest(close_token))):
            raise AuthorityRefused('legacy_pedal_receipt_changed')
        if self.read().get('active') is not None or self.has_unsettled_output():raise AuthorityRefused('shared_custody_unsettled')
        self._db().execute('DELETE FROM shared_turn WHERE id=1')

    def publish_shared_turn(self,identity):
        current=self.shared_turn()
        if not current or current['identity']!=identity or current['state']!='active' or current['exposure']!='reserved':raise AuthorityRefused('shared_custody_changed')
        self._db().execute("UPDATE shared_turn SET exposure='published' WHERE id=1 AND state='active' AND exposure='reserved'")
    def retire_unexposed_shared_turn(self,identity):
        # Valid only before the lease has escaped the original server request.
        current=self.shared_turn()
        if not current or current['identity']!=identity or current['state']!='active' or current['exposure']!='reserved':raise AuthorityRefused('shared_custody_changed')
        if self.read().get('active') is not None or self.has_unsettled_output():raise AuthorityRefused('shared_custody_unsettled')
        self._db().execute('DELETE FROM shared_turn WHERE id=1')

    def mark_shared_turn_unknown(self,identity):
        current=self.shared_turn()
        if not current or current['identity']!=identity:raise AuthorityRefused('shared_custody_changed')
        self._db().execute("UPDATE shared_turn SET state='unknown' WHERE id=1")
    def _browser_terminal_key(self,session_id,lease_hash,close_hash):
        if (not isinstance(session_id,str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',session_id)
            or not isinstance(lease_hash,str) or not re.fullmatch(r'[a-f0-9]{64}',lease_hash)
            or not isinstance(close_hash,str) or not re.fullmatch(r'[a-f0-9]{64}',close_hash)):
            raise AuthorityRefused('browser_terminal_identity_invalid')
        encoded=json.dumps([session_id,lease_hash,close_hash],separators=(',',':'))
        return 'browser-terminal:'+_digest(encoded)

    def browser_terminal_status(self,session_id,lease,close_token):
        """Read-only exact prior browser attestation; never changes any lease."""
        if (self.schema!=4 or not isinstance(lease,str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',lease)
            or not isinstance(close_token,str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',close_token)):
            raise AuthorityRefused('browser_terminal_identity_invalid')
        lease_hash=_digest(lease);close_hash=_digest(close_token);key=self._browser_terminal_key(session_id,lease_hash,close_hash)
        row=self._db().execute('SELECT origin,session_id,request_id,payload FROM settled WHERE operation_id=?',(key,)).fetchone()
        if not row:return False
        try:receipt=json.loads(row[3]);identity=receipt['identity']
        except (TypeError,ValueError,KeyError):raise AuthorityRefused('browser_terminal_receipt_invalid') from None
        if (row[:3]!=('browser_terminal',session_id,'browser-terminal') or not isinstance(identity,dict)
            or identity.get('operation_id')!=key or identity.get('origin')!='browser_terminal'
            or identity.get('session_id')!=session_id or identity.get('lease_sha256')!=lease_hash
            or identity.get('browser_close_sha256')!=close_hash
            or not re.fullmatch(r'[a-f0-9]{32}',str(identity.get('owner_instance') or ''))
            or receipt.get('state')!='browser_teardown_attested' or receipt.get('terminal') is not True):
            raise AuthorityRefused('browser_terminal_receipt_invalid')
        return True

    def release_attested_browser_turn(self,identity,close_token):
        """Consume an exact original-page teardown attestation, never replay it.

        The caller must already authenticate the original same-origin page,
        own OWNER/session locks, and verify that its page reported all local
        media and asynchronous work closed. This is not acoustic proof.
        """
        current=self.shared_turn()
        if (not current or current['identity']!=identity or current['exposure']!='published'
            or identity.get('transport')!='browser' or not isinstance(close_token,str)
            or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',close_token)
            or not isinstance(identity.get('browser_close_sha256'),str)
            or not hmac.compare_digest(identity['browser_close_sha256'],_digest(close_token))):
            raise AuthorityRefused('shared_browser_receipt_changed')
        if self.read().get('active') is not None or self.has_unsettled_output():raise AuthorityRefused('shared_custody_unsettled')
        key=self._browser_terminal_key(identity['session_id'],identity['lease_sha256'],identity['browser_close_sha256'])
        terminal_identity={'operation_id':key,'origin':'browser_terminal','session_id':identity['session_id'],
            'request_id':'browser-terminal','owner_instance':identity['owner_instance'],
            'lease_sha256':identity['lease_sha256'],'browser_close_sha256':identity['browser_close_sha256']}
        receipt={'identity':terminal_identity,'state':'browser_teardown_attested','terminal':True,
            'acoustic_delivery_verified':False,'replayed':False}
        db=self._db();db.execute('INSERT INTO settled VALUES (?,?,?,?,?,?,?)',
            (key,'browser_terminal',identity['session_id'],'browser-terminal',None,None,json.dumps(receipt,sort_keys=True,separators=(',',':'))))
        db.execute('DELETE FROM shared_turn WHERE id=1')

    def _physical_terminal_key(self,session_id,lease_hash,close_hash,press_id,selection_epoch):
        values=(session_id,lease_hash,close_hash,press_id,selection_epoch)
        if (not all(isinstance(value,str) for value in values)
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}',session_id)
            or not re.fullmatch(r'[a-f0-9]{64}',lease_hash) or not re.fullmatch(r'[a-f0-9]{64}',close_hash)
            or not re.fullmatch(r'[A-Za-z0-9_]{16,64}',press_id)
            or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',selection_epoch)):
            raise AuthorityRefused('physical_terminal_identity_invalid')
        return 'physical-terminal:'+_digest(json.dumps(values,separators=(',',':')))

    def physical_terminal_status(self,session_id,lease,close_token,press_id,selection_epoch):
        if (self.schema!=4 or not isinstance(lease,str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',lease)
            or not isinstance(close_token,str) or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',close_token)):
            raise AuthorityRefused('physical_terminal_identity_invalid')
        lease_hash=_digest(lease);close_hash=_digest(close_token)
        key=self._physical_terminal_key(session_id,lease_hash,close_hash,press_id,selection_epoch)
        row=self._db().execute('SELECT origin,session_id,request_id,payload FROM settled WHERE operation_id=?',(key,)).fetchone()
        if not row:return False
        try:receipt=json.loads(row[3]);identity=receipt['identity']
        except (TypeError,ValueError,KeyError):raise AuthorityRefused('physical_terminal_receipt_invalid') from None
        if (row[:3]!=('physical_terminal',session_id,'physical-terminal') or not isinstance(identity,dict)
            or identity.get('operation_id')!=key or identity.get('origin')!='physical_terminal'
            or identity.get('session_id')!=session_id or identity.get('lease_sha256')!=lease_hash
            or identity.get('physical_close_sha256')!=close_hash or identity.get('press_id')!=press_id
            or identity.get('selection_epoch')!=selection_epoch
            or not re.fullmatch(r'[a-f0-9]{32}',str(identity.get('owner_instance') or ''))
            or receipt.get('state')!='pedal_teardown_attested' or receipt.get('terminal') is not True):
            raise AuthorityRefused('physical_terminal_receipt_invalid')
        return True

    def release_attested_physical_turn(self,identity,close_token,press_id,selection_epoch):
        """Consume an exact local-pedal lifecycle attestation, not acoustic proof."""
        current=self.shared_turn()
        if (not current or current['identity']!=identity or current['exposure']!='published'
            or identity.get('transport')!='physical_pedal' or not isinstance(close_token,str)
            or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',close_token)
            or not isinstance(identity.get('physical_close_sha256'),str)
            or not hmac.compare_digest(identity['physical_close_sha256'],_digest(close_token))):
            raise AuthorityRefused('shared_physical_receipt_changed')
        if self.read().get('active') is not None or self.has_unsettled_output():raise AuthorityRefused('shared_custody_unsettled')
        sid=identity['session_id'];lease_hash=identity['lease_sha256'];close_hash=identity['physical_close_sha256']
        key=self._physical_terminal_key(sid,lease_hash,close_hash,press_id,selection_epoch)
        terminal_identity={'operation_id':key,'origin':'physical_terminal','session_id':sid,
            'request_id':'physical-terminal','owner_instance':identity['owner_instance'],
            'lease_sha256':lease_hash,'physical_close_sha256':close_hash,'press_id':press_id,'selection_epoch':selection_epoch}
        receipt={'identity':terminal_identity,'state':'pedal_teardown_attested','terminal':True,
            'acoustic_delivery_verified':False,'replayed':False}
        db=self._db();db.execute('INSERT INTO settled VALUES (?,?,?,?,?,?,?)',
            (key,'physical_terminal',sid,'physical-terminal',None,None,json.dumps(receipt,sort_keys=True,separators=(',',':'))))
        db.execute('DELETE FROM shared_turn WHERE id=1')

    def has_native(self,request):
        row=self._db().execute('SELECT 1 FROM settled WHERE origin=? AND session_id=? AND request_id=? AND stream_id=? AND purpose=? LIMIT 1',(request['origin'],request['session_id'],request['request_id'],request['stream_id'],request['purpose'])).fetchone()
        return row is not None
    def has_turn_ack(self,request):
        row=self._db().execute('SELECT 1 FROM settled WHERE origin=? AND session_id=? AND request_id=? LIMIT 1',('physical_turn_ack',request['session_id'],request['request_id'])).fetchone()
        return row is not None
    def has_native_ack(self,request):
        return self._db().execute('SELECT 1 FROM settled WHERE origin=? AND session_id=? AND request_id=? LIMIT 1',('native_journal_ack',request['session_id'],request['request_id'])).fetchone() is not None
    def has_weather_ack(self,request):
        return self._db().execute('SELECT 1 FROM settled WHERE origin=? AND session_id=? AND request_id=? LIMIT 1',('ui_weather_ack',request['session_id'],request['request_id'])).fetchone() is not None
    def has_turn_output(self,request):
        row=self._db().execute('SELECT 1 FROM settled WHERE origin=? AND session_id=? AND request_id=? LIMIT 1',('physical_turn_output',request['session_id'],request['request_id'])).fetchone()
        return row is not None
    def has_unsettled_output(self):
        db=self._db()
        return (db.execute("SELECT 1 FROM output_progress WHERE state IN ('running','unknown') LIMIT 1").fetchone() is not None
            or db.execute("SELECT 1 FROM browser_output WHERE state IN ('active','segment_pending','generating','media_ready','awaiting_finish','unknown') LIMIT 1").fetchone() is not None)
    def verified_output_completion(self,origin,session_id,request_id):
        """Exact completed sequence only; this does not authenticate a client.

        The caller owns an existing journal transaction and must separately
        authorize the selecting client. No cancellation token or speech text is
        returned. A process receipt does not establish acoustic delivery.
        """
        if origin not in {'physical_turn_output','native_saved','smedley_saved','ui_weather_output'} or not all(isinstance(x,str) and x for x in (session_id,request_id)):
            raise AuthorityRefused('output_completion_identity_invalid')
        db=self._db()
        progress=db.execute('SELECT output_sha256,total,next_offset,state,origin FROM output_progress WHERE session_id=? AND request_id=?',(session_id,request_id)).fetchone()
        if progress is None or progress[4]!=origin or progress[3]!='completed':return None
        digest,total,next_offset,_,_=progress
        if not isinstance(digest,str) or not re.fullmatch('[a-f0-9]{64}',digest) or type(total) is not int or total<=0 or next_offset!=total:raise AuthorityRefused('output_completion_invalid')
        rows=db.execute('SELECT operation_id,payload FROM settled WHERE origin=? AND session_id=? AND request_id=?',(origin,session_id,request_id)).fetchall()
        segments=[]
        for operation_id,payload in rows:
            try:value=json.loads(payload);identity=value['identity'];offset=int(identity['offset']);end=int(identity['next_offset']);size=int(identity['total_chars'])
            except (KeyError,TypeError,ValueError):raise AuthorityRefused('output_completion_invalid') from None
            scope_key='turn_id' if origin=='physical_turn_output' else 'correlation_id' if origin=='ui_weather_output' else 'stream_id'
            if not isinstance(identity,dict):raise AuthorityRefused('output_completion_invalid')
            scope=identity.get(scope_key)
            if (identity.get('operation_id')!=operation_id or identity.get('origin')!=origin or identity.get('session_id')!=session_id or identity.get('request_id')!=request_id or origin in {'native_saved','smedley_saved'} and identity.get('purpose')!='final' or not isinstance(scope,str) or not scope or identity.get('output_sha256')!=digest or size!=total or value.get('terminal') is not True or value.get('state')!='completed' or not 0<=offset<end<=total):raise AuthorityRefused('output_completion_invalid')
            segments.append((offset,end,operation_id,scope))
        segments.sort();end=0;stream=None
        for index,(start,stop,operation_id,segment_stream) in enumerate(segments):
            if start!=end or (index and segment_stream!=stream):raise AuthorityRefused('output_completion_invalid')
            end=stop;stream=segment_stream
        if not segments or end!=total:raise AuthorityRefused('output_completion_invalid')
        return {'session_id':session_id,'request_id':request_id,'origin':origin,'state':'completed','terminal':True,'operation_id':segments[-1][2],'stream_id':stream,'acoustic_delivery_verified':False}
    def reserve_output_segment(self,request):
        db=self._db();sid=request['session_id'];rid=request['request_id'];total=int(request['total_chars']);offset=int(request['offset']);end=int(request['next_offset'])
        if db.execute("SELECT 1 FROM browser_output WHERE state IN ('active','segment_pending','generating','media_ready','awaiting_finish','unknown') LIMIT 1").fetchone():raise AuthorityRefused('another_output_unsettled')
        if db.execute("SELECT 1 FROM output_progress WHERE state IN ('running','unknown') AND (session_id<>? OR request_id<>?) LIMIT 1",(sid,rid)).fetchone():raise AuthorityRefused('another_output_unsettled')
        row=db.execute('SELECT output_sha256,total,next_offset,state,origin FROM output_progress WHERE session_id=? AND request_id=?',(sid,rid)).fetchone()
        if row is None:
            if offset!=0:raise AuthorityRefused('output_segment_out_of_order')
            db.execute('INSERT INTO output_progress VALUES (?,?,?,?,?,?,?)',(sid,rid,request['output_sha256'],total,0,'running',request['origin']))
        elif row!=(request['output_sha256'],total,offset,'running',request['origin']):raise AuthorityRefused('output_segment_out_of_order')
        if not 0<=offset<end<=total or end-offset>800:raise AuthorityRefused('invalid_output_segment')
    def finish_output_segment(self,request,state):
        db=self._db();next_offset=int(request['next_offset']);total=int(request['total_chars'])
        # Non-completed terminal receipts retire the sequence without claiming
        # the in-flight segment was heard; its prior offset remains unchanged.
        new_state=('completed' if next_offset==total else 'running') if state=='completed' else 'interrupted'
        cur=db.execute('UPDATE output_progress SET next_offset=?,state=? WHERE session_id=? AND request_id=? AND output_sha256=? AND total=? AND next_offset=? AND state=? AND origin=?',
            (next_offset if state=='completed' else int(request['offset']),new_state,request['session_id'],request['request_id'],request['output_sha256'],total,int(request['offset']),'running',request['origin']))
        if cur.rowcount!=1:raise AuthorityRefused('output_progress_changed')
    def interrupt_idle_output(self,request):
        db=self._db()
        if self.read().get('active') is not None:return False
        cur=db.execute("UPDATE output_progress SET state='interrupted' WHERE session_id=? AND request_id=? AND output_sha256=? AND total=? AND next_offset=? AND state='running' AND origin=?",
            (request['session_id'],request['request_id'],request['output_sha256'],int(request['total_chars']),int(request['next_offset']),request['origin']))
        return cur.rowcount==1
    def save(self,value):
        if not isinstance(value,dict) or value.get('version')!=1 or not (value.get('active') is None or isinstance(value['active'],dict)) or not isinstance(value.get('settled'),dict):raise AuthorityRefused('journal_invalid')
        db=self._db();active=json.dumps(value['active'],sort_keys=True,separators=(',',':')) if value['active'] is not None else None
        db.execute('UPDATE audio_state SET active=? WHERE id=1',(active,))
        for op,receipt in dict.items(value['settled']):
            identity=receipt['identity']
            if identity.get('operation_id')!=op:raise AuthorityRefused('operation_identity_changed')
            db.execute('INSERT INTO settled VALUES (?,?,?,?,?,?,?)',(op,identity['origin'],identity['session_id'],identity['request_id'],identity.get('stream_id'),identity.get('purpose'),json.dumps(receipt,sort_keys=True,separators=(',',':'))))

class ManagedTurnAuthority:
    def __init__(self,owner,store):self.owner=owner;self.store=store;self._boot_id=None;self._boot_lock=threading.Lock()
    def _boot_identity(self):
        with self._boot_lock:
            if self._boot_id is None:
                from api.voice_pedal_stop_config import boot_identifier
                self._boot_id=boot_identifier()
            return self._boot_id
    def _valid_lease(self,request):
        origin=request.get('origin');lease=self.owner.lease or {}
        if origin=='retained_output':
            if (lease.get('transport')!='retained_output' or lease.get('sid')!=request['session_id']
                or lease.get('playback_id')!=request['playback_id'] or lease.get('purpose')!=request['purpose']
                or lease.get('source_binding')!=request['source_binding'] or lease.get('engine')!='sidecar'
                or not isinstance(lease.get('token'),str) or not hmac.compare_digest(_digest(lease['token']),request['lease_sha256'])
                or self.owner.clock()>=lease.get('expires',0) or self.owner.clock()>=lease.get('hard',0)):
                raise AuthorityRefused('retained_audio_authority_changed')
            return lease
        if origin in {'ui_weather_ack','ui_weather_output'}:
            pending=set(getattr(self.owner,'native_pending',set()))
            if (lease or getattr(self.owner,'physical_intent',None) or self.owner.device_output.busy() or getattr(self.owner,'handoffs',set()) or (pending and pending!={request['session_id']})):raise AuthorityRefused('weather_audio_authority_changed')
            active=self.store.read().get('active') or {};reserved=active.get('operation_id')==request['operation_id']
            check=getattr(self.owner,'weather_ack_check' if origin=='ui_weather_ack' else 'weather_output_check',None)
            if not callable(check):raise AuthorityRefused('weather_audio_authority_changed')
            valid=check(request,reserved)
            if valid is None:raise AuthorityRefused('weather_audio_busy')
            if valid is not True:raise AuthorityRefused('weather_audio_authority_changed')
            return None
        if origin=='native_journal_ack':
            check=getattr(self.owner,'native_ack_check',None);pending=set(getattr(self.owner,'native_pending',set()))
            if (lease or getattr(self.owner,'physical_intent',None) or self.owner.device_output.busy() or getattr(self.owner,'handoffs',set())
                or (pending and pending!={request['session_id']}) or not callable(check)):raise AuthorityRefused('native_audio_authority_changed')
            active=self.store.read().get('active') or {};reserved=active.get('operation_id')==request['operation_id']
            valid=check(request,reserved)
            if valid is None:raise AuthorityRefused('native_audio_busy')
            if valid is not True:raise AuthorityRefused('native_audio_authority_changed')
            return None
        if origin in {'native_saved','smedley_saved'}:
            check=getattr(self.owner,'native_saved_check' if origin=='native_saved' else 'smedley_saved_check',None)
            pending=set(getattr(self.owner,'native_pending',set()))
            if (lease or getattr(self.owner,'physical_intent',None) or self.owner.device_output.busy()
                or getattr(self.owner,'handoffs',set()) or (pending and pending!={request['session_id']})
                or not callable(check)):raise AuthorityRefused('native_audio_authority_changed')
            valid=check(request)
            if valid is None:raise AuthorityRefused('native_audio_busy')
            if valid is not True:raise AuthorityRefused('native_audio_authority_changed')
            return None
        if origin=='native_stream':
            from api.opencode_nats_bridge import stream_turn_registered
            pending=set(getattr(self.owner,'native_pending',set()))
            if (lease or getattr(self.owner,'physical_intent',None) or self.owner.device_output.busy()
                or getattr(self.owner,'handoffs',set()) or (pending and pending!={request['session_id']})
                or not stream_turn_registered(request['stream_id'],request['session_id'],request['request_id'])):
                raise AuthorityRefused('native_audio_authority_changed')
            return None
        if origin in {'physical_handoff','physical_turn_ack','physical_turn_output'} and lease.get('managed_release_deferred') is True:
            raise AuthorityRefused('voice_turn_changed')
        if origin=='physical_turn_ack':
            check=getattr(self.owner,'coordinator_ack_check',None)
            already_reserved=lease.get('managed_operation_id')==request['operation_id']
            if (lease.get('managed_release_deferred') is True or not callable(check) or lease.get('turn')!=request.get('turn_id')
                    or not check(request['session_id'],request['turn_id'],request['request_id'],already_reserved)):raise AuthorityRefused('voice_turn_changed')
        elif origin=='physical_turn_output':
            check=getattr(self.owner,'coordinator_output_check',None)
            if (lease.get('managed_release_deferred') is True or not callable(check) or lease.get('turn')!=request.get('turn_id')
                    or not check(request['session_id'],request['turn_id'],request['request_id'],request['output_sha256'])):raise AuthorityRefused('voice_turn_changed')
        elif origin!='physical_handoff':raise AuthorityRefused('origin_not_qualified')
        if (lease.get('transport')!='physical_pedal' or lease.get('sid')!=request['session_id']
            or (origin=='physical_handoff' and lease.get('handoff')!=request['request_id'])
            or lease.get('press_id')!=request['press_id'] or lease.get('selection_epoch')!=request['selection_epoch']
            or not isinstance(lease.get('token'),str) or not hmac.compare_digest(_digest(lease['token']),request['lease_sha256'])
            or self.owner.clock()>=lease.get('expires',0)):
            raise AuthorityRefused('voice_turn_changed')
        return lease
    def _valid_shared_lease(self,request):
        if getattr(self.store,'schema',2)!=4:return
        shared=self.store.shared_turn()
        physical=request['origin'] in {'physical_handoff','physical_turn_ack','physical_turn_output'}
        if physical:
            identity=(shared or {}).get('identity') or {}
            if (not shared or shared.get('state')!='active' or shared.get('exposure')!='published' or identity.get('transport')!='physical_pedal'
                or identity.get('session_id')!=request['session_id'] or identity.get('lease_sha256')!=request['lease_sha256']
                or identity.get('owner_instance')!=getattr(self.owner,'shared_owner_instance',None)
                or getattr(self.owner,'shared_owner_pid',None)!=os.getpid()):
                raise AuthorityRefused('shared_custody_changed')
        elif shared is not None:raise AuthorityRefused('shared_custody_unsettled')

    def reserve(self,request):
        if not isinstance(request,dict):raise AuthorityRefused('invalid_operation_identity')
        common={'origin','session_id','request_id','operation_id','request_digest','reservation_epoch','cancel_token'}
        extra=({'playback_id','lease_sha256','source_binding','purpose','offset','next_offset','total_chars'} if request.get('origin')=='retained_output' else {'press_id','selection_epoch','lease_sha256'} if request.get('origin')=='physical_handoff' else {'press_id','selection_epoch','lease_sha256','turn_id'} if request.get('origin')=='physical_turn_ack' else {'press_id','selection_epoch','lease_sha256','turn_id','output_sha256','offset','next_offset','total_chars'} if request.get('origin')=='physical_turn_output' else {'stream_id','purpose'} if request.get('origin')=='native_stream' else {'binding_id'} if request.get('origin')=='native_journal_ack' else {'correlation_id'} if request.get('origin')=='ui_weather_ack' else {'correlation_id','output_sha256','offset','next_offset','total_chars'} if request.get('origin')=='ui_weather_output' else {'stream_id','purpose','binding_id','spoken_sha256','output_sha256','offset','next_offset','total_chars'} if request.get('origin') in {'native_saved','smedley_saved'} else set())
        required=common|extra
        if not isinstance(request,dict) or set(request)!=required or any(not isinstance(v,str) or not v for v in request.values()):raise AuthorityRefused('invalid_operation_identity')
        try:valid_uuid=str(uuid.UUID(request['operation_id']))==request['operation_id']
        except ValueError:valid_uuid=False
        if (not valid_uuid or not re.fullmatch(r'[a-f0-9]{64}',request['request_digest'])
            or not re.fullmatch(r'[a-f0-9]{32}',request['reservation_epoch'])
            or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',request['cancel_token'])
            or any(not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',request[k]) for k in ('session_id','request_id'))):
            raise AuthorityRefused('invalid_operation_identity')
        if request['origin']=='retained_output':
            try:valid_playback=str(uuid.UUID(request['playback_id']))==request['playback_id']
            except (ValueError,TypeError,AttributeError):valid_playback=False
            if (not valid_playback or request['request_id']!=request['playback_id']
                or not re.fullmatch(r'[a-f0-9]{64}',request['lease_sha256'])
                or not re.fullmatch(r'[a-f0-9]{64}',request['source_binding'])
                or request['purpose'] not in {'listen','auto_read','local_voice_final','review_smedley'}
                or any(not re.fullmatch(r'0|[1-9][0-9]{0,4}',request[k]) for k in ('offset','next_offset','total_chars'))):
                raise AuthorityRefused('invalid_operation_identity')
            offset,end,total=(int(request[k]) for k in ('offset','next_offset','total_chars'))
            if not 0<=offset<end<=total<=24000 or end-offset>800:raise AuthorityRefused('invalid_operation_identity')
        elif request['origin'] in {'physical_handoff','physical_turn_ack','physical_turn_output'}:
            if not re.fullmatch(r'[a-f0-9]{64}',request['lease_sha256']) or any(not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',request[k]) for k in ('press_id','selection_epoch')):raise AuthorityRefused('invalid_operation_identity')
            if request['origin'] in {'physical_turn_ack','physical_turn_output'} and not re.fullmatch(r'v_[a-z0-9]{28}',request['turn_id']):raise AuthorityRefused('invalid_operation_identity')
            if request['origin']=='physical_turn_output' and not re.fullmatch(r'[a-f0-9]{64}',request['output_sha256']):raise AuthorityRefused('invalid_operation_identity')
            if request['origin']=='physical_turn_output' and any(not re.fullmatch(r'0|[1-9][0-9]{0,4}',request[k]) for k in ('offset','next_offset','total_chars')):raise AuthorityRefused('invalid_operation_identity')
        elif request['origin']=='native_stream':
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',request['stream_id']) or request['purpose'] not in {'ack','final'}:raise AuthorityRefused('invalid_operation_identity')
        elif request['origin'] in {'native_saved','smedley_saved'}:
            if (not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',request['stream_id']) or request['purpose']!='final'
                or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',request['binding_id'])
                or not re.fullmatch(r'[a-f0-9]{64}',request['spoken_sha256']) or request['output_sha256']!=request['spoken_sha256']
                or any(not re.fullmatch(r'0|[1-9][0-9]{0,4}',request[k]) for k in ('offset','next_offset','total_chars'))):raise AuthorityRefused('invalid_operation_identity')
            if not 1<=int(request['total_chars'])<=24000:raise AuthorityRefused('invalid_operation_identity')
        elif request['origin']=='native_journal_ack':
            if not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',request['binding_id']):raise AuthorityRefused('invalid_operation_identity')
        elif request['origin'] in {'ui_weather_ack','ui_weather_output'}:
            if not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',request['correlation_id']):raise AuthorityRefused('invalid_operation_identity')
            if request['origin']=='ui_weather_output' and (not re.fullmatch(r'[a-f0-9]{64}',request['output_sha256']) or any(not re.fullmatch(r'0|[1-9][0-9]{0,4}',request[k]) for k in ('offset','next_offset','total_chars')) or not 1<=int(request['total_chars'])<=24000):raise AuthorityRefused('invalid_operation_identity')
        else:raise AuthorityRefused('origin_not_qualified')
        boot_id=self._boot_identity() if getattr(self.store,'schema',2)==4 else None
        with self.owner.lock:
            with self.store.transaction():
                self._valid_lease(request);state=self.store.read()
                self._valid_shared_lease(request)
                if state.get('active') is not None:raise AuthorityRefused('audio_operation_unsettled')
                if request['origin'] not in {'physical_turn_output','native_saved','smedley_saved','ui_weather_output'} and hasattr(self.store,'has_unsettled_output') and self.store.has_unsettled_output():raise AuthorityRefused('audio_operation_unsettled')
                if request['operation_id'] in state.get('settled',{}):raise AuthorityRefused('operation_already_consumed')
                if request['origin']=='physical_turn_ack' and (self.store.has_turn_ack(request) if hasattr(self.store,'has_turn_ack') else any((v.get('identity') or {}).get('origin')=='physical_turn_ack' and all((v.get('identity') or {}).get(k)==request[k] for k in ('session_id','request_id')) for v in state.get('settled',{}).values())):raise AuthorityRefused('operation_already_consumed')
                if request['origin']=='native_journal_ack' and (self.store.has_native_ack(request) if hasattr(self.store,'has_native_ack') else any((v.get('identity') or {}).get('origin')=='native_journal_ack' and all((v.get('identity') or {}).get(k)==request[k] for k in ('session_id','request_id')) for v in state.get('settled',{}).values())):raise AuthorityRefused('operation_already_consumed')
                if request['origin']=='ui_weather_ack' and (self.store.has_weather_ack(request) if hasattr(self.store,'has_weather_ack') else any((v.get('identity') or {}).get('origin')=='ui_weather_ack' and all((v.get('identity') or {}).get(k)==request[k] for k in ('session_id','request_id')) for v in state.get('settled',{}).values())):raise AuthorityRefused('operation_already_consumed')
                if request['origin'] in {'physical_turn_output','native_saved','smedley_saved','ui_weather_output'}:
                    if not hasattr(self.store,'reserve_output_segment'):raise AuthorityRefused('output_progress_unavailable')
                    self.store.reserve_output_segment(request)
                if request['origin']=='native_stream' and (self.store.has_native(request) if hasattr(self.store,'has_native') else any((v.get('identity') or {}).get('origin')==request['origin'] and all((v.get('identity') or {}).get(k)==request[k] for k in ('session_id','request_id','stream_id','purpose')) for v in state.get('settled',{}).values())):raise AuthorityRefused('operation_already_consumed')
                state['active']={**request,'state':'prepared'}
                if getattr(self.store,'schema',2)==4:self.store.mark_audio_edge(request['operation_id'],boot_id,time.monotonic_ns())
                self.store.save(state)
            # Cache only after durable reservation commits, under the owner lock.
            # This capability never leaves the server or enters logs.
            if getattr(self.store,'schema',2)==4 and request['origin'] in {'physical_handoff','physical_turn_ack','physical_turn_output'}:
                # Keep the capability outside the generally copied lease.
                self.owner._managed_stop_record=copy.deepcopy(request)
            return {'operation_id':request['operation_id'],'state':'prepared'}
    def dispatch(self,request):
        # Persist uncertainty before network submission. A lost process or reply
        # leaves a hold, never a retry. Sidecar's own tombstone prevents replay.
        with self.owner.lock,self.store.transaction():
            self._valid_lease(request);self._valid_shared_lease(request);state=self.store.read();entry=state.get('active')
            if not entry or any(entry.get(k)!=v for k,v in request.items()) or entry.get('state')!='prepared':raise AuthorityRefused('operation_identity_changed')
            entry['state']='submitted_unknown';self.store.save(state)
    def validate_dispatch(self,request):
        with self.owner.lock,self.store.transaction():
            self._valid_lease(request);self._valid_shared_lease(request);entry=self.store.read().get('active')
            if not entry or any(entry.get(k)!=v for k,v in request.items()) or entry.get('state')!='submitted_unknown':raise AuthorityRefused('operation_identity_changed')

    def settle(self,request,receipt):
        with self.owner.lock:
            with self.store.transaction():
                state=self.store.read();entry=state.get('active')
                if not entry or any(entry.get(k)!=v for k,v in request.items()):raise AuthorityRefused('operation_identity_changed')
                if not isinstance(receipt,dict) or receipt.get('terminal') is not True or receipt.get('retirement_required') is True or receipt.get('state') not in {'completed','cancelled_before_start','cancelled','not_started_busy','terminated_unknown','error','retired_generation'} or any(receipt.get(k)!=request[k] for k in ('operation_id','request_digest','reservation_epoch')):
                    raise AuthorityRefused('terminal_receipt_unconfirmed')
                if receipt.get('state') == 'completed' and (receipt.get('waited') is not True or receipt.get('returncode') != 0 or not isinstance(receipt.get('playback_started_at'),(int,float)) or receipt['playback_started_at'] <= 0):
                    raise AuthorityRefused('completed_receipt_unconfirmed')
                if request.get('origin') in {'physical_turn_output','native_saved','smedley_saved','ui_weather_output'}:self.store.finish_output_segment(request,receipt.get('state'))
                # Delivery is not established by process termination alone.
                state.setdefault('settled',{})[request['operation_id']]={'identity':copy.deepcopy(request),'state':receipt.get('state'),'terminal':True}
                state['active']=None
                if getattr(self.store,'schema',2)==4:self.store.retire_audio_edge(request['operation_id'])
                self.store.save(state)
            cached=getattr(self.owner,'_managed_stop_record',None)
            if isinstance(cached,dict) and cached==request:
                self.owner._managed_stop_record=None
    def blocked(self):
        with self.owner.lock,self.store.transaction():
            return self.store.read().get('active') is not None or (hasattr(self.store,'has_unsettled_output') and self.store.has_unsettled_output())

def audio_unsettled(owner):
    """All participating claims must hold OWNER.lock and fail closed on unknown journal."""
    try:
        authority=getattr(owner,'managed_audio',None)
        return authority is None or authority.blocked()
    except Exception:return True

def queue_physical_ack(owner,*,session_id,request_id,text,voice_id,session=None,destination=None,request=None,thread_factory=None):
    """Stage one exact physical ACK through managed speech; no legacy fallback.

    A private durable intent is recorded under OWNER.lock before the worker can
    start. Unknown submission remains held until exact sidecar reconciliation.
    """
    import secrets,threading
    from api.managed_speech import digest
    from api.sidecar_operation import target,rpc
    request=request or rpc;destination=destination or target()
    if not isinstance(text,str) or not 1<=len(text)<=800 or not text.strip():raise AuthorityRefused('invalid_ack_text')
    admission=request(destination,'/speak/managed-admission')
    epoch=admission.get('admission_epoch')
    if admission.get('protocol')!='managed_speech_v1' or admission.get('read_only') is not True or admission.get('max_text_chars')!=800 or not isinstance(epoch,str) or not re.fullmatch('[a-f0-9]{32}',epoch):raise AuthorityRefused('managed_admission_unavailable')
    with owner.lock:
        lease=owner.lease or {}
        record={'origin':'physical_handoff','session_id':session_id,'request_id':request_id,
                'press_id':lease.get('press_id'),'selection_epoch':lease.get('selection_epoch'),
                'lease_sha256':_digest(lease['token']) if isinstance(lease.get('token'),str) else '',
                'operation_id':str(uuid.uuid4()),'request_digest':digest(text,voice_id),
                'reservation_epoch':epoch,'cancel_token':secrets.token_urlsafe(32)}
        owner.managed_audio.reserve(record)
        lease['managed_operation_id']=record['operation_id']
    def worker():
        try:
            owner.managed_audio.dispatch(record)
            payload={k:record[k] for k in ('operation_id','request_digest','cancel_token')}
            payload.update(expected_epoch=epoch,text=text,voice_id=voice_id or None,wait=True)
            owner.managed_audio.validate_dispatch(record)
            receipt=request(destination,'/speak/managed',body=payload,timeout=180)
            owner.managed_audio.settle(record,receipt)
            if session is not None:finalize_deferred_release(owner,session,record)
        except Exception:
            # Prepared/submitted operation stays held for exact recovery. No retry.
            return
    if thread_factory is None:
        thread_factory=lambda fn:threading.Thread(target=fn,daemon=True,name='biggy-managed-ack')
    thread=thread_factory(worker);thread.start()
    return {'queued':True,'request_id':request_id,'operation_id':record['operation_id'],
            'delivery_lane':'managed_smedley','playback_complete':False,'acoustic_delivery_verified':False}

def _log_physical_audio_span(record,receipt,submitted_at,submitted_clock):
    # Sidecar and WebUI use the same host clock. This marker is process launch,
    # and the interval after it includes both playback and receipt settlement.
    marker=receipt.get('playback_started_at')
    finished_at=time.time()
    if type(marker) not in (int,float) or not submitted_at<=marker<=finished_at:return
    logging.getLogger('biggy.voice.diagnostic').warning(
        'voice_physical_audio request_id=%s stage=%s segment_offset=%s player_start_at_ms=%d '
        'submit_to_player_ms=%d player_to_receipt_ms=%d submit_to_settlement_ms=%d',
        record['request_id'],record['origin'],record.get('offset','0'),round(marker*1000),
        round((marker-submitted_at)*1000),round((finished_at-marker)*1000),
        round((time.monotonic()-submitted_clock)*1000))

def queue_coordinated_physical_ack(owner,admission,session,turn_id,request_id,*,voice_id,destination=None,request=None,thread_factory=None):
    """Queue one fixed ACK for the exact accepted, still-pending physical turn."""
    import secrets,threading
    from api.managed_speech import digest
    from api.sidecar_operation import target,rpc
    request=request or rpc;destination=destination or target();text='Got it.'
    capability=request(destination,'/speak/managed-admission');epoch=capability.get('admission_epoch')
    if capability.get('protocol')!='managed_speech_v1' or capability.get('read_only') is not True or capability.get('max_text_chars')!=800 or not isinstance(epoch,str) or not re.fullmatch('[a-f0-9]{32}',epoch):raise AuthorityRefused('managed_admission_unavailable')
    with admission.physical_ack_custody(session,turn_id,request_id):
        check=getattr(owner,'coordinator_ack_check',None)
        if getattr(check,'__self__',None) is not admission:raise AuthorityRefused('coordinator_ack_authority_unavailable')
        lease=owner.lease or {}
        record={'origin':'physical_turn_ack','session_id':session.session_id,'request_id':request_id,'turn_id':turn_id,
                'press_id':lease.get('press_id'),'selection_epoch':lease.get('selection_epoch'),
                'lease_sha256':_digest(lease['token']) if isinstance(lease.get('token'),str) else '',
                'operation_id':str(uuid.uuid4()),'request_digest':digest(text,voice_id),
                'reservation_epoch':epoch,'cancel_token':secrets.token_urlsafe(32)}
        owner.managed_audio.reserve(record);lease['managed_operation_id']=record['operation_id']
    def worker():
        try:
            owner.managed_audio.dispatch(record);owner.managed_audio.validate_dispatch(record)
            payload={k:record[k] for k in ('operation_id','request_digest','cancel_token')}
            payload.update(expected_epoch=epoch,text=text,voice_id=voice_id or None,wait=True)
            submitted_at,submitted_clock=time.time(),time.monotonic()
            receipt=request(destination,'/speak/managed',body=payload,timeout=180)
            owner.managed_audio.settle(record,receipt)
            _log_physical_audio_span(record,receipt,submitted_at,submitted_clock)
            finalize_deferred_release(owner,session,record)
        except Exception:return
    if thread_factory is None:thread_factory=lambda fn:threading.Thread(target=fn,daemon=True,name='biggy-managed-turn-ack')
    thread_factory(worker).start()
    return {'queued':True,'request_id':request_id,'operation_id':record['operation_id'],
            'delivery_lane':'managed_smedley','playback_complete':False,'acoustic_delivery_verified':False}

def coordinated_ack_status(owner,session_id,turn_id,request_id,operation_id):
    """Read only the exact pending-turn ACK; never infer acoustic delivery."""
    if not all(isinstance(x,str) and x for x in (session_id,turn_id,request_id,operation_id)):raise AuthorityRefused('invalid_operation_identity')
    with owner.lock,owner.managed_audio.store.transaction():
        state=owner.managed_audio.store.read();active=state.get('active')
        entry=active if active and active.get('operation_id')==operation_id else (state.get('settled',{}).get(operation_id) or {}).get('identity')
        if (not entry or entry.get('origin')!='physical_turn_ack' or entry.get('session_id')!=session_id
                or entry.get('turn_id')!=turn_id or entry.get('request_id')!=request_id):raise AuthorityRefused('operation_identity_changed')
        if active and active.get('operation_id')==operation_id:return {'state':'pending','terminal':False,'acoustic_delivery_verified':False}
        receipt=state['settled'].get(operation_id) or {}
        if receipt.get('terminal') is not True:raise AuthorityRefused('terminal_receipt_unconfirmed')
        return {'state':receipt.get('state'),'terminal':True,'acoustic_delivery_verified':False}

def queue_coordinated_physical_output(owner,admission,identity,ack,result,*,voice_id,destination=None,request=None,thread_factory=None):
    """Reserve ordered, durable <=800-character segments of one decided answer.

    A failed or unknown segment stops the sequence permanently. After a crash,
    recorded progress is evidence for review, never permission to auto-replay.
    """
    import secrets
    from api.managed_speech import digest
    from api.sidecar_operation import target,rpc
    if not isinstance(identity,dict) or identity.get('source')!='physical' or not isinstance(result,dict):raise AuthorityRefused('output_identity_invalid')
    sid,tid,rid=(identity.get(k) for k in ('session_id','turn_id','request_id'))
    text=result.get('text')
    if result.get('request_id')!=rid or not isinstance(text,str) or not text.strip() or len(text)>24000:raise AuthorityRefused('output_text_invalid')
    # Preserve every character, including whitespace. Reject degenerate input
    # with an all-whitespace segment rather than silently skipping any content.
    from api.result_audio_chunks import segment as speech_segment
    segments=[];offset=0
    while offset<len(text):
        part,end=speech_segment(text,offset,limit=800)
        segments.append((offset,end,part));offset=end
    if any(not part.strip() for _,_,part in segments):raise AuthorityRefused('output_segment_unrepresentable')
    if not isinstance(ack,dict) or not isinstance(ack.get('operation_id'),str):raise AuthorityRefused('acknowledgment_unsettled')
    session=admission.session_getter(sid)
    if session is None:raise AuthorityRefused('session_changed')
    request=request or rpc;destination=destination or target()
    def reserve(segment):
        offset,end,part=segment
        capability=request(destination,'/speak/managed-admission');epoch=capability.get('admission_epoch')
        if capability.get('protocol')!='managed_speech_v1' or capability.get('read_only') is not True or capability.get('max_text_chars')!=800 or not isinstance(epoch,str) or not re.fullmatch('[a-f0-9]{32}',epoch):raise AuthorityRefused('managed_admission_unavailable')
        with admission.physical_output_custody(session,tid,rid,text):
            check=getattr(owner,'coordinator_output_check',None)
            if getattr(check,'__self__',None) is not admission:raise AuthorityRefused('coordinator_output_authority_unavailable')
            proof=coordinated_ack_status(owner,sid,tid,rid,ack['operation_id'])
            if proof.get('terminal') is not True or proof.get('state')!='completed':raise AuthorityRefused('acknowledgment_unsettled')
            lease=owner.lease or {}
            record={'origin':'physical_turn_output','session_id':sid,'request_id':rid,'turn_id':tid,
                    'press_id':lease.get('press_id'),'selection_epoch':lease.get('selection_epoch'),
                    'lease_sha256':_digest(lease['token']) if isinstance(lease.get('token'),str) else '',
                    'output_sha256':_digest(text),'offset':str(offset),'next_offset':str(end),'total_chars':str(len(text)),
                    'operation_id':str(uuid.uuid4()),'request_digest':digest(part,voice_id),
                    'reservation_epoch':epoch,'cancel_token':secrets.token_urlsafe(32)}
            owner.managed_audio.reserve(record);lease['managed_operation_id']=record['operation_id']
        return record
    from concurrent.futures import Future
    first=reserve(segments[0]);completion=Future()
    def worker():
        record=first;history_completed=False
        try:
            for index,segment in enumerate(segments):
                if index:record=reserve(segment)
                owner.managed_audio.dispatch(record);owner.managed_audio.validate_dispatch(record)
                payload={k:record[k] for k in ('operation_id','request_digest','cancel_token')}
                payload.update(expected_epoch=record['reservation_epoch'],text=segment[2],voice_id=voice_id or None,wait=True)
                submitted_at,submitted_clock=time.time(),time.monotonic()
                receipt=request(destination,'/speak/managed',body=payload,timeout=180)
                owner.managed_audio.settle(record,receipt)
                _log_physical_audio_span(record,receipt,submitted_at,submitted_clock)
                if receipt.get('state')!='completed':
                    finalize_deferred_release(owner,session,record);return
            admission.finish_physical_delivery(session,tid,rid,text)
            history_completed=True
            finalize_deferred_release(owner,session,record)
        except Exception:
            # A failed worker between completed segments owns no live process.
            # Retire only its exact idle sequence at the retained offset.
            try:
                with owner.lock,owner.managed_audio.store.transaction():
                    lease=owner.lease or {};token=lease.get('token')
                    if (lease.get('managed_operation_id')==record['operation_id']
                        and lease.get('sid')==sid and lease.get('turn')==tid and lease.get('press_id')==record['press_id']
                        and lease.get('selection_epoch')==record['selection_epoch'] and isinstance(token,str)
                        and hmac.compare_digest(_digest(token),record['lease_sha256'])):
                        owner.managed_audio.store.interrupt_idle_output(record)
                finalize_deferred_release(owner,session,record)
            except Exception:pass
        finally:
            completion.set_result(history_completed)
    if thread_factory is None:thread_factory=lambda fn:threading.Thread(target=fn,daemon=True,name='biggy-managed-turn-output')
    thread_factory(worker).start()
    return {'reserved':True,'request_id':rid,'operation_id':first['operation_id'],'playback_complete':False,
            'acoustic_delivery_verified':False,'physical_output_completion':completion}

def reconcile_exact(authority,*,stop=False,destination=None,request=None,expected=None):
    """Check or explicitly stop the one retained managed operation; never replay.

    Read/validate and final retirement are serialized separately. The remote
    call occurs without OWNER.lock, and retirement rechecks exact identity.
    """
    from urllib.parse import urlencode
    from api.sidecar_operation import target,rpc
    request=request or rpc;destination=destination or target()
    with authority.owner.lock,authority.store.transaction():
        entry=authority.store.read().get('active')
        if entry is None:return {'status':'idle','replayed':False}
        if expected is not None and (entry.get('session_id'),entry.get('operation_id'))!=expected:raise AuthorityRefused('operation_identity_changed')
        operation={k:v for k,v in entry.items() if k!='state'}
    if stop:
        body={k:operation[k] for k in ('operation_id','request_digest','reservation_epoch','cancel_token')}
        receipt=request(destination,'/speak/operation-stop',body=body,timeout=4)
    else:
        query=urlencode({k:operation[k] for k in ('operation_id','request_digest','reservation_epoch')})
        receipt=request(destination,'/speak/operation-status?'+query,timeout=3)
    try:authority.settle(operation,receipt)
    except AuthorityRefused:return {'status':'unsettled','replayed':False}
    return {'status':'terminal','replayed':False,'acoustic_delivery_verified':False}

def public_status(authority,session_id):
    """Expose only the current conversation's operation identity, never its capability."""
    with authority.owner.lock,authority.store.transaction():
        state=authority.store.read();entry=state.get('active');lease=authority.owner.lease or {}
        browser=authority.store._db().execute("SELECT session_id,client_id,playback_id FROM browser_output WHERE state IN ('active','segment_pending','generating','media_ready','awaiting_finish','unknown') LIMIT 1").fetchone()
        if entry is None and browser is not None:
            if browser[0]!=session_id:return {'state':'other_conversation'}
            return {'state':'browser_unsettled','client_id':browser[1],'playback_id':browser[2]}
        if entry is None and lease.get('managed_release_deferred') is True:
            settled=state.get('settled',{}).get(lease.get('managed_operation_id')) or {}
            identity=settled.get('identity') or {}
            if not identity:return {'state':'unavailable'}
            if identity.get('session_id')!=session_id:return {'state':'other_conversation'}
            return {'state':'cleanup_pending','operation_id':identity['operation_id'],'request_id':identity['request_id']}
        if entry is None:return {'state':'idle'}
        if entry.get('session_id')!=session_id:return {'state':'other_conversation'}
        return {'state':'unsettled','operation_id':entry['operation_id'],'request_id':entry['request_id']}

def stop_cached_exact(authority,operation,*,destination=None,request=None):
    """One exact cached Stop; no OWNER or journal lock is held over I/O.

    The capability was copied only after the matching durable reservation.
    If a receipt cannot be settled, the original journal entry remains held.
    """
    from api.sidecar_operation import target,rpc
    if not isinstance(operation,dict) or operation.get('origin') not in {'physical_handoff','physical_turn_ack','physical_turn_output'}:
        raise AuthorityRefused('invalid_cached_stop')
    request=request or rpc;destination=destination or target()
    body={k:operation[k] for k in ('operation_id','request_digest','reservation_epoch','cancel_token')}
    receipt=request(destination,'/speak/operation-stop',body=body,timeout=4)
    authority.settle(operation,receipt)
    return {'status':'terminal','replayed':False,'acoustic_delivery_verified':False}

def stop_exact_visible(authority,session_id,operation_id,*,destination=None,request=None):
    """An authenticated caller must verify same origin, CSRF and session visibility."""
    if not isinstance(session_id,str) or not isinstance(operation_id,str):raise AuthorityRefused('invalid_operation_identity')
    with authority.owner.lock,authority.store.transaction():
        entry=authority.store.read().get('active')
        if not entry or entry.get('session_id')!=session_id or entry.get('operation_id')!=operation_id:raise AuthorityRefused('operation_identity_changed')
    return reconcile_exact(authority,stop=True,destination=destination,request=request,expected=(session_id,operation_id))

def stop_home_owned(authority,session_id,*,destination=None,request=None):
    """Stop only the exact managed operation owned by the previous session.

    An idle journal does not prove an untracked legacy process stopped. No
    blanket sidecar stop is issued; unavailable/other-owner states remain
    explicitly unconfirmed for the caller to surface.
    """
    try:
        status=public_status(authority,session_id)
        # Nothing managed is playing or pending: there is nothing to stop and nothing to warn about.
        if status.get('state')=='idle':return None
        if status.get('state')!='unsettled' or not isinstance(status.get('operation_id'),str):return False
        result=stop_exact_visible(authority,session_id,status['operation_id'],destination=destination,request=request)
        return result.get('status')=='terminal' and result.get('replayed') is False
    except Exception:return False

def handle_http(handler,method,body,*,respond):
    """Authenticated owner-facing status/explicit Stop for this conversation only."""
    from api.auth import is_auth_enabled
    from api.profiles import get_active_profile_name
    from api.routes import _check_same_origin_browser_request,_check_csrf,_session_visible_to_active_profile,get_session
    if (not is_auth_enabled() or get_active_profile_name()!='biggy'
        or not _check_same_origin_browser_request(handler,require_provenance=True)
        or (method=='POST' and not _check_csrf(handler))):
        return respond(handler,{'error':'Authenticated Biggy recovery required.'},status=403)
    allowed={'session_id'} if method=='GET' else {'session_id','operation_id'} if method=='POST' else set()
    if not isinstance(body,dict) or set(body)!=allowed or not allowed or not all(isinstance(v,str) and 1<=len(v)<=128 for v in body.values()):
        return respond(handler,{'error':'Exact managed audio identity required.'},status=400)
    try:
        session=get_session(body['session_id'],metadata_only=(method=='GET'))
        if not _session_visible_to_active_profile(getattr(session,'profile',None),handler):raise KeyError()
    except KeyError:return respond(handler,{'error':'Conversation unavailable.'},status=404)
    from api.biggy_realtime import OWNER
    try:
        if method=='GET':return respond(handler,{'read_only':True,**public_status(OWNER.managed_audio,body['session_id'])})
        with OWNER.lock,OWNER.managed_audio.store.transaction():
            snapshot=OWNER.managed_audio.store.read();saved=snapshot.get('active')
            identity=copy.deepcopy(saved) if saved and saved.get('operation_id')==body['operation_id'] else None
            if identity is None:
                identity=copy.deepcopy((snapshot.get('settled',{}).get(body['operation_id']) or {}).get('identity'))
            if not identity or identity.get('session_id')!=body['session_id']:raise AuthorityRefused('operation_identity_changed')
        if saved is None:
            done=finalize_deferred_release(OWNER,session,identity)
            return respond(handler,{'status':'terminal' if done else 'unsettled','replayed':False,'acoustic_delivery_verified':False})
        result=stop_exact_visible(OWNER.managed_audio,body['session_id'],body['operation_id'])
        if result.get('status')=='terminal':
            finalized=finalize_deferred_release(OWNER,session,identity)
            with OWNER.lock:
                lease=OWNER.lease or {}
                still_deferred=(lease.get('managed_release_deferred') is True and lease.get('managed_operation_id')==body['operation_id'])
            if still_deferred and not finalized:
                return respond(handler,{'status':'unsettled','replayed':False,'acoustic_delivery_verified':False})
        return respond(handler,result)
    except Exception:return respond(handler,{'error':'Audio status or exact stop is unconfirmed. No audio was replayed.','replayed':False},status=409)

def retain_physical_output_terminal(owner,session,operation):
    """Project only exact durable stop evidence; never infer heard current audio."""
    if operation.get('origin')!='physical_turn_output' or operation.get('session_id')!=session.session_id:return False
    lease=owner.lease or {}
    if (lease.get('sid')!=session.session_id or lease.get('turn')!=operation.get('turn_id')
        or lease.get('managed_operation_id')!=operation.get('operation_id') or lease.get('press_id')!=operation.get('press_id')
        or lease.get('selection_epoch')!=operation.get('selection_epoch') or not isinstance(lease.get('token'),str)
        or not hmac.compare_digest(_digest(lease['token']),operation.get('lease_sha256',''))):return False
    with owner.managed_audio.store.transaction():
        state=owner.managed_audio.store.read()
        settled=state.get('settled',{}).get(operation.get('operation_id')) or {}
        if state.get('active') is not None or settled.get('identity')!=operation or settled.get('terminal') is not True:return False
        progress=owner.managed_audio.store._db().execute('SELECT output_sha256,total,next_offset,state,origin FROM output_progress WHERE session_id=? AND request_id=?',(session.session_id,operation.get('request_id'))).fetchone()
    matches=[row for row in session.messages if row.get('role')=='assistant' and (row.get('biggy_realtime') or {}).get('turn_id')==operation.get('turn_id') and (row.get('biggy_realtime') or {}).get('state')=='pending']
    if len(matches)!=1:return False
    row=matches[0];meta=row['biggy_realtime'];text=meta.get('draft_text')
    if not isinstance(text,str) or not isinstance(progress,tuple) or len(progress)!=5:return False
    digest,total,offset,status,origin=progress
    if (digest!=_digest(text) or operation.get('output_sha256')!=digest or operation.get('total_chars')!=str(total)
        or total!=len(text) or origin!='physical_turn_output' or status!='interrupted'
        or not isinstance(offset,int) or not 0<=offset<=total):return False
    # cancelled/idle-between-segments proves Stop, while error/terminated_unknown
    # proves only an unresolved delivery. Both retain exact generated text.
    stopped=settled.get('state') in {'cancelled','cancelled_before_start'} or (settled.get('state')=='completed' and offset<total)
    meta.update(state='interrupted' if stopped else 'uncertain',generated_text=text,completed_playback_text=text[:offset],
        audio_delivery_state=settled.get('state'),evidence='physical_terminal_receipt_partial_segments_only')
    row['content']=text+('\n[Playback stopped; generated text retained. Only prior completed audio segments are confirmed.]' if stopped else '\n[Audio delivery is unconfirmed; generated text retained. Nothing was replayed.]')
    owner._context_append(session,row)
    session.save()
    return True

def finalize_deferred_release(owner,session,operation):
    """Honor only the original release against the current exact session object."""
    from api.routes import get_session,_get_session_agent_lock
    from api.voice_session_lock import VoiceSessionBusy,voice_session_locks
    try:
        writer=_get_session_agent_lock(operation['session_id'])
    except Exception:return False
    try:
        with voice_session_locks(owner.lock,writer,timeout=.1):
            try:current=get_session(operation['session_id'])
            except Exception:return False
            if current is not session:return False
            lease=owner.lease or {}
            exact_turn=(lease.get('turn')==operation.get('turn_id')) if operation.get('origin') in {'physical_turn_ack','physical_turn_output'} else (lease.get('handoff')==operation.get('request_id'))
            if (lease.get('managed_release_deferred') is not True or lease.get('sid')!=operation.get('session_id')
                or not exact_turn or not isinstance(operation.get('operation_id'),str) or not operation['operation_id']
                or lease.get('managed_operation_id')!=operation['operation_id'] or lease.get('press_id')!=operation.get('press_id')
                or lease.get('selection_epoch')!=operation.get('selection_epoch') or not isinstance(lease.get('token'),str)
                or not hmac.compare_digest(_digest(lease['token']),operation.get('lease_sha256',''))):return False
            retain_physical_output_terminal(owner,session,operation)
            result=owner.action('release',session,{'lease':lease['token']})
            return result.get('ok') is True
    except VoiceSessionBusy:return False

def existing_physical_ack(owner,session_id,request_id):
    """Recognize only the actual physical handoff; never infer from correlation."""
    with owner.lock:
        lease=owner.lease or {}
        if lease.get('transport')!='physical_pedal' or lease.get('sid')!=session_id or lease.get('handoff')!=request_id:return None
        operation_id=lease.get('managed_operation_id')
        if not operation_id:return {'queued':False,'reason':'managed_ack_unavailable','playback_complete':False}
        return {'queued':False,'prior_queued':True,'duplicate_prevented':True,'reason':'already_managed','operation_id':operation_id,'playback_complete':False}

def checked_stream_identity(stream_id,timeout=.25):
    """Do not let native recovery's blocking file lock stall OWNER/audio admission."""
    import threading
    from api.opencode_nats_bridge import stream_turn_identity
    done=threading.Event();result={}
    def read():
        try:result['identity']=stream_turn_identity(stream_id)
        except Exception:pass
        finally:done.set()
    threading.Thread(target=read,daemon=True,name='voice-stream-identity-check').start()
    return result.get('identity') if done.wait(timeout) else None

def wait_native_predecessor(owner,identity,stream_id,*,timeout=20):
    """Final speech may wait only for this exact turn's managed acknowledgment."""
    deadline=time.monotonic()+timeout
    while True:
        with owner.lock,owner.managed_audio.store.transaction():
            active=owner.managed_audio.store.read().get('active')
            if active is None:return
            if (active.get('origin')!='native_stream' or active.get('purpose')!='ack'
                or (active.get('session_id'),active.get('request_id'))!=identity or active.get('stream_id')!=stream_id):
                raise AuthorityRefused('another_audio_operation_active')
        if time.monotonic()>=deadline:raise AuthorityRefused('ack_still_unconfirmed')
        time.sleep(.1)

def queue_native_speech(owner,*,stream_id,purpose,text,voice_id,destination=None,request=None,thread_factory=None,verify=checked_stream_identity,on_failure=None):
    """Managed native Argus speech; exact authenticated stream and turn only."""
    import secrets,threading
    from api.managed_speech import digest
    from api.sidecar_operation import target,rpc
    request=request or rpc;destination=destination or target()
    if purpose not in {'ack','final'} or not isinstance(text,str) or not 1<=len(text)<=800 or not text.strip():raise AuthorityRefused('speech_not_admitted')
    identity=verify(stream_id)
    if not isinstance(identity,tuple) or len(identity)!=2:raise AuthorityRefused('native_turn_unavailable')
    if purpose=='final':wait_native_predecessor(owner,identity,stream_id)
    admission=request(destination,'/speak/managed-admission');epoch=admission.get('admission_epoch')
    if admission.get('protocol')!='managed_speech_v1' or admission.get('read_only') is not True or admission.get('max_text_chars')!=800 or not isinstance(epoch,str) or not re.fullmatch('[a-f0-9]{32}',epoch):raise AuthorityRefused('managed_admission_unavailable')
    if verify(stream_id)!=identity:raise AuthorityRefused('native_turn_changed')
    record={'origin':'native_stream','session_id':identity[0],'request_id':identity[1],'stream_id':stream_id,'purpose':purpose,'operation_id':str(uuid.uuid4()),'request_digest':digest(text,voice_id),'reservation_epoch':epoch,'cancel_token':secrets.token_urlsafe(32)}
    owner.managed_audio.reserve(record)
    def failure_notice():
        try:
            if on_failure:on_failure()
        except Exception:pass
    def worker():
        try:
            if verify(stream_id)!=identity:raise AuthorityRefused('native_turn_changed')
            owner.managed_audio.dispatch(record);owner.managed_audio.validate_dispatch(record)
            payload={k:record[k] for k in ('operation_id','request_digest','cancel_token')}
            payload.update(expected_epoch=epoch,text=text,voice_id=voice_id or None,wait=True)
            state={};done=threading.Event()
            def submit():
                try:state['receipt']=request(destination,'/speak/managed',body=payload,timeout=180)
                except Exception:pass
                finally:done.set()
            threading.Thread(target=submit,daemon=True,name='biggy-managed-native-output').start()
            while not done.wait(.5):
                if verify(stream_id)!=identity:
                    try:
                        stop_body={k:record[k] for k in ('operation_id','request_digest','reservation_epoch','cancel_token')}
                        receipt=request(destination,'/speak/operation-stop',body=stop_body,timeout=4)
                        owner.managed_audio.settle(record,receipt)
                    except Exception:pass
                    failure_notice()
                    return
            receipt=state.get('receipt')
            if receipt is None:failure_notice();return
            owner.managed_audio.settle(record,receipt)
            if receipt.get('state')!='completed':failure_notice()
        except Exception:
            failure_notice()
            return  # Exact operation remains held; no fallback or replay.
    if thread_factory is None:thread_factory=lambda fn:threading.Thread(target=fn,daemon=True,name='biggy-managed-native-speech')
    thread=thread_factory(worker);thread.start()
    return {'queued':True,'request_id':record['request_id'],'operation_id':record['operation_id'],'playback_complete':False,'acoustic_delivery_verified':False}
