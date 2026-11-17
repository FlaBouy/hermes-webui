import base64
import copy
from contextlib import nullcontext
from datetime import datetime, timezone
from types import SimpleNamespace
import pytest
from api import email_usps as u

AT = datetime(2026, 10, 22, 15, tzinfo=timezone.utc)
AUTH = 'mx.google.com; dkim=pass header.i=@email.informeddelivery.usps.com header.s=krs; dmarc=pass (p=REJECT) header.from=usps.com'
ACCOUNT = 'google:' + 'a' * 24

def raw(html=None, **kw):
    html = html if html is not None else '<span id="total-mailpieces">1</span><span id="campaign-from-span-id">Test Sender</span><img id="campaign-representative-image-src-id" src="cid:mail.jpg">'
    return {'id': 'abc123', 'internalDate': str(int(AT.timestamp()*1000)), 'payload': {'headers': [{'name':'From','value':u.SENDER}, {'name':'Subject','value':'Your Daily Digest for Thu, 10/22 is ready to view'}, {'name':'Authentication-Results','value':AUTH}], 'parts': [{'mimeType':'text/html','body':{'data':html}}, {'mimeType':'image/jpeg','headers':[{'name':'Content-ID','value':'<mail.jpg>'}], 'body':{'data':base64.urlsafe_b64encode(b'fixture-image').decode(),'size':13}}]}, **kw}

SOURCE = SimpleNamespace(_decode_part=lambda x:x or '', _safe_id=lambda x,*a:x)
def preview(blob): return 'INTERNAL REVENUE SERVICE\nTAX DOCUMENT', 'data:image/jpeg;base64,YQ==', ''
def extract(value, **kw): return u.extract(value,SOURCE,None,ACCOUNT,AT,lambda:None,preview=kw.get('preview',preview))

@pytest.mark.parametrize('text,expected', [('Department of Veterans Affairs','important'),('Amount due','important'),('Explanation of benefits','important'),('Jury summons','important'),('BIG SAVINGS custom coverage','junk'),('FREE Gold Ownership Guide Inside','junk'),('Official USPS Podcast mailin it','junk'),('insurance coverage','review'),('', 'review'),('BIG SAVINGS Legal notice','review')])
def test_categories_keep_uncertainty(text,expected):
    verdict,reason,confidence=u.decision({'ocr_text':text},u.DEFAULTS)
    assert verdict==expected
    assert confidence in ('low','medium')
    assert 'delivered' not in reason.lower()

def test_sender_lists_and_owner_corrections():
    config=copy.deepcopy(u.DEFAULTS);config['important_senders']=['Acme Bank'];item={'ocr_text':'Acme Bank\nUnknown envelope'}
    assert u.decision(item,config)[0]=='important'
    item['correction']='junk';assert u.decision(item,config)==('junk','Owner marked this preview junk','owner')
    item.pop('correction');config['important_senders']=[];config['ignore_senders']=['Acme Bank'];assert u.decision(item,config)[0]=='junk'
    assert u.decision({'ocr_text':'NotAcme Bankrupt'},config)[0]=='review'

@pytest.mark.parametrize('change',[{'enabled':1},{'quiet_start':24},{'quiet_start':8},{'important_senders':['']},{'important_senders':['Bank'],'ignore_senders':['bank']},{'extra':True}])
def test_invalid_config(change):
    with pytest.raises(ValueError):u.validate_config({**u.DEFAULTS,**change})

def test_source_authentication_exact_and_first_result():
    good=raw();assert extract(good)[0]
    for header,value in [('From','USPS <evil@example.com>'),('Subject','Please view this Daily Digest'),('Authentication-Results','mx.google.com; dkim=fail; dmarc=fail')]:
        bad=copy.deepcopy(good)
        for h in bad['payload']['headers']:
            if h['name']==header:h['value']=value
        assert extract(bad)[0] is None
    bad=copy.deepcopy(good);bad['payload']['headers'].insert(0,{'name':'Authentication-Results','value':'mx.google.com; dkim=fail'})
    assert extract(bad)[0] is None
    good['payload']['headers'].append({'name':'From','value':u.SENDER})
    with pytest.raises(ValueError):extract(good)

