"""Explicit collection with existing Biggy Gmail read client; no mutations.

Bounded metadata selection precedes body reads. Both MIME alternatives survive
for the known community announcement; no links, attachments or script execute.
Historical expectations retain unknown original clocks instead of being erased.
"""
import asyncio
from datetime import datetime,timezone,timedelta
from email.utils import parsedate_to_datetime
import hashlib
import json
import os
import re
from pathlib import Path
from .pa_brief_preview import PassiveAdapter
from .pa_mail_announcements import classify_announcement

EXPECTATIONS_FILE='daily-brief-known-expectations.json'

class MailReadFailure(ValueError):
    """Fixed stage/reason/status only; never persist a provider error or body."""
    def __init__(self, stage, reason, http_status=None):
        super().__init__('existing mail read failed')
        self.stage=stage
        self.reason=reason
        self.http_status=http_status


def _mail_step(stage, call):
    try:
        return call()
    except Exception as exc:
        status=getattr(getattr(exc,'resp',None),'status',None)
        status=status if type(status) is int and 100<=status<=599 else None
        reason=('authentication_rejected' if status==401 else
                'access_rejected' if status==403 else
                'resource_not_found' if status==404 else
                'rate_limited' if status==429 else
                'provider_http_error' if status is not None else
                'read_timeout' if isinstance(exc,TimeoutError) else
                'client_or_transport_failed')
        raise MailReadFailure(stage,reason,status) from exc


def _failure_evidence(exc, fallback_stage='general_read'):
    if isinstance(exc,MailReadFailure):
        return {'stage':exc.stage,'reason':exc.reason,'http_status':exc.http_status}
    return {'stage':fallback_stage,'reason':'read_or_normalization_failed','http_status':None}

def known_expectations(config):
    path=config.state_root/EXPECTATIONS_FILE
    if not path.exists():return []
    if any(p.is_symlink() for p in (path,*path.parents)) or path.stat().st_mode&0o077:raise ValueError('private expectation file required')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as stream:raw=stream.read(65537)
    if len(raw)>65536:raise ValueError('expectation size limit')
    packet=json.loads(raw)
    if packet.get('profile')!='biggy' or packet.get('schema')!='pa.known-order-expectations.v1':raise ValueError('expectation authority drift')
    rows=[]
    for row in packet.get('rows',[]):
        if len(rows)>=50:raise ValueError('expectation row limit')
        if not isinstance(row,dict) or set(row)-{'source_id','text','expected_date','provenance','source_issued_at'} or not {'source_id','text','expected_date','provenance'}<=set(row):raise ValueError('selected expectation fields required')
        if any(not isinstance(row[k],str) or not row[k] or len(row[k])>1500 for k in row):raise ValueError('bounded expectations')
        from .pa_brief_mail_agenda_quality import project_order_expectation
        rows.append(project_order_expectation(row, now=datetime.now(timezone.utc)))
    return rows

