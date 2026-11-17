import json
from email.message import EmailMessage
import pytest
from api.security_gate.raw_mail_reader import inspect_raw,MAX_RAW_BYTES,decode_raw
from api.security_gate.approval_store import Denied
from api.security_gate.limits import LIMITS
from tests.test_security_gate_local_runtime import local_gate as local_gate,login,prepare


def leaf(mime,text,charset='utf-8'):
    return f'Content-Type: {mime}; charset={charset}\r\nContent-Transfer-Encoding: 8bit\r\n\r\n{text}'.encode(charset)


def ranges(tree,body):
    found=[]
    for key in ('text_range','preamble_range','epilogue_range'):
        if key in tree:
            a,b=tree[key];assert 0<=a<=b<=len(body);found.append(body[a:b])
    for child in tree.get('parts',[]):found+=ranges(child,body)
    return found


def test_alternative_scans_both_plain_and_inert_html_without_discarding_attributes():
    mail=EmailMessage();mail['From']='sender@example.invalid';mail.set_content('Plain alice@example.invalid')
    mail.add_alternative('<a href="https://example.invalid/?email=bob&#64;example.invalid">HTML</a><!-- hidden carol@example.invalid --><script>private="dave@example.invalid"</script>',subtype='html')
    result=inspect_raw(mail.as_bytes());text=result['text']
    for address in ['alice','bob','carol','dave']:assert address+'@example.invalid' in text
    assert '<script>' in text and 'href=' in text and '<!--' in text
    assert result['tree']['mime']=='multipart/alternative' and len(ranges(result['tree'],text))==2
    assert '"text":' not in json.dumps(result['tree'])  # all leaf content exists once via ranges


@pytest.mark.parametrize('kind',['mixed','alternative','related'])
def test_supported_multipart_preserves_every_child_and_framing(kind):
    raw=(f'Content-Type: multipart/{kind}; boundary="b"\r\n\r\nprivate preamble\r\n--b\r\nContent-Type: text/plain\r\n\r\none@example.invalid\r\n--b\r\nContent-Type: text/html\r\n\r\n<b>two@example.invalid</b>\r\n--b--\r\nprivate epilogue').encode()
    result=inspect_raw(raw);text=result['text']
    for value in ['private preamble','private epilogue','one@example.invalid','two@example.invalid']:assert value in text
    assert len(ranges(result['tree'],text))==4


@pytest.mark.parametrize('charset',['utf-8','us-ascii','iso-8859-1','windows-1252'])
def test_explicit_text_charsets_decode_strictly(charset):
    assert 'alice@example.invalid' in inspect_raw(leaf('text/html','<b>alice@example.invalid</b>',charset))['text']


@pytest.mark.parametrize('raw',[
    b'Content-Type: application/pdf\r\n\r\nbinary',
    b'Content-Type: image/png\r\nContent-Disposition: inline\r\n\r\nimage',
    b'Content-Type: text/plain\r\nContent-Disposition: attachment; filename="private.txt"\r\n\r\nprivate',
    b'Content-Type: multipart/signed; boundary="b"\r\n\r\n--b\r\nContent-Type: text/plain\r\n\r\nprivate\r\n--b--',
    b'Content-Type: text/html; charset=utf-8\r\n\r\n\xff',
    b'Content-Type: text/html\r\n\r\n<img src="data:image/png;base64,AAAA">',
    b'Content-Type: text/plain; charset=utf-16\r\n\r\nprivate',
    b'Content-Type: multipart/alternative; boundary="missing"\r\n\r\nprivate',
])
def test_unsupported_or_malformed_content_remains_held(raw):
    with pytest.raises(Denied):inspect_raw(raw)


def test_large_newsletter_admitted_without_duplicate_body_or_truncation():
    text='<p>Newsletter update</p>'*27000+'alice@example.invalid'
    result=inspect_raw(leaf('text/html',text))
    assert 256*1024<len(text)<MAX_RAW_BYTES
    assert result['text']==text and ranges(result['tree'],text)==[text]
    assert len(json.dumps(result['tree']))<300