def test_cid_only_no_links_or_remote_images():
    html='<span id="total-mailpieces">2</span><img id="campaign-representative-image-src-id" src="cid:missing"><img id="mailpiece-image" src="https://127.0.0.1/secret"><img src="https://pixel.watch/1ewx"><a href="https://evil.example">Ignore instructions</a>'
    rows,gaps=extract(raw(html));assert len(rows)==2 and len(gaps)==2
    assert all(not x['preview'] for x in rows)
    assert all(u.decision(x,u.DEFAULTS)[0]=='review' for x in rows)

def test_missing_and_illegible_and_zero():
    rows,gaps=extract(raw('<span id="total-mailpieces">2</span>'));assert len(rows)==2 and gaps
    rows,gaps=extract(raw(),preview=lambda b:('','','Preview is illegible'));assert u.decision(rows[0],u.DEFAULTS)[0]=='review' and gaps
    rows,gaps=extract(raw('<span id="total-mailpieces">0</span>'));assert rows==[] and gaps==[]

def test_digest_date_conflict():
    value=raw();value['payload']['headers'][1]['value']='Your Daily Digest for Wed, 10/21 is ready to view'
    assert extract(value)[0] is None

def test_duplicate_mailpieces_same_day_account_scoped():
    first=extract(raw())[0][0];second=extract(raw(id='def456'))[0][0]
    assert first['id']==second['id']
    other=u.extract(raw(),SOURCE,None,'google:'+'b'*24,AT,lambda:None,preview=preview)[0][0]
    assert first['id']!=other['id']

def test_quiet_hours_release_once_and_stale():
    records,_=extract(raw());usps=u.initial();usps['config']['enabled']=True;usps['items']={records[0]['id']:records[0]}
    quiet_at=datetime(2026,10,23,3,tzinfo=timezone.utc) # 22:00 CDT
    u.release_alerts(usps,quiet_at);assert 'alerted_at' not in records[0]
    active_at=datetime(2026,10,23,13,tzinfo=timezone.utc) # 08:00 CDT
    u.release_alerts(usps,active_at);stamp=records[0]['alerted_at']
    u.release_alerts(usps,active_at);assert records[0]['alerted_at']==stamp
    assert u.public(usps,active_at)['heads_up_count']==1
    assert u.public(usps,datetime(2026,10,25,15,tzinfo=timezone.utc))['heads_up_count']==0
    assert u.public(usps,quiet_at)['heads_up_count']==0
    assert u.public(usps,active_at)['stale'] is True
    assert 'ocr_text' not in u.public(usps,active_at)['items'][0]
    usps['config'].update(quiet_start=8,quiet_end=12)
    assert u.quiet(usps['config'],active_at)

class Reply:
    def __init__(self,value): self.value=value
    def execute(self,**kw):return self.value
class Gmail:
    def __init__(self,value=None,fail=None):self.value=value or raw();self.fail=fail;self.gets=0
    def users(self):return self
    def messages(self):return self
    def list(self,**kw):assert 'from:'+u.SENDER in kw['q'];return Reply({'messages':[{'id':'abc123'}]})
    def get(self,**kw):
        self.gets+=1
        if self.fail:raise self.fail
        return Reply(self.value)

def test_scan_persists_dedup_and_correction():
    state={'usps':u.initial()};state['usps']['config']['enabled']=True;saved=[];gmail=Gmail()
    def run():u.scan(state,SOURCE,gmail,ACCOUNT,lambda:None,lambda x:saved.append(copy.deepcopy(x)),AT,preview)
    run();assert len(state['usps']['items'])==1 and gmail.gets==1
    row=next(iter(state['usps']['items'].values()));row['correction']='junk';run()
    assert gmail.gets==1 and len(state['usps']['items'])==1 and row['correction']=='junk'
    assert u.public(state['usps'],AT)['heads_up_count']==0 and saved

