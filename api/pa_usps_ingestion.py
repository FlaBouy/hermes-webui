"""Existing-mail reader + private durable source v2; no send/task/device writes."""
from contextlib import closing
from datetime import datetime, timezone, date
from email.utils import getaddresses,parsedate_to_datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
from .pa_usps_mail_composition import classify_mail_thread,usps_mail_adapter
from .pa_usps_digest import changes_only,planner_read_projection

VERSION='usps.passive.source.v2'
class NoCurrentDigest(ValueError):
    """Successful bounded query yielded no message; never a shipment all-clear."""

def canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'),allow_nan=False)
def aware(value):
    x=datetime.fromisoformat(value.replace('Z','+00:00'))
    if x.tzinfo is None:raise ValueError('aware observation required')
    return x

def sender_authenticated(headers,expected_sender):
    """Trusted Gmail-returned ordered headers; exact From + first mx.google.com AR.

    Missing/duplicate/misaligned/failed results fail closed. Never use display name.
    This is scoped sender evidence, not a general email-auth parser or new grant.
    """
    froms=[h.get('value','') for h in headers if h.get('name','').lower()=='from']
    addresses=getaddresses(froms)
    if len(froms)!=1 or len(addresses)!=1 or addresses[0][1].lower()!=getaddresses([expected_sender])[0][1].lower():return False
    ars=[h.get('value','') for h in headers if h.get('name','').lower()=='authentication-results']
    if not ars:return False
    value=ars[0];parts=value.split(';')
    if parts[0].strip().lower()!='mx.google.com':return False
    # Parse one clause at a time; a pass from another method never qualifies DMARC.
    verdicts={}
    for part in parts[1:]:
        match=re.match(r'\s*(spf|dkim|dmarc)\s*=\s*(\w+)\b',part,re.I)
        if match:
            method=match[1].lower()
            verdicts.setdefault(method,[]).append((match[2].lower(),part))
    if any(not verdicts.get(m) or any(v[0]!='pass' for v in verdicts[m]) for m in ['spf','dkim','dmarc']):return False
    if len(verdicts['spf'])!=1 or len(verdicts['dmarc'])!=1:return False
    domain=getaddresses([expected_sender])[0][1].rsplit('@',1)[-1].lower()
    aligned=re.search(r'\bheader\.from\s*=\s*([^\s;]+)',verdicts['dmarc'][0][1],re.I)
    if not aligned:return False
    authdomain=aligned[1].strip('"').lower()
    return domain==authdomain or domain.endswith('.'+authdomain) and authdomain.endswith('usps.com') and (authdomain=='usps.com' or authdomain.endswith('.usps.com'))

class ExistingGoogleMailReader:
    def __init__(self,sources,expected_sender,clock=lambda:datetime.now(timezone.utc)):
        if not isinstance(expected_sender,str) or not re.fullmatch(r'[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+',expected_sender):raise ValueError('reviewed exact USPS sender required')
        domain=expected_sender.rsplit('@',1)[1].lower()
        if domain!='usps.com' and not domain.endswith('.usps.com'):raise ValueError('USPS sender only')
        self.sources=sources;self.sender=expected_sender;self.clock=clock
    def read_latest(self):
        s=self.sources;connection=s._connection_payload()
        if connection.get('profile')!='biggy' or connection.get('connected') is not True:raise ValueError('existing connected Biggy Mail required')
        s._require_scope(s.GMAIL_READ_SCOPE) # checks existing scope, never initiates consent
        service=s._google_service('gmail','v1') # existing bounded authenticated read transport
        rows=service.users().messages().list(userId='me',q='from:'+self.sender+' newer_than:9d',maxResults=3).execute()
        if not isinstance(rows,dict) or not isinstance(rows.get('messages',[]),list):
            raise ValueError('malformed message list')
        if not rows.get('messages',[]):
            raise NoCurrentDigest('no current digest in bounded query')
        candidates=[]
        for item in rows.get('messages',[])[:3]:
            ident=s._safe_id(item.get('id'),'message id')
            raw=service.users().messages().get(userId='me',id=ident,format='full').execute()
            if raw.get('id')!=ident:raise ValueError('provider message identity mismatch')
            payload=raw.get('payload',{});headers=payload.get('headers',[])
            if not sender_authenticated(headers,self.sender):continue
            def one(name):
                values=[h.get('value','') for h in headers if h.get('name','').lower()==name]
                if len(values)!=1:raise ValueError('exact message header required')
                return values[0]
            issued=parsedate_to_datetime(one('date'))
            if issued.tzinfo is None:continue
            body,mime=s._message_text(payload)
            observed=self.clock()
            if observed.tzinfo is None or issued>observed:continue
            subject=one('subject');day=None
            match=re.search(r'\bfor\s+\w+,\s*(\d{1,2})/(\d{1,2})\b',subject,re.I)
            if match:day=date(issued.year,int(match[1]),int(match[2])).isoformat()
            message={'id':ident,'subject':subject,'date':one('date'),'body':body[:20000],'body_mime':mime,'body_truncated':len(body)>20000}
            evidence={'message_id':ident,'observed_at':observed.isoformat(),'sender_qualified':True,'digest_date':day}
            digest=classify_mail_thread('biggy',{'messages':[message]},**evidence)
            if digest['collection_success']:candidates.append(digest)
        if not candidates:raise ValueError('no authenticated normalized digest available')
        return max(candidates,key=lambda d:aware(d['source_digest_time']))