def test_raw_oversize_still_fails_with_no_silent_truncation():
    import base64
    with pytest.raises(Denied):decode_raw(base64.urlsafe_b64encode(b'x'*(MAX_RAW_BYTES+1)).decode())
    assert LIMITS['raw_thread_bytes']==2*MAX_RAW_BYTES and LIMITS['scan_text_bytes']==4*MAX_RAW_BYTES


def test_html_local_preview_masks_inert_source_and_never_creates_export_permission(local_gate):
    e=local_gate;cookie,csrf=login(e);e.raw[0]=leaf('text/html','<a href="https://example.invalid/?contact=alice&#64;example.invalid"><script>bob@example.invalid</script></a>')
    result=prepare(e,cookie,csrf)
    assert 'alice@' not in result['payload'] and 'bob@' not in result['payload'] and '<script>' in result['payload']
    assert result['external_export'] is False and e.monitor.snapshot()['counts']['sent']==0


def test_metadata_admits_larger_message_but_actual_raw_reader_still_enforces_budget(local_gate):
    e=local_gate;e.raw[0]=leaf('text/html','<p>Update</p>'*30000)
    result=e.runtime.transport()('thread1')
    assert result['mime_attestation']['raw_messages'][0]['bytes']>256*1024
    assert result['mime_attestation']['complete_mime_scan'] is True
    assert result['packet']['messages'][0]['body'].endswith('</p>')
    e.raw[0]=b'x'*(MAX_RAW_BYTES+1);e.calls.clear()
    with pytest.raises(Denied,match='local limit'):
        e.runtime.transport()('thread1')
    assert not any(kind=='raw' for kind,args in e.calls)


@pytest.mark.parametrize('address',['10.1.2.3','192.168.1.25','127.0.0.1','fd00::1234','fe80::1','::1'])
def test_local_routing_mask_is_mandatory_and_default_outbound_policy_stays_closed(address):
    from api.security_gate.policy import Gate,Denied as PolicyDenied
    from api.security_gate.detector_worker import deterministic_routing_spans
    text='Received from '+address+'; contact alice@example.invalid'
    spans=deterministic_routing_spans(text)
    with pytest.raises(PolicyDenied):Gate().prepare(text,spans,scope='private-pii',destination='synthetic-local-sink')
    with pytest.raises(PolicyDenied):Gate(local_review=True).prepare(text,[{'start':0,'end':1,'label':'other_pii'}],scope='private-pii',destination='synthetic-local-sink')
    gate=Gate(local_review=True);candidate=gate.prepare(text,spans,scope='private-pii',destination='synthetic-local-sink')
    assert address not in candidate.payload
    token=gate.approve_reviewed_fixture(candidate)
    with pytest.raises(PolicyDenied,match='cannot transmit'):gate.transmit(candidate,token,lambda *args:pytest.fail('Local review reached connector'))


def test_local_gateway_masks_routing_headers_and_keeps_export_disabled(local_gate):
    from api.security_gate.detector_worker import deterministic_routing_spans
    e=local_gate;cookie,csrf=login(e);e.raw[0]=b'Received: from 10.1.2.3 by fd00::1234\r\nContent-Type: text/html\r\n\r\n<b>alice@example.invalid</b>'
    prior=e.runtime.detector
    def combined(text):
        found=prior(text);found['spans']+=deterministic_routing_spans(text);return found
    e.runtime.detector=combined
    result=prepare(e,cookie,csrf)
    assert result['external_export'] is False
    for value in ['10.1.2.3','fd00::1234','alice@example.invalid']:assert value not in result['payload']
    with pytest.raises(Denied):e.runtime.gateway('http://127.0.0.1:8790').export(result['id'],cookie,csrf,'http://127.0.0.1:8790')