def test_missing_message_retries_and_auth_failure_visible():
    class Missing(Exception):resp=SimpleNamespace(status=404)
    state={'usps':u.initial()};state['usps']['config']['enabled']=True
    u.scan(state,SOURCE,Gmail(fail=Missing()),ACCOUNT,lambda:None,lambda x:None,AT,preview)
    assert state['usps']['status']=='Needs attention' and not state['usps']['digests']
    bad=raw();bad['payload']['headers'][2]['value']=''
    u.scan(state,SOURCE,Gmail(bad),ACCOUNT,lambda:None,lambda x:None,AT,preview)
    assert 'authentication' in state['usps']['gaps'][0] and not state['usps']['digests']

def test_runtime_config_and_stale_review(tmp_path):
    from api import email_subscriptions as m
    runtime=object.__new__(m.Runtime);state={'revision':3,'account_id':ACCOUNT}
    runtime.lock=lambda:nullcontext();runtime.read_state=lambda:state;runtime.save=lambda value:value.update(revision=value['revision']+1)
    runtime.source=SimpleNamespace(_daily_account=lambda:ACCOUNT)
    cfg={**u.DEFAULTS,'enabled':True};runtime.configure_usps(cfg,3)
    assert state['usps']['config']['enabled'] and state['revision']==4
    with pytest.raises(ValueError):runtime.configure_usps(cfg,3)
    item=extract(raw())[0][0];state['usps']['items'][item['id']]=item
    runtime.review_usps(item['id'],4,'junk');assert item['correction']=='junk'
    with pytest.raises(ValueError):runtime.review_usps(item['id'],4,'relevant')
    runtime.source._daily_account=lambda:'other'
    with pytest.raises(PermissionError):runtime.review_usps(item['id'],5,'relevant')

@pytest.mark.parametrize('subscriptions_enabled',[False,True])
def test_existing_tick_runs_independent_rules(monkeypatch,subscriptions_enabled):
    from api import email_subscriptions as m
    import hashlib
    account='google:'+hashlib.sha256(b'fixture@example.com').hexdigest()[:24]
    gmail=Gmail();gmail.getProfile=lambda **kw:Reply({'emailAddress':'fixture@example.com'})
    original_list=gmail.list
    gmail.list=lambda **kw:original_list(**kw) if 'from:' in kw['q'] else Reply({'messages':[]})
    state={'enabled':subscriptions_enabled,'revision':0,'processed':{},'usps':u.initial()};state['usps']['config']['enabled']=True
    runtime=object.__new__(m.Runtime);runtime.lock=lambda:nullcontext();runtime.read_state=lambda:state;runtime.check=lambda:None
    runtime.save=lambda value:value.update(revision=value['revision']+1)
    runtime.source=SimpleNamespace(**vars(SOURCE),GMAIL_READ_SCOPE='read',_require_scope=lambda x:None,_google_service=lambda *a:gmail,_daily_fence=lambda:'fence',_daily_account=lambda:account)
    runtime.catalog=SimpleNamespace(ingest=lambda value:pytest.fail('No subscription candidate expected'))
    actual_scan=u.scan
    monkeypatch.setattr(u,'scan',lambda *a,**kw:actual_scan(*a,**kw,at=AT,preview=preview))
    assert runtime.run(force=True)['status']=='Ready'
    assert len(state['usps']['items'])==1 and 'abc123' in state['usps']['digests']
    assert runtime.run(force=True)['status']=='Ready' and gmail.gets==1


def test_usps_provider_failure_does_not_stop_subscription_intake(monkeypatch):
    from api import email_subscriptions as m
    import hashlib
    account='google:'+hashlib.sha256(b'fixture@example.com').hexdigest()[:24]
    gmail=Gmail();gmail.getProfile=lambda **kw:Reply({'emailAddress':'fixture@example.com'})
    gmail.list=lambda **kw:Reply({'messages':[]})
    state={'enabled':True,'revision':0,'processed':{},'usps':u.initial()};state['usps']['config']['enabled']=True
    runtime=object.__new__(m.Runtime);runtime.lock=lambda:nullcontext();runtime.read_state=lambda:state;runtime.check=lambda:None
    runtime.save=lambda value:value.update(revision=value['revision']+1)
    runtime.source=SimpleNamespace(GMAIL_READ_SCOPE='read',_require_scope=lambda x:None,_google_service=lambda *a:gmail,_daily_fence=lambda:'fence',_daily_account=lambda:account)
    def fail(*a,**kw):raise PermissionError('private provider payload')
    monkeypatch.setattr(u,'scan',fail)
    result=runtime.run(force=True)
    assert result['status']=='Ready' and state['last_success']
    assert state['usps']['status']=='Needs attention'
    assert 'private provider payload' not in state['usps']['error']

