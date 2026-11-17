import json
import re
from email.message import EmailMessage
import pytest
from api.security_gate.presentation import IndexedDocument,mail_presentation,ReadableHTML
from api.security_gate.raw_mail_reader import inspect_raw
from api.security_gate.approval_store import Denied
from tests.test_security_gate_local_runtime import local_gate as local_gate,login,prepare


def packet(raw):
    inspected=inspect_raw(raw)
    return {'thread_id':'thread1','messages':[{'id':'message1','thread_id':'thread1','body':inspected['text'],'body_mime':'text/plain','body_truncated':False,'mime_tree':inspected['tree']}]}


def present(payload):
    text=json.dumps(payload,ensure_ascii=False,sort_keys=True,allow_nan=False)
    spans=[{'start':m.start(),'end':m.end(),'label':'private_email'} for m in re.finditer(r'\w+@example\.invalid',text)]
    return mail_presentation(payload,text,spans),text,spans


def test_readable_html_headers_text_and_masked_links_never_render_code():
    raw=b'From: Sender <sender@example.invalid>\r\nSubject: Your membership card\r\nDate: Thu, 22 Oct 2026 08:00:00 -0500\r\nContent-Type: text/html; charset=utf-8\r\n\r\n<html><head><style>hidden-style</style></head><body><h1>Membership benefits</h1><p>Hello alice@example.invalid.</p><a href="https://example.invalid/?to=bob@example.invalid">Customize card</a><img src="https://example.invalid/must-not-fetch" alt="Card illustration"><script>hidden-script</script><!-- hidden-comment --></body></html>'
    view,_,_=present(packet(raw));m=view['messages'][0]
    assert m['headers']['subject']=='Your membership card' and 'sender@' not in m['headers']['from']
    assert 'Membership benefits' in m['body'] and 'Customize card' in m['body'] and '[Image: Card illustration]' in m['body']
    for absent in ['<h1>','<p>','hidden-style','hidden-script','hidden-comment','alice@','bob@']:assert absent not in m['body']
    assert 'bob@' not in ''.join(m['links']) and '[PRIVATE_' in m['links'][0]
    assert view['remote_content_loaded'] is False and view['redactions']==3


def test_plain_alternative_is_shown_once_while_complete_html_stays_in_inspection():
    message=EmailMessage();message['Subject']='Newsletter';message.set_content('Readable plain message alice@example.invalid')
    message.add_alternative('<p>Alternative HTML alice@example.invalid</p>',subtype='html')
    view,text,_=present(packet(message.as_bytes()))
    assert 'Readable plain message' in view['messages'][0]['body']
    assert 'Alternative HTML' not in view['messages'][0]['body'] and 'Alternative HTML' in text


@pytest.mark.parametrize('value',['Café "Alice"\\Jones\nHello','日本語 alice@example.invalid','emoji 😀\tprivate','a\bb\fc'])
def test_value_offsets_match_json_escape_widths_without_changing_clear_text(value):
    payload={'z':[value],'a':{'quote':'"\\\n'}};text=json.dumps(payload,ensure_ascii=False,sort_keys=True)
    doc=IndexedDocument(payload,text,[])
    assert doc.string(('z',0))==value and doc.string(('a','quote'))=='"\\\n'
    start=text.index(json.dumps(value,ensure_ascii=False))+1
    doc=IndexedDocument(payload,text,[{'start':start,'end':start+1,'label':'other_pii'}])
    assert doc.string(('z',0)).startswith('[PRIVATE_0]')


def test_masked_json_can_be_invalid_but_readable_view_uses_exact_source_offsets():
    payload={'messages':[{'body':'Contact alice@example.invalid','mime_tree':{'headers':[]},'count':12345}]}
    text=json.dumps(payload,ensure_ascii=False,sort_keys=True);a=text.index('12345');b=text.index('alice@example.invalid')
    spans=[{'start':a,'end':a+5,'label':'account_number'},{'start':b,'end':b+21,'label':'private_email'}]
    view=mail_presentation(payload,text,spans)
    assert view['messages'][0]['body']=='Contact [PRIVATE_0]' or view['messages'][0]['body']=='Contact [PRIVATE_1]'
    assert 'alice@' not in json.dumps(view)


def test_html_parser_returns_only_text_and_never_activates_url_or_markup():
    reader=ReadableHTML();reader.feed('<p onclick="attack()">Hello &amp; welcome</p><svg onload="attack()"></svg><a href="javascript:attack()">Action</a>');reader.close()
    assert reader.result()=='Hello & welcome\nAction' and reader.links==['javascript:attack()']


def test_serialization_mismatch_cannot_create_an_unbound_view():
    with pytest.raises(Denied):IndexedDocument({'body':'private'},'{"body":"different"}',[])


def test_stored_readable_view_is_bound_to_candidate_and_tamper_is_rejected(local_gate):
    e=local_gate;cookie,csrf=login(e);result=prepare(e,cookie,csrf)
    assert result['presentation']['schema']=='biggy.local-mail-review.v1'
    assert 'alice@' not in json.dumps(result['presentation'])
    with e.runtime.store.connection() as c:
        c.execute("UPDATE candidates SET body=replace(body,'biggy.local-mail-review.v1','tampered-view') WHERE id=?",(result['id'],))
    with pytest.raises(Denied):e.runtime.preview(cookie,'http://127.0.0.1:8790',result['id'])


def test_review_binding_changes_when_readable_presentation_changes(local_gate):
    e=local_gate;cookie,csrf=login(e);result=prepare(e,cookie,csrf);old=e.runtime.store.preview(result['id'])
    live=e.runtime.gateway('http://127.0.0.1:8790').resolve('mail:thread1')
    modified={**result['presentation'],'messages':[{'headers':{},'body':'Different reviewed text','links':[]}]}
    staged=e.runtime.store.stage('mail:thread1',old['source']['revision'],live['payload'],old['payload'],old['scan_binding'],presentation=modified)
    assert staged['binding']!=result['preview_hash']
    with pytest.raises(Denied):e.runtime.store.approve(staged['id'],result['preview_hash'],actor='fixture',session='fixture')

def test_inspection_details_are_structured_and_headers_use_same_masks():
    message=EmailMessage();message['From']='sender@example.invalid';message['Subject']='Newsletter';message['X-Contact']='hidden@example.invalid'
    message.set_content('Plain alice@example.invalid');message.add_alternative('<p>HTML alice@example.invalid</p>',subtype='html')
    view,text,spans=present(packet(message.as_bytes()))
    details=view['inspection']
    assert details['canonical_bytes']==len(text.encode()) and details['message_count']==1
    assert details['part_count']==3 and details['redacted_sections']==view['redactions'] and view['redactions']>0
    assert details['categories']==[{'label':'private_email','spans':len(spans)}]
    assert len(details['messages'][0]['parts'])==3
    raw=json.dumps(details)
    assert 'sender@example.invalid' not in raw and 'hidden@example.invalid' not in raw and '<p>' not in raw
    assert any(h['name']=='X-Contact' and '[PRIVATE_' in h['value'] for h in details['messages'][0]['parts'][0]['headers'])


def test_inspection_stats_reject_free_text_and_nonfinite_values():
    payload=packet(b'From: sender@example.invalid\r\nContent-Type: text/plain\r\n\r\nHello alice@example.invalid')
    text=json.dumps(payload,ensure_ascii=False,sort_keys=True)
    view=mail_presentation(payload,text,[],scan={'device':'secret-source','tokens':True,'inference_windows':-1},receipt={'elapsed_seconds':float('nan'),'warm_reused':'secret'})
    assert view['inspection']['processing']=={}
