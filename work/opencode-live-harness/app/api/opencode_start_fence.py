"""Staged durable OpenCode start reservation; no transport or GUI dependencies."""
import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

class FenceError(Exception): pass

class StartFence:
    def __init__(self, path):
        self.path = str(path)
        with self._db() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS reservations (
                profile TEXT NOT NULL, request_id TEXT PRIMARY KEY, session_id TEXT NOT NULL,
                payload_digest TEXT NOT NULL, state TEXT NOT NULL, stream_id TEXT,
                created_at REAL NOT NULL, updated_at REAL NOT NULL)''')
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_blocking_per_session ON reservations(profile,session_id) WHERE state NOT IN ('settled','cancelled')")
            db.execute('CREATE TABLE IF NOT EXISTS deleted_sessions (profile TEXT NOT NULL, session_id TEXT NOT NULL, deleted_at REAL NOT NULL, PRIMARY KEY(profile,session_id))')
            db.execute('CREATE TABLE IF NOT EXISTS request_drafts (request_id TEXT PRIMARY KEY, draft_json TEXT NOT NULL)')

    @contextmanager
    def _db(self):
        conn=sqlite3.connect(self.path,timeout=10,isolation_level=None)
        conn.row_factory=sqlite3.Row
        try:
            conn.execute('BEGIN IMMEDIATE')
            yield conn
            conn.commit()
        except BaseException:
            conn.rollback()
            raise
        finally: conn.close()

    @staticmethod
    def _identity(profile,session_id,request_id,digest):
        if not all(isinstance(v,str) and v and len(v)<=128 for v in (profile,session_id,request_id,digest)):
            raise FenceError('invalid_identity')
        try:
            if str(uuid.UUID(request_id))!=request_id: raise ValueError()
        except ValueError: raise FenceError('invalid_request_id') from None
        if len(digest)!=64 or any(c not in '0123456789abcdef' for c in digest):raise FenceError('invalid_digest')

    def prepare(self, profile, session_id, request_id, digest, draft=None):
        self._identity(profile,session_id,request_id,digest)
        if draft is not None:
            if not isinstance(draft,dict) or not isinstance(draft.get('text'),str) or len(draft['text'])>2*1024*1024 or not isinstance(draft.get('files'),list) or len(draft['files'])>50:raise FenceError('invalid_draft')
            encoded=json.dumps(draft,ensure_ascii=False,separators=(',',':'))
            if len(encoded.encode())>3*1024*1024:raise FenceError('invalid_draft')
        else: encoded=None
        with self._db() as db:
            if db.execute('SELECT 1 FROM deleted_sessions WHERE profile=? AND session_id=?',(profile,session_id)).fetchone():raise FenceError('conversation_deleted')
            old=db.execute('SELECT * FROM reservations WHERE request_id=?',(request_id,)).fetchone()
            if old:
                if (old['profile'],old['session_id'])!=(profile,session_id):raise FenceError('identity_conflict')
                if old['state']!='cancelled' and old['payload_digest']!=digest:raise FenceError('identity_conflict')
                return dict(old)
            now=time.time()
            try: db.execute('INSERT INTO reservations VALUES (?,?,?,?,?,?,?,?)',(profile,request_id,session_id,digest,'prepared',None,now,now))
            except sqlite3.IntegrityError:raise FenceError('existing_unsettled_request') from None
            if encoded is not None: db.execute('INSERT INTO request_drafts VALUES (?,?)',(request_id,encoded))
            return dict(db.execute('SELECT * FROM reservations WHERE request_id=?',(request_id,)).fetchone())

    def draft(self,profile,session_id,request_id):
        with self._db() as db:
            row=db.execute('SELECT d.draft_json FROM request_drafts d JOIN reservations r ON r.request_id=d.request_id WHERE r.profile=? AND r.session_id=? AND r.request_id=?',(profile,session_id,request_id)).fetchone()
            return json.loads(row['draft_json']) if row else None

    def start(self,profile,session_id,request_id,digest,stream_id):
        self._identity(profile,session_id,request_id,digest)
        if not isinstance(stream_id,str) or not stream_id:raise FenceError('invalid_stream_id')
        with self._db() as db:
            row=db.execute('SELECT * FROM reservations WHERE request_id=?',(request_id,)).fetchone()
            if not row or (row['profile'],row['session_id'],row['payload_digest'])!=(profile,session_id,digest):raise FenceError('reservation_mismatch')
            if row['state']!='prepared':raise FenceError('already_consumed')
            db.execute("UPDATE reservations SET state='started',stream_id=?,updated_at=? WHERE request_id=?",(stream_id,time.time(),request_id))
            return dict(db.execute('SELECT * FROM reservations WHERE request_id=?',(request_id,)).fetchone())

    def start_guarded(self,profile,session_id,request_id,digest,stream_id):
        self._identity(profile,session_id,request_id,digest)
        if not isinstance(stream_id,str) or not stream_id:raise FenceError('invalid_stream_id')
        with self._db() as db:
            if db.execute('SELECT 1 FROM deleted_sessions WHERE profile=? AND session_id=?',(profile,session_id)).fetchone():raise FenceError('conversation_deleted')
            row=db.execute('SELECT * FROM reservations WHERE request_id=?',(request_id,)).fetchone()
            if not row or (row['profile'],row['session_id'],row['payload_digest'])!=(profile,session_id,digest):raise FenceError('reservation_mismatch')
            if row['state']!='prepared':raise FenceError('already_consumed')
            db.execute("UPDATE reservations SET state='starting_guarded',stream_id=?,updated_at=? WHERE request_id=?",(stream_id,time.time(),request_id))

    def mark_started(self,profile,session_id,request_id,stream_id):
        with self._db() as db:
            row=db.execute('SELECT * FROM reservations WHERE request_id=? AND profile=? AND session_id=?',(request_id,profile,session_id)).fetchone()
            if not row or row['state']!='starting_guarded' or row['stream_id']!=stream_id:raise FenceError('admission_scope_invalid')
            db.execute("UPDATE reservations SET state='started',updated_at=? WHERE request_id=?",(time.time(),request_id))

    def abort_guarded_gap(self,profile,session_id,request_id,stream_id):
        # Caller must hold the cross-process admission lock and prove no native
        # recovery record exists. Older 'started' records are never cleared here.
        with self._db() as db:
            row=db.execute('SELECT * FROM reservations WHERE request_id=? AND profile=? AND session_id=?',(request_id,profile,session_id)).fetchone()
            if not row or row['state']!='starting_guarded' or row['stream_id']!=stream_id:raise FenceError('admission_scope_invalid')
            db.execute('CREATE TABLE IF NOT EXISTS admission_resolutions (request_id TEXT PRIMARY KEY, stream_id TEXT NOT NULL, reason TEXT NOT NULL, resolved_at REAL NOT NULL)')
            now=time.time()
            db.execute('INSERT INTO admission_resolutions VALUES (?,?,?,?)',(request_id,stream_id,'guarded_before_recovery_record',now))
            db.execute("UPDATE reservations SET state='cancelled',updated_at=? WHERE request_id=?",(now,request_id))

    def mark_deleted(self,profile,session_id):
        with self._db() as db:
            if db.execute("SELECT 1 FROM reservations WHERE profile=? AND session_id=? AND state NOT IN ('settled','cancelled')",(profile,session_id)).fetchone():raise FenceError('existing_unsettled_request')
            db.execute('INSERT OR IGNORE INTO deleted_sessions VALUES (?,?,?)',(profile,session_id,time.time()))

    def purge_deleted_drafts(self,profile,session_id):
        with self._db() as db:
            if not db.execute('SELECT 1 FROM deleted_sessions WHERE profile=? AND session_id=?',(profile,session_id)).fetchone():raise FenceError('conversation_not_deleted')
            db.execute('DELETE FROM request_drafts WHERE request_id IN (SELECT request_id FROM reservations WHERE profile=? AND session_id=?)',(profile,session_id))

    def current(self, profile, session_id):
        with self._db() as db:
            row=db.execute("SELECT * FROM reservations WHERE profile=? AND session_id=? AND state NOT IN ('settled','cancelled')",(profile,session_id)).fetchone()
            return dict(row) if row else None

    def observe(self,profile,request_id):
        with self._db() as db:
            row=db.execute('SELECT * FROM reservations WHERE request_id=? AND profile=?',(request_id,profile)).fetchone()
            return dict(row) if row else None

    def settle(self,profile,request_id,stream_id,verified):
        if verified is not True:raise FenceError('terminal_evidence_required')
        with self._db() as db:
            row=db.execute('SELECT * FROM reservations WHERE request_id=? AND profile=?',(request_id,profile)).fetchone()
            if not row or row['stream_id']!=stream_id:raise FenceError('settlement_scope_invalid')
            if row['state']=='settled':return
            if row['state'] not in ('started','starting_guarded'):raise FenceError('settlement_scope_invalid')
            db.execute("UPDATE reservations SET state='settled',updated_at=? WHERE request_id=?",(time.time(),request_id))
            db.execute('DELETE FROM request_drafts WHERE request_id=?',(request_id,))

    def cancel_request(self, profile, session_id, request_id):
        # Owner-authenticated caller; serialize cancellation against prepare/start.
        self._identity(profile,session_id,request_id,'0'*64)
        with self._db() as db:
            row=db.execute('SELECT * FROM reservations WHERE request_id=?',(request_id,)).fetchone()
            if not row:
                now=time.time()
                db.execute('INSERT INTO reservations VALUES (?,?,?,?,?,?,?,?)',(profile,request_id,session_id,'0'*64,'cancelled',None,now,now))
                return
            if (row['profile'],row['session_id'])!=(profile,session_id):raise FenceError('reservation_mismatch')
            if row['state']=='cancelled': return
            if row['state']!='prepared':raise FenceError('already_started_or_consumed')
            db.execute("UPDATE reservations SET state='cancelled',updated_at=? WHERE request_id=?",(time.time(),request_id))

    def cancel_prepared(self,profile,session_id,request_id,digest):
        # Atomically tombstone the original identity. Any delayed start is rejected.
        self._identity(profile,session_id,request_id,digest)
        with self._db() as db:
            row=db.execute('SELECT * FROM reservations WHERE request_id=?',(request_id,)).fetchone()
            if not row:
                # Tombstone before a delayed prepare can arrive. This never submits work.
                now=time.time()
                db.execute('INSERT INTO reservations VALUES (?,?,?,?,?,?,?,?)',(profile,request_id,session_id,digest,'cancelled',None,now,now))
                return
            if (row['profile'],row['session_id'],row['payload_digest'])!=(profile,session_id,digest):
                raise FenceError('reservation_mismatch')
            if row['state']!='prepared':raise FenceError('already_started_or_consumed')
            db.execute("UPDATE reservations SET state='cancelled',updated_at=? WHERE request_id=?",(time.time(),request_id))