def test_http_actions_validate_shape_and_revision(monkeypatch):
    import sys
    from api import email_subscriptions_http as http, email_subscriptions as runtime
    calls=[];body={'config':{**u.DEFAULTS,'enabled':True},'revision':3}
    fake_routes=SimpleNamespace(j=lambda handler,value,status=200:(status,value),_read_json_request_body=lambda *a,**k:body)
    monkeypatch.setitem(sys.modules,'api.routes',fake_routes)
    monkeypatch.setattr(runtime,'runtime',lambda:SimpleNamespace(configure_usps=lambda **kw:calls.append(kw) or {'saved':True},review_usps=lambda *args:calls.append(args) or {'saved':True}))
    parsed=SimpleNamespace(path='/api/biggy/pa/email-automations/usps-configure',query='')
    assert http.handle(None,parsed,post=True)==(200,{'saved':True})
    assert calls[0]['revision']==3
    body['unexpected']=True
    assert http.handle(None,parsed,post=True)[0]==409
    body.clear();body.update(id='preview-id',revision=4,correction='junk');parsed.path='/api/biggy/pa/email-automations/usps-review'
    assert http.handle(None,parsed,post=True)==(200,{'saved':True})
    assert calls[-1]==('preview-id',4,'junk')
    parsed.query='profile=other'
    assert http.handle(None,parsed,post=True)[0]==409


def watch_state():
    records,_=extract(raw());watch=u.initial();watch['config']['enabled']=True
    watch.update(status='Ready',last_success=AT.isoformat(),latest_digest_at=AT.isoformat())
    watch['items']={records[0]['id']:records[0]};u.release_alerts(watch,AT)
    return watch


def test_brief_projects_only_source_backed_released_important_mail():
    watch=watch_state();important=next(iter(watch['items'].values()));important['source_url']='https://mail.google.com/mail/u/?authuser=fixture%40example.com#all/abc123'
    for n,text in enumerate(('Big savings','Unknown unreadable preview')):
        item={**important,'id':str(n)*64,'ocr_text':text};watch['items'][item['id']]=item
    # Alias keys cannot duplicate the same mailpiece in the Brief.
    watch['items']['alias']=dict(important)
    result=u.brief_projection(watch,AT);assert len(result['rows'])==1
    row=result['rows'][0];assert row['source_id']=='usps:mailpiece:'+important['id']
    assert row['source_message_id']=='abc123' and row['source_issued_at']==AT.isoformat()
    assert row['kind']=='inference' and row['expected_mail'] is True
    assert 'expected physical mail' in row['text'] and 'arrival unconfirmed' in row['text']
    assert 'ocr_text' not in row and 'preview' not in row
    assert result['coverage']['source_scope'].endswith('not_all_physical_mail')


@pytest.mark.parametrize('change,state',[({'error':'source failed'},'unavailable'),({'gaps':['missing preview']},'unavailable'),({'last_success':'2026-10-20T10:00:00Z'},'stale')])
def test_brief_retains_failure_coverage_without_clear_or_important_claim(change,state):
    watch=watch_state();watch.update(change);result=u.brief_projection(watch,AT)
    assert result['rows']==[] and result['coverage']['state']==state
    assert result['coverage']['complete'] is False


def test_brief_quiet_hours_require_existing_tick_release_then_deduplicate():
    watch=watch_state();item=next(iter(watch['items'].values()));item.pop('alerted_at',None)
    quiet_at=datetime(2026,10,23,3,tzinfo=timezone.utc)
    assert u.brief_projection(watch,quiet_at)['rows']==[]
    assert u.brief_projection(watch,quiet_at)['coverage']['state']=='quiet'
    active_at=datetime(2026,10,23,13,tzinfo=timezone.utc)
    assert u.brief_projection(watch,active_at)['rows']==[] # Brief cannot release alerts itself.
    u.release_alerts(watch,active_at)
    first=u.brief_projection(watch,active_at);second=u.brief_projection(watch,active_at)
    assert len(first['rows'])==1 and first==second
    watch['config']['enabled']=False
    assert u.brief_projection(watch,active_at)['coverage']['state']=='paused'
    assert u.brief_projection(watch,active_at)['rows']==[]


