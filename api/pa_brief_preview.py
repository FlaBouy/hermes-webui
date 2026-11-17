"""Durable passive Daily Brief candidate; explicit path, no clients/sends/routes.

Collection is an explicit operation. get_preview never invokes an adapter.
Interrupted collection remains review-required; no automatic provider retry.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Awaitable, Callable

from .pa_daily_brief import BriefBuilder, Clock, SourceSpec, ZONE, canonical, utc

POLICY_REVISION = 'passive-brief-policy-v1'
SOURCE_SECTIONS = {'planner':'commitments','calendar':'commitments','mail':'changes',
                   'football':'owner_feeds','silver':'owner_feeds','weather':'weather',
                   'weather_alerts':'weather','projects_gui':'projects_gui','oura':'owner_feeds'}
SCHEMA_VERSION = 1
MAX_EVIDENCE_BYTES = 1_000_000

def identity(value):
    if not isinstance(value,str) or not value or len(value)>200:
        raise ValueError('bounded identity required')
    return value

@dataclass(frozen=True)
class PassiveAdapter:
    source_id: str
    profile: str
    contract_revision: str
    reader: Callable[[], Awaitable[dict]] | None = None
    max_age_seconds: int = 3600
    owner_summary_admitted: bool = False

    def validate(self,profile):
        if self.source_id not in SOURCE_SECTIONS or self.profile!=profile:
            raise ValueError('source/profile binding rejected')
        identity(self.contract_revision)
        if type(self.max_age_seconds) is not int or self.max_age_seconds<0:
            raise ValueError('source freshness policy required')

    def source_spec(self):
        async def read():
            if self.reader is None:return {'state':'unavailable'}
            raw=await self.reader()
            if not isinstance(raw,dict):return {'state':'unavailable'}
            # Collector/poll time must never masquerade as source observation age.
            if raw.get('state') in ('verified','stale') and raw.get('observation_kind')!='source':
                return {'state':'unavailable'}
            return raw
        admitted = (
            self.owner_summary_admitted
            and self.profile == "biggy"
            and self.contract_revision == "hal-dashboard-oura-v1"
            and self.source_id == "oura"
        )
        return SourceSpec(
            self.source_id,
            SOURCE_SECTIONS[self.source_id],
            read,
            self.max_age_seconds,
            owner_summary_admitted=admitted,
        )

class PassiveBriefStore:
    """One explicit profile/routine-bound local file. No automatic retention purge.

    BEGIN IMMEDIATE reserves collection before readers run. Crash recovery is
    read-only and returns collection_uncertain; retries never recollect that day.
    Caller qualifies the local profile-state path before any real integration.
    """
    def __init__(self,path:Path,profile:str,routine_id:str,clock:Clock=Clock()):
        self.path=Path(path);self.profile=identity(profile);self.routine_id=identity(routine_id);self.clock=clock;self._pin_checked=False
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS config (id INTEGER PRIMARY KEY CHECK(id=1), version INTEGER, profile TEXT, routine TEXT)')
            row=db.execute('SELECT version,profile,routine FROM config WHERE id=1').fetchone()
            pin=(SCHEMA_VERSION,self.profile,self.routine_id)
            if row and tuple(row)!=pin:raise ValueError('state schema/profile/routine binding rejected')
            db.execute('INSERT OR IGNORE INTO config VALUES(1,?,?,?)',pin)
            db.execute('CREATE TABLE IF NOT EXISTS snapshots (day TEXT PRIMARY KEY,state TEXT NOT NULL,body TEXT,digest TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY,day TEXT NOT NULL,input_hash TEXT NOT NULL)')
        self._pin_checked=True

    @classmethod
    def open_existing(cls,path,profile,routine_id,clock=Clock()):
        """Validate an existing journal using SELECT-only mode, without DDL."""
        self=cls.__new__(cls)
        self.path=Path(path);self.profile=identity(profile);self.routine_id=identity(routine_id)
        self.clock=clock;self._pin_checked=True
        with self._db(readonly=True):pass
        return self

    @contextmanager
    def _db(self,readonly=False):
        # After initialization a missing journal must fail, never silently create
        # a replacement during a supposedly read-only recovery operation.
        db=sqlite3.connect(self.path.resolve().as_uri()+('?mode=ro' if readonly else '?mode=rw'),uri=True,timeout=3) if self._pin_checked else sqlite3.connect(self.path,timeout=3)
        try:
            if self._pin_checked:
                row=db.execute('SELECT version,profile,routine FROM config WHERE id=1').fetchone()
                if not row or tuple(row)!=(SCHEMA_VERSION,self.profile,self.routine_id):
                    raise ValueError('state binding drift rejected')
            with db:yield db
        finally:db.close()

    def _input_hash(self,adapters):
        ids=[a.source_id for a in adapters]
        if len(ids)!=len(set(ids)):raise ValueError('duplicate sources')
        for adapter in adapters:adapter.validate(self.profile)
        value={'profile':self.profile,'routine':self.routine_id,'policy':POLICY_REVISION,
               'contracts':sorted((a.source_id,a.contract_revision,a.max_age_seconds) for a in adapters)}
        return hashlib.sha256(canonical(value).encode()).hexdigest()

    def _result(self,row,request_id):
        day,state,body,digest=row
        provenance={'profile':self.profile,'routine_id':self.routine_id,'request_id':identity(request_id)}
        if state!='ready':
            return provenance | {'schema':'pa.brief.preview.v1','state':'collection_uncertain' if state=='collecting' else 'collection_failed',
                    'accepted':True,'execution':'unknown' if state=='collecting' else 'failed','delivery':'not_started',
                    'functional_verification':'unverified','local_date':day,'snapshot':None}
        if not isinstance(body,str) or len(body.encode())>MAX_EVIDENCE_BYTES or hashlib.sha256(body.encode()).hexdigest()!=digest:
            raise ValueError('snapshot integrity rejected')
        snapshot=json.loads(body)
        if snapshot['local_date']!=day or hashlib.sha256(snapshot['presentation_json'].encode()).hexdigest()!=snapshot['presentation_revision']:
            raise ValueError('presentation integrity rejected')
        for source in snapshot.get('sources', []):
            if not isinstance(source, dict):
                raise ValueError('source shape rejected')
            name = str(source.get('name', '')).casefold()
            if name != 'oura':
                continue
            state = source.get('state')
            rows_json = source.get('rows_json', '[]')
            if state in ('verified', 'stale'):
                rows = json.loads(rows_json) if isinstance(rows_json, str) else []
                if not rows or not all(
                    isinstance(row, dict)
                    and isinstance(row.get('source_id'), str)
                    and row['source_id'].startswith('hal:oura:')
                    for row in rows
                ):
                    raise ValueError('oura evidence qualification rejected')
            elif state == 'restricted':
                if rows_json != '[]':
                    raise ValueError('oura evidence qualification rejected')
        return provenance | {'schema':'pa.brief.preview.v1','state':'ready','accepted':True,'execution':'complete',
                'delivery':'not_started','functional_verification':'unverified','local_date':day,'snapshot':snapshot}

    def get_preview(self,request_id):
        """Pure journal read: no collection, delivery, cleanup or provider calls."""
        identity(request_id)
        with self._db(readonly=True) as db:
            row=db.execute('SELECT s.day,s.state,s.body,s.digest FROM requests r JOIN snapshots s ON s.day=r.day WHERE r.id=?',(request_id,)).fetchone()
        if row is None:
            return {'schema':'pa.brief.preview.v1','profile':self.profile,'routine_id':self.routine_id,'request_id':request_id,'state':'not_collected','accepted':False,'execution':'not_started','delivery':'not_started','snapshot':None}
        return self._result(row,request_id)

    async def collect(self,request_id:str,adapters:tuple[PassiveAdapter,...]):
        """Explicitly collect passive evidence once per day; never send anything."""
        identity(request_id);input_hash=self._input_hash(adapters)
        start=utc(self.clock.now());day=start.astimezone(ZONE).date().isoformat()
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            prior=db.execute('SELECT day,input_hash FROM requests WHERE id=?',(request_id,)).fetchone()
            if prior:
                if prior[1]!=input_hash:raise ValueError('request identity conflict')
                return self._result(db.execute('SELECT day,state,body,digest FROM snapshots WHERE day=?',(prior[0],)).fetchone(),request_id)
            row=db.execute('SELECT day,state,body,digest FROM snapshots WHERE day=?',(day,)).fetchone()
            db.execute('INSERT INTO requests VALUES(?,?,?)',(request_id,day,input_hash))
            if row:return self._result(row,request_id)
            db.execute("INSERT INTO snapshots VALUES(?,'collecting',NULL,NULL)",(day,))
        try:
            snapshot,_=await BriefBuilder(self.clock).build(request_id,tuple(a.source_spec() for a in adapters))
            if snapshot.local_date!=day:raise ValueError('collection day changed before start')
            body=canonical(asdict(snapshot))
            if len(body.encode())>MAX_EVIDENCE_BYTES:raise ValueError('bounded snapshot required')
            digest=hashlib.sha256(body.encode()).hexdigest()
            # Validate candidate before committing it as ready.
            result=self._result((day,'ready',body,digest),request_id)
            with self._db() as db:
                db.execute('BEGIN IMMEDIATE')
                changed=db.execute("UPDATE snapshots SET state='ready',body=?,digest=? WHERE day=? AND state='collecting'",(body,digest,day)).rowcount
                if changed!=1:raise ValueError('reservation changed')
            return result
        except Exception:
            with self._db() as db:
                db.execute("UPDATE snapshots SET state='failed' WHERE day=? AND state='collecting'",(day,))
            return self.get_preview(request_id)

def handoff_readiness(preview:dict,expected:dict,current:dict,delivery_state='not_started'):
    """Read-only contract check. Eligibility is not a send/receipt or approval."""
    from .pa_brief_conversation_binding import Binding, ConversationBindingStore
    if delivery_state!='not_started':return 'reconcile_existing_request'
    if not isinstance(preview,dict) or preview.get('state')!='ready':return 'snapshot_unavailable'
    try:
        binding=Binding(**{key:expected.get(key) for key in Binding.__dataclass_fields__})
    except (TypeError,ValueError):return 'binding_changed'
    if not ConversationBindingStore._matches_preview(binding,preview):return 'snapshot_changed'
    if current.get('busy') or current.get('active_stream_id'):return 'owner_busy'
    for key in ('profile','routine_id','session_id','session_revision'):
        if type(expected[key]) is not type(current.get(key)) or expected[key]!=current.get(key):return 'binding_changed'
    return 'eligible_for_later_authorized_delivery'
