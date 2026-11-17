import json
import pytest
from api.security_gate_monitor import Monitor

@pytest.fixture
def monitor():
    ticks=[100.0];m=Monitor(clock=lambda:ticks[0],wall=lambda:1700000000+ticks[0]);return m,ticks

def attach(m,environment='isolated'):return m.attach(environment=environment,coverage=['mail-export'],policy='privacy-gate-v1')
def test_no_runtime_is_never_enforcing(monitor):
    m,_=monitor;s=m.snapshot();assert s['connection']=='inactive' and s['enforcing'] is False and s['coverage']==[]

def test_isolated_work_never_looks_like_production(monitor):
    m,_=monitor;t=attach(m);m.emit(t,job='private@example.invalid',phase='scanning');m.emit(t,job='private@example.invalid',phase='awaiting_review',reason='private_review',redactions=4)
    s=m.snapshot();assert s['phase']=='awaiting_review' and s['counts']['scanned']==1 and not s['enforcing'];assert 'private@example.invalid' not in json.dumps(s) and t not in json.dumps(s)

def test_production_is_limited_to_fresh_declared_coverage(monitor):
    m,ticks=monitor;t=attach(m,'production');assert m.snapshot()['enforcing'] and m.snapshot()['coverage']==['mail-export']
    ticks[0]+=11;assert m.snapshot()['enforcing'] is False and m.snapshot()['connection']=='stale'
    with pytest.raises(ValueError):m.heartbeat(t)

def test_heartbeat_keeps_actual_runtime_evidence_fresh(monitor):
    m,ticks=monitor;t=attach(m);ticks[0]+=8;m.heartbeat(t);ticks[0]+=8;assert m.snapshot()['connection']=='fresh'

def test_only_one_current_writer_and_old_writer_cannot_return(monitor):
    m,ticks=monitor;t=attach(m)
    with pytest.raises(ValueError):attach(m)
    ticks[0]+=11;new=attach(m)
    with pytest.raises(ValueError):m.emit(t,job='x',phase='scanning')
    m.emit(new,job='x',phase='scanning')

def test_real_transition_counts_and_terminal_replay(monitor):
    m,_=monitor;t=attach(m)
    for phase in ['scanning','awaiting_review','approved','sending','sent']:m.emit(t,job='x',phase=phase)
    m.emit(t,job='x',phase='sent')
    assert m.snapshot()['counts']=={'scanned':1,'approved':1,'blocked':0,'sent':1,'errors':0}
    with pytest.raises(ValueError):m.emit(t,job='x',phase='sending')

def test_unapproved_send_cannot_be_projected(monitor):
    m,_=monitor;t=attach(m);m.emit(t,job='x',phase='scanning')
    with pytest.raises(ValueError):m.emit(t,job='x',phase='sending')

@pytest.mark.parametrize('payload',[{'phase':'alice@example.invalid'},{'phase':'scanning','reason':'raw private content'},{'phase':'scanning','redactions':True},{'phase':'scanning','redactions':-1}])
def test_free_text_or_invalid_fields_refused(monitor,payload):
    m,_=monitor;t=attach(m)
    with pytest.raises(ValueError):m.emit(t,job='x',**payload)


def test_history_is_bounded_and_detach_changes_truth(monitor):
    m,_=monitor;t=attach(m)
    for i in range(20):m.emit(t,job=str(i),phase='scanning');m.emit(t,job=str(i),phase='blocked',reason='local_only')
    assert len(m.snapshot()['events'])==12 and m.snapshot()['counts']['blocked']==20
    m.detach(t);assert not m.snapshot()['enforcing'] and m.snapshot()['connection']=='inactive'

@pytest.mark.parametrize('scope',[[],['everything'],['mail-export','mail-export']])
def test_no_implicit_whole_fleet_claim(monitor,scope):
    m,_=monitor
    with pytest.raises(ValueError):m.attach(environment='production',coverage=scope,policy='privacy-gate-v1')

def test_outbound_hold_boundaries_are_finite_and_stale_is_unqualified(monitor):
    m,ticks=monitor
    token=m.attach(environment='local-only',coverage=['mail-inspection'],policy='privacy-gate-v1',outbound_holds=['native','core','web','model'])
    m.emit(token,job='opaque',phase='scanning',boundary='web')
    m.emit(token,job='opaque',phase='blocked',reason='local_only',boundary='web')
    s=m.snapshot();assert s['outbound_holds']==['native','core','web','model'] and s['events'][0]['boundary']=='web' and not s['enforcing']
    with pytest.raises(ValueError):m.emit(token,job='opaque2',phase='scanning',boundary='private@example.invalid')
    ticks[0]+=11;assert m.snapshot()['outbound_holds']==[]


def test_public_search_declaration_is_fixed_and_cleared_on_stale_lease():
    now=[10];m=Monitor(clock=lambda:now[0])
    m.attach(environment='local-only',coverage=['mail-inspection','public-search'],policy='privacy-gate-v1',outbound_holds=['native','core','web','model'],public_search='duckduckgo')
    snapshot=m.snapshot();assert snapshot['public_search']=='duckduckgo' and not snapshot['enforcing']
    now[0]+=11;assert m.snapshot()['public_search'] is None and not m.snapshot()['outbound_holds']
    with pytest.raises(ValueError):Monitor().attach(environment='local-only',coverage=['public-search'],policy='privacy-gate-v1',public_search='auto')


def test_local_answer_is_visible_without_counting_a_cloud_send(monitor):
    m,_=monitor;token=m.attach(environment='local-only',coverage=['local-conversation'],policy='privacy-gate-v1',outbound_holds=['native','speech','tools'])
    m.emit(token,job='opaque',phase='local_answering',reason='local_only',boundary='native')
    assert m.snapshot()['phase']=='local_answering'
    m.emit(token,job='opaque',phase='local_answered',reason='local_only',boundary='native')
    snapshot=m.snapshot();assert snapshot['phase']=='local_answered' and snapshot['counts']['sent']==0 and not snapshot['enforcing']
    with pytest.raises(ValueError):m.emit(token,job='opaque',phase='sending')