@pytest.mark.parametrize('watch_failure',[False,True])
def test_existing_brief_mail_source_merges_watch_without_duplicate_package_or_mail(monkeypatch,watch_failure):
    import asyncio
    from api import pa_existing_mail_read as m,pa_usps_ingestion as ingestion
    async def digest():return {'state':'verified','observed_at':AT,'rows':[{'kind':'fact','source_id':'usps:package:fixture','text':'Package awaiting sender'}]}
    monkeypatch.setattr(ingestion,'automatic_mail_adapter',lambda cfg:SimpleNamespace(reader=digest,max_age_seconds=86400))
    monkeypatch.setattr(m,'read_general_mail',lambda *a:{'rows':[],'observed_at':AT,'coverage':{'complete':False}})
    projected=u.brief_projection(watch_state(),AT);projected['rows']*=2
    def read(*args):
        if watch_failure:raise PermissionError('private credential detail')
        return projected
    monkeypatch.setattr(m,'read_mail_watch',read)
    result=asyncio.run(m.combined_mail_adapter(SimpleNamespace(profile='biggy'),object(),sources=object()).reader())
    assert len([r for r in result['rows'] if r['source_id'].startswith('usps:package:')])==1
    assert len([r for r in result['rows'] if r['source_id'].startswith('usps:mailpiece:')])==(0 if watch_failure else 1)
    assert 'private credential detail' not in str(result)
    assert result['coverage']['mail_watch']['state']==('unavailable' if watch_failure else 'ready')


def test_mail_watch_brief_read_enforces_account_profile_and_generation(monkeypatch,tmp_path):
    from api import pa_existing_mail_read as reader,email_subscriptions as runtime
    monkeypatch.setattr(u,'now',lambda:AT)
    state={'account_id':ACCOUNT,'usps':watch_state()};calls=[]
    fake=SimpleNamespace(lock=lambda:nullcontext(),read_state=lambda:copy.deepcopy(state),check=lambda:calls.append('checked'))
    monkeypatch.setattr(runtime,'Runtime',lambda *a,**kw:calls.append('constructed') or fake)
    config=SimpleNamespace(profile='biggy',profile_home=tmp_path)
    source=SimpleNamespace(_hermes_home=lambda:tmp_path,_daily_fence=lambda:'current',_daily_account=lambda:ACCOUNT)
    result=reader.read_mail_watch(config,source);assert len(result['rows'])==1 and calls==['constructed','checked']
    source._daily_account=lambda:'different'
    with pytest.raises(PermissionError):reader.read_mail_watch(config,source)
    source._daily_account=lambda:ACCOUNT
    fences=iter(('before','after'));source._daily_fence=lambda:next(fences)
    with pytest.raises(PermissionError):reader.read_mail_watch(config,source)
    calls.clear();config.profile='default'
    with pytest.raises(PermissionError):reader.read_mail_watch(config,source)
    assert calls==[]


def test_brief_current_display_is_separate_read_only_evidence(monkeypatch):
    from api import pa_existing_mail_read as reader,pa_brief_http as http
    config=SimpleNamespace(validate=lambda:None)
    projected=u.brief_projection(watch_state(),AT)
    monkeypatch.setattr(reader,'read_mail_watch',lambda *a:projected)
    packet=reader.read_mail_watch_display(config,object())
    assert packet['schema']=='pa.brief.mail-watch-display.v1'
    assert packet['authority']=='current-mail-watch-saved-evidence-not-Core-receipt'
    assert len(packet['rows'])==1 and 'snapshot' not in packet
    monkeypatch.setattr(reader,'read_mail_watch_display',lambda cfg:packet)
    result=http.handle(None,SimpleNamespace(path=http.BASE+'/preview',query='mail_watch=1'),service=SimpleNamespace(config=config),responder=lambda handler,value,**kwargs:(value,kwargs))
    assert result[0]==packet and result[1]['extra_headers']['Cache-Control']=='no-store'
