import logging
from api.phone_watch_ptt import latency_trace as t
RID='1bea19e0-b2b5-4efc-92b1-4e641a93b8f1'
def test_exact_metadata_only(caplog):
    with caplog.at_level(logging.INFO,logger=t._LOG.name):
        with t.span(RID,'asr'):pass
    msg=caplog.records[-1].getMessage()
    assert RID in msg and 'stage=asr' in msg and 'outcome=ok' in msg
    assert len(msg)<200

def test_error_identity_preserved(caplog):
    error=ValueError('private speech must not log')
    with caplog.at_level(logging.INFO,logger=t._LOG.name):
        try:
            with t.span(RID,'asr'):raise error
        except ValueError as got:assert got is error
    assert 'outcome=error' in caplog.text and 'private speech' not in caplog.text

def test_invalid_identity_stage_not_logged(caplog):
    with caplog.at_level(logging.INFO,logger=t._LOG.name):
        with t.span('private text','asr'):pass
        with t.span(RID,'private text'):pass
    assert not caplog.records

def test_logging_failure_does_not_change_delivery(monkeypatch):
    def fail(*args):raise OSError('log failure')
    monkeypatch.setattr(t._LOG,'info',fail)
    with t.span(RID,'asr'):pass