class USPSStore:
    def __init__(self,path,*,initialize=False):
        self.path=Path(path)
        if not self.path.is_absolute() or '..' in self.path.parts or any(p.is_symlink() for p in (self.path,*self.path.parents)):raise ValueError('qualified non-symlink private journal required')
        if initialize:
            if self.path.exists():raise ValueError('initialization requires fresh path')
            fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600);os.close(fd)
            with closing(self.connection()) as db,db:
                db.execute('CREATE TABLE metadata(version TEXT PRIMARY KEY)');db.execute('INSERT INTO metadata VALUES(?)',(VERSION,))
                db.execute('CREATE TABLE receipts(message_id TEXT PRIMARY KEY,revision TEXT NOT NULL,digest_json TEXT NOT NULL,result_json TEXT NOT NULL)')
                db.execute('CREATE TABLE baseline(id INTEGER PRIMARY KEY CHECK(id=1),state_json TEXT NOT NULL)')
                db.execute('CREATE TABLE pending(token TEXT PRIMARY KEY,proposal_json TEXT NOT NULL,success_ref TEXT)')
        self.validate()
    def validate(self):
        if not self.path.is_file() or self.path.stat().st_mode&0o077:raise ValueError('existing private source journal required')
        with self.path.open('rb') as file:head=file.read(100)
        if len(head)>=20 and head[18:20]!=b'\x01\x01':raise ValueError('WAL/unknown source journal rejected')
        with closing(self.connection()) as db:
            if db.execute('SELECT version FROM metadata').fetchall()!=[(VERSION,)]:raise ValueError('source version mismatch')
    def connection(self):
        if not self.path.is_file():raise ValueError('lost journal; do not recreate')
        return sqlite3.connect(self.path.as_uri()+'?mode=rw',uri=True,timeout=5)
    def ingest(self,digest):
        self.validate()
        if digest.get('profile')!='biggy' or digest.get('collection_success') is not True:raise ValueError('qualified Biggy classification required')
        # Private journal excludes raw MIME/body/sender labels; carrier identifiers remain private.
        clean=json.loads(canonical(digest))
        for package in clean.get('packages',[]):package.pop('sender_label',None)
        with closing(self.connection()) as db:
            db.execute('BEGIN IMMEDIATE')
            old=db.execute('SELECT revision,result_json FROM receipts WHERE message_id=?',(clean['message_id'],)).fetchone()
            if old:
                if old[0]!=clean['revision']:raise ValueError('same message changed; review required')
                db.commit();return json.loads(old[1])|{'duplicate':True}
            prior=db.execute('SELECT state_json FROM baseline WHERE id=1').fetchone()
            transition=changes_only(clean,json.loads(prior[0]) if prior else None)
            result={'source_version':VERSION,'message_id':clean['message_id'],'revision':clean['revision'],'state':transition['state'],'proposal_count':len(transition['proposals']),'projection':planner_read_projection(clean),'duplicate':False,'notification':'not_sent','planner_mutation':False}
            db.execute('INSERT INTO receipts VALUES(?,?,?,?)',(clean['message_id'],clean['revision'],canonical(clean),canonical(result)))
            if transition['state'] in {'baseline','changed','routine'}:
                db.execute('INSERT OR REPLACE INTO baseline VALUES(1,?)',(canonical(transition['next_state']),))
                for p in transition['proposals']:db.execute('INSERT OR IGNORE INTO pending(token,proposal_json) VALUES(?,?)',(p['token'],canonical(p)))
            db.commit();return result
    def adapter(self,reader):
        from .pa_brief_preview import PassiveAdapter
        import asyncio
        async def read():
            try:result=await asyncio.to_thread(lambda:self.ingest(reader.read_latest()))
            except NoCurrentDigest:return {'state':'unavailable','reason':'no_current_digest'}
            except Exception:return {'state':'unavailable'}
            value=result['projection']
            return {'state':'verified','observation_kind':'source','revision':value['revision'],'observed_at':aware(value['source_observed_at']),
                'rows':[{'kind':r['type'],'source_id':r['source_id'],'text':r['text']+' Digest issuance time; carrier update time unknown.'} for r in value['rows']],
                'coverage':{'complete':value['complete'],'collection_success':value['collection_success'],'gaps':value['gaps']}}
        return PassiveAdapter('mail','biggy',VERSION,read,86400)