def read_general_mail(config,source):
    bound=_mail_step('profile_binding',lambda: config.profile=='biggy' and source._hermes_home()==config.profile_home and source._connection_payload().get('profile')=='biggy')
    if not bound:raise MailReadFailure('profile_binding','identity_mismatch')
    _mail_step('scope_check',lambda: source._require_scope(source.GMAIL_READ_SCOPE))
    service=_mail_step('client_construction',lambda: source._google_service('gmail','v1'))
    account=_mail_step('account_identity',lambda: service.users().getProfile(userId='me').execute(num_retries=0))
    if not isinstance(account,dict) or account.get('emailAddress')!='flabouy@gmail.com':raise MailReadFailure('account_identity','identity_mismatch')
    listing=_mail_step('recent_query',lambda: service.users().messages().list(userId='me',q='newer_than:2d',maxResults=10).execute(num_retries=0))
    if not isinstance(listing,dict) or not isinstance(listing.get('messages',[]),list):raise MailReadFailure('recent_query','response_shape_invalid')
    messages=listing.get('messages',[])
    rows=[];gaps=[];issued=[];failures=[]
    seen=set()
    for item in messages[:10]:
        try:
            ident=source._safe_id(item.get('id'),'message id')
            if ident in seen:
                gaps.append('duplicate_message_id');continue
            seen.add(ident)
            meta=_mail_step('message_metadata',lambda: service.users().messages().get(userId='me',id=ident,format='metadata',metadataHeaders=['Subject','Date']).execute(num_retries=0))
            if meta.get('id')!=ident:raise ValueError('message identity mismatch')
            headers=meta.get('payload',{}).get('headers',[])
            def one(name):
                values=[h.get('value') for h in headers if h.get('name','').casefold()==name.casefold()]
                if len(values)!=1 or not isinstance(values[0],str):raise ValueError('message header ambiguity')
                return values[0]
            subject=one('Subject');date=parsedate_to_datetime(one('Date'))
            if date.tzinfo is None:raise ValueError('message issuance offset missing')
            observed=datetime.now(timezone.utc)
            if date>observed:raise ValueError('future message issuance')
            if not subject or len(subject)>240 or any(ord(c)<32 for c in subject) or 'oura' in subject.casefold():continue
            # No raw bodies or unrelated private subjects are persisted/exported.
            if 'weekly tech support' in subject.casefold() or ident=='1a130c18235c68a1':
                raw=_mail_step('announcement_body',lambda: service.users().messages().get(userId='me',id=ident,format='full').execute(num_retries=0))
                if raw.get('id')!=ident:raise ValueError('full message identity mismatch')
                observed=datetime.now(timezone.utc)
                event=classify_announcement(raw.get('payload',{}),source_id=ident,issued_at=date.isoformat(),fetched_at=observed.isoformat(),event_year=date.year,timezone_name='America/Chicago' if ident=='1a130c18235c68a1' else None)
                if event.get('event',{}).get('title')=='Weekly Tech Support':rows.extend(event['rows'])
                else:gaps.append('community_event_title_unqualified')
                gaps.extend(event.get('gaps',[]));issued.append(date.isoformat())
            elif re.search(r'\b(order|shipment|shipped|delivery)\b',subject,re.I):
                rows.append({'kind':'fact','source_id':'mail:'+ident,'text':f'Recent mail subject: {subject}; issued {date.isoformat()}. This is message evidence, not a verified shipment status, ETA or owner receipt.'});issued.append(date.isoformat())
        except Exception as exc:
            failure=_failure_evidence(exc,'message_normalization')
            failures.append(failure)
            gaps.append('known_id_not_found' if failure['http_status']==404 else 'message_read_or_normalization_unavailable')
    observed=datetime.now(timezone.utc)
    try:
        history=known_expectations(config)
        rows.extend(history)
        if any(row.get('expected_date') is None for row in history):
            gaps.append('historical_expectation_date_unqualified')
    except Exception:
        # A local historical projection must not erase fresh qualified message evidence.
        gaps.append('historical_expectations_unavailable')
    return {'rows':rows,'observed_at':observed,'coverage':{'complete':False,'collection_success':True,
            'query':'newer_than:2d','message_limit':10,'recent_query_count':len(messages),'pagination_complete':not bool(listing.get('nextPageToken')),
            'source_scope':'actual_mail_query_not_carrier_status','message_issued_at':issued,'gaps':sorted(set(gaps)),
            'historical_original_clocks_qualified':False,
            'general_mail_read':{'state':'returned','failure':None,'message_failures':failures},
            'trash_coverage_qualified':False,'carrier_status_qualified':False}}

def read_mail_watch(config, source):
    """Bound private existing-intake evidence, called only inside Mail collection."""
    if config.profile != 'biggy' or source._hermes_home().resolve() != config.profile_home.resolve():
        raise PermissionError('Mail watch profile mismatch')
    from .email_subscriptions import Runtime
    from .email_usps import initial, brief_projection
    runtime = Runtime(config.profile_home, source=source)
    fence = source._daily_fence()
    with runtime.lock():
        state = runtime.read_state()
        watch = state.get('usps', initial())
        if watch['config']['enabled']:
            if not state.get('account_id') or state['account_id'] != source._daily_account():
                raise PermissionError('Mail watch account changed')
        runtime.check()
        if source._daily_fence() != fence: raise PermissionError('Mail watch authorization changed')
        return brief_projection(watch)


