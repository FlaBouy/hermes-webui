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
            db.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_unsettled_per_session ON reservations(profile,session_id) WHERE state IN ('prepared','started','unknown')")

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

    def prepare(self, profile, session_id, request_id, digest):
        self._identity(profile,session_id,request_id,digest)
        with self._db() as db:
            old=db.execute('SELECT * FROM reservations WHERE request_id=?',(request_id,)).fetchone()
            if old:
                if (old['profile'],old['session_id'],old['payload_digest'])!=(profile,session_id,digest):raise FenceError('identity_conflict')
                return dict(old)
            now=time.time()
            try: db.execute('INSERT INTO reservations VALUES (?,?,?,?,?,?,?,?)',(profile,request_id,session_id,digest,'prepared',None,now,now))
            except sqlite3.IntegrityError:raise FenceError('existing_unsettled_request') from None
            return dict(db.execute('SELECT * FROM reservations WHERE request_id=?',(request_id,)).fetchone())

    def start(self,profile,session_id,request_id,digest,stream_id):
        self._identity(profile,session_id,request_id,digest)
        if not isinstance(stream_id,str) or not stream_id:raise FenceError('invalid_stream_id')
        with self._db() as db:
            row=db.execute('SELECT * FROM reservations WHERE request_id=?',(request_id,)).fetchone()
            if not row or (row['profile'],row['session_id'],row['payload_digest'])!=(profile,session_id,digest):raise FenceError('reservation_mismatch')
            if row['state']!='prepared':raise FenceError('already_consumed')
            db.execute("UPDATE reservations SET state='started',stream_id=?,updated_at=? WHERE request_id=?",(stream_id,time.time(),request_id))
            return dict(db.execute('SELECT * FROM reservations WHERE request_id=?',(request_id,)).fetchone())

    def observe(self,profile,request_id):
        with self._db() as db:
            row=db.execute('SELECT * FROM reservations WHERE request_id=? AND profile=?',(request_id,profile)).fetchone()
            return dict(row) if row else None

    def settle(self,profile,request_id,stream_id,verified):
        if verified is not True:raise FenceError('terminal_evidence_required')
        with self._db() as db:
            row=db.execute('SELECT * FROM reservations WHERE request_id=? AND profile=?',(request_id,profile)).fetchone()
            if not row or row['state']!='started' or row['stream_id']!=stream_id:raise FenceError('settlement_scope_invalid')
            db.execute("UPDATE reservations SET state='settled',updated_at=? WHERE request_id=?",(time.time(),request_id))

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