# Exact sender observed in coordinator's existing authorized captured USPS source.
EXPECTED_SENDER='uspsinformeddelivery@email.informeddelivery.usps.com'

def enrolled_source_store(config):
    """Called only during explicit collection; marker commits before new DB.

    Missing registered DB fails closed rather than resetting source dedup state.
    Main preview storage and existing snapshots remain separate and unchanged.
    """
    import fcntl
    config.validate()
    directory=config.directory
    if not directory.is_dir() or directory.stat().st_mode&0o077:raise ValueError('enrolled private preview directory required')
    marker=directory/'usps-source-v2.enrollment.json';journal=directory/'usps-source-v2.sqlite';lock=directory/'usps-source-v2.lock'
    if any(p.is_symlink() for p in [marker,journal,lock]):raise ValueError('source path symlink rejected')
    fd=os.open(lock,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    pin={'source_version':VERSION,'profile':'biggy','journal':'usps-source-v2.sqlite'}
    try:
        fcntl.flock(fd,fcntl.LOCK_EX)
        if marker.exists():
            if marker.stat().st_mode&0o077 or marker.stat().st_size>1024 or json.loads(marker.read_text())!=pin:raise ValueError('source enrollment drift')
            return USPSStore(journal)
        if journal.exists():raise ValueError('unregistered source journal requires review')
        mf=os.open(marker,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
        with os.fdopen(mf,'w') as file:file.write(canonical(pin));file.flush();os.fsync(file.fileno())
        return USPSStore(journal,initialize=True)
    finally:fcntl.flock(fd,fcntl.LOCK_UN);os.close(fd)

def automatic_mail_adapter(config):
    """Lazy existing authorized Mail read on collection, never page GET."""
    from .pa_brief_preview import PassiveAdapter
    import asyncio
    async def reader():
        def collect():
            from api import biggy_pa_sources as sources
            if Path(sources._hermes_home()) != config.profile_home:
                raise ValueError('existing Mail client profile path differs from preview authority')
            store=enrolled_source_store(config)
            digest=ExistingGoogleMailReader(sources,EXPECTED_SENDER).read_latest()
            return store.ingest(digest)['projection']
        try:value=await asyncio.to_thread(collect)
        except NoCurrentDigest:return {'state':'unavailable','reason':'no_current_digest'}
        except Exception:return {'state':'unavailable'}
        return {'state':'verified','observation_kind':'source','revision':value['revision'],'observed_at':aware(value['source_observed_at']),
            'rows':[{'kind':r['type'],'source_id':r['source_id'],'text':r['text']+' Digest issuance time; carrier update time unknown.'} for r in value['rows']],
            'coverage':{'complete':value['complete'],'collection_success':value['collection_success'],'gaps':value['gaps']}}
    return PassiveAdapter('mail','biggy',VERSION,reader,86400)