def read_mail_watch_display(config, source=None):
    """Existing Brief display supplement; saved intake evidence, no recollection.

    This is separate from the immutable saved Brief / retained Core receipt.
    Account qualification is the existing Gmail identity check only.
    """
    config.validate()
    if source is None:
        from . import biggy_pa_sources
        source = biggy_pa_sources
    try:
        value = read_mail_watch(config, source)
    except Exception:
        value = {'rows': [], 'coverage': {'state': 'unavailable', 'complete': False,
                 'gaps': ['mail_watch_source_or_account_unavailable']}}
    return {'schema': 'pa.brief.mail-watch-display.v1', 'profile': 'biggy',
            'authority': 'current-mail-watch-saved-evidence-not-Core-receipt',
            'read_at': datetime.now(timezone.utc).isoformat(), **value}


def combined_mail_adapter(config,legacy_config,sources=None):
    from .pa_usps_ingestion import automatic_mail_adapter
    usps=automatic_mail_adapter(legacy_config)
    async def read():
        source=sources
        if source is None:
            from . import biggy_pa_sources
            source=biggy_pa_sources
        try:
            general=await asyncio.to_thread(read_general_mail,config,source)
        except Exception as exc:
            failure=_failure_evidence(exc)
            try:rows=known_expectations(config)
            except Exception:rows=[]
            general={'rows':rows,'observed_at':datetime.now(timezone.utc),'coverage':{'complete':False,'collection_success':False,'gaps':['source_refresh_unavailable'],
                'general_mail_read':{'state':'failed','failure':failure,'message_failures':[]},
                'trash_coverage_qualified':False,'carrier_status_qualified':False}}
        digest=await usps.reader()
        rows=list(general['rows'])
        component_clock=digest.get('observed_at')
        component_state=digest.get('state')
        if component_state in {'verified','stale'}:
            if not isinstance(component_clock,datetime) or component_clock.tzinfo is None:
                component_state='unavailable'
                rows.append({'kind':'fact','source_id':'usps:clock-coverage','text':'USPS digest issuance clock unqualified; carrier status unknown.'})
            else:
                if (datetime.now(timezone.utc)-component_clock).total_seconds()>usps.max_age_seconds:component_state='stale'
                for row in digest.get('rows',[]):
                    rows.append(dict(row,text=row['text']+' Digest issued '+component_clock.isoformat()+f'; component state {component_state}; current carrier status unknown.'))
        else:rows.append({'kind':'fact','source_id':'usps:refresh-coverage','text':'USPS refresh '+str(digest.get('reason') or 'unavailable')+'. Empty recent query does not establish no outstanding orders; historical expectations remain dated evidence.'})
        try:
            watch = await asyncio.to_thread(read_mail_watch, config, source)
        except Exception:
            watch = {'rows': [], 'coverage': {'state': 'unavailable', 'complete': False,
                     'gaps': ['mail_watch_source_or_account_unavailable']}}
        seen = {row.get('source_id') for row in rows}
        for row in watch['rows']:
            if row['source_id'] not in seen:
                rows.append(row); seen.add(row['source_id'])
        value={'rows':rows,'coverage':dict(general['coverage'],mail_watch=watch['coverage'],general_mail_observed_at=general['observed_at'].isoformat(),usps_refresh=component_state,usps_reason=digest.get('reason'),usps_digest_issued_at=component_clock.isoformat() if isinstance(component_clock,datetime) else None)}
        return {'state':'verified','observation_kind':'source','observed_at':datetime.now(timezone.utc),
                'revision':hashlib.sha256(json.dumps(value,sort_keys=True,default=str).encode()).hexdigest(),**value}
    return PassiveAdapter('mail',config.profile,'existing-mail-history-v3',read,900)
